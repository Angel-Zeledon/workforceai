"""Caps of hyperparameter studies: the account's volume limits plus fixed ceilings."""

from __future__ import annotations

from dataclasses import dataclass

from fastapi import status
from pycaret.core.hpo.study import HARD_MAX_PARALLELISM, HARD_MAX_TIMEOUT_S, HARD_MAX_TRIALS, StudySpec
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from pycaret_server.billing import plans
from pycaret_server.db import HpoStudy
from pycaret_server.errors import ApiError

ACTIVE_STATUSES = ("queued", "running")
LICENCE_HINT = "ask sales@mlflow.es for a license"


@dataclass(frozen=True)
class HpoCaps:
    max_trials: int
    parallelism: int
    timeout_s: int
    active_studies: int | None
    studies: int | None


def caps_for(db: Session, workspace_id: str) -> HpoCaps:
    """Limits that apply to a workspace (``None`` = no account limit; the ceilings still hold)."""
    _plan, limits = plans._workspace_limits(db, workspace_id)

    def cap(name: str) -> int | None:
        return None if limits is None else getattr(limits, name, None)

    trials, par = cap("max_hpo_trials_per_study"), cap("max_hpo_parallelism")
    return HpoCaps(
        max_trials=min(HARD_MAX_TRIALS, trials) if trials else HARD_MAX_TRIALS,
        parallelism=min(HARD_MAX_PARALLELISM, par) if par else HARD_MAX_PARALLELISM,
        timeout_s=HARD_MAX_TIMEOUT_S,
        active_studies=cap("max_hpo_active_studies"),
        studies=cap("max_hpo_studies"),
    )


def count_studies(db: Session, workspace_id: str, *, active_only: bool = False) -> int:
    q = select(func.count()).select_from(HpoStudy).where(HpoStudy.workspace_id == workspace_id)
    if active_only:
        q = q.where(HpoStudy.status.in_(ACTIVE_STATUSES))
    return int(db.scalar(q) or 0)


def check_budget(caps: HpoCaps, spec: StudySpec, *, extra_trials: int | None = None) -> None:
    """422 when the study asks for more trials or parallelism than the account allows."""
    total = spec.max_trials if extra_trials is None else extra_trials
    if total > caps.max_trials:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "hpo_trials_over_cap",
            f"this account allows {caps.max_trials} trials per study; {LICENCE_HINT} for more",
            max=caps.max_trials,
        )
    if spec.parallelism > caps.parallelism:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "hpo_parallelism_over_cap",
            f"this account allows {caps.parallelism} trials at once; {LICENCE_HINT} for more",
            max=caps.parallelism,
        )


def check_can_create(db: Session, workspace_id: str, caps: HpoCaps) -> None:
    if caps.studies is not None and count_studies(db, workspace_id) >= caps.studies:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "hpo_study_limit_reached",
            f"this workspace already keeps {caps.studies} studies; delete one or {LICENCE_HINT}",
            max=caps.studies,
        )


def check_can_activate(db: Session, workspace_id: str, caps: HpoCaps, exclude_id: str | None = None) -> None:
    if caps.active_studies is None:
        return
    q = (
        select(func.count())
        .select_from(HpoStudy)
        .where(HpoStudy.workspace_id == workspace_id, HpoStudy.status.in_(ACTIVE_STATUSES))
    )
    if exclude_id:
        q = q.where(HpoStudy.id != exclude_id)
    if int(db.scalar(q) or 0) >= caps.active_studies:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "hpo_active_limit_reached",
            f"{caps.active_studies} studies are already running; wait for one to finish or {LICENCE_HINT}",
            max=caps.active_studies,
        )
