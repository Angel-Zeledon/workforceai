"""Admission control in front of the hosted MCP endpoint (``/mcp``).

The MCP app (package ``mlflow-es-mcp``) trusts nothing it is given: each tool
call goes back through the REST API with the caller's key, so authorization
is the REST API's. What REST routes cannot do is protect the MCP protocol
layer itself (``initialize``, ``tools/list`` and parsing cost something and
call no route), so :class:`McpGate` decides, before any MCP code runs, whether
the request may go on:

1. ``POST`` only. Stateless JSON responses need no ``GET`` stream, and an
   open one per client would hold a connection for nothing.
2. A per-IP budget for everything, authenticated or not, plus a much smaller
   one for failed credentials (key guessing).
3. ``Authorization: Bearer pck_...``: a live personal API key, checked against
   the database on every request. Session tokens are refused, cookies and
   query strings are never read.
4. Demo, unverified and deactivated accounts are refused.
5. A per-key budget and a small per-key concurrency cap (per process), so one
   agent cannot occupy the tool thread pool.

Refusals are small JSON bodies. Keys are never logged.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from typing import Any

from fastapi import HTTPException, Request
from starlette.concurrency import run_in_threadpool
from starlette.types import ASGIApp, Receive, Scope, Send

from pycaret_server import demo
from pycaret_server.config import get_settings
from pycaret_server.errors import ApiError
from pycaret_server.ratelimit import client_ip, get_rate_limiter

logger = logging.getLogger(__name__)

KEY_PREFIX = "pck_"
#: A key is 47 characters; anything much longer is not worth hashing.
_MAX_KEY_LEN = 256

_CHALLENGE = (b"www-authenticate", b'Bearer realm="mymlflow.com"')


@dataclass
class _Refusal:
    status: int
    code: str
    detail: str
    headers: list[tuple[bytes, bytes]] = field(default_factory=list)


def _bearer(scope: Scope) -> str | None:
    """The bearer credential, or ``None`` (also when the header is repeated)."""
    values = [v for k, v in scope["headers"] if k == b"authorization"]
    if len(values) != 1:
        return None
    scheme, _, credential = values[0].decode("latin-1").partition(" ")
    credential = credential.strip()
    if scheme.lower() != "bearer" or not credential or len(credential) > _MAX_KEY_LEN:
        return None
    return credential


def _too_many(retry: int, detail: str) -> _Refusal:
    return _Refusal(429, "rate_limited", detail, [(b"retry-after", str(retry).encode())])


def _unauthorized(code: str, detail: str) -> _Refusal:
    return _Refusal(401, code, detail, [_CHALLENGE])


def _check_key(credential: str) -> str | _Refusal:
    """Id of the live API key ``credential``, or why it is refused."""
    from pycaret_server.auth.deps import _require_verified, _resolve_api_key
    from pycaret_server.db import session as sess_mod

    with sess_mod.session_factory() as db:
        try:
            user, key = _resolve_api_key(db, credential)
            if demo.is_demo(user):
                return _Refusal(403, "demo_restricted", "demo accounts cannot use the MCP server")
            _require_verified(user)
        except ApiError as exc:
            if exc.status_code == 401:
                return _unauthorized(exc.code, str(exc.detail))
            return _Refusal(exc.status_code, exc.code, "this API key cannot be used here")
        except HTTPException as exc:
            return _Refusal(exc.status_code, "forbidden", "this API key cannot be used here")
        return key.id


def _admit(scope: Scope) -> str | _Refusal:
    """Run every check; the key id when the request may proceed (blocking I/O)."""
    settings = get_settings()
    request = Request(scope)
    limiter = get_rate_limiter(request)
    on = settings.rate_limit_enabled
    ip = client_ip(request, settings)
    window = settings.rate_limit_mcp_window_seconds

    if on and settings.rate_limit_mcp_ip > 0:
        retry = limiter.hit(f"mcp:ip:{ip}", settings.rate_limit_mcp_ip, window)
        if retry:
            return _too_many(retry, "too many requests from this address")

    credential = _bearer(scope)
    if credential is None:
        return _unauthorized("missing_credentials", "send 'Authorization: Bearer <mymlflow API key>'")

    fail_key, fails = f"mcp:fail:{ip}", settings.rate_limit_mcp_failures
    fail_window = settings.rate_limit_mcp_failures_window_seconds
    if on and fails > 0:
        retry = limiter.hit(fail_key, fails, fail_window, mode="check")
        if retry:
            return _too_many(retry, "too many rejected API keys from this address")

    if not credential.startswith(KEY_PREFIX):
        outcome: str | _Refusal = _unauthorized(
            "invalid_api_key", "the MCP server only accepts API keys (pck_...)"
        )
    else:
        outcome = _check_key(credential)
    if isinstance(outcome, _Refusal):
        if on and fails > 0 and outcome.status == 401:
            limiter.hit(fail_key, fails, fail_window, mode="record")
        return outcome

    if on and settings.rate_limit_mcp_key > 0:
        retry = limiter.hit(f"mcp:key:{outcome}", settings.rate_limit_mcp_key, window)
        if retry:
            return _too_many(retry, "too many MCP requests with this API key")
    return outcome


async def _refuse(refusal: _Refusal, send: Send) -> None:
    body = json.dumps({"error": refusal.code, "detail": refusal.detail}).encode()
    await send(
        {
            "type": "http.response.start",
            "status": refusal.status,
            "headers": [
                (b"content-type", b"application/json"),
                (b"cache-control", b"no-store"),
                (b"content-length", str(len(body)).encode()),
                *refusal.headers,
            ],
        }
    )
    await send({"type": "http.response.body", "body": body})


class McpGate:
    """ASGI middleware applying :func:`_admit` and the per-key concurrency cap."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app
        self._in_flight: dict[str, int] = {}

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        if scope["method"] != "POST":
            await _refuse(
                _Refusal(
                    405,
                    "method_not_allowed",
                    "this is an MCP endpoint (Streamable HTTP): it answers POST only",
                    [(b"allow", b"POST")],
                ),
                send,
            )
            return
        try:
            outcome: Any = await run_in_threadpool(_admit, scope)
        except Exception:  # noqa: BLE001 - fail closed, without details
            logger.exception("mcp: admission check failed")
            outcome = _Refusal(503, "unavailable", "try again later", [(b"retry-after", b"5")])
        if isinstance(outcome, _Refusal):
            await _refuse(outcome, send)
            return

        cap = get_settings().mcp_max_concurrent_per_key
        running = self._in_flight.get(outcome, 0)
        if cap > 0 and running >= cap:
            await _refuse(_too_many(1, "too many calls in progress with this API key"), send)
            return
        self._in_flight[outcome] = running + 1
        try:
            await self.app(scope, receive, send)
        finally:
            left = self._in_flight.get(outcome, 1) - 1
            if left > 0:
                self._in_flight[outcome] = left
            else:
                self._in_flight.pop(outcome, None)
