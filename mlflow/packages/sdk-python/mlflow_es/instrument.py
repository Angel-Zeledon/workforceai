"""Trace LangGraph / LangChain, the OpenAI Agents SDK and LlamaIndex without depending on them.

Each class is a plain object with the callback methods those frameworks call, so nothing from
them is imported here: install the framework yourself and hand it the object. Every handler
turns the framework's events into spans of a :class:`~mlflow_es.genai.Tracer` (so masking,
cost, sessions and prompt links work as for hand-written spans) and sends a trace when its
outermost step ends. A handler never raises into your code.

LangGraph (or any LangChain runnable)::

    tracer = client.tracer(ws_id, service="support-agent")
    cb = LangChainCallback(tracer, session="chat-42")
    graph.invoke(state, config={"callbacks": [cb]})

OpenAI Agents SDK::

    from agents import add_trace_processor
    add_trace_processor(AgentsTraceProcessor(tracer))

LlamaIndex (legacy callback manager)::

    from llama_index.core.callbacks import CallbackManager
    Settings.callback_manager = CallbackManager([LlamaIndexCallback(tracer)])

Any other OpenTelemetry-instrumented framework can skip this module and export OTLP to
``<server>/v1/traces`` (see :func:`otlp_env`).
"""

from __future__ import annotations

import json
import threading
import time
from typing import TYPE_CHECKING, Any

from mlflow_es.genai import Span, _new_id

if TYPE_CHECKING:
    from mlflow_es.genai import Tracer

_CLIP = 20_000


def otlp_env(base_url: str, token: str, *, experiment_id: str | None = None) -> dict[str, str]:
    """Environment variables that point a stock OpenTelemetry exporter at this server."""
    headers = f"Authorization=Bearer {token}" + (f",x-mlflow-experiment-id={experiment_id}" if experiment_id else "")
    return {
        "OTEL_EXPORTER_OTLP_ENDPOINT": base_url.rstrip("/"),
        "OTEL_EXPORTER_OTLP_PROTOCOL": "http/protobuf",
        "OTEL_EXPORTER_OTLP_HEADERS": headers.replace(" ", "%20"),
    }


def _text(v: Any) -> Any:
    if v is None or isinstance(v, (str, int, float, bool)):
        return v if not isinstance(v, str) else v[:_CLIP]
    try:
        return json.dumps(v, ensure_ascii=False, default=str)[:_CLIP]
    except (TypeError, ValueError):
        return str(v)[:_CLIP]


def _get(obj: Any, *names: str) -> Any:
    for n in names:
        v = obj.get(n) if isinstance(obj, dict) else getattr(obj, n, None)
        if v is not None:
            return v
    return None


