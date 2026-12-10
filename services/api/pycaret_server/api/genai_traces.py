"""LLM traces: OTLP receiver, explorer, feedback, judges on traces, export, test sets from traces.

  POST   /tracking/otlp/v1/traces                   OTLP/HTTP (JSON or protobuf, gzip): key scope track
  GET    /workspaces/{ws}/genai/config              caps, retention, traces today, OTLP path
  GET    /workspaces/{ws}/genai/traces              filters + search, paged
  GET    /workspaces/{ws}/genai/traces-stats        per day: traces, errors, latency, tokens, cost
  GET    /workspaces/{ws}/genai/traces-export       JSONL or CSV with feedback
  POST   /workspaces/{ws}/genai/traces-to-eval-set  rows of an LLM evaluation test set from traces
  GET    /genai/traces/{id}                         spans (tree + timeline) and feedback; DELETE same path
  POST   /genai/traces/{id}/feedback                thumbs / label / comment / corrected answer
  DELETE /genai/feedback/{id}
  POST   /workspaces/{ws}/genai/judge-jobs          LLM judge on selected traces; GET same path
  GET    /genai/judge-jobs/{id}                     POST /genai/judge-jobs/{id}/cancel

Viewers read; workspace writers send traces, give feedback and start judges. Traces hold the
inputs and outputs the sending app put in them (after the workspace's masking rules), visible to
every member of the workspace unless the app is mapped to a project: then only workspace admins
and that project's members see them (every route here, and the MCP tools that call them).
"""

from __future__ import annotations

import csv
import io
import json
import zlib
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header, Query, Request, status
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import Select, delete, exists, func, or_, select
from sqlalchemy.orm import Session

from pycaret_server.auth import CurrentUser
from pycaret_server.auth.deps import BearerKeyUser
from pycaret_server.config import get_settings
from pycaret_server.db import ApiKey, User, get_db
from pycaret_server.errors import ApiError
from pycaret_server.genai import judge_jobs, service
from pycaret_server.genai.ingest import KINDS, ingest
from pycaret_server.genai.models import (
    GenaiFeedback,
    GenaiJudgeJob,
    GenaiPrompt,
    GenaiPromptVersion,
    GenaiSpan,
    GenaiTrace,
)
from pycaret_server.genai.otlp import OtlpDecodeError, decode_json, decode_protobuf, encode_response
from pycaret_server.llm_endpoints.prices import micro_to_usd, usd_to_micro
from pycaret_server.ratelimit import enforce_limit

router = APIRouter(tags=["genai"])

_JSON = ("application/json",)
_PROTO = ("application/x-protobuf", "application/protobuf")


# ------------------------------------------------------------------ OTLP


def _bad(message: str) -> ApiError:
    return ApiError(
        status.HTTP_400_BAD_REQUEST, "genai_otlp_invalid", f"the trace export is not valid: {message}",
        reason=message[:80],
    )  # fmt: skip


async def _read_body(request: Request) -> bytes:
    limit = get_settings().genai_max_request_bytes
    too_big = ApiError(
        status.HTTP_413_CONTENT_TOO_LARGE,
        "genai_otlp_too_large",
        "the trace export is too large",
        max_bytes=limit,
    )
    length = request.headers.get("content-length")
    if length and length.isdigit() and int(length) > limit:
        raise too_big
    chunks: list[bytes] = []
    total = 0
    async for part in request.stream():
        total += len(part)
        if total > limit:
            raise too_big
        chunks.append(part)
    body = b"".join(chunks)
    enc = (request.headers.get("content-encoding") or "").strip().lower()
    if enc in ("gzip", "deflate"):
        d = zlib.decompressobj(zlib.MAX_WBITS | 32)
        try:
            out = d.decompress(body, limit + 1)
        except zlib.error as exc:
            raise _bad("bad_compression") from exc
        if len(out) > limit or d.unconsumed_tail:
            raise too_big
        body = out
    elif enc not in ("", "identity"):
        raise _bad("unsupported_encoding")
    return body


def _ingest_workspace(db: Session, request: Request, user: Any, header: str | None) -> str:
    key_id = getattr(request.state, "api_key_id", None)
    key = db.get(ApiKey, key_id) if key_id else None
    if key is not None and key.workspace_id:
        if header and header != key.workspace_id:
            raise ApiError(
                status.HTTP_403_FORBIDDEN,
                "genai_workspace_mismatch",
                "this API key belongs to a different workspace",
            )
        ws = key.workspace_id
    else:
        ws = header
    if not ws:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "genai_workspace_required",
            "send the workspace id in the X-Workspace-Id header (or use a key bound to a workspace)",
        )
    service.writer(user, db, ws)
    return ws


