"""Store spans (from OTLP, the platform's own calls or the gateway) as traces.

Spans of one trace may arrive in several requests (exporters batch by time): a trace row
is created on its first span and its totals are recomputed from all its spans after every
batch. Attribute names follow the OpenTelemetry GenAI conventions (``gen_ai.*``), the
OpenInference names (``openinference.span.kind``, ``llm.*``, ``input.value``) and our own
``mymlflow.*`` names; anything else is kept as a plain attribute (capped).

Caps: the evaluation account's ``max_traces_per_day`` refuses *new* traces past the cap
(spans of a trace already stored still land); spans per trace, payload characters,
attributes and events are capped by settings. Keys that look like credentials are dropped.
The workspace's masking rules (:mod:`pycaret_server.genai.masking`) run on every span before
it is stored, whatever its source.
"""

from __future__ import annotations

import json
import logging
import re
from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from pycaret_server.config import get_settings
from pycaret_server.genai import service
from pycaret_server.genai.masking import Masker
from pycaret_server.genai.models import GenaiPrompt, GenaiPromptVersion, GenaiSpan, GenaiTrace
from pycaret_server.genai.otlp import RawSpan
from pycaret_server.genai_compat.models import GenaiCompatTrace

_log = logging.getLogger(__name__)

_HEX32 = re.compile(r"^[0-9a-f]{32}$")
_HEX16 = re.compile(r"^[0-9a-f]{16}$")
_SECRET_KEY = re.compile(
    r"(authorization|api[_.-]?key|apikey|password|secret|cookie|x-api-key)", re.I
)

#: Attributes masking leaves alone: they name things (app, model, prompt), they hold no payload.
_STRUCTURAL = frozenset(
    {
        "resource.service.name",
        "mymlflow.prompt",
        "mymlflow.span.kind",
        "openinference.span.kind",
        "gen_ai.operation.name",
        "gen_ai.system",
        "gen_ai.request.model",
        "gen_ai.response.model",
        "llm.model_name",
        "mymlflow.model",
        "mymlflow.gateway.endpoint",
    }
)
#: openinference.span.kind values -> our kinds.
_OI_KINDS = {
    "LLM": "llm",
    "RETRIEVER": "retrieval",
    "RERANKER": "retrieval",
    "TOOL": "tool",
    "CHAIN": "chain",
    "AGENT": "agent",
    "EMBEDDING": "embedding",
    "GUARDRAIL": "chain",
    "EVALUATOR": "chain",
}
#: mlflow.spanType values (MLflow's own span attribute) -> our kinds.
_MLFLOW_KINDS = {
    "LLM": "llm",
    "CHAT_MODEL": "llm",
    "RETRIEVER": "retrieval",
    "RERANKER": "retrieval",
    "TOOL": "tool",
    "CHAIN": "chain",
    "PARSER": "chain",
    "WORKFLOW": "chain",
    "TASK": "chain",
    "GUARDRAIL": "chain",
    "EVALUATOR": "chain",
    "MEMORY": "chain",
    "AGENT": "agent",
    "EMBEDDING": "embedding",
}
#: traceloop.span.kind values (OpenLLMetry) -> our kinds.
_TL_KINDS = {"workflow": "chain", "task": "chain", "agent": "agent", "tool": "tool"}
#: gen_ai.operation.name values -> our kinds.
_OP_KINDS = {
    "chat": "llm",
    "text_completion": "llm",
    "generate_content": "llm",
    "completion": "llm",
    "embeddings": "embedding",
    "execute_tool": "tool",
    "invoke_agent": "agent",
    "invoke_workflow": "chain",
    "create_agent": "agent",
    "retrieval": "retrieval",
}
KINDS = ("llm", "retrieval", "tool", "chain", "agent", "embedding", "other")
_MODEL_KEYS = (
    "gen_ai.response.model",
    "gen_ai.request.model",
    "llm.model_name",
    "mlflow.llm.model",
    "mymlflow.model",
)
_IN_TOKENS = (
    "gen_ai.usage.input_tokens",
    "gen_ai.usage.prompt_tokens",
    "llm.token_count.prompt",
    "mymlflow.tokens_in",
)
_OUT_TOKENS = (
    "gen_ai.usage.output_tokens",
    "gen_ai.usage.completion_tokens",
    "llm.token_count.completion",
    "mymlflow.tokens_out",
)
_INPUT_KEYS = (
    "mymlflow.input",
    "mlflow.spanInputs",
    "input.value",
    "traceloop.entity.input",
    "gen_ai.tool.call.arguments",
    "gen_ai.input.messages",
    "gen_ai.prompt",
    "llm.prompts",
)
_OUTPUT_KEYS = (
    "mymlflow.output",
    "mlflow.spanOutputs",
    "output.value",
    "traceloop.entity.output",
    "gen_ai.tool.call.result",
    "gen_ai.output.messages",
    "gen_ai.completion",
    "llm.output_messages",
)
_COST_KEYS = ("mymlflow.cost_usd", "gen_ai.usage.cost", "llm.cost.total")


