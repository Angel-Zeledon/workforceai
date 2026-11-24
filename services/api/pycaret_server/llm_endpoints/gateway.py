"""``/llm/v1``: the OpenAI-format gateway (chat completions, embeddings, models).

Auth is the usual one: an API key with the ``llm`` scope (a key bound to a
workspace uses that workspace) or a session (the playground; send the
workspace in ``X-Workspace-Id``). Order of a call: size and shape checks,
authorize and resolve the alias, rate limit, concurrency slot, budget
reservation, **close the request database session**, then talk to the provider
(fallback only before the first byte), then settle the reservation and write a
metadata-only usage row. Prompts and completions are never logged or stored.
"""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import AsyncIterator
from typing import Annotated, Any

import anyio
from fastapi import APIRouter, Depends, Header, Request, status
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse, StreamingResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server.auth import CurrentUser
from pycaret_server.config import get_settings
from pycaret_server.db import get_db
from pycaret_server.errors import ApiError
from pycaret_server.llm_endpoints import core, upstream
from pycaret_server.llm_endpoints.core import Attempt, Plan
from pycaret_server.llm_endpoints.models import LlmEndpoint
from pycaret_server.llm_endpoints.prices import micro_to_usd
from pycaret_server.llm_endpoints.upstream import UpstreamFailure, estimate_tokens
from pycaret_server.ratelimit import get_rate_limiter

router = APIRouter(prefix="/llm/v1", tags=["llm-gateway"])

_UNSUPPORTED = ("n",)


def _require_enabled() -> None:
    if not get_settings().llm_endpoints_enabled:
        raise ApiError(
            status.HTTP_404_NOT_FOUND,
            "llm_endpoints_disabled",
            "LLM endpoints are not enabled on this server",
        )


async def _read_json(request: Request) -> dict[str, Any]:
    limit = get_settings().llm_ep_max_request_bytes
    too_big = ApiError(
        status.HTTP_413_CONTENT_TOO_LARGE,
        "llm_request_too_large",
        "the request is too large",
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
    try:
        data = json.loads(b"".join(chunks))
    except ValueError:
        data = None
    if not isinstance(data, dict):
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "llm_invalid_request",
            "the request body must be a JSON object",
        )
    return data


def _check_shape(req: dict[str, Any], kind: str) -> str:
    model = req.get("model")
    if not isinstance(model, str) or not model.strip():
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "llm_invalid_request",
            "'model' (the endpoint name) is required",
        )
    if kind == "chat":
        msgs = req.get("messages")
        if not isinstance(msgs, list) or not msgs or len(msgs) > 2000:
            raise ApiError(
                status.HTTP_400_BAD_REQUEST,
                "llm_invalid_request",
                "'messages' must be a non-empty list",
            )
        if req.get("n") not in (None, 1):
            raise ApiError(
                status.HTTP_400_BAD_REQUEST,
                "llm_invalid_request",
                "only n=1 is supported",
            )
    elif req.get("input") in (None, "", []):
        raise ApiError(status.HTTP_400_BAD_REQUEST, "llm_invalid_request", "'input' is required")
    return model.strip()


def _hdr(plan: Plan, cost_micro: int | None = None) -> dict[str, str]:
    h = {"x-request-id": plan.request_id}
    if cost_micro is not None:
        h["x-mlflow-cost-usd"] = f"{micro_to_usd(cost_micro):.6f}"
    return h


async def _thread(fn: Any, *args: Any, **kwargs: Any) -> Any:
    return await run_in_threadpool(fn, *args, **kwargs)


async def _shielded(fn: Any, *args: Any, **kwargs: Any) -> Any:
    with anyio.CancelScope(shield=True):
        return await run_in_threadpool(fn, *args, **kwargs)