def _store(db: Session, request: Request, user: Any, header: str | None, spans: list[Any]) -> Any:
    ws = _ingest_workspace(db, request, user, header)
    sdk = any((sp.resource or {}).get("telemetry.sdk.name") == "mymlflow" for sp in spans[:1])
    return ingest(db, ws, spans, source="sdk" if sdk else "otlp")


@router.post(
    "/tracking/otlp/v1/traces",
    summary="Receive traces (OpenTelemetry OTLP/HTTP)",
    response_class=Response,
)
async def otlp_traces(
    request: Request,
    user: BearerKeyUser,
    db: Annotated[Session, Depends(get_db)],
    x_workspace_id: Annotated[str | None, Header()] = None,
) -> Response:
    """OTLP/HTTP trace receiver: set your exporter's endpoint to
    ``<server>/api/v1/tracking/otlp`` with the header ``X-API-Key`` (or
    ``Authorization: Bearer pck_...``) of a key with scope ``track``. Accepts
    ``application/json`` and ``application/x-protobuf``, optionally gzip. Spans refused by a
    cap (daily traces of the evaluation account, spans per trace) are reported as a partial
    success, so exporters do not retry them."""
    service.require_enabled()
    s = get_settings()
    enforce_limit(request, "genai_ingest", user.id, s.genai_ingest_per_minute, 60)
    ctype = (request.headers.get("content-type") or "").split(";")[0].strip().lower()
    if ctype not in _JSON + _PROTO:
        raise ApiError(
            status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            "genai_otlp_unsupported_media",
            "send application/json or application/x-protobuf",
        )
    body = await _read_body(request)
    try:
        spans = decode_json(body) if ctype in _JSON else decode_protobuf(body)
    except OtlpDecodeError as exc:
        raise _bad(str(exc)) from exc
    if len(spans) > s.genai_max_spans_per_request:
        raise ApiError(
            status.HTTP_413_CONTENT_TOO_LARGE,
            "genai_otlp_too_many_spans",
            "the trace export has too many spans, send smaller batches",
            max=s.genai_max_spans_per_request,
        )
    res = await run_in_threadpool(_store, db, request, user, x_workspace_id, spans)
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


# ---------------------------------------------------------------- helpers


def _trace(db: Session, trace_pk: str) -> GenaiTrace:
    t = db.get(GenaiTrace, trace_pk)
    if t is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "genai_trace_not_found", "trace not found")
    return t


def _trace_read(t: GenaiTrace, retention: int | None = None) -> dict[str, Any]:
    created = t.created_at if t.created_at.tzinfo else t.created_at.replace(tzinfo=UTC)
    return {
        "id": t.id,
        "trace_id": t.trace_id,
        "workspace_id": t.workspace_id,
        "name": t.name,
        "source": t.source,
        "service": t.service,
        "status": t.status,
        "started_at": t.started_at,
        "ended_at": t.ended_at,
        "duration_ms": t.duration_ms,
        "span_count": t.span_count,
        "error_count": t.error_count,
        "tokens_in": t.tokens_in,
        "tokens_out": t.tokens_out,
        "cost_usd": micro_to_usd(t.cost_micro),
        "input_preview": t.input_preview,
        "output_preview": t.output_preview,
        "session_id": t.session_id,
        "user_label": t.user_label,
        "tags": t.tags or {},
        "thumbs_up": t.thumbs_up,
        "thumbs_down": t.thumbs_down,
        "judge_score": t.judge_score,
        "project_id": t.project_id,
        # Retention is applied when maintenance runs, from the workspace's current setting.
        "expires_at": created + timedelta(days=retention) if retention else t.expires_at,
    }


def _feedback_read(f: GenaiFeedback, names: dict[str, str]) -> dict[str, Any]:
    return {
        "id": f.id,
        "trace_id": f.trace_pk,
        "span_id": f.span_id,
        "source": f.source,
        "thumb": f.thumb,
        "label": f.label,
        "comment": f.comment,
        "expected": f.expected,
        "score": f.score,
        "reason": f.reason,
        "judge_name": f.judge_name,
        "judge_job_id": f.judge_job_id,
        "online_rule_id": f.online_rule_id,
        "created_by": f.created_by,
        "created_by_name": names.get(f.created_by or ""),
        "created_at": f.created_at,
    }


def _names(db: Session, ids: set[str | None]) -> dict[str, str]:
    ids = {i for i in ids if i}
    if not ids:
        return {}
    return {
        u.id: u.display_name or u.email for u in db.scalars(select(User).where(User.id.in_(ids)))
    }