@dataclass
class IngestResult:
    accepted: int = 0
    rejected: int = 0
    #: Why spans were refused (``daily_trace_cap``, ``invalid_id``, ``trace_span_cap``).
    reasons: set[str] | None = None
    trace_pks: list[str] | None = None

    def message(self) -> str:
        return ", ".join(sorted(self.reasons or ()))


# ------------------------------------------------------------------ mapping


def _text(v: Any) -> str | None:
    if v is None:
        return None
    if isinstance(v, str):
        return v
    try:
        return json.dumps(v, ensure_ascii=False)
    except (TypeError, ValueError):
        return str(v)


def _clip(v: str | None, n: int) -> str | None:
    if v is None:
        return None
    return v if len(v) <= n else v[:n] + "…"


def _int(v: Any) -> int:
    try:
        n = int(float(v))
    except (TypeError, ValueError):
        return 0
    return max(0, min(n, 2_000_000_000))


def span_kind(attrs: dict[str, Any], name: str) -> str:
    k = attrs.get("mymlflow.span.kind")
    if isinstance(k, str) and k.lower() in KINDS:
        return k.lower()
    ml = attrs.get("mlflow.spanType")
    if isinstance(ml, str) and ml.upper() in _MLFLOW_KINDS:
        return _MLFLOW_KINDS[ml.upper()]
    tl = attrs.get("traceloop.span.kind")
    if isinstance(tl, str) and tl.lower() in _TL_KINDS:
        return _TL_KINDS[tl.lower()]
    oi = attrs.get("openinference.span.kind")
    if isinstance(oi, str) and oi.upper() in _OI_KINDS:
        return _OI_KINDS[oi.upper()]
    op = attrs.get("gen_ai.operation.name")
    if isinstance(op, str) and op in _OP_KINDS:
        return _OP_KINDS[op]
    if any(attrs.get(k) is not None for k in _IN_TOKENS) or "gen_ai.system" in attrs:
        return "llm"
    if "db.vector.query.top_k" in attrs or "retrieval.documents" in attrs:
        return "retrieval"
    return "other"


def _first(attrs: dict[str, Any], keys: tuple[str, ...]) -> Any:
    for k in keys:
        if attrs.get(k) not in (None, ""):
            return attrs[k]
    return None


def _event_payload(events: list[dict[str, Any]], prefix_in: bool) -> str | None:
    """Prompt / answer from gen_ai.* events (older GenAI conventions)."""
    parts = []
    for e in events:
        name = str(e.get("name") or "")
        a = e.get("attributes") or {}
        if prefix_in and name in ("gen_ai.content.prompt",):
            parts.append(_text(a.get("gen_ai.prompt")))
        elif prefix_in and name.startswith("gen_ai.") and name.endswith(".message"):
            parts.append(_text(a.get("content") or a))
        elif not prefix_in and name in ("gen_ai.content.completion",):
            parts.append(_text(a.get("gen_ai.completion")))
        elif not prefix_in and name == "gen_ai.choice":
            parts.append(_text(a.get("message") or a.get("content") or a))
    parts = [p for p in parts if p]
    return "\n".join(parts) if parts else None


