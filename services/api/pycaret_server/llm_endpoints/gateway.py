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
import logging
import re
import time
from collections.abc import AsyncIterator
from typing import Annotated, Any

import anyio
from fastapi import APIRouter, Depends, Header, Request, status
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.orm import Session
from starlette.background import BackgroundTask

from pycaret_server.auth import CurrentUser
from pycaret_server.config import get_settings
from pycaret_server.db import get_db
from pycaret_server.errors import ApiError
from pycaret_server.llm_endpoints import core, optimizer, upstream
from pycaret_server.llm_endpoints.core import Attempt, Plan
from pycaret_server.llm_endpoints.models import LlmEndpoint
from pycaret_server.llm_endpoints.prices import micro_to_usd
from pycaret_server.llm_endpoints.upstream import UpstreamFailure, estimate_tokens
from pycaret_server.ratelimit import client_ip, get_rate_limiter
from pycaret_server.safe_json import SafeJSONResponse

router = APIRouter(prefix="/llm/v1", tags=["llm-gateway"])
_log = logging.getLogger(__name__)

#: Seconds past the stream cap after which a stream nobody finished is closed anyway.
WATCHDOG_GRACE = 30.0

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
    except (ValueError, RecursionError):  # RecursionError: a body of nested brackets
        data = None
    if not isinstance(data, dict):
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "llm_invalid_request",
            "the request body must be a JSON object",
        )
    return data


_TRACEPARENT = re.compile(r"^[0-9a-f]{2}-([0-9a-f]{32})-([0-9a-f]{16})-[0-9a-f]{2}$")


def parse_traceparent(value: str | None) -> tuple[str, str] | None:
    """``(trace_id, parent_span_id)`` of a W3C ``traceparent`` header, or ``None``."""
    m = _TRACEPARENT.match((value or "").strip().lower())
    if m is None or set(m.group(1)) == {"0"} or set(m.group(2)) == {"0"}:
        return None
    return m.group(1), m.group(2)


def _invalid(message: str) -> ApiError:
    return ApiError(status.HTTP_400_BAD_REQUEST, "llm_invalid_request", message)


def _check_chat_shape(req: dict[str, Any]) -> None:
    """Types of the fields the gateway reads or translates (a wrong one is a 400, not a 500)."""
    msgs = req.get("messages")
    if not isinstance(msgs, list) or not msgs or len(msgs) > 2000:
        raise _invalid("'messages' must be a non-empty list")
    for m in msgs:
        if not isinstance(m, dict) or not isinstance(m.get("role"), str):
            raise _invalid("every message must be an object with a 'role'")
        calls = m.get("tool_calls")
        if calls is not None and (
            not isinstance(calls, list) or not all(isinstance(c, dict) for c in calls)
        ):
            raise _invalid("'tool_calls' must be a list of objects")
    tools = req.get("tools")
    if tools is not None and (
        not isinstance(tools, list) or not all(isinstance(t, dict) for t in tools)
    ):
        raise _invalid("'tools' must be a list of objects")
    for name, kinds in (
        ("tool_choice", (str, dict)),
        ("response_format", (dict,)),
        ("stop", (str, list)),
        ("stream_options", (dict,)),
    ):
        v = req.get(name)
        if v is not None and not isinstance(v, kinds):
            raise _invalid(f"'{name}' has the wrong type")
    if req.get("n") not in (None, 1):
        raise _invalid("only n=1 is supported")


def _check_shape(req: dict[str, Any], kind: str) -> str:
    model = req.get("model")
    if not isinstance(model, str) or not model.strip():
        raise _invalid("'model' (the endpoint name) is required")
    if kind == "chat":
        _check_chat_shape(req)
    elif req.get("input") in (None, "", []):
        raise _invalid("'input' is required")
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


async def _release(release: Any) -> None:
    """Give a slot back; a shared (Redis) slot is released from a worker thread."""
    if getattr(release, "blocking", False):
        await _shielded(release)
    else:
        release()