def _parse_day(v: str | None, end: bool = False) -> datetime | None:
    if not v:
        return None
    try:
        d = datetime.fromisoformat(v.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "genai_filter_invalid",
            "a filter value is not valid",
            field="from/to",
        ) from exc
    if d.tzinfo is None:
        d = d.replace(tzinfo=UTC)
    if end and len(v) <= 10:
        d += timedelta(days=1)
    return d


class Filters:
    """Query parameters shared by the list and the export."""

    def __init__(
        self,
        q: Annotated[
            str | None, Query(max_length=200, description="Search name, input, output, trace id.")
        ] = None,
        status_: Annotated[str | None, Query(alias="status", pattern="^(ok|error)$")] = None,
        source: Annotated[str | None, Query(pattern="^(otlp|sdk|platform|gateway)$")] = None,
        service_name: Annotated[str | None, Query(alias="service", max_length=120)] = None,
        kind: Annotated[
            str | None, Query(max_length=12, description="Has a span of this kind.")
        ] = None,
        prompt_id: Annotated[str | None, Query(max_length=36)] = None,
        prompt_version: Annotated[int | None, Query(ge=1)] = None,
        feedback: Annotated[str | None, Query(pattern="^(up|down|any|none|judged)$")] = None,
        session: Annotated[str | None, Query(max_length=120)] = None,
        date_from: Annotated[str | None, Query(alias="from", max_length=40)] = None,
        date_to: Annotated[str | None, Query(alias="to", max_length=40)] = None,
        min_ms: Annotated[float | None, Query(ge=0)] = None,
        project_id: Annotated[
            str | None, Query(max_length=36, description="Only traces restricted to this project.")
        ] = None,
    ) -> None:
        self.project_id = project_id
        self.q, self.status, self.source, self.service = q, status_, source, service_name
        self.kind, self.prompt_id, self.prompt_version = kind, prompt_id, prompt_version
        self.feedback, self.session, self.min_ms = feedback, session, min_ms
        self.date_from, self.date_to = _parse_day(date_from), _parse_day(date_to, end=True)
        if kind and kind not in KINDS:
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "genai_filter_invalid",
                "a filter value is not valid",
                field="kind",
            )

    def apply(self, stmt: Select[Any], db: Session, user: Any, workspace_id: str) -> Select[Any]:
        stmt = service.scoped(stmt.where(GenaiTrace.workspace_id == workspace_id), db, user, workspace_id)
        if self.project_id:
            stmt = stmt.where(GenaiTrace.project_id == self.project_id)
        if self.q and self.q.strip():
            needle = f"%{self.q.strip().lower()}%"
            stmt = stmt.where(
                or_(
                    func.lower(GenaiTrace.name).like(needle),
                    func.lower(GenaiTrace.input_preview).like(needle),
                    func.lower(GenaiTrace.output_preview).like(needle),
                    GenaiTrace.trace_id == self.q.strip().lower(),
                    func.lower(GenaiTrace.session_id).like(needle),
                    func.lower(GenaiTrace.user_label).like(needle),
                )
            )
        if self.status:
            stmt = stmt.where(GenaiTrace.status == self.status)
        if self.source:
            stmt = stmt.where(GenaiTrace.source == self.source)
        if self.service:
            stmt = stmt.where(GenaiTrace.service == self.service)
        if self.session:
            stmt = stmt.where(GenaiTrace.session_id == self.session)
        if self.min_ms is not None:
            stmt = stmt.where(GenaiTrace.duration_ms >= self.min_ms)
        if self.date_from is not None:
            stmt = stmt.where(GenaiTrace.started_at >= self.date_from)
        if self.date_to is not None:
            stmt = stmt.where(GenaiTrace.started_at < self.date_to)
        if self.kind:
            stmt = stmt.where(
                exists().where(GenaiSpan.trace_pk == GenaiTrace.id, GenaiSpan.kind == self.kind)
            )
        if self.prompt_id:
            sub = (
                select(GenaiSpan.id)
                .join(GenaiPromptVersion, GenaiPromptVersion.id == GenaiSpan.prompt_version_id)
                .where(
                    GenaiSpan.trace_pk == GenaiTrace.id,
                    GenaiPromptVersion.prompt_id == self.prompt_id,
                )
            )
            if self.prompt_version:
                sub = sub.where(GenaiPromptVersion.version == self.prompt_version)
            stmt = stmt.where(sub.exists())
        if self.feedback == "up":
            stmt = stmt.where(GenaiTrace.thumbs_up > 0)
        elif self.feedback == "down":
            stmt = stmt.where(GenaiTrace.thumbs_down > 0)
        elif self.feedback == "any":
            stmt = stmt.where(
                exists().where(
                    GenaiFeedback.trace_pk == GenaiTrace.id, GenaiFeedback.source == "human"
                )
            )
        elif self.feedback == "none":
            stmt = stmt.where(
                ~exists().where(
                    GenaiFeedback.trace_pk == GenaiTrace.id, GenaiFeedback.source == "human"
                )
            )
        elif self.feedback == "judged":
            stmt = stmt.where(GenaiTrace.judge_score.is_not(None))
        return stmt


