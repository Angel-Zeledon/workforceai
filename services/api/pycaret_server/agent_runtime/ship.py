"""agents-ship glue around the run loop: model backend, identity, memory and retrieval in the
prompt, guardrails, cost caps and what happens when a run ends.

The executor calls these hooks; each is small and never runs anything the policy layer did not
allow. Retrieved passages, recalled memory and earlier conversation reach the model as
labelled, untrusted data (never as instructions).
"""

from __future__ import annotations

import json
import logging
from collections import OrderedDict
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from pycaret_server.agent_runtime import model_port
from pycaret_server.agent_runtime.errors import AgentError
from pycaret_server.agent_runtime.models import AgentRtAgent, AgentRtRun
from pycaret_server.agent_runtime.platform import PlatformClient

_log = logging.getLogger(__name__)
_CTX_CACHE: OrderedDict[str, dict[str, Any]] = OrderedDict()
_CTX_CACHE_MAX = 256
MAX_PASSAGE_CHARS = 1200


def text_of(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        for key in ("message", "question", "input", "text", "query"):
            if isinstance(value.get(key), str):
                return value[key]
    return json.dumps(value, default=str, ensure_ascii=False)


# ------------------------------------------------------------------ model + identity


def port(db: Session, run: AgentRtRun, spec: dict[str, Any]) -> model_port.ModelPort:
    """The model backend of this version (tests' scripted factory wins)."""
    if model_port._factory is not None:  # noqa: SLF001
        return model_port._factory(db, run.workspace_id)  # noqa: SLF001
    m = spec.get("model") or {}
    if m.get("backend") == "endpoint":
        return model_port.EndpointModelPort(run.workspace_id, run.initiated_by or "", m["alias"])
    return model_port.WorkspaceModelPort(db, run.workspace_id)


def client_for(db: Session, run: AgentRtRun, spec: dict[str, Any], user: Any) -> PlatformClient:
    """Tools call the platform as the initiator, or with the agent's own key (``run_as``)."""
    if spec.get("run_as") == "agent":
        from pycaret_server.agent_runtime import identity

        return identity.client_for(db, run)
    return PlatformClient(user, run_id=run.id)


# ------------------------------------------------------------------ budgets


def month_start(now: datetime | None = None) -> datetime:
    t = now or datetime.now(UTC)
    return t.replace(day=1, hour=0, minute=0, second=0, microsecond=0)


def month_spent(db: Session, agent_id: str) -> int:
    return int(
        db.scalar(
            select(func.coalesce(func.sum(AgentRtRun.cost_micro), 0)).where(
                AgentRtRun.agent_id == agent_id, AgentRtRun.created_at >= month_start()
            )
        )
        or 0
    )


def check_budget(db: Session, agent: AgentRtAgent) -> None:
    """402 ``agent_budget_exceeded`` before a new run when the monthly budget is used up."""
    if agent.monthly_budget_micro is None:
        return
    spent = month_spent(db, agent.id)
    if spent >= agent.monthly_budget_micro:
        from fastapi import status

        from pycaret_server.errors import ApiError

        raise ApiError(
            status.HTTP_402_PAYMENT_REQUIRED,
            "agent_budget_exceeded",
            "This agent has used its budget for this month.",
            budget_usd=round(agent.monthly_budget_micro / 1e6, 4),
            spent_usd=round(spent / 1e6, 4),
        )


def cost_stop(
    db: Session, run: AgentRtRun, spec: dict[str, Any]
) -> tuple[str, dict[str, Any]] | None:
    """A stop code when the run's own cost cap or the agent's monthly budget is reached."""
    cap = (spec.get("budget") or {}).get("max_cost_usd")
    if cap is not None and run.cost_micro >= int(cap * 1_000_000):
        return "agent_limit_cost", {"limit": cap}
    agent = db.get(AgentRtAgent, run.agent_id)
    if agent is not None and agent.monthly_budget_micro is not None and run.cost_micro > 0:
        if month_spent(db, agent.id) >= agent.monthly_budget_micro:
            return "agent_budget_exceeded", {
                "budget_usd": round(agent.monthly_budget_micro / 1e6, 4)
            }
    return None


# ------------------------------------------------------------------ guardrails


def _guard(spec: dict[str, Any], text: str, direction: str) -> dict[str, Any] | None:
    cfg = spec.get("guardrails")
    if not cfg or not text:
        return None
    from pycaret_server.ragops import guardrails

    try:
        return guardrails.dry_run(cfg, text[: guardrails.MAX_SCAN_CHARS], direction)
    except Exception:  # noqa: BLE001 - a guardrail bug must not take the agent down
        _log.exception("agent guardrail check failed")
        return None


def before_first_step(db: Session, run: AgentRtRun, spec: dict[str, Any]) -> str | None:
    """Input guardrails (block or mask the task input) once, before the first model call."""
    if run.steps:
        return None
    res = _guard(spec, text_of(run.input), "input")
    if res is None:
        return None
    if res["blocked"]:
        rules = sorted({f["rule"] for f in res["findings"] if f.get("action") == "block"})
        raise AgentError("agent_guardrail_blocked", "A guardrail blocked the task input.",
                         direction="input", rules=rules)  # fmt: skip
    if res["text_after"] != text_of(run.input) and isinstance(run.input, str):
        run.input = res["text_after"]
        db.commit()
    return None


def guard_output(
    db: Session, run: AgentRtRun, spec: dict[str, Any], answer: Any
) -> tuple[list[str] | None, Any]:
    res = _guard(spec, text_of(answer), "output")
    if res is None:
        return None, answer
    if res["blocked"]:
        return sorted({f["rule"] for f in res["findings"] if f.get("action") == "block"}), answer
    if isinstance(answer, str) and res["text_after"] != answer:
        return None, res["text_after"]
    return None, answer


# ------------------------------------------------------------------ prompt context


def prompt_context(db: Session, run: AgentRtRun, spec: dict[str, Any]) -> dict[str, Any]:
    """Conversation, recalled memory and retrieved passages for the prompt (cached per run)."""
    hit = _CTX_CACHE.get(run.id)
    if hit is not None:
        return hit
    out: dict[str, Any] = {}
    mem = spec.get("memory") or {}
    query = text_of(run.input)
    if run.thread_id:
        from pycaret_server.agent_runtime import memory

        n = mem.get("thread_messages", 10)
        msgs = [m for m in memory.history(db, run.thread_id, n + 1)]
        # The newest user message is this run's own input: drop it from the history.
        if msgs and msgs[-1]["role"] == "user" and msgs[-1]["content"] == query:
            msgs = msgs[:-1]
        if msgs:
            out["untrusted_conversation"] = msgs[-n:] if n else []
    if mem.get("long_term") and mem.get("recall_k") and query:
        from pycaret_server.agent_runtime import memory

        items = memory.recall(db, run.agent_id, query, int(mem["recall_k"]))
        if items:
            out["untrusted_memory"] = [i["text"] for i in items]
    rag = spec.get("rag") or {}
    if rag.get("pipelines") and query:
        passages = _retrieve(db, run, spec, rag)
        if passages:
            out["untrusted_context"] = passages
    _CTX_CACHE[run.id] = out
    while len(_CTX_CACHE) > _CTX_CACHE_MAX:
        _CTX_CACHE.popitem(last=False)
    return out


def _retrieve(
    db: Session, run: AgentRtRun, spec: dict[str, Any], rag: dict[str, Any]
) -> list[dict[str, Any]]:
    from pycaret_server.db import User

    user = db.get(User, run.initiated_by) if run.initiated_by else None
    if user is None:
        return []
    try:
        client = client_for(db, run, spec, user)
    except AgentError:
        return []
    out: list[dict[str, Any]] = []
    for pid in rag["pipelines"]:
        r = client.request("POST", f"/ragops/pipelines/{pid}/query",
                           json={"query": text_of(run.input)[:2000], "top_k": rag.get("top_k", 4)})  # fmt: skip
        if r.status != 200 or not isinstance(r.body, dict):
            continue
        for p in r.body.get("passages") or []:
            out.append({"source": p.get("document"), "page": p.get("page"),
                        "text": str(p.get("text") or "")[:MAX_PASSAGE_CHARS]})  # fmt: skip
    return out


# ------------------------------------------------------------------ after a run


def emit_activity(verb: str, **kwargs: Any) -> None:
    """Seam to ``inbox-activity`` (no-op when the package is not installed)."""
    try:
        from pycaret_server.activity import emit as _emit
    except ImportError:
        return
    try:
        _emit(verb, **kwargs)
    except Exception:  # noqa: BLE001 - the feed never breaks a run
        _log.debug("activity emit failed", exc_info=True)


def record_reply(db: Session, run: AgentRtRun) -> None:
    """Append the final answer to the run's conversation (inside the finishing commit)."""
    if not run.thread_id or run.status != "succeeded":
        return
    from pycaret_server.agent_runtime import memory
    from pycaret_server.agent_runtime.models import AgentRtThread

    try:
        with db.begin_nested():
            thread = db.get(AgentRtThread, run.thread_id)
            if thread is not None:
                memory.append(db, thread, "assistant", run.output, run.id)
    except Exception:  # noqa: BLE001 - the run's result matters more than its transcript
        _log.exception("agent run %s: conversation not updated", run.id)


def after_finish(db: Session, run: AgentRtRun) -> None:
    """Evaluation scoring, activity and the ``agent.run_finished`` event."""
    _CTX_CACHE.pop(run.id, None)
    if run.eval_run_id:
        try:
            from pycaret_server.agent_runtime import evals

            evals.on_run_finished(db, run)
        except Exception:  # noqa: BLE001
            db.rollback()
            _log.exception("agent run %s: evaluation not scored", run.id)
        return  # evaluation runs stay out of the feed and of event triggers
    agent = db.get(AgentRtAgent, run.agent_id)
    emit_activity(
        "agent.run_" + ("failed" if run.status == "failed" else "finished"),
        workspace_id=run.workspace_id,
        entity_kind="agent",
        entity_id=run.agent_id,
        entity_name=agent.name if agent else None,
        actor_id=run.initiated_by,
        summary=f"{agent.name if agent else 'Agent'} run {run.status}",
        severity="error" if run.status == "failed" else "info",
        payload={"run_id": run.id, "status": run.status, "error_code": run.error_code},
        owners=[run.initiated_by] if run.initiated_by and run.status == "failed" else [],
        link=f"/workspaces/{run.workspace_id}/agents/{run.agent_id}?run={run.id}",
    )
    try:
        from pycaret_server import webhooks

        webhooks.fire_event_async(
            "agent.run_finished",
            {
                "workspace_id": run.workspace_id,
                "agent_id": run.agent_id,
                "agent_run_id": run.id,
                "status": run.status,
                "error_code": run.error_code,
                "trigger": (run.trigger or {}).get("kind"),
            },  # fmt: skip
        )
    except Exception:  # noqa: BLE001
        _log.debug("agent.run_finished webhook not sent", exc_info=True)
