"""Sliding-window rate limiting for public auth endpoints (Studio v2, Task 37).

One :class:`RateLimiter` lives on ``app.state.rate_limiter`` (created lazily, so
every app instance -- and every test ``TestClient`` -- gets fresh counters).
It uses an in-memory store by default and a Redis store when
``PYCARET_RUNS_BACKEND=redis`` (same ``PYCARET_REDIS_URL`` as the job queue).
Rejected requests are not recorded, so a blocked client recovers as soon as
its oldest hit leaves the window. If Redis is unreachable the limiter fails
open (logged) rather than locking everyone out of sign-in.

Usage
-----
Per-IP: add ``Depends(limit_by_ip("scope", "<ip_limit_setting>", "<window_setting>"))``
to the route. Per-subject (e.g. email) inside the handler, after normalising::

    enforce_limit(request, "login:email", normalize_email(email),
                  settings.rate_limit_login_email, settings.rate_limit_login_window_seconds)

Both return 429 with a ``Retry-After`` header and a generic body that never
reveals whether an account exists.

Task 25 (password reset) should apply it to its routes like this:

* ``POST /auth/password-reset/request`` (and any "forgot password" route):
  ``limit_by_ip("reset", "rate_limit_reset_ip", "rate_limit_reset_window_seconds")``
  plus ``enforce_limit(request, "reset:email", normalize_email(email),
  settings.rate_limit_reset_email, settings.rate_limit_reset_window_seconds)``.
* ``POST /auth/password-reset/confirm``: per-IP only, with the same ``reset``
  scope or a new ``reset-confirm`` scope.

Task 25 must add the ``rate_limit_reset_ip`` / ``rate_limit_reset_email`` /
``rate_limit_reset_window_seconds`` settings to ``Settings`` (suggested
defaults: 5 per IP, 3 per email, 3600 seconds).
"""

from __future__ import annotations

import logging
import math
import time
import uuid
from collections import deque
from collections.abc import Callable
from threading import Lock
from typing import Any

from fastapi import HTTPException, Request, status

from pycaret_server.config import Settings, get_settings

logger = logging.getLogger(__name__)

# Atomic sliding-window check on a sorted set (score = timestamp).
_LUA = """
local key, now, window, limit, member = KEYS[1], tonumber(ARGV[1]), tonumber(ARGV[2]), tonumber(ARGV[3]), ARGV[4]
redis.call('ZREMRANGEBYSCORE', key, '-inf', now - window)
if redis.call('ZCARD', key) >= limit then
  local oldest = redis.call('ZRANGE', key, 0, 0, 'WITHSCORES')
  return tostring(oldest[2])
end
redis.call('ZADD', key, now, member)
redis.call('EXPIRE', key, math.ceil(window) + 1)
return nil
"""


class RateLimiter:
    """Sliding-window limiter; ``clock`` is injectable for tests."""

    def __init__(
        self,
        *,
        clock: Callable[[], float] = time.time,
        redis_url: str | None = None,
        redis_client: Any = None,
    ) -> None:
        self._clock = clock
        self._hits: dict[str, deque[float]] = {}
        self._lock = Lock()
        self._redis = redis_client
        if self._redis is None and redis_url:
            import redis  # optional dependency; only for the redis backend

            self._redis = redis.Redis.from_url(
                redis_url, socket_timeout=2, socket_connect_timeout=2
            )

    def reset(self) -> None:
        """Forget all in-memory counters (tests)."""
        with self._lock:
            self._hits.clear()

    def hit(self, key: str, limit: int, window: float) -> int:
        """Record a hit; return 0 if allowed else seconds to wait (>= 1)."""
        now = self._clock()
        if self._redis is not None:
            try:
                oldest = self._redis.eval(
                    _LUA, 1, f"pycaret:rl:{key}", now, window, limit, uuid.uuid4().hex
                )
            except Exception:  # noqa: BLE001 - fail open
                logger.warning("rate limiter redis error; failing open", exc_info=True)
                return 0
            if oldest is None:
                return 0
            if isinstance(oldest, bytes):
                oldest = oldest.decode()
            return max(1, math.ceil(float(oldest) + window - now))
        with self._lock:
            q = self._hits.setdefault(key, deque())
            while q and q[0] <= now - window:
                q.popleft()
            if len(q) >= limit:
                return max(1, math.ceil(q[0] + window - now))
            q.append(now)
            return 0


def get_rate_limiter(request: Request) -> RateLimiter:
    """Return the app's limiter, creating it from settings on first use."""
    limiter = getattr(request.app.state, "rate_limiter", None)
    if limiter is None:
        settings = get_settings()
        url = settings.redis_url if settings.runs_backend == "redis" else None
        limiter = RateLimiter(redis_url=url)
        request.app.state.rate_limiter = limiter
    return limiter


def normalize_email(email: str) -> str:
    """Canonical form used as a limiter subject."""
    return email.strip().lower()


def client_ip(request: Request, settings: Settings | None = None) -> str:
    """Client address: socket peer, or forwarded-for only when trusted."""
    settings = settings or get_settings()
    peer = request.client.host if request.client else "unknown"
    if not settings.trust_forwarded_for:
        return peer
    parts = [p.strip() for p in request.headers.get("x-forwarded-for", "").split(",") if p.strip()]
    hops = max(1, settings.forwarded_for_hops)
    if len(parts) >= hops:
        return parts[-hops]
    return parts[0] if parts else peer


def enforce_limit(request: Request, scope: str, subject: str, limit: int, window: int) -> None:
    """Raise 429 (with ``Retry-After``) when ``subject`` exceeded ``limit`` per ``window`` s."""
    settings = get_settings()
    if not settings.rate_limit_enabled or limit <= 0:
        return
    retry = get_rate_limiter(request).hit(f"{scope}:{subject}", limit, window)
    if retry:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "too many requests, try again later",
            headers={"Retry-After": str(retry)},
        )


def limit_by_ip(scope: str, limit_setting: str, window_setting: str) -> Callable[[Request], None]:
    """Build a FastAPI dependency limiting ``scope`` per client IP."""

    def dependency(request: Request) -> None:
        settings = get_settings()
        enforce_limit(
            request,
            scope,
            client_ip(request, settings),
            getattr(settings, limit_setting),
            getattr(settings, window_setting),
        )

    return dependency