class Settlement:
    """Writes the usage row and frees the reservation exactly once, whatever happens.

    ``finalize`` can fail (database down, pool timeout): that is logged and never
    skips the slot release. A reservation left behind is repaired by the
    maintenance sweep (``core.sweep_stale_reservations``).
    """

    def __init__(self, plan: Plan, started: float) -> None:
        self.plan = plan
        self.started = started
        self.done = False

    async def __call__(
        self,
        *,
        status_: str,
        http_status: int,
        error_code: str | None,
        tokens_in: int = 0,
        tokens_out: int = 0,
        estimated: bool = False,
        attempt: Attempt | None = None,
        fallback_used: bool = False,
        quality: dict[str, Any] | None = None,
    ) -> int:
        if self.done:
            return 0
        self.done = True
        try:
            return await _shielded(
                core.finalize, self.plan, status_=status_, http_status=http_status,
                error_code=error_code, tokens_in=tokens_in, tokens_out=tokens_out,
                estimated=estimated, attempt=attempt, fallback_used=fallback_used,
                latency_ms=int((time.monotonic() - self.started) * 1000),
                quality=quality,
            )  # fmt: skip
        except Exception:  # noqa: BLE001 - never let accounting skip the release
            _log.exception("llm usage settlement failed (request %s)", self.plan.request_id)
            return 0


async def _admit(request: Request, plan: Plan) -> Any:
    """Rate limit, concurrency slot, budget reservation. Returns the release function."""
    if plan.rate_limit_per_min:
        # The limiter is synchronous (Redis when configured): never on the event loop.
        retry = await _thread(
            get_rate_limiter(request).hit, f"llm_ep:{plan.endpoint_id}", plan.rate_limit_per_min, 60
        )
        if retry:
            raise ApiError(
                status.HTTP_429_TOO_MANY_REQUESTS,
                "llm_rate_limited",
                "this endpoint is receiving too many calls, retry after the delay",
                headers={"Retry-After": str(retry), **_hdr(plan)},
            )
    # acquire and reserve run in threads that a cancelled request cannot interrupt, so they
    # are shielded: whatever they took is handed back here if the request is cancelled.
    took: dict[str, Any] = {}

    def acquire() -> Any:
        took["release"] = core.acquire(plan.concurrency_keys)
        return took["release"]

    def reserve() -> bool:
        took["reserved"] = bool(core.reserve(plan)) and plan.budget_micro is not None
        return bool(took["reserved"]) or plan.budget_micro is None

    try:
        release = await _shielded(acquire)
        if release is None:
            raise ApiError(
                status.HTTP_429_TOO_MANY_REQUESTS,
                "llm_too_many_concurrent",
                "too many calls in flight, retry shortly",
                headers={"Retry-After": "1", **_hdr(plan)},
            )
        ok = await _shielded(reserve)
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
        with anyio.CancelScope(shield=True):
            if took.get("reserved"):
                try:
                    await _shielded(core.unreserve, plan)
                except Exception:  # noqa: BLE001 - the sweeper repairs it
                    _log.exception("could not give a reservation back (%s)", plan.request_id)
            if took.get("release") is not None:
                await _release(took["release"])
        raise
    return release


def _failure_error(plan: Plan, failures: list[UpstreamFailure]) -> ApiError:
    last = failures[-1]
    if last.reason == "busy":
        return ApiError(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "llm_busy",
            "the server is busy resolving provider addresses, retry shortly",
            headers={"Retry-After": "2", **_hdr(plan)},
        )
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
    plan: Plan,
    failures: list[UpstreamFailure],
    settle: Settlement,
    attempt: Attempt | None,
) -> ApiError:
    err = _failure_error(plan, failures)
    await settle(
        status_="timeout" if err.status_code == 504 else "error",
        http_status=err.status_code,
        error_code=err.code,
        attempt=attempt,
        fallback_used=len(failures) > 1,
    )
    return err


# ---------------------------------------------------------------- non-stream


def _quality(plan: Plan, req: dict[str, Any], body: dict[str, Any]) -> dict[str, Any] | None:
    """Answer flags (empty, refusal, schema) and an optional sample; never raises."""
    if plan.kind != "chat":
        return None
    try:
        from pycaret_server.llm_eval import monitor

        return monitor.inspect(plan.monitor, req, body, plan.request_id)
    except Exception:  # noqa: BLE001 - monitoring must never fail a call
        _log.exception("llm quality inspection failed (request %s)", plan.request_id)
        return None


