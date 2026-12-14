"""Compatibility layer: the trace calls of the open-source MLflow REST protocol, and OTLP at its usual path.

Mounted at ``/api/3.0/mlflow`` (current trace calls) and ``/api/2.0/mlflow`` (legacy trace calls),
plus the OpenTelemetry paths ``/v1/traces``, ``/v1/metrics`` and ``/v1/logs`` so a stock OTLP
exporter pointed at this server's base URL works.

  traces (3.0)  POST   /traces                    start (trace info); POST /traces/search; GET /traces/{id}
                PATCH|DELETE /traces/{id}/tags    POST /traces/delete-traces
                POST   /traces/{id}/assessments   GET|PATCH|DELETE /traces/{id}/assessments/{aid}
  traces (2.0)  POST /traces  PATCH /traces/{id}  GET /traces/{id}/info  GET /traces
                PATCH|DELETE /traces/{id}/tags     POST /traces/delete-traces
  artifacts     ``<experiment>/traces/<trace id>/artifacts/traces.json`` (see tracking_compat_artifacts)
  OTLP          POST /v1/traces with ``x-mlflow-experiment-id`` puts the traces in that experiment

A trace is a normal GenAI trace (explorer, feedback, judges, masking, retention, daily caps).
The token is a workspace API key with scope ``track`` (``read`` for the reads).
"""

from __future__ import annotations

import json
from typing import Annotated, Any

from fastapi import APIRouter, Body, Depends, Header, Query, Request, status
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import Response
from sqlalchemy import delete
from sqlalchemy.orm import Session

from pycaret_server.api.genai_traces import _read_body
from pycaret_server.api.tracking import _reads, _writes
from pycaret_server.api.tracking_compat import _ProtocolRoute
from pycaret_server.auth.deps import BearerKeyUser
from pycaret_server.config import get_settings
from pycaret_server.db import get_db
from pycaret_server.errors import ApiError
from pycaret_server.genai import service
from pycaret_server.genai.ingest import ingest
from pycaret_server.genai.models import GenaiTrace
from pycaret_server.genai.otlp import OtlpDecodeError, decode_json, decode_protobuf, encode_response
from pycaret_server.genai_compat import traces as tr
from pycaret_server.genai_compat.models import GenaiCompatAssessment, GenaiCompatTrace
from pycaret_server.ratelimit import enforce_limit

TAGS = ["tracking-compat", "genai-compat"]
r3 = APIRouter(prefix="/api/3.0/mlflow", tags=TAGS, route_class=_ProtocolRoute)
r2 = APIRouter(prefix="/api/2.0/mlflow", tags=TAGS, route_class=_ProtocolRoute)
otlp = APIRouter(prefix="/v1", tags=["genai-compat"], route_class=_ProtocolRoute)
Db = Annotated[Session, Depends(get_db)]
Body_ = Annotated[dict[str, Any] | None, Body()]
Text = Annotated[str | None, Query(max_length=1000)]


def _need(body: dict[str, Any] | None, *names: str) -> dict[str, Any]:
    b = body or {}
    for n in names:
        if b.get(n) in (None, ""):
            raise ApiError(400, "genai_compat_invalid", f"{n} is required")
    return b


def _info_response(db: Session, ct: GenaiCompatTrace, gt: GenaiTrace) -> dict[str, Any]:
    return {
        "trace": {"trace_info": tr.trace_info_json(ct, gt, tr.assessments_of(db, [gt.id])[gt.id])}
    }


# ------------------------------------------------------------------ 3.0


