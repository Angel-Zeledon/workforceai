"""Protocol traces on top of the GenAI trace store.

A trace the open MLflow protocol knows is a ``genai_traces`` row plus a ``genai_compat_traces``
row (experiment, client id, metadata, tags). Spans arrive in the client's ``traces.json`` artifact or
through OTLP and are stored as ordinary spans, so they get masking, cost, feedback, judges and the
explorer for free. What is read back (``traces.json``, trace info) is built from those rows.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
import re
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import status
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from pycaret_server.api.project_access import require_project_role
from pycaret_server.config import get_settings
from pycaret_server.db import Experiment
from pycaret_server.errors import ApiError
from pycaret_server.genai import service
from pycaret_server.genai.models import GenaiAppProject, GenaiSpan, GenaiTrace
from pycaret_server.genai.otlp import RawSpan
from pycaret_server.genai_compat.models import GenaiCompatAssessment, GenaiCompatTrace
from pycaret_server.tracking import service as tsvc

TAG_ARTIFACT = "mlflow.artifactLocation"
TAG_NAME = "mlflow.traceName"
META_SESSION = "mlflow.trace.session"
META_USER = "mlflow.trace.user"
_HEX32 = re.compile(r"^[0-9a-f]{32}$")
_STATES = {"OK": "ok", "ERROR": "error", "IN_PROGRESS": "unset", "STATE_UNSPECIFIED": "unset"}
#: Our span kinds <-> the protocol's span types.
KIND_TO_TYPE = {
    "llm": "LLM",
    "retrieval": "RETRIEVER",
    "tool": "TOOL",
    "chain": "CHAIN",
    "agent": "AGENT",
    "embedding": "EMBEDDING",
    "other": "UNKNOWN",
}
MAX_TAGS = 50
MAX_SEARCH_SCAN = 5000
MAX_RESULTS = 500


def _not_found() -> ApiError:
    return ApiError(status.HTTP_404_NOT_FOUND, "genai_compat_trace_not_found", "trace not found")


def _invalid(message: str, **params: Any) -> ApiError:
    return ApiError(status.HTTP_400_BAD_REQUEST, "genai_compat_invalid", message, **params)


# ------------------------------------------------------------------ ids and times


def to_ids(client_id: str) -> tuple[str, str]:
    """``(our 32-hex trace id, the client's id)``; an id that is not ``tr-<32 hex>`` is hashed."""
    cid = (client_id or "").strip()
    if not cid or len(cid) > 120:
        raise _invalid("trace_id is required (at most 120 characters)")
    raw = cid[3:] if cid.startswith("tr-") else cid
    raw = raw.lower()
    if _HEX32.match(raw) and set(raw) != {"0"}:
        return raw, cid
    return hashlib.md5(cid.encode(), usedforsecurity=False).hexdigest(), cid  # noqa: S324


def new_client_id() -> tuple[str, str]:
    hexid = uuid.uuid4().hex
    return hexid, f"tr-{hexid}"


def iso(ms: int | None) -> str:
    dt = datetime.fromtimestamp((ms or 0) / 1000, UTC)
    return dt.strftime("%Y-%m-%dT%H:%M:%S.") + f"{dt.microsecond // 1000:03d}Z"


def parse_time_ms(value: Any) -> int:
    """Milliseconds of an ISO-8601 string or a number (ms)."""
    if isinstance(value, bool):
        raise _invalid("request_time is not valid")
    if isinstance(value, (int, float)):
        return int(value)
    if isinstance(value, str) and value.strip():
        s = value.strip()
        if re.fullmatch(r"-?\d+", s):
            return int(s)
        try:
            dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
        except ValueError as exc:
            raise _invalid("request_time is not valid") from exc
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=UTC)
        return int(dt.timestamp() * 1000)
    return int(datetime.now(UTC).timestamp() * 1000)


def parse_duration_ms(value: Any) -> int | None:
    """Milliseconds of a protobuf duration (``"0.023s"``) or a number (ms)."""
    if value is None or value == "":
        return None
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return int(value)
    m = re.fullmatch(r"\s*(-?\d+(?:\.\d+)?)s\s*", str(value))
    if m:
        return max(0, int(round(float(m.group(1)) * 1000)))
    try:
        return int(float(str(value)))
    except ValueError as exc:
        raise _invalid("execution_duration is not valid") from exc


def duration_str(ms: int | None) -> str | None:
    return None if ms is None else f"{ms / 1000:.3f}s"


