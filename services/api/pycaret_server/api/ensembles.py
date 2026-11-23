"""Blend / Stack ensembles from the results screen.

- ``GET  /runs/{run_id}/ensembles/options`` — what may be offered for this
  run: blend methods, meta-learners, and per-trial eligibility (with the
  reason a trial can't be picked).
- ``POST /runs/{run_id}/ensembles`` — validate + queue an ensemble trial in
  the same run. Returns 202 with the new (queued) trial; it is polled like
  any other trial. Validation failures are 422 with a readable ``detail``.

Access: project roles (``project_access``): options need ``viewer`` on the
run's project, creating an ensemble needs ``editor``. Logic lives in
``pycaret_server.runs.ensembles``.
"""

from __future__ import annotations

import logging
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server.api.runs import _run_access, _trial_response_dict
from pycaret_server.auth import CurrentUser
from pycaret_server.db import Trial, get_db
from pycaret_server.errors import ApiError
from pycaret_server.runs import ensembles as ens

router = APIRouter(tags=["ensembles"])
_log = logging.getLogger(__name__)


class EnsembleCreate(BaseModel):
    """Body of ``POST /runs/{run_id}/ensembles``."""

    model_config = ConfigDict(extra="forbid")

    kind: Literal["blend", "stack"]
    trial_ids: list[str] = Field(min_length=1, max_length=50)
    #: Blend only: ``soft`` / ``hard`` (classification) or ``average``
    #: (regression). Omitted = soft when every member supports it, else hard.
    method: str | None = None
    #: Stack only: an id from the options' ``meta_learners``.
    meta_learner: str | None = None


def _proba_ids(task: str) -> frozenset[str]:
    try:
        return ens.soft_voting_model_ids(task)
    except Exception:  # noqa: BLE001 — unknown task / engine import issue
        _log.warning("soft-voting lookup failed for task %r", task, exc_info=True)
        return frozenset()


@router.get("/runs/{run_id}/ensembles/options")
def ensemble_options(
    run_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    run = _run_access(run_id, user, db, "viewer")
    trials = list(db.scalars(select(Trial).where(Trial.run_id == run_id)).all())
    task = ((run.snapshot or {}).get("task") or "").lower()
    return ens.ensemble_options(run, trials, _proba_ids(task))


@router.post("/runs/{run_id}/ensembles", status_code=status.HTTP_202_ACCEPTED)
def create_ensemble(
    run_id: str,
    payload: EnsembleCreate,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    run = _run_access(run_id, user, db, "editor")
    # Only this run's trials: ids from elsewhere read as "not found", so a
    # request can't probe other workspaces' trial names.
    rows = db.scalars(
        select(Trial).where(Trial.id.in_(payload.trial_ids), Trial.run_id == run_id)
    ).all()
    by_id = {t.id: t for t in rows}
    task = ((run.snapshot or {}).get("task") or "").lower()
    try:
        resolved = ens.resolve_ensemble(
            run=run,
            trials_by_id=by_id,
            kind=payload.kind,
            trial_ids=payload.trial_ids,
            method=payload.method,
            meta_learner=payload.meta_learner,
            proba_ids=_proba_ids(task),
        )
        members = [by_id[tid] for tid in resolved.member_ids]
        override = ens.member_setup_override(db, members)
    except ens.EnsembleRequestError as exc:
        # One literal code for the envelope; the specific, localizable reason
        # travels as ``reason_code`` (+ its params) for the web's ensemble strings.
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "ensemble_request_invalid",
            str(exc),
            reason_code=exc.code,
            **exc.params,
        ) from exc
    trial = ens.create_ensemble_trial(db, run, resolved, members, override, user_id=user.id)
    return _trial_response_dict(trial)
