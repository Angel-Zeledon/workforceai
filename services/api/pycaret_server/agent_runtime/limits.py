"""Evaluation caps of the agent runtime (``PlanLimits``); absent everywhere else (= unlimited)."""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from pycaret_server.agent_runtime.models import AgentRtAgent, AgentRtRun


def plan_value(db: Session, workspace_id: str, key: str) -> int | None:
    from pycaret_server.billing.plans import effective_plan, limits_for
    from pycaret_server.config import get_settings
    from pycaret_server.db import Workspace

    if not get_settings().billing_enabled:
        return None
    ws = db.get(Workspace, workspace_id)
    lim = limits_for(effective_plan(ws)) if ws is not None else None
    return getattr(lim, key, None) if lim is not None else None


def _plan(db: Session, workspace_id: str) -> str:
    from pycaret_server.billing.plans import effective_plan
    from pycaret_server.db import Workspace

    ws = db.get(Workspace, workspace_id)
    return effective_plan(ws) if ws is not None else "self_hosted"


def check_new_agent(db: Session, workspace_id: str) -> None:
    from pycaret_server.billing.plans import PlanLimitExceeded

    cap = plan_value(db, workspace_id, "max_agents")
    if cap is None:
        return
    have = (
        db.scalar(
            select(func.count())
            .select_from(AgentRtAgent)
            .where(AgentRtAgent.workspace_id == workspace_id)
        )
        or 0
    )
    if have >= cap:
        raise PlanLimitExceeded(
            limit="ai_agents", current=have, max_=cap, plan=_plan(db, workspace_id)
        )


def check_new_run(db: Session, workspace_id: str) -> None:
    from pycaret_server.billing.plans import PlanLimitExceeded

    cap = plan_value(db, workspace_id, "max_agent_runs_per_day")
    if cap is None:
        return
    t = datetime.now(UTC)
    start = t.replace(hour=0, minute=0, second=0, microsecond=0)
    have = (
        db.scalar(
            select(func.count())
            .select_from(AgentRtRun)
            .where(AgentRtRun.workspace_id == workspace_id, AgentRtRun.created_at >= start)
        )
        or 0
    )
    if have >= cap:
        raise PlanLimitExceeded(
            limit="agent_runs_per_day", current=have, max_=cap, plan=_plan(db, workspace_id)
        )