@r3.post("/traces", summary="Start (store the info of) a trace")
def start_v3(
    user: BearerKeyUser, db: Db, request: Request, payload: Body_ = None
) -> dict[str, Any]:
    _writes(request, user)
    body = _need(payload, "trace")
    info = (body["trace"] or {}).get("trace_info") if isinstance(body["trace"], dict) else None
    if not isinstance(info, dict):
        raise ApiError(400, "genai_compat_invalid", "trace.trace_info is required")
    loc = info.get("trace_location") or {}
    exp_id = (loc.get("mlflow_experiment") or {}).get("experiment_id") or info.get("experiment_id")
    exp = tr.experiment_of(db, user, exp_id, "editor")
    ct, gt = tr.upsert(
        db,
        user,
        exp=exp,
        client_id=info.get("trace_id"),
        request_ms=tr.parse_time_ms(info.get("request_time")),
        execution_ms=tr.parse_duration_ms(info.get("execution_duration")),
        state=str(info.get("state") or "IN_PROGRESS"),
        metadata=tr._clean_map(info.get("trace_metadata"), "trace_metadata"),
        tags=tr._clean_map(info.get("tags"), "tags"),
        request_preview=info.get("request_preview"),
        response_preview=info.get("response_preview"),
    )
    return _info_response(db, ct, gt)


@r3.get("/traces/{trace_id}", summary="The info of one trace")
def get_v3(trace_id: str, user: BearerKeyUser, db: Db, request: Request) -> dict[str, Any]:
    _reads(request, user)
    ct, gt = tr.find(db, user, trace_id, "viewer")
    return _info_response(db, ct, gt)


@r3.post("/traces/search", summary="Search traces")
def search_v3(
    user: BearerKeyUser, db: Db, request: Request, payload: Body_ = None
) -> dict[str, Any]:
    _reads(request, user)
    b = payload or {}
    ids = [
        str((loc.get("mlflow_experiment") or {}).get("experiment_id"))
        for loc in b.get("locations") or []
        if isinstance(loc, dict) and (loc.get("mlflow_experiment") or {}).get("experiment_id")
    ]
    ids += [str(i) for i in b.get("experiment_ids") or []]
    return _search(db, user, ids, b, v3=True)


def _search(
    db: Session, user: Any, ids: list[str], b: dict[str, Any], *, v3: bool
) -> dict[str, Any]:
    from pycaret_server.tracking import search as srch

    max_results = int(b.get("max_results") or 100)
    order_by = b.get("order_by") or None
    fp = srch._fingerprint(sorted(ids), b.get("filter"), order_by, "traces")
    token = b.get("page_token")
    offset = srch._decode_token(token, fp) if token else 0
    page, more = tr.search(
        db,
        user,
        ids,
        filter_text=b.get("filter"),
        order_by=order_by,
        max_results=max_results,
        offset=offset,
    )
    pks = [g.id for _c, g in page]
    assess = tr.assessments_of(db, pks)
    out: dict[str, Any] = {
        "traces": [
            tr.trace_info_json(c, g, assess[g.id]) if v3 else tr.trace_info_v2(c) for c, g in page
        ]
    }
    if more:
        out["next_page_token"] = srch._encode_token(offset + max_results, fp)
    return out


def _tag_body(
    trace_id: str, user: Any, db: Session, request: Request, body: dict[str, Any], delete_: bool
) -> dict[str, Any]:
    _writes(request, user)
    ct, _gt = tr.find(db, user, trace_id, "editor")
    key = body.get("key")
    if not isinstance(key, str) or not key:
        raise ApiError(400, "genai_compat_invalid", "key is required")
    tr.set_tag(db, ct, key, None if delete_ else str(body.get("value", "")))
    return {}


@r3.patch("/traces/{trace_id}/tags", summary="Set a tag of a trace")
def tag_set_v3(
    trace_id: str, user: BearerKeyUser, db: Db, request: Request, payload: Body_ = None
) -> dict[str, Any]:
    return _tag_body(
        trace_id, user, db, request, {**dict(request.query_params), **(payload or {})}, False
    )


@r3.delete("/traces/{trace_id}/tags", summary="Remove a tag of a trace")
def tag_delete_v3(
    trace_id: str,
    user: BearerKeyUser,
    db: Db,
    request: Request,
    key: Text = None,
    payload: Body_ = None,
) -> dict[str, Any]:
    return _tag_body(trace_id, user, db, request, {"key": key, **(payload or {})}, True)