class _Recorder:
    """Spans of callback-style frameworks: start / end by key, send when a trace's root ends."""

    def __init__(self, tracer: Tracer, session: str | None, user: str | None) -> None:
        self.tracer, self.session, self.user = tracer, session, user
        self._lock = threading.Lock()
        self._open: dict[str, Span] = {}
        self._trace_of: dict[str, str] = {}
        self._spans: dict[str, list[Span]] = {}
        self._roots: dict[str, str] = {}

    def start(
        self, key: str, parent: str | None, name: str, kind: str, *, inputs: Any = None, attrs: dict[str, Any] | None = None, trace_key: str | None = None
    ) -> Span | None:
        try:
            with self._lock:
                parent_span = self._open.get(parent) if parent else None
                tid = self._trace_of.get(parent) if parent and parent in self._trace_of else (trace_key and self._roots.get(trace_key)) or None
                if tid is None:
                    tid = _new_id(16)
                    if trace_key:
                        self._roots[trace_key] = tid
                    self._spans[tid] = []
                sp = Span(tid, _new_id(8), parent_span.span_id if parent_span else None, (name or kind)[:200], time.time_ns())
                sp.attributes["mymlflow.span.kind"] = kind
                if self.session:
                    sp.attributes["session.id"] = self.session
                if self.user:
                    sp.attributes["user.id"] = self.user
                sp.attributes.update(attrs or {})
                if inputs is not None:
                    sp.set_input(_text(inputs))
                self._open[key], self._trace_of[key] = sp, tid
                self._spans.setdefault(tid, []).append(sp)
                return sp
        except Exception:  # noqa: BLE001
            return None

    def end(self, key: str, *, output: Any = None, error: str | None = None, usage: dict[str, Any] | None = None, attrs: dict[str, Any] | None = None) -> None:
        try:
            with self._lock:
                sp = self._open.pop(key, None)
                tid = self._trace_of.pop(key, None)
            if sp is None or tid is None:
                return
            sp.end_ns = time.time_ns()
            if output is not None:
                sp.set_output(_text(output))
            if error:
                sp.fail(error)
            if usage:
                sp.set_usage(**usage)
            sp.attributes.update(attrs or {})
            if sp.parent_span_id is None:
                self.flush(tid)
        except Exception:  # noqa: BLE001
            return

    def flush(self, tid: str) -> None:
        with self._lock:
            spans = self._spans.pop(tid, [])
            for k in [k for k, v in self._roots.items() if v == tid]:
                self._roots.pop(k, None)
        now = time.time_ns()
        for s in spans:
            s.end_ns = s.end_ns or now
        self.tracer._send(spans)


# ------------------------------------------------------------------ LangChain / LangGraph


def _lc_name(serialized: Any, kwargs: dict[str, Any], default: str) -> str:
    if kwargs.get("name"):
        return str(kwargs["name"])
    if isinstance(serialized, dict):
        if serialized.get("name"):
            return str(serialized["name"])
        ident = serialized.get("id")
        if isinstance(ident, list) and ident:
            return str(ident[-1])
    return default


def _lc_usage(response: Any) -> dict[str, Any]:
    out = _get(response, "llm_output") or {}
    u = (out.get("token_usage") or out.get("usage")) if isinstance(out, dict) else None
    if not isinstance(u, dict):
        gens = _get(response, "generations") or []
        try:
            meta = getattr(gens[0][0], "message", None)
            u = getattr(meta, "usage_metadata", None) or {}
        except (IndexError, TypeError):
            u = {}
    model = (out.get("model_name") or out.get("model")) if isinstance(out, dict) else None
    res: dict[str, Any] = {}
    if model:
        res["model"] = str(model)
    i, o = u.get("prompt_tokens", u.get("input_tokens")), u.get("completion_tokens", u.get("output_tokens"))
    if i is not None:
        res["input_tokens"] = i
    if o is not None:
        res["output_tokens"] = o
    return res


