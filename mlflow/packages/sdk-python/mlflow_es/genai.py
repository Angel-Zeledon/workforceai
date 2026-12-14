"""Prompt registry and LLM tracing (``client.prompts``, ``client.traces``, ``client.tracer``).

Prompts::

    p = client.prompts.load(ws_id, "support-reply", alias="production", app="shop-bot")
    text = p.render(name="Ana", topic="refunds")

Tracing (spans are sent as OTLP/HTTP JSON when the outermost span ends)::

    tracer = client.tracer(ws_id, service="shop-bot")

    @tracer.trace(kind="chain")
    def answer(question: str) -> str:
        with tracer.span("search", kind="retrieval") as s:
            docs = search(question)
            s.set_output(docs)
        with tracer.span("chat", kind="llm", prompt=p.uri) as s:
            s.set_usage(model="gpt-4o-mini", input_tokens=812, output_tokens=95)
            reply = call_model(text, headers={"traceparent": tracer.traceparent()})
            s.set_output(reply)
        return reply

Any OpenTelemetry exporter can send to the same receiver instead; this module only
needs ``httpx``.
"""

from __future__ import annotations

import functools
import inspect
import json
import os
import re
import time
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, TypeVar

if TYPE_CHECKING:
    from mlflow_es._http import HTTPTransport

F = TypeVar("F", bound=Callable[..., Any])
OTLP_PATH = "tracking/otlp/v1/traces"
KINDS = ("llm", "retrieval", "tool", "chain", "agent", "embedding", "other")
_VAR_RE = re.compile(r"\{\{\s*([A-Za-z_][A-Za-z0-9_.]{0,63})\s*\}\}")


# ------------------------------------------------------------------ prompts


@dataclass
class PromptVersion:
    """One immutable version of a registered prompt."""

    raw: dict[str, Any]

    @property
    def name(self) -> str:
        return str(self.raw.get("prompt_name") or "")

    @property
    def version(self) -> int:
        return int(self.raw.get("version") or 0)

    @property
    def uri(self) -> str:
        """``name@version``: put it in a span's ``prompt=`` to link the span to this version."""
        return str(self.raw.get("uri") or f"{self.name}@{self.version}")

    @property
    def kind(self) -> str:
        return str(self.raw.get("kind") or "text")

    @property
    def template(self) -> str | None:
        return self.raw.get("template")

    @property
    def messages(self) -> list[dict[str, str]] | None:
        return self.raw.get("messages")

    @property
    def variables(self) -> list[str]:
        return list(self.raw.get("variables") or [])

    @property
    def model_settings(self) -> dict[str, Any] | None:
        return self.raw.get("model_settings")

    def render(self, **values: Any) -> Any:
        """The template (str) or messages (list) with ``{{ variables }}`` filled locally.

        Raises ``KeyError`` naming the first variable without a value.
        """

        def fill(text: str) -> str:
            def sub(m: re.Match[str]) -> str:
                if m.group(1) not in values:
                    raise KeyError(m.group(1))
                return str(values[m.group(1)])

            return _VAR_RE.sub(sub, text)

        if self.kind == "chat":
            return [{"role": m["role"], "content": fill(m["content"])} for m in self.messages or []]
        return fill(self.template or "")


