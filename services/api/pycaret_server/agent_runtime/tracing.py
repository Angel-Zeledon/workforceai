"""A run is a trace: the run is the ``agent`` root span, each model decision an ``llm`` span and
each tool call a ``tool`` span (their rows are ``agentrt_steps``).

``run_spans`` renders them in an OTLP-like shape for the API. When LLM traces are on
(``PYCARET_GENAI_ENABLED`` and ``PYCARET_GENAI_TRACE_PLATFORM``), a finished run is also written
to the workspace's GenAI traces (source ``agent``, ``session.id`` = run id), so the trace
explorer, judges, tool metrics and "trace to test set" work on agent runs unchanged.
Extra sinks can be added with :func:`register_trace_sink`. Tracing never breaks a run.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server.agent_runtime.models import AgentRtAgent, AgentRtRun, AgentRtStep

_log = logging.getLogger(__name__)
_sinks: list[Callable[[str, list[dict[str, Any]]], None]] = []


def register_trace_sink(fn: Callable[[str, list[dict[str, Any]]], None]) -> None:
    """``fn(workspace_id, spans)`` is called once per finished run."""
    _sinks.append(fn)


def _aware(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)


def _ns(dt: datetime | None) -> int:
    dt = _aware(dt)
    return int(dt.timestamp() * 1e9) if dt is not None else 0


def run_spans(db: Session, run: AgentRtRun) -> list[dict[str, Any]]:
    agent = db.get(AgentRtAgent, run.agent_id)
    steps = db.scalars(
        select(AgentRtStep).where(AgentRtStep.run_id == run.id).order_by(AgentRtStep.seq)
    ).all()
    start = run.started_at or run.created_at
    end = run.finished_at or (steps[-1].ended_at if steps else None) or start
    root = {
        "trace_id": run.trace_id,
        "span_id": run.root_span_id,
        "parent_span_id": None,
        "name": f"agent {agent.name if agent else run.agent_id} v{run.version}",
        "kind": "agent",
        "start_ns": _ns(start),
        "end_ns": max(_ns(end), _ns(start)),
        "status": "error"
        if run.status == "failed"
        else ("ok" if run.status == "succeeded" else "unset"),
        "attributes": {
            "session.id": run.id,
            "mymlflow.span.kind": "agent",
            "mymlflow.input": run.input,
            "mymlflow.output": run.output,
            "mymlflow.agent.id": run.agent_id,
            "mymlflow.agent.version": run.version,
            "mymlflow.agent.status": run.status,
            "mymlflow.agent.error_code": run.error_code,
        },
    }
    out = [root]
    for s in steps:
        attrs: dict[str, Any] = {"mymlflow.span.kind": s.kind, "mymlflow.step.seq": s.seq}
        if s.kind == "llm":
            attrs.update({"gen_ai.usage.input_tokens": s.tokens_in,
                          "gen_ai.usage.output_tokens": s.tokens_out,
                          "mymlflow.output": s.output})  # fmt: skip
        else:
            attrs.update({"tool.name": s.tool, "mymlflow.tool.risk": s.risk,
                          "mymlflow.input": s.input, "mymlflow.output": s.output,
                          "mymlflow.step.status": s.status})  # fmt: skip
        if s.error_code:
            attrs["mymlflow.error_code"] = s.error_code
        out.append(
            {
                "trace_id": run.trace_id,
                "span_id": s.span_id,
                "parent_span_id": s.parent_span_id or run.root_span_id,
                "name": "decide" if s.kind == "llm" else (s.tool or "tool"),
                "kind": s.kind,
                "start_ns": _ns(s.started_at),
                "end_ns": max(_ns(s.ended_at or s.started_at), _ns(s.started_at)),
                "status": "error" if s.status in ("error",) else "ok",
                "attributes": attrs,
            }
        )
    return out


def _genai_on() -> bool:
    from pycaret_server.config import get_settings

    s = get_settings()
    return bool(s.genai_enabled and s.genai_trace_platform)


def export_finished(db: Session, run: AgentRtRun) -> None:
    """Write a finished run to GenAI traces and every registered sink (best effort)."""
    try:
        spans = run_spans(db, run)
    except Exception:  # noqa: BLE001
        _log.exception("agent run %s: could not build its trace", run.id)
        return
    for fn in list(_sinks):
        try:
            fn(run.workspace_id, spans)
        except Exception:  # noqa: BLE001
            _log.exception("agent trace sink failed")
    if not _genai_on():
        return
    try:
        from pycaret_server.genai.ingest import ingest
        from pycaret_server.genai.otlp import RawSpan
        from pycaret_server.genai.tracer import SERVICE

        raw = [
            RawSpan(
                trace_id=sp["trace_id"],
                span_id=sp["span_id"],
                parent_span_id=sp["parent_span_id"],
                name=sp["name"][:200],
                start_ns=sp["start_ns"],
                end_ns=sp["end_ns"],
                attributes={k: v for k, v in sp["attributes"].items() if v is not None},
                status_code={"ok": 1, "error": 2}.get(sp["status"], 0),
                resource={"service.name": SERVICE},
            )
            for sp in spans
        ]
        ingest(db, run.workspace_id, raw, source="agent")
    except Exception:  # noqa: BLE001 - tracing must never break a run
        db.rollback()
        _log.exception("agent run %s: could not store its trace", run.id)