def _delete(db: Session, user: Any, request: Request, b: dict[str, Any]) -> dict[str, Any]:
    _writes(request, user)
    exp = tr.experiment_of(db, user, b.get("experiment_id"), "editor")
    ids = b.get("request_ids") or b.get("trace_ids")
    ts = b.get("max_timestamp_millis")
    n = tr.delete_traces(
        db,
        user,
        exp,
        client_ids=[str(i) for i in ids] if ids else None,
        max_timestamp_ms=int(ts) if ts is not None else None,
        max_traces=int(b["max_traces"]) if b.get("max_traces") else None,
    )
    return {"traces_deleted": n}


@r3.post("/traces/delete-traces", summary="Delete traces")
def delete_v3(
    user: BearerKeyUser, db: Db, request: Request, payload: Body_ = None
) -> dict[str, Any]:
    return _delete(db, user, request, payload or {})


# assessments


def _assessment(
    db: Session, ct: GenaiCompatTrace, gt: GenaiTrace, aid: str
) -> GenaiCompatAssessment:
    a = db.get(GenaiCompatAssessment, aid)
    if a is None or a.trace_pk != gt.id:
        raise ApiError(404, "genai_compat_assessment_not_found", "assessment not found")
    return a


@r3.post("/traces/{trace_id}/assessments", summary="Add an assessment to a trace")
def assess_create(
    trace_id: str, user: BearerKeyUser, db: Db, request: Request, payload: Body_ = None
) -> dict[str, Any]:
    _writes(request, user)
    ct, gt = tr.find(db, user, trace_id, "editor")
    f = tr.assessment_fields(payload or {}, partial=False)
    n = len(tr.assessments_of(db, [gt.id])[gt.id])
    if n >= 500:
        raise ApiError(400, "genai_compat_invalid", "a trace has at most 500 assessments", max=500)
    a = GenaiCompatAssessment(workspace_id=gt.workspace_id, trace_pk=gt.id, created_by=user.id, **f)
    db.add(a)
    db.commit()
    db.refresh(a)
    return {"assessment": tr.assessment_json(a, ct.client_trace_id)}


@r3.get("/traces/{trace_id}/assessments/{assessment_id}", summary="One assessment")
def assess_get(
    trace_id: str, assessment_id: str, user: BearerKeyUser, db: Db, request: Request
) -> dict[str, Any]:
    _reads(request, user)
    ct, gt = tr.find(db, user, trace_id, "viewer")
    return {
        "assessment": tr.assessment_json(_assessment(db, ct, gt, assessment_id), ct.client_trace_id)
    }


@r3.patch("/traces/{trace_id}/assessments/{assessment_id}", summary="Change an assessment")
def assess_update(
    trace_id: str,
    assessment_id: str,
    user: BearerKeyUser,
    db: Db,
    request: Request,
    payload: Body_ = None,
) -> dict[str, Any]:
    _writes(request, user)
    ct, gt = tr.find(db, user, trace_id, "editor")
    a = _assessment(db, ct, gt, assessment_id)
    for k, v in tr.assessment_fields(payload or {}, partial=True).items():
        if k == "kind" and v != a.kind:
            a.value = None
        setattr(a, k, v)
    db.commit()
    db.refresh(a)
    return {"assessment": tr.assessment_json(a, ct.client_trace_id)}


@r3.delete("/traces/{trace_id}/assessments/{assessment_id}", summary="Remove an assessment")
def assess_delete(
    trace_id: str, assessment_id: str, user: BearerKeyUser, db: Db, request: Request
) -> dict[str, Any]:
    _writes(request, user)
    ct, gt = tr.find(db, user, trace_id, "editor")
    a = _assessment(db, ct, gt, assessment_id)
    db.execute(delete(GenaiCompatAssessment).where(GenaiCompatAssessment.id == a.id))
    db.commit()
    return {}


# ------------------------------------------------------------------ 2.0 (legacy)


