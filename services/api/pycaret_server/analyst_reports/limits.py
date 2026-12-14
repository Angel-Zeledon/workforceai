"""Volume caps of scheduled reports.

``PlanLimits.max_report_*`` / ``min_report_interval_seconds`` hold for evaluation
accounts (clear numbers, every feature on); the ``report_*`` settings are safety
nets that also apply to self-hosted installs. The lowest cap of the two wins.
"""

from __future__ import annotations

from datetime import UTC, datetime

from fastapi import status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from pycaret_server.analyst_reports import timing
from pycaret_server.billing import plans
from pycaret_server.config import get_settings
from pycaret_server.db import ReportRun, ReportSchedule
from pycaret_server.errors import ApiError


def _cap(db: Session, workspace_id: str, plan_attr: str, setting_cap: int | None):
    """``(cap, from_plan)``: the lowest of the account cap and the install cap."""
    _plan, limits = plans._workspace_limits(db, workspace_id)
    plan_cap = getattr(limits, plan_attr, None) if limits else None
    caps = [(c, src) for c, src in ((plan_cap, True), (setting_cap, False)) if c is not None]
    if not caps:
        return None, False
    return min(caps, key=lambda x: x[0])


def check_schedule_count(db: Session, workspace_id: str) -> None:
    cap, from_plan = _cap(db, workspace_id, "max_report_schedules", get_settings().report_max_schedules_per_workspace)
    if cap is None:
        return
    n = db.scalar(
        select(func.count()).select_from(ReportSchedule).where(ReportSchedule.workspace_id == workspace_id)
    )
    if (n or 0) >= cap:
        raise ApiError(
            status.HTTP_402_PAYMENT_REQUIRED if from_plan else status.HTTP_409_CONFLICT,
            "report_schedule_limit",
            f"this workspace can have at most {cap} scheduled reports",
            max=cap,
        )


def recipient_cap(db: Session, workspace_id: str) -> int:
    cap, _ = _cap(db, workspace_id, "max_report_recipients", get_settings().report_max_recipients)
    return int(cap or get_settings().report_max_recipients)


def check_interval(db: Session, workspace_id: str, tt: dict) -> None:
    _plan, limits = plans._workspace_limits(db, workspace_id)
    floor = getattr(limits, "min_report_interval_seconds", None) if limits else None
    if floor is None:
        return
    gap = timing.shortest_gap_seconds(tt)
    if gap is not None and gap < floor:
        minutes = max(1, round(floor / 60))
        raise ApiError(
            status.HTTP_402_PAYMENT_REQUIRED,
            "report_interval_too_short",
            f"a report can run at most every {minutes} minutes in this workspace",
            minutes=minutes,
        )


def _utc_midnight() -> datetime:
    return datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)


def runs_today(db: Session, workspace_id: str) -> int:
    return int(
        db.scalar(
            select(func.count())
            .select_from(ReportRun)
            .where(ReportRun.workspace_id == workspace_id, ReportRun.created_at >= _utc_midnight())
        )
        or 0
    )


def daily_runs_cap(db: Session, workspace_id: str) -> int | None:
    cap, _ = _cap(db, workspace_id, "max_report_runs_per_day", get_settings().report_max_runs_per_day_per_workspace)
    return cap


def daily_runs_exhausted(db: Session, workspace_id: str) -> int | None:
    """The cap when today's runs reached it, else ``None``."""
    cap = daily_runs_cap(db, workspace_id)
    if cap is not None and runs_today(db, workspace_id) >= cap:
        return int(cap)
    return None


def check_daily_runs(db: Session, workspace_id: str) -> None:
    cap = daily_runs_exhausted(db, workspace_id)
    if cap is not None:
        raise ApiError(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "report_daily_run_limit",
            f"this workspace reached its {cap} report runs for today; try again tomorrow",
            max=cap,
        )


def emails_today(db: Session, workspace_id: str) -> int:
    rows = db.scalars(
        select(ReportRun.delivered_to).where(
            ReportRun.workspace_id == workspace_id, ReportRun.created_at >= _utc_midnight()
        )
    ).all()
    total = 0
    for d in rows:
        try:
            total += len((d or {}).get("email") or [])
        except TypeError:
            continue
    return total