class LangChainCallback:
    """A LangChain callback handler (also what LangGraph uses) that records spans."""

    ignore_llm = ignore_chain = ignore_agent = ignore_retriever = ignore_chat_model = ignore_custom_event = False
    ignore_retry = False
    raise_error = False
    run_inline = False

    def __init__(self, tracer: Tracer, *, session: str | None = None, user: str | None = None) -> None:
        self._r = _Recorder(tracer, session, user)

    @staticmethod
    def _k(run_id: Any) -> str:
        return str(run_id)

    def _start(self, run_id: Any, parent: Any, name: str, kind: str, inputs: Any, attrs: dict[str, Any] | None = None) -> None:
        self._r.start(self._k(run_id), self._k(parent) if parent else None, name, kind, inputs=inputs, attrs=attrs)

    def on_chain_start(self, serialized: Any, inputs: Any, *, run_id: Any, parent_run_id: Any = None, **kw: Any) -> None:
        meta = kw.get("metadata") or {}
        node = meta.get("langgraph_node") if isinstance(meta, dict) else None
        self._start(run_id, parent_run_id, _lc_name(serialized, kw, "chain"), "agent" if node and not parent_run_id else "chain", inputs)

    def on_chain_end(self, outputs: Any, *, run_id: Any, **kw: Any) -> None:
        self._r.end(self._k(run_id), output=outputs)

    def on_chain_error(self, error: BaseException, *, run_id: Any, **kw: Any) -> None:
        self._r.end(self._k(run_id), error=f"{type(error).__name__}: {error}")

    def on_llm_start(self, serialized: Any, prompts: list[str], *, run_id: Any, parent_run_id: Any = None, **kw: Any) -> None:
        self._start(run_id, parent_run_id, _lc_name(serialized, kw, "llm"), "llm", prompts[0] if len(prompts) == 1 else prompts)

    def on_chat_model_start(self, serialized: Any, messages: Any, *, run_id: Any, parent_run_id: Any = None, **kw: Any) -> None:
        flat = [{"role": getattr(m, "type", "message"), "content": getattr(m, "content", str(m))} for batch in messages for m in batch]
        self._start(run_id, parent_run_id, _lc_name(serialized, kw, "chat model"), "llm", flat)

    def on_llm_end(self, response: Any, *, run_id: Any, **kw: Any) -> None:
        try:
            text = "\n".join(getattr(g, "text", "") for batch in response.generations for g in batch)
        except Exception:  # noqa: BLE001
            text = _text(response)
        self._r.end(self._k(run_id), output=text, usage=_lc_usage(response))

    def on_llm_error(self, error: BaseException, *, run_id: Any, **kw: Any) -> None:
        self._r.end(self._k(run_id), error=f"{type(error).__name__}: {error}")

    def on_tool_start(self, serialized: Any, input_str: str, *, run_id: Any, parent_run_id: Any = None, **kw: Any) -> None:
        self._start(run_id, parent_run_id, _lc_name(serialized, kw, "tool"), "tool", kw.get("inputs") or input_str)

    def on_tool_end(self, output: Any, *, run_id: Any, **kw: Any) -> None:
        self._r.end(self._k(run_id), output=getattr(output, "content", output))

    def on_tool_error(self, error: BaseException, *, run_id: Any, **kw: Any) -> None:
        self._r.end(self._k(run_id), error=f"{type(error).__name__}: {error}")

    def on_retriever_start(self, serialized: Any, query: str, *, run_id: Any, parent_run_id: Any = None, **kw: Any) -> None:
        self._start(run_id, parent_run_id, _lc_name(serialized, kw, "retriever"), "retrieval", query)

    def on_retriever_end(self, documents: Any, *, run_id: Any, **kw: Any) -> None:
        self._r.end(self._k(run_id), output=[getattr(d, "page_content", str(d))[:500] for d in documents or []])

    def on_retriever_error(self, error: BaseException, *, run_id: Any, **kw: Any) -> None:
        self._r.end(self._k(run_id), error=f"{type(error).__name__}: {error}")


# ------------------------------------------------------------------ OpenAI Agents SDK

_AGENTS_KINDS = {"agent": "agent", "function": "tool", "generation": "llm", "response": "llm", "handoff": "agent", "guardrail": "chain", "mcp_tools": "tool", "custom": "other"}