async def _guard_output(plan: Plan, req: dict[str, Any], body: dict[str, Any], app: Any) -> Any:
    """Output guardrails of a non-stream answer: records events, may mask ``body``; returns a
    ``guardrails.Blocked`` when the answer must be withheld (``None`` otherwise). Never raises."""
    from pycaret_server.ragops import guardrails

    if plan.guard is None or plan.kind != "chat":
        return None
    blocked = None
    try:
        findings = await guardrails.check_output(plan, req, body, app)
    except guardrails.Blocked as exc:
        blocked = exc
        findings = [exc.finding]
    except Exception:  # noqa: BLE001 - a guardrail bug must not fail a call that already ran
        _log.exception("guardrail output check failed (request %s)", plan.request_id)
        return None
    if findings:
        await _thread(guardrails.record, plan, findings)
    return blocked


async def _run_plain(plan: Plan, req: dict[str, Any], release: Any, app: Any = None) -> SafeJSONResponse:
    s = get_settings()
    started = time.monotonic()
    settle = Settlement(plan, started)
    deadline = started + s.llm_ep_timeout_seconds
    client = upstream.make_client()
    failures: list[UpstreamFailure] = []
    attempt: Attempt | None = None
    try:
        if plan.cache is not None and plan.kind == "chat":
            hit = await _thread(optimizer.lookup, plan, req)
            if hit is not None:
                plan.cache_hit, plan.saved_micro = True, hit.cost_micro
                await settle(
                    status_="ok", http_status=200, error_code=None, tokens_in=0, tokens_out=0,
                    attempt=plan.attempts[0], fallback_used=False, quality=None,
                )  # fmt: skip
                headers = {**_hdr(plan, 0), "x-mlflow-cache": "hit" if hit.exact else f"semantic;similarity={hit.similarity:.3f}"}
                return SafeJSONResponse(hit.body, headers=headers)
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
                if (not f.retryable and attempt.tier != "cheap") or time.monotonic() >= deadline:
                    break
                continue
            except Exception:  # noqa: BLE001 - an odd request or answer must still settle
                failures.append(UpstreamFailure("bad_response"))
                break
            if attempt.tier == "cheap" and i < len(plan.attempts) - 1 and plan.kind == "chat":
                why = optimizer.escalation_reason(plan.route, _quality(plan, req, res.body) or {})
                if why:  # the cheap answer is unusable: its cost stays on the call, the endpoint's own model answers
                    plan.extra_cost_micro += plan.cost_for(attempt, res.input_tokens, res.output_tokens)
                    continue
            blocked = await _guard_output(plan, req, res.body, app)
            cost = await settle(
                status_="error" if blocked else "ok",
                http_status=422 if blocked else 200,
                error_code="llm_guardrail_output_blocked" if blocked else None,
                tokens_in=res.input_tokens,
                tokens_out=res.output_tokens,
                estimated=res.estimated,
                attempt=attempt,
                fallback_used=i > 0,
                quality=_quality(plan, req, res.body),
            )
            if blocked:
                raise blocked.api_error(headers=_hdr(plan, cost))
            headers = _hdr(plan, cost)
            if plan.guard_flags:
                headers["x-mlflow-guardrails"] = ",".join(plan.guard_flags)[:300]
            if plan.rag_meta:
                res.body["rag"] = {"pipeline": plan.rag_meta["pipeline"], "sources": plan.rag_meta["sources"]}
            if plan.cache is not None and plan.kind == "chat" and not blocked:
                stored = {k: v for k, v in res.body.items() if k != "rag"}
                await _thread(optimizer.store, plan, req, stored, cost, res.input_tokens, res.output_tokens)
                if optimizer.eligible(plan.cache, req):
                    headers["x-mlflow-cache"] = "miss"
            if plan.route is not None:
                headers["x-mlflow-routed"] = attempt.tier
            return SafeJSONResponse(res.body, headers=headers)
        raise await _fail(plan, failures, settle, attempt)
    except ApiError:
        await settle(status_="error", http_status=500, error_code="llm_internal", attempt=attempt)
        raise
    except asyncio.CancelledError:
        # The provider may have billed the prompt already: charge the estimated input.
        await settle(
            status_="cancelled", http_status=499, error_code="cancelled", attempt=attempt,
            tokens_in=upstream.estimate_input_tokens(req), estimated=True,
            fallback_used=len(failures) > 0,
        )  # fmt: skip
        raise
    except Exception:
        _log.exception("llm gateway call failed (request %s)", plan.request_id)
        await settle(status_="error", http_status=500, error_code="llm_internal", attempt=attempt)
        raise
    finally:
        with anyio.CancelScope(shield=True):
            try:
                await client.aclose()
            finally:
                await _release(release)