@r2.post("/traces", summary="Start a trace (legacy)")
def start_v2(
    user: BearerKeyUser, db: Db, request: Request, payload: Body_ = None
) -> dict[str, Any]:
    _writes(request, user)
    b = _need(payload, "experiment_id")
    exp = tr.experiment_of(db, user, b["experiment_id"], "editor")
    tags = tr._clean_map(b.get("tags"), "tags")
    ct, _gt = tr.upsert(
        db,
        user,
        exp=exp,
        client_id=None,
        request_ms=tr.parse_time_ms(b.get("timestamp_ms")),
        execution_ms=None,
        state="IN_PROGRESS",
        metadata=tr._clean_map(b.get("request_metadata"), "request_metadata"),
        tags=tags,
        request_preview=None,
        response_preview=None,
    )
    return {"trace_info": tr.trace_info_v2(ct)}


@r2.patch("/traces/{trace_id}", summary="End a trace (legacy)")
def end_v2(
    trace_id: str, user: BearerKeyUser, db: Db, request: Request, payload: Body_ = None
) -> dict[str, Any]:
    _writes(request, user)
    b = payload or {}
    ct, _gt = tr.find(db, user, trace_id, "editor")
    exp = tr.experiment_of(db, user, ct.experiment_id, "editor")
    start = int(ct.request_ms)
    end = b.get("timestamp_ms")
    ct2, _ = tr.upsert(
        db,
        user,
        exp=exp,
        client_id=ct.client_trace_id,
        request_ms=start,
        execution_ms=max(0, int(end) - start) if end is not None else ct.execution_ms,
        state=str(b.get("status") or ct.state),
        metadata=tr._clean_map(b.get("request_metadata"), "request_metadata"),
        tags=tr._clean_map(b.get("tags"), "tags"),
        request_preview=ct.request_preview,
        response_preview=ct.response_preview,
    )
    return {"trace_info": tr.trace_info_v2(ct2)}


@r2.get("/traces/{trace_id}/info", summary="The info of one trace (legacy)")
def get_v2(trace_id: str, user: BearerKeyUser, db: Db, request: Request) -> dict[str, Any]:
    _reads(request, user)
    ct, _gt = tr.find(db, user, trace_id, "viewer")
    return {"trace_info": tr.trace_info_v2(ct)}


@r2.get("/traces", summary="Search traces (legacy)")
def search_v2(
    user: BearerKeyUser,
    db: Db,
    request: Request,
    experiment_ids: Annotated[list[str] | None, Query()] = None,
    filter_: Annotated[str | None, Query(alias="filter", max_length=4000)] = None,
    max_results: Annotated[int, Query()] = 100,
    order_by: Annotated[list[str] | None, Query()] = None,
    page_token: Annotated[str | None, Query(max_length=512)] = None,
) -> dict[str, Any]:
    _reads(request, user)
    return _search(
        db,
        user,
        experiment_ids or [],
        {
            "filter": filter_,
            "max_results": max_results,
            "order_by": order_by,
            "page_token": page_token,
        },
        v3=False,
    )


@r2.patch("/traces/{trace_id}/tags", summary="Set a tag of a trace (legacy)")
def tag_set_v2(
    trace_id: str, user: BearerKeyUser, db: Db, request: Request, payload: Body_ = None
) -> dict[str, Any]:
    return _tag_body(
        trace_id, user, db, request, {**dict(request.query_params), **(payload or {})}, False
    )


@r2.delete("/traces/{trace_id}/tags", summary="Remove a tag of a trace (legacy)")
def tag_delete_v2(
    trace_id: str,
    user: BearerKeyUser,
    db: Db,
    request: Request,
    key: Text = None,
    payload: Body_ = None,
) -> dict[str, Any]:
    return _tag_body(trace_id, user, db, request, {"key": key, **(payload or {})}, True)


@r2.post("/traces/delete-traces", summary="Delete traces (legacy)")
def delete_v2(
    user: BearerKeyUser, db: Db, request: Request, payload: Body_ = None
) -> dict[str, Any]:
    return _delete(db, user, request, payload or {})


# ------------------------------------------------------------------ trace data (artifact traces.json)


