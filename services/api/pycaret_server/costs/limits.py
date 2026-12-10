"""Evaluation volume caps of reproducibility and cost management.

Both caps come from the workspace's limits (``max_reproductions_per_day``, ``max_cost_budgets``);
they apply on evaluation accounts and are absent (unlimited) on a licensed install.
"""

from __future__ import annotations

from datetime import UTC, datetime

from fastapi import status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from pycaret_server.billing import plans
from pycaret_server.db import CostBudget, RunReproduction
from pycaret_server.errors import ApiError


def _cap(db: Session, workspace_id: str, attr: str) -> int | None:
    _plan, limits = plans._workspace_limits(db, workspace_id)  # noqa: SLF001
    return getattr(limits, attr, None) if limits is not None else None


def reproductions_today(db: Session, workspace_id: str, *, now: datetime | None = None) -> int:
    """Reproductions the workspace started since 00:00 UTC (shown on the Usage page)."""
    now = now or datetime.now(UTC)
    day = datetime(now.year, now.month, now.day, tzinfo=UTC)
    return int(
        db.scalar(
            select(func.count())
            .select_from(RunReproduction)
            .where(RunReproduction.workspace_id == workspace_id, RunReproduction.created_at >= day)
        )
        or 0
    )


def budget_count(db: Session, workspace_id: str) -> int:
    return int(
        db.scalar(
            select(func.count()).select_from(CostBudget).where(CostBudget.workspace_id == workspace_id)
        )
        or 0
    )


def check_reproduction_quota(db: Session, workspace_id: str, *, now: datetime | None = None) -> None:
    """402 once the workspace started its daily quota of reproductions (UTC day)."""
    cap = _cap(db, workspace_id, "max_reproductions_per_day")
    if cap is None:
        return
    used = reproductions_today(db, workspace_id, now=now)
    if used >= cap:
        raise ApiError(
            status.HTTP_402_PAYMENT_REQUIRED,
            "reproduction_daily_limit",
            f"this workspace can start {cap} reproductions per day; try again tomorrow",
            max=cap,
            used=used,
        )


def check_budget_quota(db: Session, workspace_id: str) -> None:
    """402 when the workspace already keeps as many cost budgets as it may."""
    cap = _cap(db, workspace_id, "max_cost_budgets")
    if cap is None:
        return
    if budget_count(db, workspace_id) >= cap:
        raise ApiError(
            status.HTTP_402_PAYMENT_REQUIRED,
            "cost_budget_limit",
            f"this workspace can keep at most {cap} cost budgets",
            max=cap,
        )
