"""Evaluation caps of the prediction sink (``PlanLimits.max_pred_sink*``); absent on a licensed install."""

from __future__ import annotations

from datetime import UTC, datetime

from fastapi import status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from pycaret_server.billing import plans
from pycaret_server.errors import ApiError
from pycaret_server.pred_sink.models import PredSink, PredSinkDestination, PredSinkRow


def _cap(db: Session, workspace_id: str, attr: str) -> int | None:
    _plan, limits = plans._workspace_limits(db, workspace_id)  # noqa: SLF001
    return None if limits is None else getattr(limits, attr, None)


def sink_count(db: Session, workspace_id: str) -> int:
    return int(db.scalar(select(func.count()).select_from(PredSink).where(PredSink.workspace_id == workspace_id)) or 0)


def rows_today(db: Session, workspace_id: str, *, now: datetime | None = None) -> int:
    day = (now or datetime.now(UTC)).date()
    return int(
        db.scalar(
            select(func.count())
            .select_from(PredSinkRow)
            .where(PredSinkRow.workspace_id == workspace_id, PredSinkRow.day == day)
        )
        or 0
    )


def rows_left_today(db: Session, workspace_id: str) -> int | None:
    """Rows that may still be kept today (``None`` = unlimited)."""
    cap = _cap(db, workspace_id, "max_pred_sink_rows_per_day")
    return None if cap is None else max(0, cap - rows_today(db, workspace_id))


def check_sink_quota(db: Session, workspace_id: str) -> None:
    cap = _cap(db, workspace_id, "max_pred_sinks")
    if cap is None:
        return
    used = sink_count(db, workspace_id)
    if used >= cap:
        raise ApiError(
            status.HTTP_402_PAYMENT_REQUIRED,
            "pred_sink_limit_reached",
            f"this workspace already publishes predictions from {used} of the {cap} deployments it may",
            used=used,
            cap=cap,
        )


def check_destination_quota(db: Session, workspace_id: str) -> None:
    cap = _cap(db, workspace_id, "max_pred_sink_destinations")
    if cap is None:
        return
    used = int(
        db.scalar(
            select(func.count()).select_from(PredSinkDestination).where(PredSinkDestination.workspace_id == workspace_id)
        )
        or 0
    )
    if used >= cap:
        raise ApiError(
            status.HTTP_402_PAYMENT_REQUIRED,
            "pred_sink_destination_limit",
            f"this workspace already has {used} of the {cap} write-back destinations it may keep",
            used=used,
            cap=cap,
        )


def retention_days(db: Session, workspace_id: str, asked: int | None) -> int:
    """Retention to apply: the asked value (or the default), bounded by the evaluation cap."""
    from pycaret_server.config import get_settings

    days = asked or get_settings().pred_sink_retention_days
    cap = _cap(db, workspace_id, "max_pred_sink_retention_days")
    return min(days, cap) if cap is not None else days
