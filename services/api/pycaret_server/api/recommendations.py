"""Deterministic recommendation engine route (Sub-project C).

Additive — reads the *existing* dataset profile (``data_sources.py``'s
``dataset_profile`` route function, called directly rather than
duplicated) and feeds it into the engine's pure rule-based
``pycaret.steps.recommender.recommend_steps``. Nothing here touches
``data_sources.py``'s own behavior; this file only imports from it.

See ``docs/superpowers/specs/2026-07-18-recommendation-engine-design.md``
for the full rule table and API contract.

Dismissals (Studio v2 P8) are persisted per user, per pipeline spec family and
per the family's data source:

  GET     /pipeline-specs/{spec_id}/recommendation-dismissals
  POST    /pipeline-specs/{spec_id}/recommendation-dismissals         {rule}
  DELETE  /pipeline-specs/{spec_id}/recommendation-dismissals[?rule=]

A dismissal is the caller's own view preference, not a change to the project,
so every route needs only ``viewer`` on the spec's project (T27 project
roles); a caller without access gets 404, like every spec route.
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, status
from pycaret.steps.recommender import recommend_steps
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from pycaret_server.api import data_sources
from pycaret_server.api.project_access import require_spec_role, visible_project_ids
from pycaret_server.api.schemas import (
    RECOMMENDATION_RULE_PATTERN,
    RecommendationDismissalCreate,
    RecommendationDismissalsResponse,
    RecommendationResponse,
)
from pycaret_server.auth import CurrentUser
from pycaret_server.db import (
    Dataset,
    DataSource,
    Experiment,
    PipelineSpec,
    RecommendationDismissal,
    get_db,
)
from pycaret_server.errors import ApiError

router = APIRouter(tags=["recommendations"])


def resolve_target(db: Session, user: Any, data_source_id: str) -> dict[str, Any] | None:
    """Resolve the supervised label recorded for ``data_source_id``.

    The platform already stores the label on ``Experiment.target``, and
    ``Experiment.data_source_id`` points back at the DataSource — so the
    target is *derivable* from existing rows and needs no new column on
    ``DataSource`` (and therefore no migration).

    When every supervised Experiment bound to this DataSource agrees, that
    name is returned (``source="experiment"``). When they disagree, the one
    from the most recently updated Experiment wins (``source=
    "experiment_latest"``) and every distinct candidate is listed so the UI
    can say which was used and which were not. ``None`` when nothing is
    recorded. The target is never inferred from column names.

    Only Experiments in projects ``user`` can see count: neither the choice nor
    ``candidates`` nor the experiment's id and name reveal a private project.

    Returns ``{"column", "source", "experiment_id", "experiment_name",
    "candidates"}`` or ``None``.
    """
    ds = db.get(DataSource, data_source_id)
    if ds is None:
        return None
    visible = visible_project_ids(db, user, ds.workspace_id)
    if visible is not None and not visible:
        return None
    query = select(Experiment.id, Experiment.name, Experiment.target).where(
        Experiment.data_source_id == data_source_id,
        Experiment.target.is_not(None),
        Experiment.target != "",
    )
    if visible is not None:
        query = query.where(Experiment.project_id.in_(visible))
    rows = db.execute(
        query.order_by(Experiment.updated_at.desc(), Experiment.created_at.desc(), Experiment.id)
    ).all()
    if not rows:
        return None
    candidates = list(dict.fromkeys(r.target for r in rows))
    first = rows[0]
    return {
        "column": first.target,
        "source": "experiment" if len(candidates) == 1 else "experiment_latest",
        "experiment_id": first.id,
        "experiment_name": first.name,
        "candidates": candidates,
    }


def _resolve_target_column(db: Session, user: Any, data_source_id: str) -> str | None:
    """The resolved label name for ``data_source_id``, or ``None`` (see :func:`resolve_target`)."""
    resolved = resolve_target(db, user, data_source_id)
    return resolved["column"] if resolved else None


def target_resolution_for(
    db: Session, user: Any, data_source_id: str, target_column: str | None
) -> dict[str, Any] | None:
    """How the target applied to a request was chosen (additive response field)."""
    if target_column is not None:
        return {"column": target_column or None, "source": "request"}
    resolved = resolve_target(db, user, data_source_id)
    if resolved is None:
        return None
    return resolved


@router.get(
    "/data-sources/{data_source_id}/recommendations",
    response_model=RecommendationResponse,
)
def get_recommendations(
    data_source_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    sample_rows: int = 10,
    target_column: str | None = None,
) -> RecommendationResponse:
    """Recommend Pipeline Studio steps for a dataset, with reasoning.

    Delegates entirely to ``data_sources.dataset_profile`` for the
    profile (same auth check, same CSV/driver reading, same cache — it
    is a plain Python function despite the ``@router.get`` decorator,
    so calling it in-process is safe and avoids duplicating any of its
    I/O logic) and to the engine's deterministic
    ``recommend_steps(profile)`` for the rule evaluation.

    ``target_column``, when supplied, names the supervised label
    column and is forwarded to ``recommend_steps`` so the target is
    excluded from every rule (imputation, encoding, scaling, PCA,
    correlation-based removal) instead of being recommended for
    transformation like any other feature.

    When it is *not* supplied the server resolves the label itself from
    the Experiments already bound to this DataSource (see
    ``resolve_target``; several Experiments with different labels resolve to the
    most recently updated one, named in ``target_resolution``) — previously the target was silently
    treated as a feature whenever the caller happened not to know it,
    which is a data-leakage-shaped footgun. An explicit
    ``target_column`` always wins over the resolved one; when nothing
    resolves, behavior is exactly what it was before.
    """
    # ``is not None`` (not truthiness): an explicit empty string stays a
    # caller-chosen no-op rather than silently opting into resolution.
    resolution = target_resolution_for(db, user, data_source_id, target_column)
    effective_target = (
        target_column
        if target_column is not None
        else (resolution["column"] if resolution else None)
    )
    # Resolved first, then forwarded, so the profile behind these
    # recommendations is the *same* target-aware profile the Data screen
    # shows — one resolution, one cache entry, no chance of the
    # leakage warnings and the recommended steps disagreeing about
    # which column is the label.
    profile = data_sources.dataset_profile(
        data_source_id,
        user,
        db,
        sample_rows=sample_rows,
        target_column=effective_target,
    )
    recommendations = recommend_steps(profile, target_column=effective_target)
    return RecommendationResponse(
        data_source_id=data_source_id,
        target_column=effective_target,
        target_resolution=resolution,
        recommendations=recommendations,
    )


# ------------------------------------------------------------------ dismissals


def _dismissal_scope(
    db: Session, user: CurrentUser, spec_id: str, *, include_deleted: bool = False
) -> tuple[PipelineSpec, str | None]:
    """The spec (checked for ``viewer``) and the data source it was built on."""
    spec, _exp, _proj = require_spec_role(
        db, user, spec_id, "viewer", include_deleted=include_deleted
    )
    data_source_id = (
        db.scalar(select(Dataset.data_source_id).where(Dataset.id == spec.dataset_id))
        if spec.dataset_id
        else None
    )
    return spec, data_source_id


def _dismissed(
    db: Session, user_id: str, spec: PipelineSpec, data_source_id: str | None
) -> RecommendationDismissalsResponse:
    rules: list[str] = []
    if data_source_id is not None:
        rules = list(
            db.scalars(
                select(RecommendationDismissal.rule)
                .where(
                    RecommendationDismissal.user_id == user_id,
                    RecommendationDismissal.spec_family_id == spec.family_id,
                    RecommendationDismissal.data_source_id == data_source_id,
                )
                .order_by(RecommendationDismissal.created_at, RecommendationDismissal.rule)
            ).all()
        )
    return RecommendationDismissalsResponse(
        spec_family_id=spec.family_id, data_source_id=data_source_id, rules=rules
    )


@router.get(
    "/pipeline-specs/{spec_id}/recommendation-dismissals",
    response_model=RecommendationDismissalsResponse,
)
def list_recommendation_dismissals(
    spec_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> RecommendationDismissalsResponse:
    """Rules the caller dismissed for this spec family and its data source."""
    # Old (soft-deleted) versions stay readable by id, like the spec itself.
    spec, data_source_id = _dismissal_scope(db, user, spec_id, include_deleted=True)
    return _dismissed(db, user.id, spec, data_source_id)


@router.post(
    "/pipeline-specs/{spec_id}/recommendation-dismissals",
    response_model=RecommendationDismissalsResponse,
)
def dismiss_recommendation(
    spec_id: str,
    payload: RecommendationDismissalCreate,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> RecommendationDismissalsResponse:
    """Dismiss one rule. Idempotent: dismissing it again changes nothing."""
    spec, data_source_id = _dismissal_scope(db, user, spec_id)
    if data_source_id is None:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "this_pipeline_has_no_dataset_so_it",
            "this pipeline has no dataset, so it has no recommendations to dismiss",
        )
    exists = db.scalar(
        select(RecommendationDismissal.id).where(
            RecommendationDismissal.user_id == user.id,
            RecommendationDismissal.spec_family_id == spec.family_id,
            RecommendationDismissal.data_source_id == data_source_id,
            RecommendationDismissal.rule == payload.rule,
        )
    )
    if exists is None:
        db.add(
            RecommendationDismissal(
                user_id=user.id,
                experiment_id=spec.experiment_id,
                spec_family_id=spec.family_id,
                data_source_id=data_source_id,
                rule=payload.rule,
            )
        )
        try:
            db.commit()
        except IntegrityError:
            # A concurrent request dismissed the same rule first.
            db.rollback()
    return _dismissed(db, user.id, spec, data_source_id)


@router.delete(
    "/pipeline-specs/{spec_id}/recommendation-dismissals",
    response_model=RecommendationDismissalsResponse,
)
def restore_recommendations(
    spec_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    rule: Annotated[str | None, Query(pattern=RECOMMENDATION_RULE_PATTERN)] = None,
) -> RecommendationDismissalsResponse:
    """Bring back one dismissed rule (``?rule=``) or all of them."""
    spec, data_source_id = _dismissal_scope(db, user, spec_id)
    if data_source_id is not None:
        stmt = delete(RecommendationDismissal).where(
            RecommendationDismissal.user_id == user.id,
            RecommendationDismissal.spec_family_id == spec.family_id,
            RecommendationDismissal.data_source_id == data_source_id,
        )
        if rule is not None:
            stmt = stmt.where(RecommendationDismissal.rule == rule)
        db.execute(stmt.execution_options(synchronize_session=False))
        db.commit()
    return _dismissed(db, user.id, spec, data_source_id)