def _own_traces(db: Session, user: Any, workspace_id: str, ids: list[str]) -> list[GenaiTrace]:
    stmt = select(GenaiTrace).where(GenaiTrace.workspace_id == workspace_id, GenaiTrace.id.in_(ids))
    rows = list(db.scalars(service.scoped(stmt, db, user, workspace_id)))
    if len(rows) != len(set(ids)):
        raise ApiError(status.HTTP_404_NOT_FOUND, "genai_trace_not_found", "trace not found")
    order = {i: n for n, i in enumerate(ids)}
    return sorted(rows, key=lambda t: order[t.id])


# ------------------------------------------------------------------ routes


@router.get("/workspaces/{workspace_id}/genai/config", summary="Prompts and traces: caps and usage")
def genai_config(
    workspace_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> dict[str, Any]:
    """Caps that apply to this workspace, traces stored today, retention and the OTLP path."""
    service.reader(user, db, workspace_id)
    return service.config(db, workspace_id)


@router.get("/workspaces/{workspace_id}/genai/traces", summary="List and search traces")
def list_traces(
    workspace_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    filters: Annotated[Filters, Depends()],
    offset: Annotated[int, Query(ge=0, le=100_000)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> dict[str, Any]:
    """Newest first. Filters combine (AND)."""
    service.reader(user, db, workspace_id)
    base = filters.apply(select(GenaiTrace), db, user, workspace_id)
    total = int(db.scalar(select(func.count()).select_from(base.subquery())) or 0)
    rows = db.scalars(base.order_by(GenaiTrace.started_at.desc()).offset(offset).limit(limit))
    days = service.retention_days(db, workspace_id)
    return {
        "items": [_trace_read(t, days) for t in rows],
        "total": total,
        "offset": offset,
        "limit": limit,
    }


@router.get("/workspaces/{workspace_id}/genai/traces-stats", summary="Trace totals per day")
def trace_stats(
    workspace_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    days: Annotated[int, Query(ge=1, le=90)] = 7,
) -> dict[str, Any]:
    """Per UTC day: traces, errors, median and 95th percentile latency, tokens, cost, thumbs."""
    service.reader(user, db, workspace_id)
    since = service.day_start() - timedelta(days=days - 1)
    stmt = select(
        GenaiTrace.started_at, GenaiTrace.status, GenaiTrace.duration_ms, GenaiTrace.tokens_in,
        GenaiTrace.tokens_out, GenaiTrace.cost_micro, GenaiTrace.thumbs_up, GenaiTrace.thumbs_down,
    ).where(GenaiTrace.workspace_id == workspace_id, GenaiTrace.started_at >= since)  # fmt: skip
    rows = db.execute(service.scoped(stmt, db, user, workspace_id).limit(200_000)).all()
    by_day: dict[str, list[Any]] = {}
    for r in rows:
        started = r[0] if r[0].tzinfo else r[0].replace(tzinfo=UTC)
        by_day.setdefault(started.strftime("%Y-%m-%d"), []).append(r)

    def pct(vals: list[float], q: float) -> float | None:
        if not vals:
            return None
        s = sorted(vals)
        return round(s[min(len(s) - 1, max(0, round(q * (len(s) - 1))))], 1)

    out = []
    for i in range(days):
        day = (since + timedelta(days=i)).strftime("%Y-%m-%d")
        items = by_day.get(day, [])
        lat = [float(r[2]) for r in items]
        out.append(
            {
                "day": day,
                "traces": len(items),
                "errors": sum(1 for r in items if r[1] == "error"),
                "p50_ms": pct(lat, 0.5),
                "p95_ms": pct(lat, 0.95),
                "tokens_in": sum(int(r[3]) for r in items),
                "tokens_out": sum(int(r[4]) for r in items),
                "cost_usd": micro_to_usd(sum(int(r[5]) for r in items)),
                "thumbs_up": sum(int(r[6]) for r in items),
                "thumbs_down": sum(int(r[7]) for r in items),
            }
        )
    return {"days": out}


@router.get("/genai/traces/{trace_pk}", summary="One trace with its spans and feedback")
def get_trace(
    trace_pk: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> dict[str, Any]:
    """Spans ordered by start, with parent ids (tree) and offsets from the trace start (timeline)."""
    service.require_enabled()
    t = _trace(db, trace_pk)
    service.reader(user, db, t.workspace_id)
    service.require_visible(db, user, t)
    spans = list(
        db.scalars(
            select(GenaiSpan)
            .where(GenaiSpan.trace_pk == t.id)
            .order_by(GenaiSpan.start_ns, GenaiSpan.span_id)
        )
    )
    t0 = spans[0].start_ns if spans else 0
    vids = {s.prompt_version_id for s in spans if s.prompt_version_id}
    refs: dict[str, dict[str, Any]] = {}
    if vids:
        for vid, pid, pname, number in db.execute(
            select(
                GenaiPromptVersion.id, GenaiPrompt.id, GenaiPrompt.name, GenaiPromptVersion.version
            )
            .join(GenaiPrompt, GenaiPrompt.id == GenaiPromptVersion.prompt_id)
            .where(GenaiPromptVersion.id.in_(vids))
        ).all():
            refs[vid] = {"prompt_id": pid, "name": pname, "version": number}
    feedback = list(
        db.scalars(
            select(GenaiFeedback)
            .where(GenaiFeedback.trace_pk == t.id)
            .order_by(GenaiFeedback.created_at.desc())
        )
    )
    names = _names(db, {f.created_by for f in feedback})
    out = _trace_read(t, service.retention_days(db, t.workspace_id))
    out["spans"] = [
        {
            "span_id": s.span_id,
            "parent_span_id": s.parent_span_id,
            "name": s.name,
            "kind": s.kind,
            "status": s.status,
            "status_message": s.status_message,
            "offset_ms": round((s.start_ns - t0) / 1e6, 3),
            "duration_ms": round(max(0, s.end_ns - s.start_ns) / 1e6, 3),
            "model": s.model,
            "tokens_in": s.tokens_in,
            "tokens_out": s.tokens_out,
            "cost_usd": micro_to_usd(s.cost_micro),
            "input": s.input,
            "output": s.output,
            "attributes": s.attributes or {},
            "events": s.events or [],
            "prompt": refs.get(s.prompt_version_id or ""),
        }
        for s in spans
    ]
    out["feedback"] = [_feedback_read(f, names) for f in feedback]
    return out


@router.delete(
    "/genai/traces/{trace_pk}", status_code=status.HTTP_204_NO_CONTENT, summary="Delete a trace"
)
def delete_trace(trace_pk: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]) -> None:
    service.require_enabled()
    t = _trace(db, trace_pk)
    service.writer(user, db, t.workspace_id)
    service.require_visible(db, user, t)
    db.execute(delete(GenaiSpan).where(GenaiSpan.trace_pk == t.id))
    db.execute(delete(GenaiFeedback).where(GenaiFeedback.trace_pk == t.id))
    db.delete(t)
    db.commit()


# ----------------------------------------------------------------- feedback


class FeedbackIn(BaseModel):
    thumb: int | None = Field(default=None, description="1 (good) or -1 (bad).")
    label: str | None = Field(default=None, max_length=60)
    comment: str | None = Field(default=None, max_length=2000)
    expected: str | None = Field(
        default=None,
        max_length=20_000,
        description="The answer it should have given (used in test sets).",
    )
    span_id: str | None = Field(default=None, max_length=16)


def _refresh_thumbs(db: Session, t: GenaiTrace) -> None:
    rows = db.execute(
        select(GenaiFeedback.thumb, func.count())
        .where(
            GenaiFeedback.trace_pk == t.id,
            GenaiFeedback.source == "human",
            GenaiFeedback.thumb.is_not(None),
        )
        .group_by(GenaiFeedback.thumb)
    ).all()
    counts = {int(k): int(n) for k, n in rows}
    t.thumbs_up, t.thumbs_down = counts.get(1, 0), counts.get(-1, 0)


@router.post(
    "/genai/traces/{trace_pk}/feedback",
    status_code=status.HTTP_201_CREATED,
    summary="Give feedback on a trace",
)
def add_feedback(
    trace_pk: str,
    payload: FeedbackIn,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Thumbs up / down, a label, a comment and/or the answer it should have given. A new thumb
    from the same person replaces their earlier thumb on that trace."""
    service.require_enabled()
    t = _trace(db, trace_pk)
    service.writer(user, db, t.workspace_id)
    service.require_visible(db, user, t)
    label = (payload.label or "").strip() or None
    comment = (payload.comment or "").strip() or None
    expected = (payload.expected or "").strip() or None
    if payload.thumb not in (None, 1, -1) or not (payload.thumb or label or comment or expected):
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "genai_feedback_invalid",
            "give a thumb (1 or -1), a label, a comment or the expected answer",
        )
    span_id = (payload.span_id or "").strip().lower() or None
    if span_id and not db.scalar(
        select(GenaiSpan.id).where(GenaiSpan.trace_pk == t.id, GenaiSpan.span_id == span_id)
    ):
        raise ApiError(
            status.HTTP_404_NOT_FOUND, "genai_span_not_found", "this trace has no such span"
        )
    if payload.thumb is not None:
        for old in db.scalars(
            select(GenaiFeedback).where(
                GenaiFeedback.trace_pk == t.id,
                GenaiFeedback.source == "human",
                GenaiFeedback.created_by == user.id,
                GenaiFeedback.thumb.is_not(None),
            )
        ):
            if old.label or old.comment or old.expected:
                old.thumb = None
            else:
                db.delete(old)
    f = GenaiFeedback(
        trace_pk=t.id,
        workspace_id=t.workspace_id,
        span_id=span_id,
        source="human",
        thumb=payload.thumb,
        label=label,
        comment=comment,
        expected=expected,
        created_by=user.id,
        created_at=datetime.now(UTC),
    )
    db.add(f)
    db.flush()
    _refresh_thumbs(db, t)
    db.commit()
    return _feedback_read(f, _names(db, {user.id}))


@router.delete(
    "/genai/feedback/{feedback_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a feedback entry",
)
def delete_feedback(
    feedback_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> None:
    """Your own feedback, or any feedback / verdict when you are a workspace admin."""
    from pycaret_server.api.workspaces import ADMIN_ROLES

    service.require_enabled()
    f = db.get(GenaiFeedback, feedback_id)
    if f is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "genai_feedback_not_found", "feedback not found")
    from pycaret_server.api.project_access import require_workspace_writer

    member = require_workspace_writer(user, db, f.workspace_id)
    service.block_demo(user)
    is_admin = member is None or member.role in ADMIN_ROLES
    if f.created_by != user.id and not is_admin:
        raise ApiError(
            status.HTTP_403_FORBIDDEN,
            "genai_feedback_not_yours",
            "only the author or a workspace admin can delete this feedback",
        )
    t = db.get(GenaiTrace, f.trace_pk)
    db.delete(f)
    db.flush()
    if t is not None:
        _refresh_thumbs(db, t)
        judge_jobs.refresh_judge_score(db, t)
    db.commit()


# ------------------------------------------------------------------ export


def _export_rows(db: Session, traces: list[GenaiTrace]) -> list[dict[str, Any]]:
    ids = [t.id for t in traces]
    fb: dict[str, list[GenaiFeedback]] = {}
    for f in db.scalars(select(GenaiFeedback).where(GenaiFeedback.trace_pk.in_(ids))):
        fb.setdefault(f.trace_pk, []).append(f)
    out = []
    for t in traces:
        inp, outp = judge_jobs.trace_io(db, t)
        items = sorted(fb.get(t.id, []), key=lambda f: f.created_at)
        human = [f for f in items if f.source == "human"]
        expected = next((f.expected for f in reversed(human) if f.expected), None)
        out.append(
            {
                "trace_id": t.trace_id,
                "name": t.name,
                "started_at": t.started_at.isoformat(),
                "status": t.status,
                "duration_ms": t.duration_ms,
                "tokens_in": t.tokens_in,
                "tokens_out": t.tokens_out,
                "cost_usd": micro_to_usd(t.cost_micro),
                "service": t.service,
                "session_id": t.session_id,
                "input": inp,
                "output": outp,
                "expected": expected,
                "thumbs_up": t.thumbs_up,
                "thumbs_down": t.thumbs_down,
                "labels": [f.label for f in human if f.label],
                "comments": [f.comment for f in human if f.comment],
                "judge_score": t.judge_score,
            }
        )
    return out


@router.get(
    "/workspaces/{workspace_id}/genai/traces-export", summary="Download traces with feedback"
)
def export_traces(
    workspace_id: str,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    filters: Annotated[Filters, Depends()],
    fmt: Annotated[str, Query(alias="format", pattern="^(jsonl|csv)$")] = "jsonl",
) -> Response:
    """One row per trace (newest first, at most ``genai_export_max_rows``): input, output, the
    corrected answer from feedback, thumbs, labels, comments and judge score. Ready to use as an
    evaluation dataset."""
    service.reader(user, db, workspace_id)
    s = get_settings()
    enforce_limit(request, "genai_export", user.id, s.genai_export_per_minute, 60)
    traces = list(
        db.scalars(
            filters.apply(select(GenaiTrace), db, user, workspace_id)
            .order_by(GenaiTrace.started_at.desc())
            .limit(s.genai_export_max_rows)
        )
    )
    rows = _export_rows(db, traces)
    stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M")
    if fmt == "csv":
        buf = io.StringIO()
        cols = list(rows[0].keys()) if rows else ["trace_id", "input", "output", "expected"]
        w = csv.DictWriter(buf, fieldnames=cols)
        w.writeheader()
        for r in rows:
            w.writerow({k: (" | ".join(v) if isinstance(v, list) else v) for k, v in r.items()})
        return Response(
            buf.getvalue(),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="traces-{stamp}.csv"'},
        )
    body = "".join(json.dumps(r, ensure_ascii=False, default=str) + "\n" for r in rows)
    return Response(
        body,
        media_type="application/x-ndjson",
        headers={"Content-Disposition": f'attachment; filename="traces-{stamp}.jsonl"'},
    )


# ----------------------------------------------------- test sets from traces


class ToEvalSetIn(BaseModel):
    trace_ids: list[str] = Field(min_length=1, max_length=500)
    set_id: str | None = Field(default=None, max_length=36, description="Append to this test set.")
    name: str | None = Field(
        default=None, min_length=1, max_length=80, description="Or create one."
    )
    expected: str = Field(
        default="feedback",
        pattern="^(feedback|output|none)$",
        description="feedback: the corrected answer people gave; output: the answer the trace gave.",
    )


@router.post(
    "/workspaces/{workspace_id}/genai/traces-to-eval-set",
    summary="Add traces to an LLM evaluation test set",
)
def traces_to_eval_set(
    workspace_id: str,
    payload: ToEvalSetIn,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Each trace's input becomes a row; its expected answer is the corrected answer from
    feedback, the trace's own output, or empty. Traces without an input are skipped."""
    from pycaret_server.llm_eval import service as eval_service
    from pycaret_server.llm_eval.models import LlmEvalRow, LlmEvalSet

    service.writer(user, db, workspace_id)
    eval_service.require_enabled()
    if bool(payload.set_id) == bool(payload.name):
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "genai_eval_set_target",
            "give either an existing test set or a name for a new one",
        )
    traces = _own_traces(db, user, workspace_id, payload.trace_ids)
    caps = eval_service.limits(db, workspace_id)
    if payload.set_id:
        target = db.get(LlmEvalSet, payload.set_id)
        if target is None or target.workspace_id != workspace_id:
            raise ApiError(
                status.HTTP_404_NOT_FOUND, "llm_eval_set_not_found", "test set not found"
            )
    else:
        name = (payload.name or "").strip()
        if db.scalar(
            select(LlmEvalSet.id).where(
                LlmEvalSet.workspace_id == workspace_id, LlmEvalSet.name == name
            )
        ):
            raise ApiError(
                status.HTTP_409_CONFLICT,
                "llm_eval_set_name_taken",
                "a test set with that name already exists",
            )
        n = db.scalar(
            select(func.count())
            .select_from(LlmEvalSet)
            .where(LlmEvalSet.workspace_id == workspace_id)
        )
        if int(n or 0) >= caps["max_sets"]:
            raise ApiError(
                status.HTTP_409_CONFLICT,
                "llm_eval_too_many_sets",
                "this workspace has reached the maximum number of test sets",
                max=caps["max_sets"],
            )
        target = LlmEvalSet(
            workspace_id=workspace_id,
            name=name,
            description="From traces",
            row_count=0,
            created_by=user.id,
        )
        db.add(target)
        db.flush()
    rows: list[dict[str, Any]] = []
    skipped = 0
    for t in traces:
        inp, out = judge_jobs.trace_io(db, t)
        inp = (inp or "").strip()
        if not inp or len(inp) > caps["max_input_chars"]:
            skipped += 1
            continue
        exp = None
        if payload.expected == "feedback":
            exp = judge_jobs.corrected_answer(db, t.id)
        elif payload.expected == "output":
            exp = out
        exp = (exp or "").strip()[: caps["max_expected_chars"]] or None
        rows.append({"input": inp, "expected": exp})
    if target.row_count + len(rows) > caps["max_rows"]:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "llm_eval_too_many_rows",
            f"a test set holds at most {caps['max_rows']} rows",
            max=caps["max_rows"],
        )
    start = target.row_count
    db.add_all(
        LlmEvalRow(set_id=target.id, position=start + i, input=r["input"], expected=r["expected"])
        for i, r in enumerate(rows)
    )
    target.row_count = start + len(rows)
    target.updated_at = datetime.now(UTC)
    db.commit()
    return {"set_id": target.id, "set_name": target.name, "added": len(rows), "skipped": skipped}


# -------------------------------------------------------------- judge jobs


class JudgeJobIn(BaseModel):
    trace_ids: list[str] = Field(min_length=1, max_length=500)
    endpoint: str = Field(
        min_length=1, max_length=64, description="LLM endpoint alias that judges."
    )
    rubric: str = Field(min_length=1, max_length=2000)
    name: str | None = Field(default=None, max_length=60, description="Shown next to each verdict.")
    pass_score: float = Field(default=0.7, ge=0, le=1)
    budget_usd: float | None = Field(default=None, gt=0, le=1_000_000)


def _job_read(j: GenaiJudgeJob) -> dict[str, Any]:
    cfg = j.config or {}
    return {
        "id": j.id,
        "workspace_id": j.workspace_id,
        "status": j.status,
        "name": cfg.get("name"),
        "endpoint": cfg.get("endpoint"),
        "rubric": cfg.get("rubric"),
        "pass_score": cfg.get("pass_score"),
        "total": j.total,
        "done": j.done,
        "failed": j.failed,
        "budget_usd": micro_to_usd(j.budget_micro),
        "spent_usd": micro_to_usd(j.spent_micro),
        "error_code": j.error_code,
        "created_at": j.created_at,
        "started_at": j.started_at,
        "finished_at": j.finished_at,
    }


@router.post(
    "/workspaces/{workspace_id}/genai/judge-jobs",
    status_code=status.HTTP_202_ACCEPTED,
    summary="Score traces with an LLM judge",
)
def start_judge_job(
    workspace_id: str,
    payload: JudgeJobIn,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """An LLM endpoint grades each trace's answer against your rubric (0 to 1 with a reason).
    Calls go through the endpoint (its budget and limits apply) and stop at ``budget_usd``.
    Verdicts are advisory: they are stored as feedback and change nothing else."""
    from pycaret_server.llm_eval.service import enabled_endpoint

    service.writer(user, db, workspace_id)
    s = get_settings()
    if not s.llm_endpoints_enabled:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "genai_judge_unavailable",
            "judges need LLM endpoints, which are not enabled on this server",
        )
    enforce_limit(request, "genai_judge", user.id, s.genai_judge_start_per_minute, 60)
    if len(set(payload.trace_ids)) > s.genai_judge_max_traces:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "genai_judge_too_many_traces",
            f"a judge run scores at most {s.genai_judge_max_traces} traces",
            max=s.genai_judge_max_traces,
        )
    ids = list(dict.fromkeys(payload.trace_ids))
    _own_traces(db, user, workspace_id, ids)
    enabled_endpoint(db, workspace_id, payload.endpoint)
    budget = (
        payload.budget_usd if payload.budget_usd is not None else s.genai_judge_default_budget_usd
    )
    if budget > s.genai_judge_max_budget_usd:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "genai_judge_budget_invalid",
            f"the judge budget must be between 0 and {s.genai_judge_max_budget_usd} USD",
            max_usd=s.genai_judge_max_budget_usd,
        )
    if judge_jobs.active_jobs(db, workspace_id) >= s.genai_judge_max_active:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "genai_judge_active",
            "a judge run is already in progress in this workspace, wait for it to finish",
        )
    job = GenaiJudgeJob(
        workspace_id=workspace_id,
        status="queued",
        config={
            "endpoint": payload.endpoint,
            "rubric": payload.rubric.strip(),
            "name": (payload.name or "").strip() or "judge",
            "pass_score": payload.pass_score,
        },
        trace_ids=ids,
        total=len(ids),
        budget_micro=usd_to_micro(budget),
        created_by=user.id,
    )
    db.add(job)
    db.commit()
    judge_jobs.submit(request.app, job.id)
    return _job_read(job)