# -------------------------------------------------------------------- stream


def _sse(obj: dict[str, Any]) -> bytes:
    return b"data: " + json.dumps(obj, ensure_ascii=False).encode() + b"\n\n"


class StreamLease:
    """Owns everything a stream holds (client, upstream response, slot, reservation).

    ``close`` is idempotent and is reachable from three places, so nothing leaks
    even if the response body generator never starts: the generator's own
    ``finally``, the response's background task (runs when the response ends)
    and a watchdog timer that fires past the stream cap.
    """

    def __init__(
        self, plan: Plan, client: Any, release: Any, started: float, req: dict[str, Any]
    ) -> None:
        self.plan = plan
        self.client = client
        self.release = release
        self.req = req
        self.settle = Settlement(plan, started)
        self.app: Any = None
        self.stream: upstream.OpenStream | None = None
        self.attempt: Attempt | None = None
        self.fallback_used = False
        self.closed = False
        self._timer: asyncio.TimerHandle | None = None
        self._task: asyncio.Task[Any] | None = None

    def arm_watchdog(self, seconds: float) -> None:
        loop = asyncio.get_running_loop()
        self._timer = loop.call_later(seconds, self._fire)

    def _fire(self) -> None:
        self._task = asyncio.ensure_future(self.close("timeout", 504, "llm_stream_failed"))

    async def close(
        self,
        state: str,
        http_status: int,
        code: str | None,
        usage: dict[str, Any] | None = None,
        out_chars: int = 0,
    ) -> tuple[int, int, bool]:
        """Drop the connection, settle and free the slot.

        Returns ``(tokens_in, tokens_out, estimated)``.
        """
        estimated = usage is None
        if usage is not None:
            tin = upstream.safe_int(usage.get("prompt_tokens"))
            tout = upstream.safe_int(usage.get("completion_tokens"))
        else:
            tin = upstream.estimate_input_tokens(self.req)
            tout = estimate_tokens("x" * out_chars) if out_chars else 0
        if self.closed:
            return tin, tout, estimated
        self.closed = True
        if self._timer is not None:
            self._timer.cancel()
        with anyio.CancelScope(shield=True):
            try:
                try:
                    if self.stream is not None:
                        await self.stream.aclose()
                finally:
                    await self.client.aclose()
            except Exception:  # noqa: BLE001 - closing is best effort
                _log.debug("llm stream close failed", exc_info=True)
            finally:
                try:
                    await self.settle(
                        status_=state, http_status=http_status, error_code=code,
                        tokens_in=tin, tokens_out=tout, estimated=estimated,
                        attempt=self.attempt, fallback_used=self.fallback_used,
                    )  # fmt: skip
                finally:
                    await _release(self.release)
        return tin, tout, estimated

    async def abandon(self) -> None:
        """The response ended without its body generator doing the cleanup."""
        await self.close("cancelled", 499, "cancelled")


def _stream_error(code: str) -> bytes:
    return _sse(
        {"error": {"message": "the provider stream failed", "type": "upstream_error", "code": code}}
    )