# ------------------------------------------------------------------ lookup and access


def experiment_of(db: Session, user: Any, experiment_id: Any, role: str) -> Experiment:
    if not isinstance(experiment_id, str) or not experiment_id.strip():
        raise _invalid("experiment_id is required")
    exp = (
        tsvc.experiment_for_write(db, user, experiment_id.strip())
        if role == "editor"
        else tsvc.experiment_for_read(db, user, experiment_id.strip())
    )
    return exp


def workspace_of(db: Session, exp: Experiment) -> str:
    from pycaret_server.db import Project

    p = db.get(Project, exp.project_id)
    assert p is not None
    return p.workspace_id


def find(db: Session, user: Any, client_id: str, role: str) -> tuple[GenaiCompatTrace, GenaiTrace]:
    """The trace the client calls ``client_id`` in the caller's workspace, access checked."""
    ws = tsvc.workspace_for_user(db, user)
    service.require_enabled()
    tid, cid = to_ids(client_id)
    ct = db.scalar(
        select(GenaiCompatTrace).where(
            GenaiCompatTrace.workspace_id == ws, GenaiCompatTrace.client_trace_id == cid
        )
    )
    if ct is None:
        # a trace logged only through OTLP / the native routes has no experiment: not for this protocol
        raise _not_found()
    gt = db.get(GenaiTrace, ct.trace_pk)
    if gt is None:
        raise _not_found()
    require_project_role(
        db,
        user,
        _project_of(db, ct.experiment_id),
        "editor" if role == "editor" else "viewer",
        not_found="trace not found",
    )
    if role == "editor":
        service.block_demo(user)
    return ct, gt


def _project_of(db: Session, experiment_id: str) -> str:
    e = db.get(Experiment, experiment_id)
    if e is None:
        raise _not_found()
    return e.project_id


# ------------------------------------------------------------------ write


def _clean_map(items: Any, what: str) -> dict[str, str]:
    if items is None:
        return {}
    pairs: list[tuple[Any, Any]]
    if isinstance(items, dict):
        pairs = list(items.items())
    elif isinstance(items, list):
        pairs = [(i.get("key"), i.get("value")) for i in items if isinstance(i, dict)]
    else:
        raise _invalid(f"{what} must be a map or a list of key/value pairs")
    if len(pairs) > 400:
        raise _invalid(f"too many {what}")
    out: dict[str, str] = {}
    for k, v in pairs:
        if not isinstance(k, str) or not k or len(k) > 250:
            raise _invalid(f"a key of {what} must have 1 to 250 characters")
        out[k] = "" if v is None else str(v)[:8000]
    return out


def _mapped_project(db: Session, exp: Experiment, ws: str) -> str | None:
    return db.scalar(
        select(GenaiAppProject.project_id)
        .where(GenaiAppProject.workspace_id == ws, GenaiAppProject.project_id == exp.project_id)
        .limit(1)
    )