def _clean_attrs(attrs: dict[str, Any], resource: dict[str, Any]) -> dict[str, Any]:
    s = get_settings()
    out: dict[str, Any] = {}
    used = 2
    skip = set(_INPUT_KEYS) | set(_OUTPUT_KEYS)
    merged = {**{f"resource.{k}": v for k, v in resource.items() if k == "service.name"}, **attrs}
    for k, v in merged.items():
        if len(out) >= s.genai_max_attributes:
            break
        if k in skip or _SECRET_KEY.search(k):
            continue
        val: Any = v
        if isinstance(v, str):
            val = v[:2000]
        elif isinstance(v, (list, dict)):
            raw = _text(v) or ""
            val = v if len(raw) <= 2000 else raw[:2000]
        size = len(k) + len(_text(val) or "") + 6
        if used + size > s.genai_max_attribute_bytes:
            continue
        used += size
        out[str(k)[:120]] = val
    return out


def _events(events: list[dict[str, Any]]) -> list[dict[str, Any]] | None:
    cap = get_settings().genai_max_events
    out = []
    for e in events[:cap]:
        attrs = {
            str(k)[:80]: (_clip(_text(v), 1000))
            for k, v in list((e.get("attributes") or {}).items())[:10]
            if not _SECRET_KEY.search(str(k))
        }
        out.append(
            {
                "name": str(e.get("name") or "")[:120],
                "time_ns": int(e.get("time_ns") or 0),
                "attributes": attrs,
            }
        )
    return out or None


def _is_error(sp: RawSpan) -> bool:
    return sp.status_code == 2 or any(e.get("name") == "exception" for e in sp.events)


def _error_message(sp: RawSpan) -> str | None:
    if sp.status_message:
        return sp.status_message[:500]
    for e in sp.events:
        if e.get("name") == "exception":
            a = e.get("attributes") or {}
            msg = f"{a.get('exception.type') or ''}: {a.get('exception.message') or ''}".strip(": ")
            return msg[:500] or None
    return None


# ------------------------------------------------------------------ pricing


class _Pricer:
    def __init__(self, db: Session, workspace_id: str) -> None:
        from pycaret_server.llm_endpoints.models import LlmPrice

        self.overrides = {
            r.model: (r.input_per_mtok, r.output_per_mtok)
            for r in db.scalars(select(LlmPrice).where(LlmPrice.workspace_id == workspace_id))
        }

    def cost(self, model: str | None, tin: int, tout: int) -> int:
        from pycaret_server.llm_endpoints.prices import cost_micro, price_for

        if not model or not (tin or tout):
            return 0
        price = price_for(model, self.overrides)
        return cost_micro(tin, tout, price) if price else 0