class Prompts:
    """Prompt registry: prompts, immutable versions, aliases, diff and lineage."""

    def __init__(self, http: HTTPTransport) -> None:
        self._http = http

    def list(self, workspace_id: str, *, q: str | None = None) -> list[dict[str, Any]]:
        return self._http.json("GET", f"workspaces/{workspace_id}/genai/prompts", params={"q": q})

    def get(self, prompt_id: str) -> dict[str, Any]:
        return self._http.json("GET", f"genai/prompts/{prompt_id}")

    def create(
        self,
        workspace_id: str,
        name: str,
        *,
        template: str | None = None,
        messages: Sequence[Mapping[str, str]] | None = None,
        model_settings: Mapping[str, Any] | None = None,
        description: str | None = None,
        tags: Mapping[str, str] | None = None,
        commit_message: str | None = None,
    ) -> dict[str, Any]:
        body = _content(template, messages, model_settings, commit_message)
        body.update(
            {"name": name, "description": description, "tags": dict(tags) if tags else None}
        )
        return self._http.json("POST", f"workspaces/{workspace_id}/genai/prompts", json=body)

    def create_version(
        self,
        prompt_id: str,
        *,
        template: str | None = None,
        messages: Sequence[Mapping[str, str]] | None = None,
        model_settings: Mapping[str, Any] | None = None,
        commit_message: str | None = None,
    ) -> PromptVersion:
        body = _content(template, messages, model_settings, commit_message)
        return PromptVersion(
            self._http.json("POST", f"genai/prompts/{prompt_id}/versions", json=body)
        )

    def get_version(self, prompt_id: str, version: int) -> PromptVersion:
        return PromptVersion(
            self._http.json("GET", f"genai/prompts/{prompt_id}/versions/{version}")
        )

    def load(
        self,
        workspace_id: str,
        name: str,
        *,
        alias: str | None = None,
        version: int | None = None,
        app: str | None = None,
    ) -> PromptVersion:
        """The version an alias points at, a version number, or the latest.

        ``app`` (your application's name) is recorded in the prompt's lineage.
        """
        params = {"alias": alias, "version": version, "app": app}
        return PromptVersion(
            self._http.json(
                "GET", f"workspaces/{workspace_id}/genai/prompts/by-name/{name}", params=params
            )
        )

    def set_alias(self, prompt_id: str, alias: str, version: int) -> dict[str, int]:
        out = self._http.json(
            "PUT", f"genai/prompts/{prompt_id}/aliases/{alias}", json={"version": version}
        )
        return dict(out["aliases"])

    def delete_alias(self, prompt_id: str, alias: str) -> None:
        self._http.json("DELETE", f"genai/prompts/{prompt_id}/aliases/{alias}")

    def diff(self, prompt_id: str, from_version: int, to_version: int) -> dict[str, Any]:
        return self._http.json(
            "GET",
            f"genai/prompts/{prompt_id}/diff",
            params={"from": from_version, "to": to_version},
        )

    def lineage(self, prompt_id: str) -> list[dict[str, Any]]:
        return list(self._http.json("GET", f"genai/prompts/{prompt_id}/lineage")["items"])

    def delete(self, prompt_id: str) -> None:
        self._http.json("DELETE", f"genai/prompts/{prompt_id}")


def _content(
    template: str | None,
    messages: Sequence[Mapping[str, str]] | None,
    model_settings: Mapping[str, Any] | None,
    commit_message: str | None,
) -> dict[str, Any]:
    if (template is None) == (messages is None):
        raise ValueError("give either template= or messages=")
    return {
        "template": template,
        "messages": [dict(m) for m in messages] if messages is not None else None,
        "model_settings": dict(model_settings) if model_settings else None,
        "commit_message": commit_message,
    }


# ------------------------------------------------------------------- traces


class Traces:
    """Stored traces: search, feedback, judges, export and test sets."""

    def __init__(self, http: HTTPTransport) -> None:
        self._http = http

    def list(
        self, workspace_id: str, *, offset: int = 0, limit: int = 50, **filters: Any
    ) -> dict[str, Any]:
        """``filters``: q, status, source, service, kind, prompt_id, prompt_version, feedback,
        session, from_ (``from``), to, min_ms."""
        params = {("from" if k == "from_" else k): v for k, v in filters.items()}
        params.update({"offset": offset, "limit": limit})
        return self._http.json("GET", f"workspaces/{workspace_id}/genai/traces", params=params)

    def get(self, trace_id: str) -> dict[str, Any]:
        """``trace_id`` is the stored trace's ``id`` (the list's ``id`` field)."""
        return self._http.json("GET", f"genai/traces/{trace_id}")

    def feedback(
        self,
        trace_id: str,
        *,
        thumb: int | None = None,
        label: str | None = None,
        comment: str | None = None,
        expected: str | None = None,
        span_id: str | None = None,
    ) -> dict[str, Any]:
        body = {
            "thumb": thumb,
            "label": label,
            "comment": comment,
            "expected": expected,
            "span_id": span_id,
        }
        return self._http.json("POST", f"genai/traces/{trace_id}/feedback", json=body)

    def export(self, workspace_id: str, *, format: str = "jsonl", **filters: Any) -> str:
        params = {("from" if k == "from_" else k): v for k, v in filters.items()}
        params["format"] = format
        return self._http.request(
            "GET", f"workspaces/{workspace_id}/genai/traces-export", params=params
        ).text

    def to_eval_set(
        self,
        workspace_id: str,
        trace_ids: Sequence[str],
        *,
        set_id: str | None = None,
        name: str | None = None,
        expected: str = "feedback",
    ) -> dict[str, Any]:
        body = {"trace_ids": list(trace_ids), "set_id": set_id, "name": name, "expected": expected}
        return self._http.json(
            "POST", f"workspaces/{workspace_id}/genai/traces-to-eval-set", json=body
        )

    def judge(
        self,
        workspace_id: str,
        trace_ids: Sequence[str],
        *,
        endpoint: str,
        rubric: str,
        name: str | None = None,
        budget_usd: float | None = None,
    ) -> dict[str, Any]:
        body = {
            "trace_ids": list(trace_ids),
            "endpoint": endpoint,
            "rubric": rubric,
            "name": name,
            "budget_usd": budget_usd,
        }
        return self._http.json("POST", f"workspaces/{workspace_id}/genai/judge-jobs", json=body)

    def judge_job(self, job_id: str) -> dict[str, Any]:
        return self._http.json("GET", f"genai/judge-jobs/{job_id}")

    # --- online evaluation (read; rules are managed by workspace admins in the web app or API)

    def online_rules(self, workspace_id: str) -> list[dict[str, Any]]:
        """Online evaluation rules with their last-24-hour scores and any open alert."""
        return self._http.json("GET", f"workspaces/{workspace_id}/genai/online-rules")

    def online_series(
        self, rule_id: str, *, bucket: str = "day", days: int = 7
    ) -> dict[str, Any]:
        """Verdicts of a rule per ``hour`` or ``day``: samples, mean score, pass rate."""
        return self._http.json(
            "GET", f"genai/online-rules/{rule_id}/series", params={"bucket": bucket, "days": days}
        )

    def online_alerts(self, workspace_id: str, *, status: str = "open") -> list[dict[str, Any]]:
        return self._http.json(
            "GET", f"workspaces/{workspace_id}/genai/online-alerts", params={"status": status}
        )