async def _admit(request: Request, plan: Plan) -> Any:
    """Rate limit, concurrency slot, budget reservation. Returns the release function."""
    if plan.rate_limit_per_min:
        retry = get_rate_limiter(request).hit(
            f"llm_ep:{plan.endpoint_id}", plan.rate_limit_per_min, 60
        )
        if retry:
            raise ApiError(
                status.HTTP_429_TOO_MANY_REQUESTS,
                "llm_rate_limited",
                "this endpoint is receiving too many calls, retry after the delay",
                headers={"Retry-After": str(retry), **_hdr(plan)},
            )
    release = core.acquire(plan.concurrency_keys)
    if release is None:
        raise ApiError(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "llm_too_many_concurrent",
            "too many calls in flight, retry shortly",
            headers={"Retry-After": "1", **_hdr(plan)},
        )
    try:
        ok = await _thread(core.reserve, plan)
        if not ok:
            state = await _thread(core.budget_state, plan)
            raise ApiError(
                status.HTTP_402_PAYMENT_REQUIRED,
                "llm_budget_exceeded",
                "the monthly budget of this endpoint is used up",
                headers=_hdr(plan),
                spent_usd=state["spent_usd"],
                budget_usd=state["budget_usd"],
            )
    except BaseException:
        release()
        raise
    return release


def _failure_error(plan: Plan, failures: list[UpstreamFailure]) -> ApiError:
    last = failures[-1]
    if all(f.reason == "timeout" for f in failures):
        return ApiError(
            status.HTTP_504_GATEWAY_TIMEOUT,
            "llm_upstream_timeout",
            "the provider did not answer in time",
            headers=_hdr(plan),
        )
    if not last.retryable:
        return ApiError(
            status.HTTP_400_BAD_REQUEST,
            "llm_upstream_rejected",
            "the provider rejected the request",
            headers=_hdr(plan),
            status=last.status,
            detail=last.message or "",
        )
    return ApiError(
        status.HTTP_502_BAD_GATEWAY,
        "llm_all_failed",
        "every provider of this endpoint failed",
        headers=_hdr(plan),
        attempts=len(failures),
        reason=last.reason,
    )


async def _fail(
    plan: Plan, failures: list[UpstreamFailure], started: float, attempt: Attempt | None
) -> ApiError:
    err = _failure_error(plan, failures)
    await _shielded(
        core.finalize,
        plan,
        status_="timeout" if err.status_code == 504 else "error",
        http_status=err.status_code,
        error_code=err.code,
        tokens_in=0,
        tokens_out=0,
        estimated=False,
        attempt=attempt,
        latency_ms=int((time.monotonic() - started) * 1000),
        fallback_used=len(failures) > 1,
    )
    return err


# ---------------------------------------------------------------- non-stream


async def _run_plain(plan: Plan, req: dict[str, Any], release: Any) -> JSONResponse:
    s = get_settings()
    started = time.monotonic()
    deadline = started + s.llm_ep_timeout_seconds
    client = upstream.make_client()
    failures: list[UpstreamFailure] = []
    attempt: Attempt | None = None
    try:
        for i, attempt in enumerate(plan.attempts):
            left = max(deadline - time.monotonic(), 1.0)
            try:
                if plan.kind == "chat":
                    res = await upstream.call_chat(
                        client, attempt.provider, attempt.model, plan.endpoint_name, req,
                        plan.cap, timeout=left,
                    )  # fmt: skip
                else:
                    res = await upstream.call_embeddings(
                        client, attempt.provider, attempt.model, plan.endpoint_name, req,
                        timeout=left,
                    )  # fmt: skip
            except UpstreamFailure as f:
                failures.append(f)
                if not f.retryable or time.monotonic() >= deadline:
                    break
                continue
            cost = await _shielded(
                core.finalize,
                plan,
                status_="ok",
                http_status=200,
                error_code=None,
                tokens_in=res.input_tokens,
                tokens_out=res.output_tokens,
                estimated=res.estimated,
                attempt=attempt,
                latency_ms=int((time.monotonic() - started) * 1000),
                fallback_used=i > 0,
            )
            return JSONResponse(res.body, headers=_hdr(plan, cost))
        raise await _fail(plan, failures, started, attempt)
    except asyncio.CancelledError:
        await _shielded(
            core.finalize, plan, status_="cancelled", http_status=499, error_code="cancelled",
            tokens_in=0, tokens_out=0, estimated=False, attempt=attempt,
            latency_ms=int((time.monotonic() - started) * 1000), fallback_used=len(failures) > 0,
        )  # fmt: skip
        raise
    finally:
        with anyio.CancelScope(shield=True):
            await client.aclose()
        release()


