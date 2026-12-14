"""Evaluation volume cap of dashboards (``PlanLimits.max_dashboards``); absent on a licensed install."""

from __future__ import annotations

from fastapi import status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from pycaret_server.billing import plans
from pycaret_server.db import Dashboard
from pycaret_server.errors import ApiError


def dashboard_count(db: Session, workspace_id: str) -> int:
    return int(
        db.scalar(
            select(func.count())
            .select_from(Dashboard)
            .where(Dashboard.workspace_id == workspace_id, Dashboard.archived_at.is_(None))
        )
        or 0
    )


def check_dashboard_quota(db: Session, workspace_id: str) -> None:
    """402 when the workspace already keeps as many dashboards as its limits allow."""
    _plan, limits = plans._workspace_limits(db, workspace_id)  # noqa: SLF001
    cap = None if limits is None else limits.max_dashboards
    if cap is None:
        return
    used = dashboard_count(db, workspace_id)
    if used >= cap:
        raise ApiError(
            status.HTTP_402_PAYMENT_REQUIRED,
            "dashboard_limit_reached",
            f"this workspace already has {used} of the {cap} dashboards it may keep; delete one you no longer use",
            used=used,
            cap=cap,
        )