class _Prompts:
    """Resolve ``mymlflow.prompt`` references of a batch, with a small cache.

    ``name@3`` names a version; ``name:production`` the version the alias points at *when
    the span is stored* (later alias moves do not rewrite stored spans).
    """

    def __init__(self, db: Session, workspace_id: str) -> None:
        self.db, self.ws = db, workspace_id
        self.cache: dict[tuple[str, int | str], tuple[str, str] | None] = {}

    def ref(self, attrs: dict[str, Any]) -> tuple[str, int | str] | None:
        raw = attrs.get("mymlflow.prompt")
        if isinstance(raw, str) and "@" in raw:
            name, _, num = raw.rpartition("@")
            if num.isdigit():
                return name, int(num)
        if isinstance(raw, str) and ":" in raw:
            name, _, alias = raw.partition(":")
            if name and alias:
                return name, alias.lower()
        name, num = attrs.get("mymlflow.prompt.name"), attrs.get("mymlflow.prompt.version")
        if isinstance(name, str) and num is not None and str(num).isdigit():
            return name, int(num)
        return None

    def resolve(self, attrs: dict[str, Any]) -> tuple[str, str] | None:
        """``(prompt_id, version_id)`` or ``None``."""
        from pycaret_server.genai.models import GenaiPromptAlias

        key = self.ref(attrs)
        if key is None:
            return None
        if key not in self.cache:
            stmt = (
                select(GenaiPrompt.id, GenaiPromptVersion.id)
                .join(GenaiPromptVersion, GenaiPromptVersion.prompt_id == GenaiPrompt.id)
                .where(GenaiPrompt.workspace_id == self.ws, GenaiPrompt.name == key[0][:80])
            )
            if isinstance(key[1], int):
                stmt = stmt.where(GenaiPromptVersion.version == key[1])
            else:
                stmt = stmt.join(
                    GenaiPromptAlias, GenaiPromptAlias.version_id == GenaiPromptVersion.id
                ).where(GenaiPromptAlias.alias == key[1][:40])
            row = self.db.execute(stmt).first()
            self.cache[key] = (row[0], row[1]) if row else None
        return self.cache[key]


# ------------------------------------------------------------------- ingest


def _ns_dt(ns: int) -> datetime:
    return datetime.fromtimestamp(ns / 1e9, UTC) if ns > 0 else datetime.now(UTC)


def ingest(
    db: Session, workspace_id: str, spans: list[RawSpan], *, source: str = "otlp"
) -> IngestResult:
    """Store ``spans``; one retry when a concurrent batch created the same trace or span."""
    for attempt in range(2):
        try:
            res = _ingest(db, workspace_id, spans, source=source)
            db.commit()
            return res
        except IntegrityError:
            db.rollback()
            if attempt:
                raise
    raise AssertionError("unreachable")  # pragma: no cover


def _ingest(db: Session, workspace_id: str, spans: list[RawSpan], *, source: str) -> IngestResult:
    s = get_settings()
    res = IngestResult(reasons=set(), trace_pks=[])
    groups: dict[str, list[RawSpan]] = defaultdict(list)
    for sp in spans:
        sp.trace_id = (sp.trace_id or "").lower()
        sp.span_id = (sp.span_id or "").lower()
        if (
            not _HEX32.match(sp.trace_id)
            or not _HEX16.match(sp.span_id)
            or set(sp.trace_id) == {"0"}
            or set(sp.span_id) == {"0"}
        ):
            res.rejected += 1
            res.reasons.add("invalid_id")
            continue
        groups[sp.trace_id].append(sp)
    if not groups:
        return res
    existing = {
        t.trace_id: t
        for t in db.scalars(
            select(GenaiTrace).where(
                GenaiTrace.workspace_id == workspace_id, GenaiTrace.trace_id.in_(list(groups))
            )
        )
    }
    cap = service.daily_cap(db, workspace_id)
    room = None if cap is None else max(0, cap - service.traces_today(db, workspace_id))
    now = datetime.now(UTC)
    retention = service.retention_days(db, workspace_id)
    pricer = _Pricer(db, workspace_id)
    prompts = _Prompts(db, workspace_id)
    masker = Masker.for_workspace(db, workspace_id)
    for trace_id, items in groups.items():
        trace = existing.get(trace_id)
        if trace is None:
            if room is not None and room <= 0:
                res.rejected += len(items)
                res.reasons.add("daily_trace_cap")
                continue
            if room is not None:
                room -= 1
            first = min(items, key=lambda x: x.start_ns or 0)
            trace = GenaiTrace(
                workspace_id=workspace_id,
                trace_id=trace_id,
                name=(first.name or "")[:200],
                source=source,
                started_at=_ns_dt(first.start_ns),
                created_at=now,
                expires_at=now + timedelta(days=retention),
            )
            db.add(trace)
            db.flush()
            have: set[str] = set()
        else:
            if trace.source == "gateway" and source != "gateway":
                trace.source = source
            have = set(db.scalars(select(GenaiSpan.span_id).where(GenaiSpan.trace_pk == trace.id)))
        room_spans = s.genai_max_spans_per_trace - len(have)
        for sp in items:
            if sp.span_id in have:
                continue  # an exporter retry: the span is already stored
            if room_spans <= 0:
                res.rejected += 1
                res.reasons.add("trace_span_cap")
                continue
            room_spans -= 1
            have.add(sp.span_id)
            db.add(_to_row(trace.id, sp, pricer, prompts, masker))
            res.accepted += 1
        db.flush()
        refresh_trace(db, trace)
        res.trace_pks.append(trace.id)
    return res