# ------------------------------------------------------------------- tracer


def _new_id(n: int) -> str:
    return os.urandom(n).hex()


def _any_value(v: Any) -> dict[str, Any]:
    if isinstance(v, bool):
        return {"boolValue": v}
    if isinstance(v, int):
        return {"intValue": str(v)}
    if isinstance(v, float):
        return {"doubleValue": v}
    if isinstance(v, str):
        return {"stringValue": v}
    try:
        return {"stringValue": json.dumps(v, ensure_ascii=False, default=str)}
    except (TypeError, ValueError):
        return {"stringValue": str(v)}


@dataclass
class Span:
    """A span being recorded; set what you know, the tracer sends it."""

    trace_id: str
    span_id: str
    parent_span_id: str | None
    name: str
    start_ns: int
    end_ns: int = 0
    attributes: dict[str, Any] = field(default_factory=dict)
    error: str | None = None

    def set(self, key: str, value: Any) -> None:
        self.attributes[key] = value

    def set_input(self, value: Any) -> None:
        self.attributes["mymlflow.input"] = value

    def set_output(self, value: Any) -> None:
        self.attributes["mymlflow.output"] = value

    def set_usage(
        self,
        *,
        model: str | None = None,
        input_tokens: int | None = None,
        output_tokens: int | None = None,
        cost_usd: float | None = None,
    ) -> None:
        if model:
            self.attributes["gen_ai.request.model"] = model
        if input_tokens is not None:
            self.attributes["gen_ai.usage.input_tokens"] = int(input_tokens)
        if output_tokens is not None:
            self.attributes["gen_ai.usage.output_tokens"] = int(output_tokens)
        if cost_usd is not None:
            self.attributes["mymlflow.cost_usd"] = float(cost_usd)

    def fail(self, message: str) -> None:
        self.error = message[:500]

    def to_otlp(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "traceId": self.trace_id,
            "spanId": self.span_id,
            "name": self.name,
            "startTimeUnixNano": str(self.start_ns),
            "endTimeUnixNano": str(self.end_ns or self.start_ns),
            "attributes": [{"key": k, "value": _any_value(v)} for k, v in self.attributes.items()],
            "status": {"code": 2, "message": self.error} if self.error else {"code": 1},
        }
        if self.parent_span_id:
            out["parentSpanId"] = self.parent_span_id
        return out


@dataclass
class _Open:
    trace_id: str
    spans: list[Span] = field(default_factory=list)
    stack: list[Span] = field(default_factory=list)


