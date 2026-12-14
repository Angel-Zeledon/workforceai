"""Evaluation caps of the agent runtime (``PlanLimits``); absent everywhere else (= unlimited)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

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


# ------------------------------------------------------------------ agents-ship caps


def check_count(db: Session, workspace_id: str, key: str, limit: str, count_q: Any, add: int = 1) -> None:
    """``plan_limit`` (402) when ``count_q`` + ``add`` would pass the evaluation cap ``key``."""
    from pycaret_server.billing.plans import PlanLimitExceeded

    cap = plan_value(db, workspace_id, key)
    if cap is None:
        return
    have = int(db.scalar(count_q) or 0)
    if have + add > cap:
        raise PlanLimitExceeded(limit=limit, current=have, max_=cap, plan=_plan(db, workspace_id))


def check_new_trigger(db: Session, workspace_id: str) -> None:
    from pycaret_server.agent_runtime.models import AgentRtTrigger

    check_count(db, workspace_id, "max_agent_triggers", "agent_triggers",
                select(func.count()).select_from(AgentRtTrigger)
                .where(AgentRtTrigger.workspace_id == workspace_id))  # fmt: skip


def check_new_publication(db: Session, workspace_id: str) -> None:
    from pycaret_server.agent_runtime.models import AgentRtPublication

    check_count(db, workspace_id, "max_agent_publications", "agent_publications",
                select(func.count()).select_from(AgentRtPublication)
                .where(AgentRtPublication.workspace_id == workspace_id))  # fmt: skip


def check_eval_cases(db: Session, workspace_id: str, n: int) -> None:
    """Tasks of one evaluation set: the evaluation cap, and always the server ceiling."""
    from pycaret_server.billing.plans import PlanLimitExceeded
    from pycaret_server.config import get_settings

    cap = plan_value(db, workspace_id, "max_agent_eval_cases")
    hard = get_settings().agentrt_eval_max_cases
    if cap is not None and n > cap:
        raise PlanLimitExceeded(limit="agent_eval_cases", current=n, max_=cap,
                                plan=_plan(db, workspace_id))  # fmt: skip
    if n > hard:
        from pycaret_server.agent_runtime.errors import AgentError

        raise AgentError("agent_eval_too_many_cases",
                         f"An evaluation set holds at most {hard} tasks.", max=hard)  # fmt: skip


def usage_counts(db: Session, workspace_id: str) -> dict[str, int]:
    """Current counts of the agent usage rows (Usage & plan page)."""
    from pycaret_server.agent_runtime.models import (
        AgentRtMemory,
        AgentRtPublication,
        AgentRtTrigger,
    )

    def n(model: Any, *where: Any) -> int:
        return int(
            db.scalar(select(func.count()).select_from(model)
                      .where(model.workspace_id == workspace_id, *where)) or 0
        )  # fmt: skip

    start = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    return {
        "ai_agents": n(AgentRtAgent),
        "agent_runs_today": n(AgentRtRun, AgentRtRun.created_at >= start),
        "agent_triggers": n(AgentRtTrigger),
        "agent_publications": n(AgentRtPublication),
        "agent_memory_items": n(AgentRtMemory),
    }