async def _stream_body(
    lease: StreamLease, stream: upstream.OpenStream, wants_usage: bool
) -> AsyncIterator[bytes]:
    plan, attempt = lease.plan, lease.attempt
    s = get_settings()
    limit = plan.max_stream_seconds or s.llm_ep_max_stream_seconds
    deadline = lease.settle.started + min(limit, s.llm_ep_max_stream_seconds)
    usage: dict[str, Any] | None = None
    out_chars = 0
    text_parts: list[str] = []
    state, http_status, code = "ok", 200, None
    chunks = stream.chunks().__aiter__()
    try:
        while True:
            # The deadline is wall-clock: keep-alives and pings that produce no chunk
            # must not be able to hold the connection past it.
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise UpstreamFailure("timeout")
            try:
                async with asyncio.timeout(remaining):
                    chunk = await chunks.__anext__()
            except StopAsyncIteration:
                break
            except TimeoutError:
                raise UpstreamFailure("timeout") from None
            if isinstance(chunk.get("usage"), dict):
                usage = chunk["usage"]
                tin = upstream.safe_int(usage.get("prompt_tokens"))
                tout = upstream.safe_int(usage.get("completion_tokens"))
                usage["cost_usd"] = micro_to_usd(plan.cost_for(attempt, tin, tout))
                if not chunk.get("choices"):
                    if wants_usage:
                        yield _sse(chunk)
                    continue
                if not wants_usage:
                    chunk.pop("usage", None)
            for c in chunk.get("choices") or []:
                piece = (c.get("delta") or {}).get("content") if isinstance(c, dict) else None
                if isinstance(piece, str):
                    out_chars += len(piece)
                    if plan.guard is not None and out_chars <= 60_000:
                        text_parts.append(piece)
            yield _sse(chunk)
    except UpstreamFailure as f:
        state, http_status = ("timeout", 504) if f.reason == "timeout" else ("error", 502)
        code = "llm_stream_failed"
        yield _stream_error(code)
    except (asyncio.CancelledError, GeneratorExit):
        state, http_status, code = "cancelled", 499, "cancelled"
        raise
    except Exception:  # noqa: BLE001 - never leak provider text
        state, http_status, code = "error", 502, "llm_stream_failed"
        yield _stream_error(code)
    finally:
        tin, tout, _est = await lease.close(state, http_status, code, usage, out_chars)
    if state == "ok" and plan.guard is not None and text_parts:
        # Bytes already left: a stream's answer can only be flagged (calls that need masking or
        # blocking of answers are refused up front when they ask for a stream).
        await _guard_output(
            plan, lease.req, {"choices": [{"message": {"content": "".join(text_parts)}}]}, lease.app
        )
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
    plan: Plan, req: dict[str, Any], release: Any, wants_usage: bool, app: Any = None
) -> StreamingResponse:
    s = get_settings()
    started = time.monotonic()
    client = upstream.make_client()
    lease = StreamLease(plan, client, release, started, req)
    lease.app = app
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
                if not f.retryable and attempt.tier != "cheap":
                    break
                continue
            lease.stream, lease.attempt, lease.fallback_used = stream, attempt, i > 0
            lease.arm_watchdog(
                min(plan.max_stream_seconds or 10**9, s.llm_ep_max_stream_seconds) + WATCHDOG_GRACE
            )
            headers = {**_hdr(plan), "cache-control": "no-cache", "x-accel-buffering": "no"}
            if plan.rag_meta:
                headers["x-mlflow-rag-sources"] = ",".join(plan.rag_meta["chunk_ids"])[:600]
            if plan.guard_flags:
                headers["x-mlflow-guardrails"] = ",".join(plan.guard_flags)[:300]
            return StreamingResponse(
                _stream_body(lease, stream, wants_usage),
                media_type="text/event-stream",
                headers=headers,
                background=BackgroundTask(lease.abandon),
            )
        raise await _fail(plan, failures, lease.settle, attempt)
    except BaseException as exc:
        if isinstance(exc, asyncio.CancelledError):
            await lease.settle(status_="cancelled", http_status=499, error_code="cancelled")
        elif not isinstance(exc, ApiError):
            _log.exception("llm gateway stream failed (request %s)", plan.request_id)
            await lease.settle(status_="error", http_status=500, error_code="llm_internal")
        with anyio.CancelScope(shield=True):
            try:
                await client.aclose()
            finally:
                await _release(release)
        raise


# -------------------------------------------------------------------- routes