def upsert(
    db: Session,
    user: Any,
    *,
    exp: Experiment,
    client_id: str | None,
    request_ms: int,
    execution_ms: int | None,
    state: str,
    metadata: dict[str, str],
    tags: dict[str, str],
    request_preview: str | None,
    response_preview: str | None,
) -> tuple[GenaiCompatTrace, GenaiTrace]:
    """Create the trace (or update its info when the client sends it again)."""
    ws = workspace_of(db, exp)
    service.writer(user, db, ws)
    if client_id:
        tid, cid = to_ids(client_id)
    else:
        tid, cid = new_client_id()
    ct = db.scalar(
        select(GenaiCompatTrace).where(
            GenaiCompatTrace.workspace_id == ws, GenaiCompatTrace.client_trace_id == cid
        )
    )
    gt = db.get(GenaiTrace, ct.trace_pk) if ct is not None else None
    if ct is not None and ct.experiment_id != exp.id:
        raise _invalid("this trace belongs to another experiment")
    state = state if state in _STATES else "IN_PROGRESS"
    started = datetime.fromtimestamp(max(request_ms, 0) / 1000, UTC)
    if gt is None:
        # the same trace id may exist from OTLP spans that arrived first
        gt = db.scalar(
            select(GenaiTrace).where(GenaiTrace.workspace_id == ws, GenaiTrace.trace_id == tid)
        )
        if gt is None:
            cap = service.daily_cap(db, ws)
            if cap is not None and service.traces_today(db, ws) >= cap:
                raise ApiError(
                    status.HTTP_413_CONTENT_TOO_LARGE,
                    "genai_trace_daily_cap",
                    "this workspace reached its daily trace limit",
                    max=cap,
                )
            now = datetime.now(UTC)
            gt = GenaiTrace(
                workspace_id=ws,
                trace_id=tid,
                name=(tags.get(TAG_NAME) or "")[:200],
                source="sdk",
                started_at=started,
                created_at=now,
                expires_at=now + timedelta(days=service.retention_days(db, ws)),
            )
            db.add(gt)
            db.flush()
    gt.project_id = _mapped_project(db, exp, ws)
    if tags.get(TAG_NAME):
        gt.name = tags[TAG_NAME][:200]
    gt.started_at = started
    if execution_ms is not None:
        gt.duration_ms = float(execution_ms)
        gt.ended_at = started + timedelta(milliseconds=execution_ms)
    gt.status = _STATES[state]
    if request_preview:
        gt.input_preview = request_preview[:497]
    if response_preview:
        gt.output_preview = response_preview[:497]
    if metadata.get(META_SESSION):
        gt.session_id = metadata[META_SESSION][:120]
    if metadata.get(META_USER):
        gt.user_label = metadata[META_USER][:120]
    if ct is None:
        ct = GenaiCompatTrace(
            workspace_id=ws,
            trace_pk=gt.id,
            experiment_id=exp.id,
            client_trace_id=cid,
            created_by=user.id,
        )
        db.add(ct)
    ct.request_ms = request_ms
    ct.execution_ms = execution_ms
    ct.state = state
    ct.trace_metadata = {**(ct.trace_metadata or {}), **metadata}
    merged = {**(ct.tags or {}), **tags}
    merged.pop(TAG_ARTIFACT, None)
    ct.tags = merged
    ct.request_preview = request_preview
    ct.response_preview = response_preview
    db.commit()
    db.refresh(ct)
    db.refresh(gt)
    return ct, gt


def set_tag(db: Session, ct: GenaiCompatTrace, key: str, value: str | None) -> None:
    key = (key or "").strip()
    if not key or len(key) > 250:
        raise _invalid("key must have 1 to 250 characters")
    tags = dict(ct.tags or {})
    if value is None:
        tags.pop(key, None)
    else:
        if key not in tags and len(tags) >= MAX_TAGS:
            raise _invalid(f"a trace has at most {MAX_TAGS} tags", max=MAX_TAGS)
        tags[key] = str(value)[:8000]
    ct.tags = tags
    gt = db.get(GenaiTrace, ct.trace_pk)
    if gt is not None and key == TAG_NAME and value:
        gt.name = str(value)[:200]
    db.commit()


def delete_traces(
    db: Session,
    user: Any,
    exp: Experiment,
    *,
    client_ids: list[str] | None,
    max_timestamp_ms: int | None,
    max_traces: int | None,
) -> int:
    ws = workspace_of(db, exp)
    service.writer(user, db, ws)
    q = select(GenaiCompatTrace).where(GenaiCompatTrace.experiment_id == exp.id)
    if client_ids is not None:
        q = q.where(GenaiCompatTrace.client_trace_id.in_(client_ids[:1000]))
    elif max_timestamp_ms is None:
        raise _invalid("send request_ids or max_timestamp_millis")
    if max_timestamp_ms is not None:
        q = q.where(GenaiCompatTrace.request_ms <= max_timestamp_ms)
    q = q.order_by(GenaiCompatTrace.request_ms).limit(min(max_traces or 1000, 1000))
    rows = list(db.scalars(q))
    if not rows:
        return 0
    pks = [r.trace_pk for r in rows]
    db.execute(delete(GenaiTrace).where(GenaiTrace.id.in_(pks)))
    db.commit()
    return len(pks)


# ------------------------------------------------------------------ spans: traces.json <-> rows


def _b64(raw: str, size: int) -> str:
    """Hex id -> base64 of its bytes (the client's JSON form of an id)."""
    try:
        return base64.b64encode(bytes.fromhex(raw.rjust(size * 2, "0"))).decode()
    except ValueError:
        return ""


def _hex_id(value: Any, size: int) -> str | None:
    """Our hex form of an id sent as hex or as base64 of its bytes."""
    if not isinstance(value, str) or not value:
        return None
    v = value.strip().lower()
    if re.fullmatch(rf"[0-9a-f]{{{size * 2}}}", v):
        return v
    if v.startswith("0x") and re.fullmatch(rf"[0-9a-f]{{{size * 2}}}", v[2:]):
        return v[2:]
    try:
        raw = base64.b64decode(value, validate=False)
    except (binascii.Error, ValueError):
        return None
    return raw.hex().rjust(size * 2, "0") if 0 < len(raw) <= size else None


