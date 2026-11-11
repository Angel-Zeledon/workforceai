"""Deterministic recommendation engine route (Sub-project C).

Additive — reads the *existing* dataset profile (``data_sources.py``'s
``dataset_profile`` route function, called directly rather than
duplicated) and feeds it into the engine's pure rule-based
``pycaret.steps.recommender.recommend_steps``. Nothing here touches
``data_sources.py``'s own behavior; this file only imports from it.

See ``docs/superpowers/specs/2026-07-18-recommendation-engine-design.md``
for the full rule table and API contract.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends
from pycaret.steps.recommender import recommend_steps
from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server.api import data_sources
from pycaret_server.api.schemas import RecommendationResponse
from pycaret_server.auth import CurrentUser
from pycaret_server.db import Experiment, get_db

router = APIRouter(tags=["recommendations"])


def _resolve_target_column(db: Session, data_source_id: str) -> str | None:
    """Return the supervised label recorded for ``data_source_id``, or ``None``.

    The platform already stores the label on ``Experiment.target``, and
    ``Experiment.data_source_id`` points back at the DataSource — so the
    target is *derivable* from existing rows and needs no new column on
    ``DataSource`` (and therefore no migration).

    Deliberately conservative: a name is returned only when every
    supervised Experiment bound to this DataSource agrees on it. One
    dataset legitimately backing two experiments with different labels
    is not an error, and picking one of them would be a guess — exactly
    the kind of guess the deterministic engine must never make. In that
    case, and when nothing is recorded at all, the caller gets the
    pre-existing no-target behavior. The target is never inferred from
    column names.
    """
    targets = db.scalars(
        select(Experiment.target)
        .where(
            Experiment.data_source_id == data_source_id,
            Experiment.target.is_not(None),
            Experiment.target != "",
        )
        .distinct()
    ).all()
    return targets[0] if len(targets) == 1 else None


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
    ``_resolve_target_column``) — previously the target was silently
    treated as a feature whenever the caller happened not to know it,
    which is a data-leakage-shaped footgun. An explicit
    ``target_column`` always wins over the resolved one; when nothing
    resolves, behavior is exactly what it was before.
    """
    # ``is not None`` (not truthiness): an explicit empty string stays a
    # caller-chosen no-op rather than silently opting into resolution.
    effective_target = (
        target_column if target_column is not None else _resolve_target_column(db, data_source_id)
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
        recommendations=recommendations,
    )