def _to_row(
    trace_pk: str, sp: RawSpan, pricer: _Pricer, prompts: _Prompts, masker: Masker | None = None
) -> GenaiSpan:
    cap = get_settings().genai_max_payload_chars
    a = sp.attributes or {}
    kind = span_kind(a, sp.name)
    model = _first(a, _MODEL_KEYS)
    tin, tout = _int(_first(a, _IN_TOKENS)), _int(_first(a, _OUT_TOKENS))
    usage = a.get("mlflow.chat.tokenUsage")
    if isinstance(usage, dict) and not (tin or tout):
        tin, tout = _int(usage.get("input_tokens")), _int(usage.get("output_tokens"))
    explicit = _first(a, _COST_KEYS)
    if explicit is not None:
        try:
            cost = max(0, int(round(float(explicit) * 1_000_000)))
        except (TypeError, ValueError):
            cost = 0
    else:
        cost = pricer.cost(str(model) if model else None, tin, tout)
    inp = _text(_first(a, _INPUT_KEYS)) or _event_payload(sp.events, True)
    out = _text(_first(a, _OUTPUT_KEYS)) or _event_payload(sp.events, False)
    end = sp.end_ns if sp.end_ns >= sp.start_ns else sp.start_ns
    pv = prompts.resolve(a)
    parent = (sp.parent_span_id or "").lower()
    attributes = _clean_attrs(a, sp.resource or {})
    events = _events(sp.events or [])
    message = _error_message(sp)
    svc = (sp.resource or {}).get("service.name") or a.get("service.name")
    rules = masker.rules_for(svc if isinstance(svc, str) else None) if masker else []
    if rules and masker is not None:
        counts: dict[str, int] = {}
        inp = masker.text(inp, rules, counts)
        out = masker.text(out, rules, counts)
        message = masker.text(message, rules, counts)
        attributes = {
            k: v if k in _STRUCTURAL else masker.value(v, rules, counts)
            for k, v in attributes.items()
        }
        if events:
            events = [
                {**e, "attributes": masker.value(e.get("attributes") or {}, rules, counts)}
                for e in events
            ]
        if counts:
            attributes["mymlflow.masked"] = sum(counts.values())
    return GenaiSpan(
        trace_pk=trace_pk,
        span_id=sp.span_id,
        parent_span_id=parent if _HEX16.match(parent) and set(parent) != {"0"} else None,
        name=(sp.name or "")[:200],
        kind=kind,
        status="error" if _is_error(sp) else ("ok" if sp.status_code == 1 else "unset"),
        status_message=message,
        start_ns=int(sp.start_ns or 0),
        end_ns=int(end or 0),
        model=str(model)[:160] if model else None,
        tokens_in=tin,
        tokens_out=tout,
        cost_micro=cost,
        input=_clip(inp, cap),
        output=_clip(out, cap),
        attributes=attributes,
        events=events,
        prompt_version_id=pv[1] if pv else None,
    )