def _decode_attr(value: Any) -> Any:
    """Attribute values of ``traces.json`` are JSON texts; plain strings stay as they are."""
    if isinstance(value, str):
        try:
            return json.loads(value)
        except ValueError:
            return value
    return value


_STATUS = {
    "STATUS_CODE_OK": 1,
    "STATUS_CODE_ERROR": 2,
    "STATUS_CODE_UNSET": 0,
    "OK": 1,
    "ERROR": 2,
    "UNSET": 0,
}


def spans_from_json(doc: Any, trace_id: str) -> list[RawSpan]:
    """The spans of a ``traces.json`` document as raw spans of trace ``trace_id`` (hex)."""
    if not isinstance(doc, dict) or not isinstance(doc.get("spans"), list):
        raise _invalid("traces.json must be an object with a spans list")
    out: list[RawSpan] = []
    for s in doc["spans"][: get_settings().genai_max_spans_per_request]:
        if not isinstance(s, dict):
            continue
        span_id = _hex_id(s.get("span_id"), 8)
        if span_id is None:
            continue
        parent = _hex_id(s.get("parent_span_id"), 8)
        attrs: dict[str, Any] = {}
        raw_attrs = s.get("attributes")
        if isinstance(raw_attrs, dict):
            attrs = {str(k): _decode_attr(v) for k, v in raw_attrs.items()}
        elif isinstance(raw_attrs, list):
            attrs = {
                str(a.get("key")): _decode_attr(a.get("value"))
                for a in raw_attrs
                if isinstance(a, dict)
            }
        events = []
        for e in s.get("events") or []:
            if isinstance(e, dict):
                ea = e.get("attributes")
                events.append(
                    {
                        "name": str(e.get("name") or ""),
                        "time_ns": int(e.get("time_unix_nano") or 0),
                        "attributes": ea if isinstance(ea, dict) else {},
                    }
                )
        st = s.get("status") if isinstance(s.get("status"), dict) else {}
        code = st.get("code")
        out.append(
            RawSpan(
                trace_id=trace_id,
                span_id=span_id,
                parent_span_id=parent if parent and set(parent) != {"0"} else None,
                name=str(s.get("name") or ""),
                start_ns=int(s.get("start_time_unix_nano") or 0),
                end_ns=int(s.get("end_time_unix_nano") or 0),
                attributes=attrs,
                events=events,
                status_code=_STATUS.get(str(code), code if isinstance(code, int) else 0),
                status_message=str(st.get("message") or ""),
                resource={},
            )
        )
    return out


def spans_to_json(db: Session, ct: GenaiCompatTrace, gt: GenaiTrace) -> dict[str, Any]:
    """``traces.json`` of a stored trace (masking already applied to the rows)."""
    rows = list(
        db.scalars(
            select(GenaiSpan)
            .where(GenaiSpan.trace_pk == gt.id)
            .order_by(GenaiSpan.start_ns, GenaiSpan.span_id)
        )
    )
    spans = []
    for r in rows:
        attrs: dict[str, Any] = {
            k: v
            for k, v in (r.attributes or {}).items()
            if not k.startswith("resource.") and not k.startswith("mymlflow.")
        }
        attrs["mlflow.traceRequestId"] = ct.client_trace_id
        attrs["mlflow.spanType"] = KIND_TO_TYPE.get(r.kind, "UNKNOWN")
        if r.input is not None:
            attrs["mlflow.spanInputs"] = _json_or_text(r.input)
        if r.output is not None:
            attrs["mlflow.spanOutputs"] = _json_or_text(r.output)
        if r.model:
            attrs.setdefault("mlflow.llm.model", r.model)
        if r.tokens_in or r.tokens_out:
            attrs.setdefault(
                "mlflow.chat.tokenUsage",
                {
                    "input_tokens": r.tokens_in,
                    "output_tokens": r.tokens_out,
                    "total_tokens": r.tokens_in + r.tokens_out,
                },
            )
        spans.append(
            {
                "trace_id": _b64(gt.trace_id, 16),
                "span_id": _b64(r.span_id, 8),
                "trace_state": "",
                "parent_span_id": _b64(r.parent_span_id, 8) if r.parent_span_id else None,
                "name": r.name,
                "start_time_unix_nano": r.start_ns,
                "end_time_unix_nano": r.end_ns,
                "events": [
                    {
                        "name": e.get("name", ""),
                        "time_unix_nano": e.get("time_ns", 0),
                        "attributes": e.get("attributes") or {},
                    }
                    for e in (r.events or [])
                ],
                "status": {
                    "code": {"ok": "STATUS_CODE_OK", "error": "STATUS_CODE_ERROR"}.get(
                        r.status, "STATUS_CODE_UNSET"
                    ),
                    "message": r.status_message or "",
                },
                "attributes": {k: json.dumps(v, default=str) for k, v in attrs.items()},
            }
        )
    return {"spans": spans}


