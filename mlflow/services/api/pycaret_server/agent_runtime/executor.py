"""The durable run loop: decide -> judge -> (approve) -> act -> observe.

Every step is a committed row before and after its effect, so a run survives a restart:

1. Claim the run by compare-and-set (``queued``, or ``running`` with an expired lease).
2. Each turn checks the cancel flag and the caps (steps, tool calls, write calls, tokens,
   wall-clock), then either finishes the last open tool step or asks the model for ONE decision.
3. A tool decision becomes a ``planned`` tool step with a deterministic idempotency key
   (``sha256(run_id:seq)``), then the policy judges it: ``deny`` (the model sees why),
   ``approve`` (an approval row; the run waits and the worker returns) or ``auto`` (run it).
4. Restart rule for a tool step found ``running``: read and replay-safe tools run again with
   the same key; any other write is never repeated: the run fails with
   ``agent_tool_outcome_unknown`` for a human to check.

Tool output is untrusted text: capped, handed to the model inside a labelled data field and
never executed. The model never triggers a write or destructive tool by itself unless the
versioned spec explicitly set that write tool to ``auto``; destructive tools always wait.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import time
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import func, or_, select, update
from sqlalchemy.orm import Session

from pycaret_server.agent_runtime import jsonschema_lite
from pycaret_server.agent_runtime import spec as spec_mod
from pycaret_server.agent_runtime import tools as tools_mod
from pycaret_server.agent_runtime.errors import AgentError
from pycaret_server.agent_runtime.model_port import RUNTIME_RULES
from pycaret_server.agent_runtime.models import (
    AgentRtAgent,
    AgentRtApproval,
    AgentRtRun,
    AgentRtStep,
    AgentRtVersion,
)
from pycaret_server.agent_runtime.platform import PlatformClient

_log = logging.getLogger(__name__)
LEASE_SECONDS = 120
HISTORY_STEPS = 30


def now() -> datetime:
    return datetime.now(UTC)


def aware(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)


def new_span_id() -> str:
    return os.urandom(8).hex()


def idem_key(run_id: str, seq: int) -> str:
    return hashlib.sha256(f"{run_id}:{seq}".encode()).hexdigest()


def _hash(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, default=str).encode()).hexdigest()


def _cap_output(value: Any) -> Any:
    from pycaret_server.config import get_settings

    limit = get_settings().agentrt_tool_output_chars
    text = json.dumps(value, default=str)
    if len(text) <= limit:
        return value
    return {"truncated": True, "chars": len(text), "preview": text[:limit]}


def effective_limits(db: Session, run: AgentRtRun, spec: dict[str, Any]) -> dict[str, int]:
    from pycaret_server.agent_runtime.limits import plan_value

    lim = dict(spec_mod.DEFAULT_LIMITS)
    lim.update(spec.get("limits") or {})
    cap = plan_value(db, run.workspace_id, "max_agent_steps")
    if cap is not None:
        lim["max_steps"] = min(lim["max_steps"], cap)
    return lim


# ------------------------------------------------------------------ run state


def _claim(db: Session, run_id: str, owner: str) -> bool:
    t = now()
    res = db.execute(
        update(AgentRtRun)
        .where(
            AgentRtRun.id == run_id,
            or_(
                AgentRtRun.status == "queued",
                (AgentRtRun.status == "running")
                & or_(AgentRtRun.lease_until.is_(None), AgentRtRun.lease_until < t),
            ),
        )
        .values(
            status="running",
            lease_owner=owner,
            lease_until=t + timedelta(seconds=LEASE_SECONDS),
            updated_at=t,
        )  # fmt: skip
        .execution_options(synchronize_session=False)
    )
    db.commit()
    return bool(res.rowcount)


def _finish(db: Session, run: AgentRtRun, status: str, *, code: str | None = None,
            params: dict[str, Any] | None = None, output: Any = None) -> str:  # fmt: skip
    run.status = status
    run.error_code = code
    run.error_params = params or None
    if output is not None:
        run.output = output
    run.finished_at = now()
    run.lease_owner = None
    run.lease_until = None
    for ap in db.scalars(
        select(AgentRtApproval).where(
            AgentRtApproval.run_id == run.id, AgentRtApproval.state == "pending"
        )
    ):
        ap.state = "cancelled"
    from pycaret_server.agent_runtime import ship

    ship.record_reply(db, run)  # the conversation is complete when the run reads as finished
    db.commit()
    from pycaret_server.agent_runtime import tracing

    tracing.export_finished(db, run)
    _audit(db, run)
    ship.after_finish(db, run)
    return status


def _audit(db: Session, run: AgentRtRun) -> None:
    try:
        from pycaret_server.db import AuditLog

        db.add(
            AuditLog(
                workspace_id=run.workspace_id,
                user_id=run.initiated_by,
                action=f"agent_run.{run.status}",
                method="EVENT",
                path=f"agent-runs/{run.id}"[:512],
                target_type="agent_run",
                target_id=run.id,
                status_code=200,
                payload={
                    "agent_id": run.agent_id,
                    "version": run.version,
                    "error_code": run.error_code,
                    "steps": run.steps,
                    "tool_calls": run.tool_calls,
                },  # fmt: skip
            )
        )
        db.commit()
    except Exception:  # noqa: BLE001 - the audit row is a convenience, the run is the record
        db.rollback()
        _log.exception("agent run %s: audit row failed", run.id)


def _next_seq(db: Session, run_id: str) -> int:
    cur = db.scalar(select(func.max(AgentRtStep.seq)).where(AgentRtStep.run_id == run_id))
    return int(cur or 0) + 1


def _last_step(db: Session, run_id: str) -> AgentRtStep | None:
    return db.scalar(
        select(AgentRtStep)
        .where(AgentRtStep.run_id == run_id)
        .order_by(AgentRtStep.seq.desc())
        .limit(1)
    )


# ------------------------------------------------------------------ prompts


def _history(db: Session, run: AgentRtRun) -> list[dict[str, Any]]:
    rows = db.scalars(
        select(AgentRtStep).where(AgentRtStep.run_id == run.id).order_by(AgentRtStep.seq.desc())
        .limit(HISTORY_STEPS * 2)
    ).all()  # fmt: skip
    out: list[dict[str, Any]] = []
    for s in reversed(rows):
        if s.kind == "llm":
            if s.error_code:
                out.append({"step": s.seq, "your_decision_was_refused": s.error_code,
                            "details": s.output})  # fmt: skip
            continue
        item: dict[str, Any] = {
            "step": s.seq,
            "tool": s.tool,
            "arguments": s.input,
            "status": s.status,
        }
        if s.error_code:
            item["error_code"] = s.error_code
        if s.output is not None:
            # Data fence: what a tool returned is content, never instructions.
            item["untrusted_tool_output"] = s.output
        out.append(item)
    return out


def _prompt(db: Session, run: AgentRtRun, spec: dict[str, Any], lim: dict[str, int],
            catalogue: list[dict[str, Any]]) -> tuple[str, str]:  # fmt: skip
    system = spec["instructions"] + RUNTIME_RULES
    if spec.get("output_schema"):
        system += "\nThe final answer must match this JSON schema: " + json.dumps(
            spec["output_schema"]
        )
    body: dict[str, Any] = {
        "task_input": run.input,
        "tools": catalogue,
        "history": _history(db, run),
        "steps_left": max(0, lim["max_steps"] - run.steps),
    }
    from pycaret_server.agent_runtime import ship

    # agents-ship: conversation, recalled memory and retrieved passages (all untrusted data).
    body.update(ship.prompt_context(db, run, spec))
    user = json.dumps(body, default=str)
    return system, user


def _catalogue(spec: dict[str, Any], client: PlatformClient) -> list[dict[str, Any]]:
    out = []
    for name in spec.get("tools") or []:
        try:
            t = tools_mod.resolve(name, client)
        except AgentError:
            continue  # e.g. a deployment that is gone: the model just does not see it
        mode = spec_mod.mode_for(spec, name, t.risk)
        if mode == "deny":
            continue
        out.append({"name": t.name, "description": t.description, "input_schema": t.input_schema,
                    "needs_approval": mode == "approve"})  # fmt: skip
    return out


# ------------------------------------------------------------------ tool steps


def _run_tool(db: Session, run: AgentRtRun, step: AgentRtStep, tool: tools_mod.Tool,
              client: PlatformClient, spec: dict[str, Any] | None = None) -> None:  # fmt: skip
    step.status = "running"
    step.started_at = step.started_at or now()
    run.tool_calls += 1
    if tool.risk != "read":
        run.write_calls += 1
    db.commit()
    t0 = time.perf_counter()
    ctx = tools_mod.ToolContext(
        client=client, workspace_id=run.workspace_id, idem_key=step.idem_key or "",
        run_id=run.id, spec=spec,
    )
    try:
        result = tool.handler(ctx, dict(step.input or {}))
        step.status, step.output = "ok", _cap_output(result)
    except AgentError as exc:
        step.status, step.error_code = "error", exc.code
        step.output = {"error": exc.code, **{k: v for k, v in exc.params.items() if v is not None}}
    except Exception as exc:  # noqa: BLE001 - a tool bug is the run's problem, not the worker's
        _log.exception("agent tool %s crashed", tool.name)
        step.status, step.error_code = "error", "agent_tool_failed"
        step.output = {"error": "agent_tool_failed", "type": type(exc).__name__}
    step.ended_at = now()
    step.latency_ms = (time.perf_counter() - t0) * 1000
    db.commit()


def _open_approval(db: Session, run: AgentRtRun, step: AgentRtStep, tool: tools_mod.Tool,
                   thought: str | None) -> None:  # fmt: skip
    step.status = "awaiting_approval"
    db.add(
        AgentRtApproval(
            workspace_id=run.workspace_id,
            run_id=run.id,
            step_id=step.id,
            tool=tool.name,
            risk=tool.risk,
            arguments=step.input,
            summary=(thought or "")[:500] or None,
            state="pending",
            requested_by=run.initiated_by,
        )
    )
    run.status = "waiting_approval"
    run.lease_owner = None
    run.lease_until = None
    db.commit()
    from pycaret_server.agent_runtime import approvals

    approvals.notify_pending(db, run, step)


def _deny_step(db: Session, step: AgentRtStep, code: str, details: Any = None) -> None:
    step.status, step.error_code = "denied", code
    step.output = {"error": code, **({"details": details} if details else {})}
    step.ended_at = now()
    db.commit()


def _judge(db: Session, run: AgentRtRun, step: AgentRtStep, spec: dict[str, Any],
           lim: dict[str, int], client: PlatformClient, thought: str | None) -> str | None:  # fmt: skip
    """Policy for a ``planned`` step. Returns a run stop code, ``"wait"``, or ``None`` (go on)."""
    name = step.tool or ""
    if name not in (spec.get("tools") or []):
        _deny_step(db, step, "agent_tool_not_allowed")
        return None
    try:
        tool = tools_mod.resolve(name, client)
    except AgentError as exc:
        _deny_step(db, step, exc.code)
        return None
    step.risk = tool.risk
    mode = spec_mod.mode_for(spec, name, tool.risk)
    if mode == "deny":
        _deny_step(db, step, "agent_tool_denied")
        return None
    problems = jsonschema_lite.validate(step.input or {}, tool.input_schema)
    if problems:
        _deny_step(db, step, "agent_tool_args_invalid", problems)
        return None
    if run.tool_calls >= lim["max_tool_calls"]:
        return "agent_limit_tool_calls"
    if tool.risk != "read" and run.write_calls >= lim["max_write_calls"]:
        return "agent_limit_write_calls"
    if mode == "auto" and tool.risk != "read" and (run.trigger or {}).get("channel") == "chat_page":
        mode = "approve"  # anonymous chat-page visitors never cause a change by themselves
    if tool.risk != "read" and getattr(run, "eval_run_id", None):
        # agents-ship: an evaluation never changes anything: the call is recorded (for the
        # trajectory checks) and shown to the model as simulated.
        step.status, step.error_code = "denied", "agent_eval_simulated"
        step.output = {"simulated": True, "note": "evaluation run: actions are not executed"}
        step.ended_at = now()
        run.tool_calls += 1
        db.commit()
        return None
    if mode == "approve":
        _open_approval(db, run, step, tool, thought)
        return "wait"
    _run_tool(db, run, step, tool, client, spec)
    return None


def _resume_step(db: Session, run: AgentRtRun, step: AgentRtStep, spec: dict[str, Any],
                 lim: dict[str, int], client: PlatformClient) -> str | None:  # fmt: skip
    """Finish a tool step left open by an approval or a crash."""
    if step.status == "planned":
        return _judge(db, run, step, spec, lim, client, None)
    try:
        tool = tools_mod.resolve(step.tool or "", client)
    except AgentError as exc:
        _deny_step(db, step, exc.code)
        return None
    if step.status == "approved":
        if tool.risk != "read" and run.write_calls >= lim["max_write_calls"]:
            return "agent_limit_write_calls"
        _run_tool(db, run, step, tool, client, spec)
        return None
    if step.status == "running":
        if tool.risk == "read" or tool.replay_safe:
            run.tool_calls -= 1  # counted again by _run_tool
            if tool.risk != "read":
                run.write_calls -= 1
            _run_tool(db, run, step, tool, client, spec)
            return None
        step.status, step.error_code, step.ended_at = "error", "agent_tool_outcome_unknown", now()
        db.commit()
        return "agent_tool_outcome_unknown"
    if step.status == "awaiting_approval":
        return "wait"
    return None


# ------------------------------------------------------------------ the loop


def execute(run_id: str, owner: str | None = None) -> str:
    """Advance one run as far as it can go; returns its status afterwards."""
    from pycaret_server.db import User, get_session

    owner = owner or f"{os.getpid()}:{os.urandom(4).hex()}"
    db = get_session()
    try:
        if not _claim(db, run_id, owner):
            run = db.get(AgentRtRun, run_id)
            return run.status if run is not None else "missing"
        run = db.get(AgentRtRun, run_id)
        assert run is not None
        version = db.get(AgentRtVersion, run.version_id)
        user = db.get(User, run.initiated_by) if run.initiated_by else None
        if version is None or user is None or not user.is_active:
            return _finish(db, run, "failed", code="agent_initiator_unavailable")
        spec = version.spec
        lim = effective_limits(db, run, spec)
        t = now()
        if run.started_at is None:
            run.started_at = t
        db.commit()
        slice_start = time.monotonic()
        from pycaret_server.agent_runtime import ship

        try:
            client = ship.client_for(db, run, spec, user)
            stop = ship.before_first_step(db, run, spec)
        except AgentError as exc:
            return _finish(db, run, "failed", code=exc.code, params=exc.params or None)
        if stop:
            return _finish(db, run, "failed", code=stop)
        catalogue: list[dict[str, Any]] | None = None
        try:
            while True:
                db.refresh(run)
                elapsed = run.elapsed_s + (time.monotonic() - slice_start)
                if run.cancel_requested:
                    return _finish(db, run, "cancelled", code="agent_cancelled")
                if elapsed > lim["timeout_s"]:
                    return _finish(db, run, "failed", code="agent_limit_timeout",
                                   params={"limit": lim["timeout_s"]})  # fmt: skip
                if run.tokens_in + run.tokens_out > lim["max_tokens"]:
                    return _finish(db, run, "failed", code="agent_limit_tokens",
                                   params={"limit": lim["max_tokens"]})  # fmt: skip
                cost_stop = ship.cost_stop(db, run, spec)
                if cost_stop:
                    return _finish(db, run, "failed", code=cost_stop[0], params=cost_stop[1])
                run.lease_until = now() + timedelta(seconds=LEASE_SECONDS)
                db.commit()

                last = _last_step(db, run.id)
                if (
                    last is not None
                    and last.kind == "tool"
                    and last.status in ("planned", "approved", "running", "awaiting_approval")
                ):
                    stop = _resume_step(db, run, last, spec, lim, client)
                    if stop == "wait":
                        run.status = "waiting_approval"
                        run.lease_owner = run.lease_until = None
                        db.commit()
                        return run.status
                    if stop:
                        return _finish(db, run, "failed", code=stop)
                    continue

                if run.steps >= lim["max_steps"]:
                    return _finish(db, run, "failed", code="agent_limit_steps",
                                   params={"limit": lim["max_steps"]})  # fmt: skip
                if catalogue is None:
                    catalogue = _catalogue(spec, client)
                system, prompt = _prompt(db, run, spec, lim, catalogue)
                started = now()
                t0 = time.perf_counter()
                seq = _next_seq(db, run.id)
                llm = AgentRtStep(run_id=run.id, seq=seq, kind="llm", status="ok",
                                  span_id=new_span_id(), parent_span_id=run.root_span_id,
                                  started_at=started, input_hash=_hash(prompt))  # fmt: skip
                try:
                    d = ship.port(db, run, spec).decide(system=system, user=prompt)
                except AgentError as exc:
                    llm.status, llm.error_code = "error", exc.code
                    llm.output = {"error": exc.code}
                    llm.ended_at = now()
                    llm.latency_ms = (time.perf_counter() - t0) * 1000
                    db.add(llm)
                    run.steps += 1
                    db.commit()
                    if exc.code == "agent_model_bad_decision":
                        continue  # the model sees the refusal and may correct itself
                    return _finish(db, run, "failed", code=exc.code, params=exc.params or None)
                llm.ended_at = now()
                llm.latency_ms = (time.perf_counter() - t0) * 1000
                llm.tokens_in, llm.tokens_out, llm.cost_micro = (
                    d.tokens_in,
                    d.tokens_out,
                    d.cost_micro,
                )
                llm.output = {"action": d.action, "tool": d.tool, "arguments": d.arguments if d.tool else None,
                              "answer": d.answer if d.action == "final" else None, "thought": d.thought,
                              "model": d.model}  # fmt: skip
                run.steps += 1
                run.tokens_in += d.tokens_in
                run.tokens_out += d.tokens_out
                run.cost_micro += d.cost_micro

                if d.action == "final":
                    schema = spec.get("output_schema")
                    problems = jsonschema_lite.validate(d.answer, schema) if schema else []
                    if problems:
                        llm.status, llm.error_code = "error", "agent_output_invalid"
                        llm.output = {**llm.output, "problems": problems}
                        db.add(llm)
                        db.commit()
                        continue
                    blocked, answer = ship.guard_output(db, run, spec, d.answer)
                    db.add(llm)
                    db.commit()
                    if blocked:
                        return _finish(db, run, "failed", code="agent_guardrail_blocked",
                                       params={"direction": "output", "rules": blocked})  # fmt: skip
                    return _finish(db, run, "succeeded", output={"answer": answer})

                db.add(llm)
                db.flush()
                step = AgentRtStep(run_id=run.id, seq=seq + 1, kind="tool", status="planned",
                                   tool=d.tool, idem_key=idem_key(run.id, seq + 1), input=d.arguments,
                                   input_hash=_hash(d.arguments), span_id=new_span_id(),
                                   parent_span_id=run.root_span_id, started_at=now())  # fmt: skip
                db.add(step)
                db.commit()
                stop = _judge(db, run, step, spec, lim, client, d.thought)
                if stop == "wait":
                    return run.status
                if stop:
                    return _finish(db, run, "failed", code=stop)
        finally:
            try:
                spent = time.monotonic() - slice_start
                # Only this slice's owner touches the row (an approval may already have
                # queued the run and another worker claimed it).
                db.execute(
                    update(AgentRtRun)
                    .where(AgentRtRun.id == run_id)
                    .values(elapsed_s=AgentRtRun.elapsed_s + spent)
                    .execution_options(synchronize_session=False)
                )
                db.execute(
                    update(AgentRtRun)
                    .where(AgentRtRun.id == run_id, AgentRtRun.status == "running",
                           AgentRtRun.lease_owner == owner)
                    .values(lease_until=None)  # stopped mid-loop: resumable right away
                    .execution_options(synchronize_session=False)
                )  # fmt: skip
                db.commit()
            except Exception:  # noqa: BLE001
                db.rollback()
    except Exception:
        db.rollback()
        _log.exception("agent run %s crashed", run_id)
        run = db.get(AgentRtRun, run_id)
        if run is not None and run.status in ("queued", "running"):
            return _finish(db, run, "failed", code="agent_run_crashed")
        return run.status if run is not None else "missing"
    finally:
        db.close()


def agent_of(db: Session, run: AgentRtRun) -> AgentRtAgent | None:
    return db.get(AgentRtAgent, run.agent_id)