def store_trace_data(
    db: Session, user: Any, ct: GenaiCompatTrace, gt: GenaiTrace, body: bytes
) -> None:
    """Store the spans of an uploaded ``traces.json`` (masking, cost and previews apply)."""
    service.writer(user, db, gt.workspace_id)
    try:
        doc = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise ApiError(400, "genai_compat_invalid", "traces.json is not valid JSON") from exc
    spans = tr.spans_from_json(doc, gt.trace_id)
    if spans:
        ingest(db, gt.workspace_id, spans, source="sdk")
        db.refresh(gt)
        # the protocol's info (times, status, previews) stays what the client sent
        info_ct = db.get(GenaiCompatTrace, ct.id)
        if info_ct is not None and info_ct.execution_ms is not None:
            gt.duration_ms = float(info_ct.execution_ms)
            db.commit()


# ------------------------------------------------------------------ OTLP at the usual paths


@otlp.post("/traces", summary="Receive traces (OpenTelemetry OTLP/HTTP)", response_class=Response)
async def otlp_traces(
    request: Request,
    user: BearerKeyUser,
    db: Db,
    x_mlflow_experiment_id: Annotated[str | None, Header()] = None,
    x_workspace_id: Annotated[str | None, Header()] = None,
) -> Response:
    """Send OTLP/HTTP (JSON or protobuf, optionally gzip) with a ``track`` key. With the header
    ``x-mlflow-experiment-id`` the traces also appear in that experiment of the MLflow-protocol routes."""
    from pycaret_server.api.genai_traces import _JSON, _PROTO, _bad, _ingest_workspace

    _writes(request, user)
    service.require_enabled()
    s = get_settings()
    enforce_limit(request, "genai_ingest", user.id, s.genai_ingest_per_minute, 60)
    ctype = (request.headers.get("content-type") or "").split(";")[0].strip().lower()
    if ctype not in _JSON + _PROTO:
        raise ApiError(
            415, "genai_otlp_unsupported_media", "send application/json or application/x-protobuf"
        )
    body = await _read_body(request)
    try:
        spans = decode_json(body) if ctype in _JSON else decode_protobuf(body)
    except OtlpDecodeError as exc:
        raise _bad(str(exc)) from exc
    if len(spans) > s.genai_max_spans_per_request:
        raise ApiError(
            413,
            "genai_otlp_too_many_spans",
            "the trace export has too many spans, send smaller batches",
            max=s.genai_max_spans_per_request,
        )

    def work() -> Any:
        ws = _ingest_workspace(db, request, user, x_workspace_id)
        sdk = any((sp.resource or {}).get("telemetry.sdk.name") == "mymlflow" for sp in spans[:1])
        res = ingest(db, ws, spans, source="sdk" if sdk else "otlp")
        if x_mlflow_experiment_id and res.trace_pks:
            exp = tr.experiment_of(db, user, x_mlflow_experiment_id, "editor")
            tr.attach(db, user, exp, res.trace_pks)
        return res

    res = await run_in_threadpool(work)
    if ctype in _PROTO:
        return Response(
            encode_response(res.rejected, res.message()), media_type="application/x-protobuf"
        )
    payload: dict[str, Any] = {}
    if res.rejected:
        payload["partialSuccess"] = {
            "rejectedSpans": str(res.rejected),
            "errorMessage": res.message(),
        }
    return Response(json.dumps(payload), media_type="application/json")


@otlp.post("/metrics", summary="Accept OTLP metrics (not stored)", response_class=Response)
@otlp.post("/logs", summary="Accept OTLP logs (not stored)", response_class=Response)
async def otlp_ignored(request: Request, user: BearerKeyUser) -> Response:
    """A stock exporter sends metrics and logs to the same base URL; they are acknowledged and dropped."""
    _writes(request, user)
    async for _ in request.stream():
        pass
    ctype = (request.headers.get("content-type") or "").split(";")[0].strip().lower()
    if ctype in ("application/json",):
        return Response("{}", media_type="application/json")
    return Response(b"", media_type="application/x-protobuf", status_code=status.HTTP_200_OK)