def _json_or_text(text: str) -> Any:
    try:
        return json.loads(text)
    except ValueError:
        return text


# ------------------------------------------------------------------ views


def assessment_json(a: GenaiCompatAssessment, client_id: str) -> dict[str, Any]:
    out: dict[str, Any] = {
        "assessment_id": a.id,
        "assessment_name": a.name,
        "trace_id": client_id,
        "source": {
            "source_type": a.source_type,
            **({"source_id": a.source_id} if a.source_id else {}),
        },
        "create_time": iso(int(a.created_at.timestamp() * 1000)),
        "last_update_time": iso(int(a.updated_at.timestamp() * 1000)),
        "valid": a.valid,
    }
    if a.span_id:
        out["span_id"] = a.span_id
    if a.rationale:
        out["rationale"] = a.rationale
    if a.meta:
        out["metadata"] = a.meta
    if a.overrides:
        out["overrides"] = a.overrides
    if a.kind == "expectation":
        out["expectation"] = {"value": a.value}
    else:
        fb: dict[str, Any] = {}
        if a.error:
            fb["error"] = a.error
        else:
            fb["value"] = a.value
        out["feedback"] = fb
    return out


def assessments_of(db: Session, trace_pks: list[str]) -> dict[str, list[GenaiCompatAssessment]]:
    out: dict[str, list[GenaiCompatAssessment]] = {p: [] for p in trace_pks}
    if trace_pks:
        for a in db.scalars(
            select(GenaiCompatAssessment)
            .where(GenaiCompatAssessment.trace_pk.in_(trace_pks))
            .order_by(GenaiCompatAssessment.created_at)
        ):
            out[a.trace_pk].append(a)
    return out


def trace_info_json(
    ct: GenaiCompatTrace, gt: GenaiTrace, assess: list[GenaiCompatAssessment] | None = None
) -> dict[str, Any]:
    """The protocol's trace info (version 3)."""
    tags = {**(ct.tags or {}), TAG_ARTIFACT: artifact_location(ct)}
    info: dict[str, Any] = {
        "trace_id": ct.client_trace_id,
        "trace_location": {
            "type": "MLFLOW_EXPERIMENT",
            "mlflow_experiment": {"experiment_id": ct.experiment_id},
        },
        "request_time": iso(ct.request_ms),
        "state": ct.state,
        "trace_metadata": dict(ct.trace_metadata or {}),
        "tags": tags,
    }
    dur = duration_str(ct.execution_ms)
    if dur is not None:
        info["execution_duration"] = dur
    if ct.request_preview is not None:
        info["request_preview"] = ct.request_preview
    if ct.response_preview is not None:
        info["response_preview"] = ct.response_preview
    if assess:
        info["assessments"] = [assessment_json(a, ct.client_trace_id) for a in assess]
    return info


def trace_info_v2(ct: GenaiCompatTrace) -> dict[str, Any]:
    """The legacy (version 2) trace info."""
    return {
        "request_id": ct.client_trace_id,
        "experiment_id": ct.experiment_id,
        "timestamp_ms": ct.request_ms,
        **({"execution_time_ms": ct.execution_ms} if ct.execution_ms is not None else {}),
        "status": ct.state,
        "request_metadata": [{"key": k, "value": v} for k, v in (ct.trace_metadata or {}).items()],
        "tags": [
            {"key": k, "value": v}
            for k, v in {**(ct.tags or {}), TAG_ARTIFACT: artifact_location(ct)}.items()
        ],
    }


def artifact_location(ct: GenaiCompatTrace) -> str:
    return f"mlflow-artifacts:/{ct.experiment_id}/traces/{ct.client_trace_id}/artifacts"


# ------------------------------------------------------------------ search

