"""Phase 0-v2 trial-centric read API.

The legacy ``/runs/{run_id}/trials/...`` routes are the primary surface
(every Trial belongs to one Run via ``Trial.run_id``). These endpoints
exist as a convenience for the cross-experiment views — "every Trial
in this Experiment" — and for direct deep-linking by trial id.

Endpoints:

- ``GET    /experiments/{experiment_id}/trials``
- ``GET    /trials/{trial_id}``                          (direct fetch)
- ``PATCH  /trials/{trial_id}``                          (name, notes)
- ``DELETE /trials/{trial_id}``                          (refuses if promoted)
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server import body_fields
from pycaret_server.api.project_access import (
    ProjectRole,
    require_experiment_role,
    require_trial_role,
)
from pycaret_server.auth import CurrentUser
from pycaret_server.db import Experiment, Trial, get_db
from pycaret_server.errors import ApiError

router = APIRouter(tags=["trials"])


def _experiment_workspace(experiment_id: str, user, db: Session) -> Experiment:
    e, _p = require_experiment_role(db, user, experiment_id, "viewer")
    return e


def _trial_workspace(trial_id: str, user, db: Session, min_role: ProjectRole) -> Trial:
    """Trial by id, checked against its owning project (trial -> run -> project)."""
    return require_trial_role(db, user, trial_id, min_role)


def _serialise(t: Trial) -> dict:
    return {
        "id": t.id,
        "run_id": t.run_id,
        "experiment_id": t.experiment_id,
        "workspace_id": t.workspace_id,
        "name": t.name,
        "model_id": t.model_id,
        "kind": t.kind or "compare",
        "status": t.status,
        "rank": t.rank,
        "is_best": bool(t.is_best),
        "is_baseline": bool(t.is_baseline),
        "metrics": dict(t.metrics or {}),
        "params": dict(t.params or {}),
        "started_at": t.started_at.isoformat() if t.started_at else None,
        "finished_at": t.finished_at.isoformat() if t.finished_at else None,
        "duration_ms": t.duration_ms,
        "error": t.error,
        "stored_path": t.stored_path,
        "sha256": t.sha256,
        "size_bytes": t.size_bytes,
        "has_artifact": bool(t.stored_path),
        "parent_trial_ids": t.parent_trial_ids or [],
        "created_by_action_id": t.created_by_action_id,
        "fitted_pipeline_id": t.fitted_pipeline_id,
        "notes": t.notes,
        "created_at": t.created_at.isoformat() if t.created_at else None,
        "updated_at": t.updated_at.isoformat() if t.updated_at else None,
    }


@router.get("/experiments/{experiment_id}/trials")
def list_experiment_trials(
    experiment_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    kind: str | None = None,
    run_id: str | None = None,
    limit: int = 200,
) -> dict:
    """Every Trial under an Experiment, optionally narrowed.

    Filters:
      - ``kind`` — ``compare`` | ``tuned`` | ``ensembled`` | ``blended`` | ``stacked`` | ``manual``.
      - ``run_id`` — limit to Trials in a single Run.
      - ``limit`` — cap at 1000 (default 200).
    """
    _experiment_workspace(experiment_id, user, db)
    bounded = max(1, min(int(limit), 1000))
    q = (
        select(Trial)
        .where(Trial.experiment_id == experiment_id)
        .order_by(Trial.created_at.desc())
        .limit(bounded)
    )
    if kind:
        q = q.where(Trial.kind == kind)
    if run_id:
        q = q.where(Trial.run_id == run_id)
    rows = db.scalars(q).all()
    return {
        "experiment_id": experiment_id,
        "items": [_serialise(t) for t in rows],
    }


@router.get("/trials/{trial_id}")
def get_trial_direct(
    trial_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    """Fetch a Trial by id, no Run umbrella required."""
    return _serialise(_trial_workspace(trial_id, user, db, "viewer"))


@router.get("/trials/{trial_id}/explain")
def get_trial_explain(
    trial_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    """Explainability record: 200 with status ok/failed/skipped, 404 if none exists."""
    t = _trial_workspace(trial_id, user, db, "viewer")
    if not t.explain:
        raise ApiError(
            status.HTTP_404_NOT_FOUND,
            "no_explainability_data_for_this_trial",
            "no explainability data for this trial",
        )
    return dict(t.explain)


@router.patch("/trials/{trial_id}")
def patch_trial_direct(
    trial_id: str,
    payload: dict[str, Any],
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    """Mutate ``name`` / ``notes``. Other fields are workflow-derived."""
    t = _trial_workspace(trial_id, user, db, "editor")
    if "name" in payload:
        name = payload["name"]
        if name is not None and not isinstance(name, str):
            raise ApiError(
                status.HTTP_400_BAD_REQUEST,
                "name_must_be_a_string_or_null",
                "name must be a string or null",
            )
        if name and len(name) > 128:
            raise body_fields.too_long("name", 128)
        t.name = name if name else None
    if "notes" in payload:
        notes = payload["notes"]
        if notes is not None and not isinstance(notes, str):
            raise ApiError(
                status.HTTP_400_BAD_REQUEST,
                "notes_must_be_a_string_or_null",
                "notes must be a string or null",
            )
        t.notes = notes if notes else None
    db.commit()
    db.refresh(t)
    return _serialise(t)


@router.delete("/trials/{trial_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_trial(
    trial_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> None:
    """Delete a Trial. Refused if a Pipeline still references it via
    ``fitted_pipeline_id`` — un-promote first."""
    t = _trial_workspace(trial_id, user, db, "editor")
    if t.fitted_pipeline_id:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "trial_is_promoted_to_a_pipeline_un",
            "trial is promoted to a Pipeline — un-promote it before deleting",
        )
    from pycaret_server.agents.service import purge_trial_artifacts

    purge_trial_artifacts(db, [t.id])
    db.delete(t)
    db.commit()
    from pycaret_server.storage.plot_cache import purge_trial_plot_caches

    purge_trial_plot_caches([trial_id])
    return None


__all__ = ["router"]