# -------------------------------------------------------------------- stream


def _sse(obj: dict[str, Any]) -> bytes:
    return b"data: " + json.dumps(obj, ensure_ascii=False).encode() + b"\n\n"


async def _stream_body(
    plan: Plan,
    stream: upstream.OpenStream,
    attempt: Attempt,
    fallback_used: bool,
    wants_usage: bool,
    started: float,
    client: Any,
    release: Any,
    req: dict[str, Any],
) -> AsyncIterator[bytes]:
    s = get_settings()
    deadline = started + s.llm_ep_max_stream_seconds
    usage: dict[str, Any] | None = None
    out_chars = 0
    state = "ok"
    http_status = 200
    code: str | None = None
    try:
        async for chunk in stream.chunks():
            if isinstance(chunk.get("usage"), dict):
                usage = chunk["usage"]
                tin, tout = (
                    int(usage.get("prompt_tokens") or 0),
                    int(usage.get("completion_tokens") or 0),
                )
                usage["cost_usd"] = micro_to_usd(plan.cost_for(attempt, tin, tout))
                if not chunk.get("choices"):
                    if wants_usage:
                        yield _sse(chunk)
                    continue
                if not wants_usage:
                    chunk.pop("usage", None)
            for c in chunk.get("choices") or []:
                piece = (c.get("delta") or {}).get("content")
                if isinstance(piece, str):
                    out_chars += len(piece)
            yield _sse(chunk)
            if time.monotonic() > deadline:
                raise UpstreamFailure("timeout")
    except UpstreamFailure as f:
        state, http_status = ("timeout", 504) if f.reason == "timeout" else ("error", 502)
        code = "llm_stream_failed"
        yield _sse(
            {
                "error": {
                    "message": "the provider stream failed",
                    "type": "upstream_error",
                    "code": code,
                }
            }
        )
    except (asyncio.CancelledError, GeneratorExit):
        state, http_status, code = "cancelled", 499, "cancelled"
        raise
    except Exception:  # noqa: BLE001 - never leak provider text
        state, http_status, code = "error", 502, "llm_stream_failed"
        yield _sse(
            {
                "error": {
                    "message": "the provider stream failed",
                    "type": "upstream_error",
                    "code": code,
                }
            }
        )
    finally:
        with anyio.CancelScope(shield=True):
            await stream.aclose()
            await client.aclose()
            estimated = usage is None
            if usage is not None:
                tin, tout = (
                    int(usage.get("prompt_tokens") or 0),
                    int(usage.get("completion_tokens") or 0),
                )
            else:
                tin, tout = (
                    upstream.estimate_input_tokens(req),
                    (estimate_tokens("x" * out_chars) if out_chars else 0),
                )
            await run_in_threadpool(
                core.finalize, plan, status_=state, http_status=http_status, error_code=code,
                tokens_in=tin, tokens_out=tout, estimated=estimated, attempt=attempt,
                latency_ms=int((time.monotonic() - started) * 1000), fallback_used=fallback_used,
            )  # fmt: skip
            release()
    if state == "ok":
        if usage is None and wants_usage:
            yield _sse(
                {
                    "object": "chat.completion.chunk",
                    "model": plan.endpoint_name,
                    "choices": [],
                    "usage": {
                        "prompt_tokens": tin,
                        "completion_tokens": tout,
                        "total_tokens": tin + tout,
                        "cost_usd": micro_to_usd(plan.cost_for(attempt, tin, tout)),
                    },
                }
            )
    yield b"data: [DONE]\n\n"