_COND = re.compile(
    r"""\s*(?P<key>`[^`]+`(?:\.`[^`]+`)*|[A-Za-z_][\w.\-]*(?:\.`[^`]+`)?)\s*
        (?P<op>!=|>=|<=|=|>|<|\bNOT\s+ILIKE\b|\bNOT\s+LIKE\b|\bILIKE\b|\bLIKE\b|\bNOT\s+IN\b|\bIN\b|\bIS\s+NOT\s+NULL\b|\bIS\s+NULL\b)\s*
        (?P<val>'(?:[^']|'')*'|"(?:[^"]|"")*"|\([^)]*\)|[^\s]+)?\s*""",
    re.X | re.I,
)


def parse_filter(text: str | None) -> list[tuple[str, str, Any]]:
    """``trace.status = 'OK' AND tags.team = 'a'`` as ``(key, op, value)`` triples."""
    if text is None or not text.strip():
        return []
    if len(text) > 4000:
        raise _invalid("the filter is too long")
    parts = re.split(r"\s+AND\s+", text.strip(), flags=re.I)
    if len(parts) > 20:
        raise _invalid("a filter can have at most 20 conditions")
    out: list[tuple[str, str, Any]] = []
    for part in parts:
        m = _COND.fullmatch(part)
        if m is None:
            raise _invalid(f"cannot read the condition '{part[:60]}'")
        key = m.group("key").replace("`", "")
        op = re.sub(r"\s+", " ", m.group("op").lower())
        raw = m.group("val")
        val: Any = None
        if raw is not None:
            if raw[0] in "'\"" and raw[-1] == raw[0] and len(raw) >= 2:
                val = raw[1:-1].replace(raw[0] * 2, raw[0])
            elif raw.startswith("("):
                val = [x.strip().strip("'\"") for x in raw[1:-1].split(",") if x.strip()]
            else:
                val = raw
        out.append((key, op, val))
    return out


def _like(pattern: str, text: str, *, ci: bool) -> bool:
    rx = "".join(".*" if c == "%" else "." if c == "_" else re.escape(c) for c in pattern)
    return re.fullmatch(rx, text, re.S | (re.I if ci else 0)) is not None


def _cmp(op: str, left: Any, right: Any) -> bool:
    if op in ("is null", "is not null"):
        return (left is None) == (op == "is null")
    if left is None:
        return op in ("!=", "not like", "not ilike", "not in")
    if op in ("in", "not in"):
        hit = str(left) in [str(x) for x in (right or [])]
        return hit if op == "in" else not hit
    if op in ("like", "ilike", "not like", "not ilike"):
        hit = _like(
            str(right), str(left), ci="i" in op.replace("like", "l", 1) and op.endswith("ilike")
        )
        return hit if not op.startswith("not") else not hit
    try:
        a, b = (
            (float(left), float(right))
            if op not in ("=", "!=") or _num(left) and _num(right)
            else (str(left), str(right))
        )
    except (TypeError, ValueError):
        a, b = str(left), str(right)
    return {"=": a == b, "!=": a != b, ">": a > b, ">=": a >= b, "<": a < b, "<=": a <= b}[op]  # type: ignore[operator]


def _num(v: Any) -> bool:
    try:
        float(v)
    except (TypeError, ValueError):
        return False
    return True


_ATTR_ALIASES = {
    "trace.name": "name",
    "name": "name",
    "trace.status": "status",
    "status": "status",
    "attributes.status": "status",
    "attributes.name": "name",
    "trace.timestamp_ms": "timestamp_ms",
    "timestamp_ms": "timestamp_ms",
    "timestamp": "timestamp_ms",
    "attributes.timestamp_ms": "timestamp_ms",
    "trace.execution_time_ms": "execution_time_ms",
    "execution_time_ms": "execution_time_ms",
    "execution_time": "execution_time_ms",
    "attributes.execution_time_ms": "execution_time_ms",
    "trace.request_id": "request_id",
    "trace.id": "request_id",
    "request_id": "request_id",
    "trace_id": "request_id",
    "trace.run_id": "run_id",
}
ORDER_FIELDS = frozenset({"timestamp_ms", "execution_time_ms", "name", "status", "request_id"})


def _attr(ct: GenaiCompatTrace, field: str) -> Any:
    if field == "name":
        return (ct.tags or {}).get(TAG_NAME)
    if field == "status":
        return ct.state
    if field == "timestamp_ms":
        return ct.request_ms
    if field == "execution_time_ms":
        return ct.execution_ms
    if field == "request_id":
        return ct.client_trace_id
    if field == "run_id":
        return (ct.trace_metadata or {}).get("mlflow.sourceRun")
    return None