def refresh_trace(db: Session, trace: GenaiTrace) -> None:
    """Recompute a trace's name, times, status, totals and previews from all its spans."""
    rows = list(db.scalars(select(GenaiSpan).where(GenaiSpan.trace_pk == trace.id)))
    if not rows:
        return
    ids = {r.span_id for r in rows}
    roots = [r for r in rows if not r.parent_span_id or r.parent_span_id not in ids]
    root = min(roots or rows, key=lambda r: (r.start_ns, r.span_id))
    start = min(r.start_ns for r in rows)
    end = max(r.end_ns for r in rows)
    trace.name = root.name[:200] if root.name else trace.name
    trace.started_at = _ns_dt(start)
    trace.ended_at = _ns_dt(end)
    trace.duration_ms = round(max(0, end - start) / 1e6, 3)
    trace.span_count = len(rows)
    trace.error_count = sum(1 for r in rows if r.status == "error")
    trace.status = "error" if trace.error_count else "ok"
    gen = [r for r in rows if r.kind in ("llm", "embedding")] or rows
    trace.tokens_in = sum(r.tokens_in for r in gen)
    trace.tokens_out = sum(r.tokens_out for r in gen)
    trace.cost_micro = sum(r.cost_micro for r in gen)
    by_start = sorted(rows, key=lambda r: r.start_ns)
    inp = root.input or next((r.input for r in by_start if r.input), None)
    out = root.output or next((r.output for r in reversed(by_start) if r.output), None)
    trace.input_preview = _clip(inp, 497) if inp else None
    trace.output_preview = _clip(out, 497) if out else None
    attrs_all = [r.attributes or {} for r in rows]
    for a in attrs_all:
        svc = a.get("resource.service.name")
        if isinstance(svc, str) and svc and not trace.service:
            trace.service = svc[:120]
        sess = (
            a.get("session.id")
            or a.get("gen_ai.conversation.id")
            or a.get("mlflow.trace.session")
            or a.get("mymlflow.session")
        )
        if isinstance(sess, str) and sess and not trace.session_id:
            trace.session_id = sess[:120]
        usr = a.get("user.id") or a.get("enduser.id") or a.get("mlflow.trace.user") or a.get("mymlflow.user")
        if isinstance(usr, str) and usr and not trace.user_label:
            trace.user_label = usr[:120]
    pinned = db.scalar(select(GenaiCompatTrace.id).where(GenaiCompatTrace.trace_pk == trace.id))
    if trace.service and not (pinned and trace.project_id):
        trace.project_id = service.project_for_service(db, trace.workspace_id, trace.service)
    tags = dict(trace.tags or {})
    for a in attrs_all:
        for k, v in a.items():
            if k.startswith("mymlflow.tag.") and len(tags) < 20:
                tags[k[len("mymlflow.tag.") :][:60]] = str(v)[:200]
    trace.tags = tags or None
    _record_links(db, trace, rows)


def _record_links(db: Session, trace: GenaiTrace, rows: list[GenaiSpan]) -> None:
    """Lineage: an app (service) and any gateway endpoint that used a prompt version."""
    from pycaret_server.genai.prompts import add_link

    versions = {r.prompt_version_id for r in rows if r.prompt_version_id}
    if not versions:
        return
    endpoints = {
        str((r.attributes or {}).get("mymlflow.gateway.endpoint"))
        for r in rows
        if (r.attributes or {}).get("mymlflow.gateway.endpoint")
    }
    pv_prompt = dict(
        db.execute(
            select(GenaiPromptVersion.id, GenaiPromptVersion.prompt_id).where(
                GenaiPromptVersion.id.in_(versions)
            )
        ).all()
    )
    try:
        with db.begin_nested():
            for vid, pid in pv_prompt.items():
                if trace.service:
                    add_link(
                        db, workspace_id=trace.workspace_id, prompt_id=pid, version_id=vid,
                        kind="app", ref=trace.service, label=trace.service,
                    )  # fmt: skip
                for ep in endpoints:
                    add_link(
                        db, workspace_id=trace.workspace_id, prompt_id=pid, version_id=vid,
                        kind="endpoint", ref=ep, label=ep,
                    )  # fmt: skip
    except IntegrityError:  # a concurrent batch wrote the same link: it exists, fine
        _log.debug("prompt link raced", exc_info=True)