class AgentsTraceProcessor:
    """A trace processor for the OpenAI Agents SDK (``agents.add_trace_processor``)."""

    def __init__(self, tracer: Tracer, *, session: str | None = None, user: str | None = None) -> None:
        self._r = _Recorder(tracer, session, user)

    def on_trace_start(self, trace: Any) -> None:
        self._r.start(f"trace:{_get(trace, 'trace_id')}", None, str(_get(trace, "name") or "agent run"), "agent", trace_key=str(_get(trace, "trace_id")))

    def on_trace_end(self, trace: Any) -> None:
        self._r.end(f"trace:{_get(trace, 'trace_id')}")

    def on_span_start(self, span: Any) -> None:
        data = _get(span, "span_data")
        kind = _AGENTS_KINDS.get(str(_get(data, "type") or "custom"), "other")
        parent = _get(span, "parent_id")
        key = f"span:{_get(span, 'span_id')}"
        self._r.start(
            key, f"span:{parent}" if parent else f"trace:{_get(span, 'trace_id')}",
            str(_get(data, "name", "from_agent") or kind), kind,
            inputs=_get(data, "input"), trace_key=str(_get(span, "trace_id")),
        )  # fmt: skip

    def on_span_end(self, span: Any) -> None:
        data = _get(span, "span_data")
        usage = _get(data, "usage") or {}
        resp = _get(data, "response")
        if resp is not None and not usage:
            usage = _get(resp, "usage") or {}
        u: dict[str, Any] = {}
        model = _get(data, "model") or (_get(resp, "model") if resp is not None else None)
        if model:
            u["model"] = str(model)
        i, o = _get(usage, "input_tokens", "prompt_tokens"), _get(usage, "output_tokens", "completion_tokens")
        if i is not None:
            u["input_tokens"] = i
        if o is not None:
            u["output_tokens"] = o
        out = _get(data, "output")
        if out is None and resp is not None:
            out = _get(resp, "output_text", "output")
        if out is None and str(_get(data, "type")) == "handoff":
            out = f"handoff to {_get(data, 'to_agent')}"
        err = _get(span, "error")
        self._r.end(f"span:{_get(span, 'span_id')}", output=out, usage=u or None, error=str(_get(err, "message") or err) if err else None)

    def shutdown(self) -> None:
        return None

    def force_flush(self) -> None:
        return None


# ------------------------------------------------------------------ LlamaIndex (callback manager)

_LI_KINDS = {
    "llm": "llm", "embedding": "embedding", "retrieve": "retrieval", "reranking": "retrieval", "function_call": "tool",
    "agent_step": "agent", "query": "chain", "synthesize": "chain", "sub_question": "chain", "tree": "chain",
    "chunking": "other", "node_parsing": "other", "templating": "other", "exception": "other",
}  # fmt: skip


class LlamaIndexCallback:
    """A LlamaIndex callback handler (``CallbackManager([...])``) that records spans."""

    def __init__(self, tracer: Tracer, *, session: str | None = None, user: str | None = None) -> None:
        self._r = _Recorder(tracer, session, user)
        self.event_starts_to_ignore: list[Any] = []
        self.event_ends_to_ignore: list[Any] = []

    def start_trace(self, trace_id: str | None = None) -> None:
        return None

    def end_trace(self, trace_id: str | None = None, trace_map: Any = None) -> None:
        return None

    @staticmethod
    def _kind(event_type: Any) -> str:
        return str(getattr(event_type, "value", event_type))

    def on_event_start(self, event_type: Any, payload: dict[str, Any] | None = None, event_id: str = "", parent_id: str = "", **kw: Any) -> str:
        p = payload or {}
        kind = self._kind(event_type)
        inp = _get(p, "query_str", "formatted_prompt", "messages", "function_call", "chunks", "serialized")
        parent = None if parent_id in ("", "root", None) else parent_id
        self._r.start(event_id, parent, kind.replace("_", " "), _LI_KINDS.get(kind, "other"), inputs=inp)
        return event_id

    def on_event_end(self, event_type: Any, payload: dict[str, Any] | None = None, event_id: str = "", **kw: Any) -> None:
        p = payload or {}
        out: Any = _get(p, "response", "completion", "function_output", "embeddings")
        if out is None and _get(p, "nodes") is not None:
            out = [str(getattr(n, "text", getattr(getattr(n, "node", None), "text", n)))[:500] for n in _get(p, "nodes") or []]
        out = getattr(out, "text", getattr(out, "response", out))
        exc = _get(p, "exception")
        self._r.end(event_id, output=out, error=f"{type(exc).__name__}: {exc}" if exc else None)