def _match(
    ct: GenaiCompatTrace,
    clauses: list[tuple[str, str, Any]],
    spans: dict[str, list[GenaiSpan]],
    assess: dict[str, list[GenaiCompatAssessment]],
    gt: GenaiTrace,
) -> bool:
    for key, op, val in clauses:
        lk = key.lower()
        if lk in _ATTR_ALIASES:
            ok = _cmp(op, _attr(ct, _ATTR_ALIASES[lk]), val)
        elif lk.startswith(("tags.", "tag.")):
            ok = _cmp(op, (ct.tags or {}).get(key.split(".", 1)[1]), val)
        elif lk.startswith(("metadata.", "request_metadata.")):
            ok = _cmp(op, (ct.trace_metadata or {}).get(key.split(".", 1)[1]), val)
        elif lk.startswith("span."):
            field = lk.split(".", 1)[1]
            ok = any(
                _cmp(
                    op,
                    {
                        "name": s.name,
                        "type": KIND_TO_TYPE.get(s.kind, "UNKNOWN"),
                        "status": s.status.upper(),
                    }.get(field),
                    val,
                )
                for s in spans.get(gt.id, [])
            )
        elif lk.startswith(("feedback.", "expectation.")):
            kind, name = lk.split(".", 1)[0], key.split(".", 1)[1]
            ok = any(
                _cmp(
                    op,
                    a.value if not isinstance(a.value, (dict, list)) else json.dumps(a.value),
                    val,
                )
                for a in assess.get(gt.id, [])
                if a.kind == kind and a.name == name and a.valid
            )
        else:
            raise _invalid(
                f"unknown field '{key}'; use trace.name, trace.status, trace.timestamp_ms, "
                "trace.execution_time_ms, tags.<name>, metadata.<name>, span.name, span.type, "
                "feedback.<name> or expectation.<name>"
            )
        if not ok:
            return False
    return True


def search(
    db: Session,
    user: Any,
    experiment_ids: list[str],
    *,
    filter_text: str | None,
    order_by: list[str] | None,
    max_results: int,
    offset: int,
) -> tuple[list[tuple[GenaiCompatTrace, GenaiTrace]], bool]:
    """``(page, more)``: traces of the experiments the caller can read, filtered and ordered."""
    if not experiment_ids:
        return [], False
    if max_results < 1 or max_results > MAX_RESULTS:
        raise _invalid(f"max_results must be 1 to {MAX_RESULTS}", max=MAX_RESULTS)
    for eid in experiment_ids[:50]:
        tsvc.experiment_for_read(db, user, str(eid))
    clauses = parse_filter(filter_text)
    order: list[tuple[str, bool]] = []
    for item in (order_by or ["timestamp_ms DESC"])[:3]:
        m = re.fullmatch(
            r"\s*(?:trace\.|attributes\.)?([A-Za-z_]+)(?:\s+(ASC|DESC))?\s*", item or "", re.I
        )
        field = _ATTR_ALIASES.get(
            (m.group(1) if m else "").lower(), (m.group(1) if m else "").lower()
        )
        if m is None or field not in ORDER_FIELDS:
            raise _invalid(f"cannot sort by '{item}'; use one of {', '.join(sorted(ORDER_FIELDS))}")
        order.append((field, (m.group(2) or "ASC").upper() == "DESC"))
    ws = tsvc.workspace_for_user(db, user)
    q = (
        select(GenaiCompatTrace, GenaiTrace)
        .join(GenaiTrace, GenaiTrace.id == GenaiCompatTrace.trace_pk)
        .where(
            GenaiCompatTrace.workspace_id == ws,
            GenaiCompatTrace.experiment_id.in_([str(e) for e in experiment_ids[:50]]),
        )
        .order_by(GenaiCompatTrace.request_ms.desc())
        .limit(MAX_SEARCH_SCAN)
    )
    rows = [(c, g) for c, g in db.execute(q).all()]
    spans: dict[str, list[GenaiSpan]] = {}
    assess: dict[str, list[GenaiCompatAssessment]] = {}
    if any(k.lower().startswith("span.") for k, _o, _v in clauses) and rows:
        for s in db.scalars(
            select(GenaiSpan).where(GenaiSpan.trace_pk.in_([g.id for _c, g in rows]))
        ):
            spans.setdefault(s.trace_pk, []).append(s)
    if any(k.lower().startswith(("feedback.", "expectation.")) for k, _o, _v in clauses) and rows:
        assess = assessments_of(db, [g.id for _c, g in rows])
    rows = [(c, g) for c, g in rows if _match(c, clauses, spans, assess, g)]
    for field, desc in reversed(order):
        rows.sort(
            key=lambda r, f=field: (_attr(r[0], f) is None, _attr(r[0], f) or 0), reverse=desc
        )  # type: ignore[misc]
    page = rows[offset : offset + max_results]
    return page, offset + max_results < len(rows)


