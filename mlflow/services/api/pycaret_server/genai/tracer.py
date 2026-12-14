"""Traces of the platform's own LLM calls (advisors, copilot, ask data, documents).

``platform_trace`` opens a trace for one feature call (e.g. "Ask your documents"); spans
added while it is open (``span`` and every ``LLMRouter.consult`` through
:func:`record_llm_call`) become its children. A model call made outside any open trace is
stored as a one-span trace. Everything here is best effort: a tracing failure is logged and
never reaches the feature. Spans are written with their own database session when the
trace closes, so the feature's transaction is never touched.

The open trace lives in a ``ContextVar``: each request (and each worker thread started from
it) sees only its own trace.
"""

from __future__ import annotations

import logging
import os
import time
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any

from pycaret_server.config import get_settings
from pycaret_server.genai.otlp import RawSpan

_log = logging.getLogger(__name__)
SERVICE = "mymlflow"


def new_trace_id() -> str:
    return os.urandom(16).hex()


def new_span_id() -> str:
    return os.urandom(8).hex()


def _on() -> bool:
    s = get_settings()
    return bool(s.genai_enabled and s.genai_trace_platform)


@dataclass
class SpanHandle:
    raw: RawSpan

    def set_input(self, value: Any) -> None:
        self.raw.attributes["mymlflow.input"] = value

    def set_output(self, value: Any) -> None:
        self.raw.attributes["mymlflow.output"] = value

    def set(self, key: str, value: Any) -> None:
        self.raw.attributes[key] = value

    def fail(self, message: str) -> None:
        self.raw.status_code = 2
        self.raw.status_message = message[:500]


@dataclass
class _OpenTrace:
    workspace_id: str
    trace_id: str
    spans: list[RawSpan] = field(default_factory=list)
    stack: list[str] = field(default_factory=list)


_current: ContextVar[_OpenTrace | None] = ContextVar("genai_platform_trace", default=None)


def _raw(trace_id: str, parent: str | None, name: str, kind: str, start_ns: int) -> RawSpan:
    return RawSpan(
        trace_id=trace_id,
        span_id=new_span_id(),
        parent_span_id=parent,
        name=name[:200],
        start_ns=start_ns,
        end_ns=start_ns,
        attributes={"mymlflow.span.kind": kind},
        resource={"service.name": SERVICE},
    )


def _store(workspace_id: str, spans: list[RawSpan]) -> None:
    try:
        from pycaret_server.genai.ingest import ingest
        from pycaret_server.llm_endpoints.core import session_factory

        with session_factory()() as db:
            ingest(db, workspace_id, spans, source="platform")
    except Exception:  # noqa: BLE001 - tracing must never break a feature
        _log.exception("could not store a platform trace")


@contextmanager
def platform_trace(
    workspace_id: str, name: str, kind: str = "chain"
) -> Iterator[SpanHandle | None]:
    """Open a trace for one feature call; nested use becomes a child span."""
    if not _on():
        yield None
        return
    if _current.get() is not None:
        with span(name, kind) as h:
            yield h
        return
    t = _OpenTrace(workspace_id, new_trace_id())
    root = _raw(t.trace_id, None, name, kind, time.time_ns())
    t.spans.append(root)
    t.stack.append(root.span_id)
    token = _current.set(t)
    handle = SpanHandle(root)
    try:
        yield handle
    except BaseException as exc:
        handle.fail(type(exc).__name__)
        raise
    finally:
        _current.reset(token)
        root.end_ns = time.time_ns()
        _store(workspace_id, t.spans)


@contextmanager
def span(name: str, kind: str = "other") -> Iterator[SpanHandle | None]:
    """A child span of the open platform trace (nothing when none is open)."""
    t = _current.get()
    if t is None:
        yield None
        return
    sp = _raw(t.trace_id, t.stack[-1] if t.stack else None, name, kind, time.time_ns())
    t.spans.append(sp)
    t.stack.append(sp.span_id)
    handle = SpanHandle(sp)
    try:
        yield handle
    except BaseException as exc:
        handle.fail(type(exc).__name__)
        raise
    finally:
        t.stack.pop()
        sp.end_ns = time.time_ns()


def record_llm_call(
    workspace_id: str,
    *,
    name: str,
    provider: str,
    model: str,
    started_ns: int,
    ended_ns: int,
    error: str | None,
    prompt: str | None,
    answer: Any,
    tokens: tuple[int, int] | None,
    redact: bool,
) -> None:
    """One model call of the platform: a child of the open trace, or a trace of its own."""
    if not _on():
        return
    try:
        t = _current.get()
        own = t is None or t.workspace_id != workspace_id
        trace_id = new_trace_id() if own else t.trace_id  # type: ignore[union-attr]
        parent = None if own else (t.stack[-1] if t.stack else None)  # type: ignore[union-attr]
        sp = _raw(trace_id, parent, name, "llm", started_ns)
        sp.end_ns = max(ended_ns, started_ns)
        sp.attributes.update(
            {
                "gen_ai.system": provider,
                "gen_ai.request.model": model,
                "mymlflow.redacted": bool(redact),
            }
        )
        if tokens and (tokens[0] or tokens[1]):
            sp.attributes["gen_ai.usage.input_tokens"] = int(tokens[0])
            sp.attributes["gen_ai.usage.output_tokens"] = int(tokens[1])
        if not redact:
            if prompt:
                sp.attributes["mymlflow.input"] = prompt
            if answer is not None:
                sp.attributes["mymlflow.output"] = answer
        if error:
            sp.status_code, sp.status_message = 2, error[:500]
        else:
            sp.status_code = 1
        if own:
            _store(workspace_id, [sp])
        else:
            t.spans.append(sp)  # type: ignore[union-attr]
    except Exception:  # noqa: BLE001 - tracing must never break a feature
        _log.exception("could not record a platform LLM call")
