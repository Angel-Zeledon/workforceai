"""Evaluation caps of the inbox and the activity feed (coded 402, no plan wording)."""

from __future__ import annotations

from fastapi import status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from pycaret_server.activity import catalog
from pycaret_server.activity.models import ActivityEvent, ActivityWatch, InboxRoute
from pycaret_server.billing import plans
from pycaret_server.errors import ApiError


def cap(db: Session, workspace_id: str, attr: str) -> int | None:
    _plan, limits = plans._workspace_limits(db, workspace_id)  # noqa: SLF001
    return None if limits is None else getattr(limits, attr, None)


def event_count(db: Session, workspace_id: str) -> int:
    return int(
        db.scalar(select(func.count()).select_from(ActivityEvent).where(ActivityEvent.workspace_id == workspace_id))
        or 0
    )


def route_count(db: Session, workspace_id: str) -> int:
    return int(
        db.scalar(select(func.count()).select_from(InboxRoute).where(InboxRoute.workspace_id == workspace_id)) or 0
    )


def watch_count(db: Session, workspace_id: str) -> int:
    return int(
        db.scalar(select(func.count()).select_from(ActivityWatch).where(ActivityWatch.workspace_id == workspace_id))
        or 0
    )


def retention_days(db: Session, workspace_id: str) -> int:
    """Days an event is kept: the evaluation cap, else the install default."""
    c = cap(db, workspace_id, "max_activity_retention_days")
    return min(c, catalog.DEFAULT_RETENTION_DAYS) if c else catalog.DEFAULT_RETENTION_DAYS


def check_routes(db: Session, workspace_id: str) -> None:
    c = cap(db, workspace_id, "max_inbox_routes")
    if c is None:
        return
    used = route_count(db, workspace_id)
    if used >= c:
        raise ApiError(
            status.HTTP_402_PAYMENT_REQUIRED,
            "inbox_routes_limit_reached",
            f"This workspace already has {used} chat or paging routes; the evaluation allows {c}. "
            "Delete one you no longer use.",
            used=used,
            cap=c,
        )


def check_watches(db: Session, workspace_id: str) -> None:
    c = cap(db, workspace_id, "max_watches")
    if c is None:
        return
    used = watch_count(db, workspace_id)
    if used >= c:
        raise ApiError(
            status.HTTP_402_PAYMENT_REQUIRED,
            "watches_limit_reached",
            f"This workspace already follows {used} items; the evaluation allows {c}. Stop following one you no longer need.",
            used=used,
            cap=c,
        )
