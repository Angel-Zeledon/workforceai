"""Monthly budgets with warn / exceeded alerts and an optional block on new jobs."""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import Any

from fastapi import status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from pycaret_server.db import CostBudget, CostBudgetAlert, CostUsage
from pycaret_server.errors import ApiError

_log = logging.getLogger(__name__)

SCOPES = ("workspace", "project", "experiment", "user")


def period_key(now: datetime | None = None) -> str:
    return (now or datetime.now(UTC)).strftime("%Y-%m")


def month_bounds(now: datetime | None = None) -> tuple[datetime, datetime]:
    now = now or datetime.now(UTC)
    start = datetime(now.year, now.month, 1, tzinfo=UTC)
    end = datetime(now.year + (now.month == 12), 1 if now.month == 12 else now.month + 1, 1, tzinfo=UTC)
    return start, end


def _usage_filter(b: CostBudget) -> list[Any]:
    conds: list[Any] = [CostUsage.workspace_id == b.workspace_id]
    col = {
        "project": CostUsage.project_id,
        "experiment": CostUsage.experiment_id,
        "user": CostUsage.user_id,
    }.get(b.scope_kind)
    if col is not None:
        conds.append(col == b.scope_id)
    return conds


def llm_spent_micro(
    db: Session, workspace_id: str, start: datetime, end: datetime, *, user_id: str | None = None
) -> int:
    """Gateway spend (micro-USD) of the workspace, or of one user, in ``[start, end)``."""
    from pycaret_server.llm_endpoints.models import LlmUsage

    q = select(func.coalesce(func.sum(LlmUsage.cost_micro), 0)).where(
        LlmUsage.workspace_id == workspace_id, LlmUsage.created_at >= start, LlmUsage.created_at < end
    )
    if user_id:
        q = q.where(LlmUsage.user_id == user_id)
    return int(db.scalar(q) or 0)


def spent_micro(db: Session, b: CostBudget, now: datetime | None = None) -> int:
    """What the budget's scope spent this month: compute, plus LLM tokens for workspace / user scopes."""
    start, end = month_bounds(now)
    total = int(
        db.scalar(
            select(func.coalesce(func.sum(CostUsage.cost_micro), 0)).where(
                *_usage_filter(b), CostUsage.ended_at >= start, CostUsage.ended_at < end
            )
        )
        or 0
    )
    if b.include_llm and b.scope_kind in ("workspace", "user"):
        total += llm_spent_micro(
            db, b.workspace_id, start, end, user_id=b.scope_id if b.scope_kind == "user" else None
        )
    return total


def state_of(spent: int, b: CostBudget) -> str:
    """``ok`` | ``warn`` | ``exceeded``."""
    if b.amount_micro <= 0:
        return "ok"
    if spent >= b.amount_micro:
        return "exceeded"
    if spent * 100 >= b.amount_micro * b.warn_pct:
        return "warn"
    return "ok"


def budget_status(db: Session, b: CostBudget, now: datetime | None = None) -> dict[str, Any]:
    spent = spent_micro(db, b, now)
    return {
        "id": b.id,
        "name": b.name,
        "scope_kind": b.scope_kind,
        "scope_id": b.scope_id,
        "amount": b.amount_micro / 1e6,
        "currency": b.currency,
        "warn_pct": b.warn_pct,
        "block_new_jobs": b.block_new_jobs,
        "include_llm": b.include_llm,
        "enabled": b.enabled,
        "period": period_key(now),
        "spent": spent / 1e6,
        "percent": round(100 * spent / b.amount_micro, 1) if b.amount_micro else 0.0,
        "state": state_of(spent, b) if b.enabled else "disabled",
        "blocking": bool(b.enabled and b.block_new_jobs and state_of(spent, b) == "exceeded"),
    }


def evaluate_budgets(db: Session, workspace_id: str, now: datetime | None = None) -> list[dict[str, Any]]:
    """Raise the alerts the month's spending earned (each level once per budget and month).

    A new alert is fired as the webhook event ``cost.budget.warn`` / ``cost.budget.exceeded``
    (the workspace's webhook subscriptions and action rules receive it).
    """
    fired: list[dict[str, Any]] = []
    period = period_key(now)
    for b in db.scalars(
        select(CostBudget).where(CostBudget.workspace_id == workspace_id, CostBudget.enabled.is_(True))
    ):
        spent = spent_micro(db, b, now)
        st = state_of(spent, b)
        levels = {"ok": [], "warn": ["warn"], "exceeded": ["warn", "exceeded"]}[st]
        for level in levels:
            exists = db.scalar(
                select(CostBudgetAlert.id).where(
                    CostBudgetAlert.budget_id == b.id,
                    CostBudgetAlert.period_key == period,
                    CostBudgetAlert.level == level,
                )
            )
            if exists:
                continue
            db.add(
                CostBudgetAlert(
                    budget_id=b.id, workspace_id=workspace_id, period_key=period, level=level,
                    spent_micro=spent, amount_micro=b.amount_micro,
                )
            )
            db.commit()
            payload = {
                "workspace_id": workspace_id,
                "budget_id": b.id,
                "name": b.name,
                "scope_kind": b.scope_kind,
                "scope_id": b.scope_id,
                "level": level,
                "period": period,
                "spent": spent / 1e6,
                "amount": b.amount_micro / 1e6,
                "currency": b.currency,
                "blocks_new_jobs": bool(b.block_new_jobs and level == "exceeded"),
            }
            fired.append(payload)
            try:
                from pycaret_server.webhooks import fire_event_async

                fire_event_async(f"cost.budget.{level}", payload)
            except Exception:  # noqa: BLE001 - an alert target outage must not break training
                _log.warning("budget webhook failed", exc_info=True)
            # One email per recipient, level and month: the alert row above is the de-dup.
            from pycaret_server.costs.notify import notify_budget_alert

            notify_budget_alert(db, b, payload)
    return fired


def check_new_job(
    db: Session,
    workspace_id: str,
    *,
    project_id: str | None = None,
    experiment_id: str | None = None,
    user_id: str | None = None,
) -> None:
    """402 when a budget that blocks new jobs is used up for this workspace / project / experiment / user."""
    budgets = db.scalars(
        select(CostBudget).where(
            CostBudget.workspace_id == workspace_id,
            CostBudget.enabled.is_(True),
            CostBudget.block_new_jobs.is_(True),
        )
    ).all()
    for b in budgets:
        applies = (
            b.scope_kind == "workspace"
            or (b.scope_kind == "project" and b.scope_id == project_id)
            or (b.scope_kind == "experiment" and b.scope_id == experiment_id)
            or (b.scope_kind == "user" and b.scope_id == user_id)
        )
        if not applies:
            continue
        spent = spent_micro(db, b)
        if state_of(spent, b) == "exceeded":
            raise ApiError(
                status.HTTP_402_PAYMENT_REQUIRED,
                "cost_budget_blocks_new_jobs",
                f"The budget {b.name[:80]!r} is used up this month, so new training runs are "
                "paused. Raise the budget or turn off the block in Costs.",
                name=b.name[:80],
                spent=round(spent / 1e6, 2),
                amount=round(b.amount_micro / 1e6, 2),
                currency=b.currency,
            )
