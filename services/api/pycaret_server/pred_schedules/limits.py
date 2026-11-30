"""Plan and abuse caps of scheduled predictions.

Plan limits (``PlanLimits.max_prediction_*``) apply only while hosted billing
is on; the ``pred_*`` settings are safety nets that always apply.
"""

from __future__ import annotations

from datetime import UTC, datetime

from fastapi import status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from pycaret_server.billing import plans
from pycaret_server.config import get_settings
from pycaret_server.db import PredictionRun, PredictionSchedule
from pycaret_server.errors import ApiError


def _cap(db: Session, workspace_id: str, plan_attr: str, setting_cap: int | None):
    """``(cap, from_plan)``: the lowest of the plan cap and the install cap."""
    _plan, limits = plans._workspace_limits(db, workspace_id)
    plan_cap = getattr(limits, plan_attr, None) if limits else None
    caps = [(c, src) for c, src in ((plan_cap, True), (setting_cap, False)) if c is not None]
    if not caps:
        return None, False
    return min(caps, key=lambda x: x[0])


def check_schedule_count(db: Session, workspace_id: str) -> None:
    cap, from_plan = _cap(
        db,
        workspace_id,
        "max_prediction_schedules",
        get_settings().pred_max_schedules_per_workspace,
    )
    if cap is None:
        return
    n = db.scalar(
        select(func.count())
        .select_from(PredictionSchedule)
        .where(PredictionSchedule.workspace_id == workspace_id)
    )
    if (n or 0) >= cap:
        raise ApiError(
            status.HTTP_402_PAYMENT_REQUIRED if from_plan else status.HTTP_409_CONFLICT,
            "pred_schedule_limit",
            f"this workspace can have at most {cap} scheduled predictions",
            max=cap,
        )


def rows_limit(db: Session, workspace_id: str) -> int:
    """Most rows one run may score."""
    cap, _ = _cap(db, workspace_id, "max_prediction_rows", get_settings().batch_max_rows)
    return int(cap or get_settings().batch_max_rows)


def _utc_midnight() -> datetime:
    now = datetime.now(UTC)
    return now.replace(hour=0, minute=0, second=0, microsecond=0)


def runs_today(db: Session, workspace_id: str) -> int:
    return int(
        db.scalar(
            select(func.count())
            .select_from(PredictionRun)
            .where(
                PredictionRun.workspace_id == workspace_id,
                PredictionRun.created_at >= _utc_midnight(),
            )
        )
        or 0
    )


def daily_runs_cap(db: Session, workspace_id: str) -> int | None:
    cap, _ = _cap(
        db,
        workspace_id,
        "max_prediction_runs_per_day",
        get_settings().pred_max_runs_per_day_per_workspace,
    )
    return cap


def daily_runs_exhausted(db: Session, workspace_id: str) -> int | None:
    """The cap when today's runs already reached it, else ``None``."""
    cap = daily_runs_cap(db, workspace_id)
    if cap is not None and runs_today(db, workspace_id) >= cap:
        return int(cap)
    return None


def check_daily_runs(db: Session, workspace_id: str) -> None:
    cap = daily_runs_exhausted(db, workspace_id)
    if cap is not None:
        raise ApiError(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "pred_daily_run_limit",
            f"this workspace reached its {cap} prediction runs for today; try again tomorrow",
            max=cap,
        )


def emails_today(db: Session, workspace_id: str) -> int:
    """Mails the runs of the workspace sent since UTC midnight."""
    rows = db.scalars(
        select(PredictionRun.details).where(
            PredictionRun.workspace_id == workspace_id,
            PredictionRun.created_at >= _utc_midnight(),
        )
    ).all()
    total = 0
    for d in rows:
        try:
            total += int((((d or {}).get("delivery") or {}).get("email") or {}).get("sent", 0))
        except (TypeError, ValueError):
            continue
    return total