class Tracer:
    """Record spans in-process and send each finished trace to the OTLP receiver.

    Nesting follows the call stack (a context variable, so threads and asyncio tasks
    each keep their own current span). Sending never raises: a failed export is
    counted in :attr:`dropped` and the traced code goes on.
    """

    def __init__(
        self,
        http: HTTPTransport,
        workspace_id: str | None = None,
        *,
        service: str = "app",
        enabled: bool = True,
    ) -> None:
        self._http = http
        self.workspace_id = workspace_id
        self.service = service
        self.enabled = enabled
        self.dropped = 0
        self._current: ContextVar[_Open | None] = ContextVar(
            f"mlflow_es_trace_{id(self)}", default=None
        )

    @contextmanager
    def span(
        self,
        name: str,
        *,
        kind: str = "other",
        prompt: str | None = None,
        attributes: Mapping[str, Any] | None = None,
        session: str | None = None,
        user: str | None = None,
    ) -> Iterator[Span]:
        """A span (the trace's root when none is open). ``prompt`` = ``name@3`` or
        ``name:alias`` links it to a registered prompt version."""
        if kind not in KINDS:
            raise ValueError(f"kind must be one of {', '.join(KINDS)}")
        t = self._current.get()
        token = None
        if t is None:
            t = _Open(_new_id(16))
            token = self._current.set(t)
        parent = t.stack[-1].span_id if t.stack else None
        sp = Span(t.trace_id, _new_id(8), parent, name[:200], time.time_ns())
        sp.attributes["mymlflow.span.kind"] = kind
        if prompt:
            sp.attributes["mymlflow.prompt"] = prompt
        if session:
            sp.attributes["session.id"] = session
        if user:
            sp.attributes["user.id"] = user
        sp.attributes.update(dict(attributes or {}))
        t.spans.append(sp)
        t.stack.append(sp)
        try:
            yield sp
        except BaseException as exc:
            sp.fail(f"{type(exc).__name__}: {exc}")
            raise
        finally:
            sp.end_ns = time.time_ns()
            t.stack.pop()
            if token is not None:
                self._current.reset(token)
                self._send(t.spans)

    def trace(
        self, name: str | None = None, *, kind: str = "chain", capture: bool = True
    ) -> Callable[[F], F]:
        """Decorator: one span per call; with ``capture`` the arguments and the return value
        are recorded as the span's input and output."""

        def wrap(fn: F) -> F:
            label = name or fn.__qualname__
            sig = inspect.signature(fn)

            def inputs(args: tuple[Any, ...], kwargs: dict[str, Any]) -> dict[str, Any]:
                try:
                    bound = sig.bind_partial(*args, **kwargs)
                except TypeError:
                    return {"args": list(args), "kwargs": kwargs}
                return {k: v for k, v in bound.arguments.items() if k not in ("self", "cls")}

            if inspect.iscoroutinefunction(fn):

                @functools.wraps(fn)
                async def awrapper(*args: Any, **kwargs: Any) -> Any:
                    with self.span(label, kind=kind) as sp:
                        if capture:
                            sp.set_input(inputs(args, kwargs))
                        result = await fn(*args, **kwargs)
                        if capture:
                            sp.set_output(result)
                        return result

                return awrapper  # type: ignore[return-value]

            @functools.wraps(fn)
            def wrapper(*args: Any, **kwargs: Any) -> Any:
                with self.span(label, kind=kind) as sp:
                    if capture:
                        sp.set_input(inputs(args, kwargs))
                    result = fn(*args, **kwargs)
                    if capture:
                        sp.set_output(result)
                    return result

            return wrapper  # type: ignore[return-value]

        return wrap

    def traceparent(self) -> str | None:
        """W3C ``traceparent`` of the current span: send it with calls to an LLM endpoint and
        the call is added to this trace (model, tokens, cost, latency)."""
        t = self._current.get()
        if t is None or not t.stack:
            return None
        return f"00-{t.trace_id}-{t.stack[-1].span_id}-01"

    def otlp_payload(self, spans: Sequence[Span]) -> dict[str, Any]:
        resource = [
            {"key": "service.name", "value": {"stringValue": self.service}},
            {"key": "telemetry.sdk.name", "value": {"stringValue": "mymlflow"}},
        ]
        return {
            "resourceSpans": [
                {
                    "resource": {"attributes": resource},
                    "scopeSpans": [
                        {"scope": {"name": "mlflow_es"}, "spans": [s.to_otlp() for s in spans]}
                    ],
                }
            ]
        }

    def _send(self, spans: Sequence[Span]) -> None:
        if not self.enabled or not spans:
            return
        headers = {"X-Workspace-Id": self.workspace_id} if self.workspace_id else None
        try:
            self._http.request("POST", OTLP_PATH, json=self.otlp_payload(spans), headers=headers)
        except Exception:  # noqa: BLE001 - tracing must never break the traced code
            self.dropped += len(spans)