# ------------------------------------------------------------------ assessments


def assessment_fields(body: dict[str, Any], *, partial: bool) -> dict[str, Any]:
    """Columns of an assessment sent as ``{"assessment": {...}}``."""
    a = body.get("assessment") if isinstance(body.get("assessment"), dict) else body
    out: dict[str, Any] = {}
    name = a.get("assessment_name") or a.get("name")
    if name or not partial:
        if not isinstance(name, str) or not name or len(name) > 200:
            raise _invalid("assessment_name is required (at most 200 characters)")
        out["name"] = name
    if "expectation" in a and a["expectation"] is not None:
        out["kind"] = "expectation"
        ex = a["expectation"]
        out["value"] = ex.get("value") if isinstance(ex, dict) else ex
        if isinstance(ex, dict) and "serialized_value" in ex and "value" not in ex:
            sv = ex["serialized_value"]
            out["value"] = (
                _json_or_text(sv["value"]) if isinstance(sv, dict) and "value" in sv else sv
            )
    elif "feedback" in a and a["feedback"] is not None:
        out["kind"] = "feedback"
        fb = a["feedback"]
        out["value"] = fb.get("value") if isinstance(fb, dict) else fb
        out["error"] = fb.get("error") if isinstance(fb, dict) else None
    elif not partial:
        raise _invalid("send a feedback or an expectation")
    src = a.get("source")
    if isinstance(src, dict):
        out["source_type"] = str(src.get("source_type") or "HUMAN")[:24]
        out["source_id"] = str(src["source_id"])[:200] if src.get("source_id") else None
    elif not partial:
        out["source_type"] = "HUMAN"
    if "rationale" in a:
        out["rationale"] = None if a["rationale"] is None else str(a["rationale"])[:8000]
    if "metadata" in a:
        out["meta"] = _clean_map(a["metadata"], "metadata")
    if "span_id" in a:
        out["span_id"] = _hex_id(a["span_id"], 8) or (
            str(a["span_id"])[:16] if a["span_id"] else None
        )
    if "valid" in a:
        out["valid"] = bool(a["valid"])
    if "overrides" in a:
        out["overrides"] = str(a["overrides"])[:36] if a["overrides"] else None
    return out


def count_for_experiment(db: Session, experiment_id: str) -> int:
    return int(
        db.scalar(
            select(func.count())
            .select_from(GenaiCompatTrace)
            .where(GenaiCompatTrace.experiment_id == experiment_id)
        )
        or 0
    )


def attach(db: Session, user: Any, exp: Experiment, trace_pks: list[str]) -> None:
    """Put traces that arrived through OTLP into ``exp`` (once; a trace keeps its first experiment)."""
    ws = workspace_of(db, exp)
    have = set(
        db.scalars(
            select(GenaiCompatTrace.trace_pk).where(GenaiCompatTrace.trace_pk.in_(trace_pks))
        )
    )
    for gt in db.scalars(
        select(GenaiTrace).where(GenaiTrace.id.in_([p for p in trace_pks if p not in have]))
    ):
        started = gt.started_at if gt.started_at.tzinfo else gt.started_at.replace(tzinfo=UTC)
        db.add(
            GenaiCompatTrace(
                workspace_id=ws,
                trace_pk=gt.id,
                experiment_id=exp.id,
                client_trace_id=f"tr-{gt.trace_id}",
                request_ms=int(started.timestamp() * 1000),
                execution_ms=int(gt.duration_ms),
                state={"ok": "OK", "error": "ERROR"}.get(gt.status, "IN_PROGRESS"),
                trace_metadata={},
                tags={TAG_NAME: gt.name} if gt.name else {},
                request_preview=gt.input_preview,
                response_preview=gt.output_preview,
                created_by=user.id,
            )
        )
        if gt.project_id is None:
            gt.project_id = _mapped_project(db, exp, ws)
    db.commit()
