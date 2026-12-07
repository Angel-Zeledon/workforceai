"""CORS for the deployment predict routes only.

Browsers on any origin may call ``POST /api/v1/deployments/{slug}/predict``
and ``POST /api/v1/inference/{workspace}/{model}/predict`` (and the
``predict-image`` twins of both) when the
deployment's access mode is ``public`` or ``api-key`` (the caller brings its
own credential in ``X-API-Key``). ``workspace`` deployments get no CORS
headers from this middleware: the app's own origins keep working through the
global CORS policy. Credentials (cookies) are never allowed here, so the
wildcard origin is safe.

Pure ASGI, like ``public_contact.ContactCorsMiddleware``.
"""

from __future__ import annotations

import re
import time
from typing import Any

from sqlalchemy import select
from starlette.concurrency import run_in_threadpool
from starlette.responses import PlainTextResponse

_SLUG = re.compile(r"^/api/v1/deployments/([^/]+)/predict(?:-image)?/?$")
_ALIAS = re.compile(r"^/api/v1/inference/([^/]+)/([^/]+)/predict(?:-image)?/?$")
CORS_MODES = frozenset({"public", "api-key"})

# A browser page can send an ``Origin`` header at will, so the access-mode
# lookup (one DB session) is remembered for a few seconds per path: a flood
# of cross-origin calls costs a dict hit, not a query.
_MODE_TTL_SECONDS = 5.0
_MODE_CACHE_MAX = 512
_mode_cache: dict[str, tuple[float, str | None]] = {}


def _cached_auth_mode(path: str) -> str | None:
    now = time.monotonic()
    hit = _mode_cache.get(path)
    if hit is not None and now - hit[0] < _MODE_TTL_SECONDS:
        return hit[1]
    mode = _auth_mode(path)
    if len(_mode_cache) >= _MODE_CACHE_MAX:
        _mode_cache.clear()
    _mode_cache[path] = (now, mode)
    return mode


def _auth_mode(path: str) -> str | None:
    """Access mode of the deployment ``path`` addresses, or ``None``."""
    from pycaret_server.db import Deployment, RegisteredModel
    from pycaret_server.db import session as sess_mod

    m = _SLUG.match(path)
    a = _ALIAS.match(path)
    with sess_mod.session_factory() as db:
        if m:
            d = db.scalar(select(Deployment).where(Deployment.endpoint_slug == m.group(1)))
            return d.auth_mode if d is not None and d.status != "external" else None
        if a:
            rm = db.scalar(
                select(RegisteredModel).where(
                    RegisteredModel.workspace_id == a.group(1),
                    RegisteredModel.name == a.group(2),
                )
            )
            if rm is None or not rm.current_version_id:
                return None
            d = db.scalar(
                select(Deployment)
                .where(
                    Deployment.registered_model_version_id == rm.current_version_id,
                    Deployment.status == "active",
                )
                .order_by(Deployment.created_at.desc())
                .limit(1)
            )
            return d.auth_mode if d is not None else None
    return None


class PredictCorsMiddleware:
    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        path = scope.get("path", "")
        if scope["type"] != "http" or not (_SLUG.match(path) or _ALIAS.match(path)):
            await self.app(scope, receive, send)
            return
        headers = {k.decode().lower(): v.decode() for k, v in scope["headers"]}
        if "origin" not in headers:
            await self.app(scope, receive, send)
            return
        allowed = await run_in_threadpool(_cached_auth_mode, path) in CORS_MODES
        if scope["method"] == "OPTIONS" and "access-control-request-method" in headers:
            if allowed:
                resp = PlainTextResponse(
                    "OK",
                    headers={
                        "Access-Control-Allow-Origin": "*",
                        "Access-Control-Allow-Methods": "POST, OPTIONS",
                        "Access-Control-Allow-Headers": "content-type, x-api-key, x-pycaret-key",
                        "Access-Control-Max-Age": "600",
                    },
                )
            else:
                # Not an open deployment: leave the decision to the global policy.
                await self.app(scope, receive, send)
                return
            await resp(scope, receive, send)
            return
        if not allowed:
            await self.app(scope, receive, send)
            return

        async def send_with_cors(message: Any) -> None:
            if message["type"] == "http.response.start":
                drop = (b"access-control-allow-origin", b"access-control-allow-credentials")
                hdrs = [(k, v) for k, v in message.get("headers", []) if k.lower() not in drop]
                hdrs.append((b"access-control-allow-origin", b"*"))
                hdrs.append(
                    (
                        b"access-control-expose-headers",
                        b"x-ratelimit-limit, x-ratelimit-remaining, x-ratelimit-reset, retry-after",
                    )
                )
                message = {**message, "headers": hdrs}
            await send(message)

        await self.app(scope, receive, send_with_cors)