async def _guard_input(plan: Plan, req: dict[str, Any], app: Any, stream: bool) -> None:
    """Input guardrails (may mask ``req`` in place). A refused call writes its usage row
    (no tokens, no cost) and raises the coded error; nothing reaches the provider."""
    if plan.guard is None or plan.kind != "chat":
        return
    from pycaret_server.ragops import guardrails

    if stream and guardrails.output_blocks_stream(plan.guard):
        err = ApiError(
            status.HTTP_400_BAD_REQUEST,
            "llm_guardrail_stream_unsupported",
            "this endpoint checks answers before returning them: call it without stream",
        )
        await _thread(
            core.finalize, plan, status_="error", http_status=400, error_code=err.code, tokens_in=0,
            tokens_out=0, estimated=False, attempt=None, latency_ms=0, fallback_used=False,
            release_reservation=False,
        )  # fmt: skip
        raise err
    try:
        findings = await guardrails.check_input(plan, req, app)
    except guardrails.Blocked as exc:
        await _thread(guardrails.record, plan, [exc.finding])
        err = exc.api_error(headers={"x-request-id": plan.request_id})
        await _thread(
            core.finalize, plan, status_="error", http_status=err.status_code, error_code=err.code,
            tokens_in=0, tokens_out=0, estimated=False, attempt=None, latency_ms=0,
            fallback_used=False, release_reservation=False,
        )  # fmt: skip
        raise err from None
    except Exception:  # noqa: BLE001 - a guardrail bug must not take the endpoint down
        _log.exception("guardrail input check failed (request %s)", plan.request_id)
        return
    if findings:
        await _thread(guardrails.record, plan, findings)


async def _call(request: Request, user: Any, db: Session, workspace: str | None, kind: str) -> Any:
    _require_enabled()
    req = await _read_json(request)
    alias = _check_shape(req, kind)
    if kind == "chat" and alias.startswith("agent:"):
        # agents-ship: ``model="agent:<alias>"`` runs a published agent (its own route's rules).
        from pycaret_server.api import agent_ship

        ws = await _thread(agent_ship._gateway_workspace, request, db, user, workspace)  # noqa: SLF001
        return await _thread(
            agent_ship.chat_completion, request, db, user, ws, alias.split(":", 1)[1], req,
            request.headers.get("x-thread-id"),
        )  # fmt: skip
    stream = kind == "chat" and bool(req.get("stream"))
    api_key_id = getattr(request.state, "api_key_id", None)
    rag_meta = None
    if kind == "chat" and get_settings().ragops_enabled:
        from pycaret_server.ragops import gateway_hooks

        # A deployed RAG pipeline answers to its serve name: retrieve, then call its generation endpoint.
        rag_meta = await _thread(
            gateway_hooks.maybe_rewrite, db, request.app, user, api_key_id, workspace, req, alias
        )
    plan = await _thread(
        core.prepare, db, user, api_key_id, workspace, req["model"].strip() if rag_meta else alias,
        kind=kind, stream=stream, req=req, ip=client_ip(request),
    )  # fmt: skip
    plan.trace_parent = parse_traceparent(request.headers.get("traceparent"))
    plan.rag_meta = rag_meta
    # Nothing below holds a database connection while the provider answers.
    await _thread(db.close)
    await _guard_input(plan, req, request.app, stream)
    release = await _admit(request, plan)
    if kind == "embeddings":
        return await _run_plain(plan, req, release)
    if stream:
        wants = bool((req.get("stream_options") or {}).get("include_usage"))
        return await _run_stream(plan, req, release, wants, request.app)
    return await _run_plain(plan, req, release, request.app)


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


def _rag_models(db: Session, workspace_id: str) -> list[dict[str, Any]]:
    """Deployed RAG pipelines answer to their serve name like any other alias."""
    if not get_settings().ragops_enabled:
        return []
    from pycaret_server.ragops import gateway_hooks

    return [
        {
            "id": p.serve_name,
            "object": "model",
            "created": int(p.created_at.timestamp()),
            "owned_by": "mymlflow-rag",
        }
        for p in gateway_hooks.deployed_names(db, workspace_id)
    ]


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
                "owned_by": "mymlflow",
            }
            for r in rows
        ]
        + _rag_models(db, ws),
    }