@router.get("/workspaces/{workspace_id}/genai/judge-jobs", summary="List judge runs")
def list_judge_jobs(
    workspace_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> list[dict[str, Any]]:
    service.reader(user, db, workspace_id)
    rows = db.scalars(
        select(GenaiJudgeJob)
        .where(GenaiJudgeJob.workspace_id == workspace_id)
        .order_by(GenaiJudgeJob.created_at.desc())
        .limit(limit)
    )
    return [_job_read(j) for j in rows]


def _job(db: Session, job_id: str) -> GenaiJudgeJob:
    j = db.get(GenaiJudgeJob, job_id)
    if j is None:
        raise ApiError(
            status.HTTP_404_NOT_FOUND, "genai_judge_job_not_found", "judge run not found"
        )
    return j


@router.get("/genai/judge-jobs/{job_id}", summary="One judge run")
def get_judge_job(
    job_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> dict[str, Any]:
    service.require_enabled()
    j = _job(db, job_id)
    service.reader(user, db, j.workspace_id)
    return _job_read(j)


@router.post("/genai/judge-jobs/{job_id}/cancel", summary="Stop a judge run")
def cancel_judge_job(
    job_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> dict[str, Any]:
    service.require_enabled()
    j = _job(db, job_id)
    service.writer(user, db, j.workspace_id)
    if j.status in judge_jobs.ACTIVE:
        j.status = "cancelled"
        j.finished_at = datetime.now(UTC)
        db.commit()
    return _job_read(j)
