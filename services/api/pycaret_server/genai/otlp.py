"""Decode OTLP/HTTP trace exports (JSON and protobuf) into plain span records.

Written from the public OTLP field numbers (``ExportTraceServiceRequest`` and the common
``AnyValue`` / ``KeyValue`` messages); no protobuf runtime is needed. Only the wire format
subset the trace messages use is read: varint (0), 64-bit (1), length-delimited (2) and
32-bit (5). Unknown fields are skipped, as protobuf requires, so newer exporters keep
working. Anything malformed raises :class:`OtlpDecodeError` (the route answers 400).
"""

from __future__ import annotations

import base64
import binascii
import json
import re
import struct
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Any

#: Deepest nesting of array / kvlist values read (a hostile body cannot recurse forever).
MAX_DEPTH = 8
_HEX = re.compile(r"^[0-9a-fA-F]*$")


class OtlpDecodeError(ValueError):
    """The body is not a valid OTLP trace export."""


@dataclass
class RawSpan:
    trace_id: str
    span_id: str
    parent_span_id: str | None
    name: str
    start_ns: int
    end_ns: int
    attributes: dict[str, Any] = field(default_factory=dict)
    events: list[dict[str, Any]] = field(default_factory=list)
    #: OTLP status code: 0 unset, 1 ok, 2 error.
    status_code: int = 0
    status_message: str = ""
    #: OTLP span kind (0..5); informative only.
    otel_kind: int = 0
    resource: dict[str, Any] = field(default_factory=dict)
    scope: str = ""


# ------------------------------------------------------------------ protobuf


def _varint(buf: bytes, i: int) -> tuple[int, int]:
    result = 0
    shift = 0
    while True:
        if i >= len(buf):
            raise OtlpDecodeError("truncated varint")
        b = buf[i]
        i += 1
        result |= (b & 0x7F) << shift
        if not b & 0x80:
            return result, i
        shift += 7
        if shift > 63:
            raise OtlpDecodeError("varint too long")


def _fields(buf: bytes) -> Iterator[tuple[int, int, Any]]:
    """``(field number, wire type, value)``; value is int (varint), bytes (len / fixed)."""
    i = 0
    n = len(buf)
    while i < n:
        key, i = _varint(buf, i)
        num, wt = key >> 3, key & 7
        if num == 0:
            raise OtlpDecodeError("field number 0")
        if wt == 0:
            val, i = _varint(buf, i)
        elif wt == 1:
            if i + 8 > n:
                raise OtlpDecodeError("truncated fixed64")
            val, i = buf[i : i + 8], i + 8
        elif wt == 2:
            size, i = _varint(buf, i)
            if i + size > n:
                raise OtlpDecodeError("truncated field")
            val, i = buf[i : i + size], i + size
        elif wt == 5:
            if i + 4 > n:
                raise OtlpDecodeError("truncated fixed32")
            val, i = buf[i : i + 4], i + 4
        else:
            raise OtlpDecodeError(f"unsupported wire type {wt}")
        yield num, wt, val


def _str(v: Any) -> str:
    if not isinstance(v, (bytes, bytearray)):
        raise OtlpDecodeError("expected a string")
    try:
        return bytes(v).decode("utf-8")
    except UnicodeDecodeError:
        return bytes(v).decode("utf-8", errors="replace")


def _u64(v: Any) -> int:
    if isinstance(v, (bytes, bytearray)) and len(v) == 8:
        return int.from_bytes(v, "little")
    if isinstance(v, int):
        return v
    raise OtlpDecodeError("expected a 64-bit integer")


def _signed(v: int) -> int:
    return v - (1 << 64) if v >= 1 << 63 else v


def _pb_any(buf: bytes, depth: int) -> Any:
    if depth > MAX_DEPTH:
        raise OtlpDecodeError("value nested too deep")
    out: Any = None
    for num, wt, v in _fields(buf):
        if num == 1 and wt == 2:
            out = _str(v)
        elif num == 2 and wt == 0:
            out = bool(v)
        elif num == 3 and wt == 0:
            out = _signed(v)
        elif num == 4 and wt == 1:
            out = struct.unpack("<d", v)[0]
        elif num == 5 and wt == 2:
            out = [_pb_any(x, depth + 1) for n2, w2, x in _fields(v) if n2 == 1 and w2 == 2]
        elif num == 6 and wt == 2:
            out = _pb_kvlist(v, depth + 1)
        elif num == 7 and wt == 2:
            out = bytes(v).hex()
    return out


def _pb_kv(buf: bytes, depth: int) -> tuple[str, Any]:
    key, value = "", None
    for num, wt, v in _fields(buf):
        if num == 1 and wt == 2:
            key = _str(v)
        elif num == 2 and wt == 2:
            value = _pb_any(v, depth)
    return key, value