async def _run_stream(
    plan: Plan, req: dict[str, Any], release: Any, wants_usage: bool
) -> StreamingResponse:
    s = get_settings()
    started = time.monotonic()
    client = upstream.make_client()
    failures: list[UpstreamFailure] = []
    attempt: Attempt | None = None
    try:
        for i, attempt in enumerate(plan.attempts):
            try:
                stream = await upstream.open_stream(
                    client, attempt.provider, attempt.model, plan.endpoint_name, req, plan.cap,
                    first_byte_timeout=float(s.llm_ep_first_byte_seconds),
                )  # fmt: skip
            except UpstreamFailure as f:
                failures.append(f)
                if not f.retryable:
                    break
                continue
            body = _stream_body(
                plan, stream, attempt, i > 0, wants_usage, started, client, release, req
            )
            headers = {**_hdr(plan), "cache-control": "no-cache", "x-accel-buffering": "no"}
            return StreamingResponse(body, media_type="text/event-stream", headers=headers)
        raise await _fail(plan, failures, started, attempt)
    except BaseException:
        with anyio.CancelScope(shield=True):
            await client.aclose()
        release()
        raise


# -------------------------------------------------------------------- routes


async def _call(request: Request, user: Any, db: Session, workspace: str | None, kind: str) -> Any:
    _require_enabled()
    req = await _read_json(request)
    alias = _check_shape(req, kind)
    stream = kind == "chat" and bool(req.get("stream"))
    api_key_id = getattr(request.state, "api_key_id", None)
    plan = await _thread(
        core.prepare, db, user, api_key_id, workspace, alias, kind=kind, stream=stream, req=req
    )
    # Nothing below holds a database connection while the provider answers.
    db.close()
    release = await _admit(request, plan)
    if kind == "embeddings":
        return await _run_plain(plan, req, release)
    if stream:
        wants = bool((req.get("stream_options") or {}).get("include_usage"))
        return await _run_stream(plan, req, release, wants)
    return await _run_plain(plan, req, release)


@router.post("/chat/completions", summary="Chat completions (OpenAI format)")
async def chat_completions(
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    x_workspace_id: Annotated[str | None, Header()] = None,
) -> Any:
    """OpenAI-compatible chat completions through a workspace endpoint alias (``model``)."""
    return await _call(request, user, db, x_workspace_id, "chat")


@router.post("/embeddings", summary="Embeddings (OpenAI format)")
async def embeddings(
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    x_workspace_id: Annotated[str | None, Header()] = None,
) -> Any:
    """OpenAI-compatible embeddings; the alias must point at an OpenAI-compatible provider."""
    return await _call(request, user, db, x_workspace_id, "embeddings")


@router.get("/models", summary="List the workspace's endpoint aliases")
def list_models(
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    request: Request,
    x_workspace_id: Annotated[str | None, Header()] = None,
) -> dict[str, Any]:
    """The aliases callers may use as ``model`` (OpenAI ``/models`` shape)."""
    from pycaret_server.api.workspaces import _require_access
    from pycaret_server.db import ApiKey

    _require_enabled()
    key_id = getattr(request.state, "api_key_id", None)
    key = db.get(ApiKey, key_id) if key_id else None
    ws = key.workspace_id if key is not None and key.workspace_id else x_workspace_id
    if not ws:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "llm_workspace_required",
            "send the workspace id in the X-Workspace-Id header (or use a key bound to a workspace)",
        )
    _require_access(user, db, ws)
    rows = db.scalars(
        select(LlmEndpoint)
        .where(LlmEndpoint.workspace_id == ws, LlmEndpoint.enabled.is_(True))
        .order_by(LlmEndpoint.name)
    ).all()
    return {
        "object": "list",
        "data": [
            {
                "id": r.name,
                "object": "model",
                "created": int(r.created_at.timestamp()),
                "owned_by": "mlflow",
            }
            for r in rows
        ],
    }