def _pb_kvlist(buf: bytes, depth: int) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for num, wt, v in _fields(buf):
        if num == 1 and wt == 2:
            k, val = _pb_kv(v, depth)
            out[k] = val
    return out


def _pb_attrs(chunks: list[bytes]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for c in chunks:
        k, v = _pb_kv(c, 0)
        if k:
            out[k] = v
    return out


def _pb_span(buf: bytes, resource: dict[str, Any], scope: str) -> RawSpan:
    trace_id = span_id = parent = b""
    name = ""
    start = end = 0
    kind = 0
    attrs: list[bytes] = []
    events: list[dict[str, Any]] = []
    status_code, status_msg = 0, ""
    for num, wt, v in _fields(buf):
        if num == 1 and wt == 2:
            trace_id = v
        elif num == 2 and wt == 2:
            span_id = v
        elif num == 4 and wt == 2:
            parent = v
        elif num == 5 and wt == 2:
            name = _str(v)
        elif num == 6 and wt == 0:
            kind = v
        elif num == 7:
            start = _u64(v)
        elif num == 8:
            end = _u64(v)
        elif num == 9 and wt == 2:
            attrs.append(v)
        elif num == 11 and wt == 2:
            ev: dict[str, Any] = {"name": "", "time_ns": 0, "attributes": {}}
            ev_attrs: list[bytes] = []
            for n2, w2, x in _fields(v):
                if n2 == 1:
                    ev["time_ns"] = _u64(x)
                elif n2 == 2 and w2 == 2:
                    ev["name"] = _str(x)
                elif n2 == 3 and w2 == 2:
                    ev_attrs.append(x)
            ev["attributes"] = _pb_attrs(ev_attrs)
            events.append(ev)
        elif num == 15 and wt == 2:
            for n2, w2, x in _fields(v):
                if n2 == 2 and w2 == 2:
                    status_msg = _str(x)
                elif n2 == 3 and w2 == 0:
                    status_code = x
    return RawSpan(
        trace_id=bytes(trace_id).hex(),
        span_id=bytes(span_id).hex(),
        parent_span_id=bytes(parent).hex() or None,
        name=name,
        start_ns=start,
        end_ns=end,
        attributes=_pb_attrs(attrs),
        events=events,
        status_code=int(status_code),
        status_message=status_msg,
        otel_kind=int(kind),
        resource=resource,
        scope=scope,
    )


def decode_protobuf(body: bytes) -> list[RawSpan]:
    """Spans of a protobuf ``ExportTraceServiceRequest``."""
    spans: list[RawSpan] = []
    for num, wt, rs in _fields(body):
        if num != 1 or wt != 2:
            continue
        resource: dict[str, Any] = {}
        scope_chunks: list[bytes] = []
        for n2, w2, v in _fields(rs):
            if n2 == 1 and w2 == 2:
                resource = _pb_attrs([x for n3, w3, x in _fields(v) if n3 == 1 and w3 == 2])
            elif n2 == 2 and w2 == 2:
                scope_chunks.append(v)
        for ss in scope_chunks:
            scope = ""
            span_chunks: list[bytes] = []
            for n3, w3, v in _fields(ss):
                if n3 == 1 and w3 == 2:
                    for n4, w4, x in _fields(v):
                        if n4 == 1 and w4 == 2:
                            scope = _str(x)
                elif n3 == 2 and w3 == 2:
                    span_chunks.append(v)
            spans.extend(_pb_span(s, resource, scope) for s in span_chunks)
    return spans


def _enc_varint(n: int) -> bytes:
    out = bytearray()
    while True:
        b = n & 0x7F
        n >>= 7
        if n:
            out.append(b | 0x80)
        else:
            out.append(b)
            return bytes(out)


def encode_response(rejected: int, message: str) -> bytes:
    """A protobuf ``ExportTraceServiceResponse``; empty when every span was accepted."""
    if not rejected and not message:
        return b""
    inner = b"\x08" + _enc_varint(rejected)
    if message:
        m = message.encode("utf-8")
        inner += b"\x12" + _enc_varint(len(m)) + m
    return b"\x0a" + _enc_varint(len(inner)) + inner


# ---------------------------------------------------------------------- JSON


def _json_id(v: Any, size: int) -> str:
    """Hex id; OTLP/JSON uses hex, some exporters send base64 (accepted too)."""
    if v in (None, ""):
        return ""
    if not isinstance(v, str):
        raise OtlpDecodeError("ids must be strings")
    if len(v) == size * 2 and _HEX.match(v):
        return v.lower()
    try:
        raw = base64.b64decode(v, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise OtlpDecodeError("ids must be hex") from exc
    if len(raw) != size:
        raise OtlpDecodeError("ids have the wrong length")
    return raw.hex()


def _json_int(v: Any) -> int:
    if isinstance(v, bool):
        raise OtlpDecodeError("expected an integer")
    if isinstance(v, int):
        return v
    if isinstance(v, str) and v.strip().lstrip("-").isdigit():
        return int(v)
    if v is None:
        return 0
    raise OtlpDecodeError("expected an integer")


def _json_any(v: Any, depth: int = 0) -> Any:
    if depth > MAX_DEPTH:
        raise OtlpDecodeError("value nested too deep")
    if not isinstance(v, dict):
        return None
    if "stringValue" in v:
        return str(v["stringValue"])
    if "boolValue" in v:
        return bool(v["boolValue"])
    if "intValue" in v:
        return _json_int(v["intValue"])
    if "doubleValue" in v:
        try:
            return float(v["doubleValue"])
        except (TypeError, ValueError) as exc:
            raise OtlpDecodeError("bad double") from exc
    if "arrayValue" in v:
        vals = (v["arrayValue"] or {}).get("values") or []
        return [_json_any(x, depth + 1) for x in vals if isinstance(x, dict)]
    if "kvlistValue" in v:
        return _json_attrs((v["kvlistValue"] or {}).get("values") or [], depth + 1)
    if "bytesValue" in v:
        try:
            return base64.b64decode(str(v["bytesValue"])).hex()
        except (binascii.Error, ValueError):
            return None
    return None


def _json_attrs(items: Any, depth: int = 0) -> dict[str, Any]:
    out: dict[str, Any] = {}
    if not isinstance(items, list):
        return out
    for kv in items:
        if isinstance(kv, dict) and isinstance(kv.get("key"), str):
            out[kv["key"]] = _json_any(kv.get("value"), depth)
    return out


_KIND_NAMES = {
    "SPAN_KIND_UNSPECIFIED": 0,
    "SPAN_KIND_INTERNAL": 1,
    "SPAN_KIND_SERVER": 2,
    "SPAN_KIND_CLIENT": 3,
    "SPAN_KIND_PRODUCER": 4,
    "SPAN_KIND_CONSUMER": 5,
}
_STATUS_NAMES = {"STATUS_CODE_UNSET": 0, "STATUS_CODE_OK": 1, "STATUS_CODE_ERROR": 2}


def _enum(v: Any, names: dict[str, int]) -> int:
    if isinstance(v, str):
        return names.get(v, 0)
    try:
        return int(v or 0)
    except (TypeError, ValueError):
        return 0


def decode_json(body: bytes) -> list[RawSpan]:
    """Spans of an OTLP/JSON ``ExportTraceServiceRequest``."""
    try:
        data = json.loads(body)
    except (ValueError, RecursionError) as exc:
        raise OtlpDecodeError("not JSON") from exc
    if not isinstance(data, dict):
        raise OtlpDecodeError("not a JSON object")
    spans: list[RawSpan] = []
    for rs in data.get("resourceSpans") or data.get("resource_spans") or []:
        if not isinstance(rs, dict):
            raise OtlpDecodeError("resourceSpans items must be objects")
        resource = _json_attrs((rs.get("resource") or {}).get("attributes"))
        scopes = (
            rs.get("scopeSpans")
            or rs.get("scope_spans")
            or rs.get("instrumentationLibrarySpans")
            or []
        )
        for ss in scopes:
            if not isinstance(ss, dict):
                raise OtlpDecodeError("scopeSpans items must be objects")
            scope_obj = ss.get("scope") or ss.get("instrumentationLibrary") or {}
            scope = str(scope_obj.get("name") or "") if isinstance(scope_obj, dict) else ""
            for s in ss.get("spans") or []:
                if not isinstance(s, dict):
                    raise OtlpDecodeError("spans must be objects")
                status = s.get("status") or {}
                events = []
                for e in s.get("events") or []:
                    if isinstance(e, dict):
                        events.append(
                            {
                                "name": str(e.get("name") or ""),
                                "time_ns": _json_int(e.get("timeUnixNano")),
                                "attributes": _json_attrs(e.get("attributes")),
                            }
                        )
                spans.append(
                    RawSpan(
                        trace_id=_json_id(s.get("traceId"), 16),
                        span_id=_json_id(s.get("spanId"), 8),
                        parent_span_id=_json_id(s.get("parentSpanId"), 8) or None,
                        name=str(s.get("name") or ""),
                        start_ns=_json_int(s.get("startTimeUnixNano")),
                        end_ns=_json_int(s.get("endTimeUnixNano")),
                        attributes=_json_attrs(s.get("attributes")),
                        events=events,
                        status_code=_enum(status.get("code"), _STATUS_NAMES)
                        if isinstance(status, dict)
                        else 0,
                        status_message=str(status.get("message") or "")
                        if isinstance(status, dict)
                        else "",
                        otel_kind=_enum(s.get("kind"), _KIND_NAMES),
                        resource=resource,
                        scope=scope,
                    )
                )
    return spans
