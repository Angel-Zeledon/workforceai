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

Failure-only counting (security audit AU-7): :func:`peek_limit` and
:func:`check_limit` answer without recording anything and :func:`record_hit`
records without checking, so a caller can count only failed attempts (the
login route's per-(email, IP) failure throttle and its soft per-email
backoff).

Public API (per API key): :func:`enforce_api_key_limit` is called by the
API-key auth path and uses :meth:`RateLimiter.consume`, which also reports
the remaining budget; :class:`RateLimitHeadersMiddleware` copies that onto
the response as ``X-RateLimit-Limit`` / ``-Remaining`` / ``-Reset`` (seconds
until a slot frees up), and a 429 adds ``Retry-After``.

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

import hashlib
import ipaddress
import logging
import math
import time
import uuid
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from threading import Lock
from typing import Any

from fastapi import Request, status

from pycaret_server.config import Settings, get_settings
from pycaret_server.errors import ApiError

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

# Check only: same answer as _LUA, but never records the hit.
_LUA_CHECK = """
local key, now, window, limit = KEYS[1], tonumber(ARGV[1]), tonumber(ARGV[2]), tonumber(ARGV[3])
redis.call('ZREMRANGEBYSCORE', key, '-inf', now - window)
if redis.call('ZCARD', key) >= limit then
  local oldest = redis.call('ZRANGE', key, 0, 0, 'WITHSCORES')
  return tostring(oldest[2])
end
return nil
"""

# Record only: add the hit whatever the count.
_LUA_RECORD = """
local key, now, window, member = KEYS[1], tonumber(ARGV[1]), tonumber(ARGV[2]), ARGV[3]
redis.call('ZREMRANGEBYSCORE', key, '-inf', now - window)
redis.call('ZADD', key, now, member)
redis.call('EXPIRE', key, math.ceil(window) + 1)
return nil
"""

# Consume one slot and report the window state: {allowed, count, oldest}.
_LUA_CONSUME = """
local key, now, window, limit, member = KEYS[1], tonumber(ARGV[1]), tonumber(ARGV[2]), tonumber(ARGV[3]), ARGV[4]
redis.call('ZREMRANGEBYSCORE', key, '-inf', now - window)
local count = redis.call('ZCARD', key)
local allowed = 0
if count < limit then
  redis.call('ZADD', key, now, member)
  redis.call('EXPIRE', key, math.ceil(window) + 1)
  count = count + 1
  allowed = 1
end
local oldest = redis.call('ZRANGE', key, 0, 0, 'WITHSCORES')
return {allowed, count, tostring(oldest[2] or now)}
"""


@dataclass(frozen=True)
class RateLimitState:
    """Outcome of :meth:`RateLimiter.consume`, enough for ``X-RateLimit-*``."""

    allowed: bool
    limit: int
    remaining: int
    #: Seconds until the oldest counted hit leaves the window (>= 1).
    reset_after: int


class RateLimiter:
    """Sliding-window limiter; ``clock`` is injectable for tests.

    The in-memory store sweeps expired keys every ``_SWEEP_EVERY`` hits and
    never holds more than ``max_keys`` keys (oldest-touched evicted first).
    When Redis errors, calls fall back to the in-memory store for
    ``_REDIS_COOLDOWN`` seconds (one warning per outage), so a Redis outage
    degrades to per-process limiting instead of none and logins never wait on
    repeated timeouts.
    """

    _SWEEP_EVERY = 256
    _REDIS_COOLDOWN = 30.0

    def __init__(
        self,
        *,
        clock: Callable[[], float] | None = None,
        redis_url: str | None = None,
        redis_client: Any = None,
        max_keys: int = 10_000,
    ) -> None:
        self._mem_clock = clock or time.monotonic
        self._redis_clock = clock or time.time
        self._cooldown_clock = clock or time.monotonic
        # key -> (hits, window); dict order = least recently touched first.
        self._hits: dict[str, tuple[deque[float], float]] = {}
        self._max_keys = max_keys
        self._calls = 0
        self._lock = Lock()
        self._redis = redis_client
        self._redis_down_until = 0.0
        self._outage_logged = False
        if self._redis is None and redis_url:
            try:
                import redis  # optional dependency; only for the redis backend

                self._redis = redis.Redis.from_url(
                    redis_url, socket_timeout=0.5, socket_connect_timeout=0.5
                )
            except Exception:  # noqa: BLE001 - bad URL / missing package
                logger.warning("rate limiter: redis unavailable, using memory", exc_info=True)

    def reset(self) -> None:
        """Forget all in-memory counters (tests)."""
        with self._lock:
            self._hits.clear()

    def hit(self, key: str, limit: int, window: float, *, mode: str = "hit") -> int:
        """Record a hit; return 0 if allowed else seconds to wait (>= 1).

        ``mode="check"`` only answers (never records); ``mode="record"``
        records unconditionally and returns 0.
        """
        if self._redis is not None and self._cooldown_clock() >= self._redis_down_until:
            try:
                result = self._hit_redis(key, limit, window, mode)
            except Exception:  # noqa: BLE001 - degrade to memory
                self._redis_down_until = self._cooldown_clock() + self._REDIS_COOLDOWN
                if not self._outage_logged:
                    self._outage_logged = True
                    logger.warning("rate limiter: redis error, using memory", exc_info=True)
            else:
                if self._outage_logged:
                    self._outage_logged = False
                    logger.info("rate limiter: redis recovered")
                return result
        return self._hit_memory(key, limit, window, mode)

    def consume(self, key: str, limit: int, window: float) -> RateLimitState:
        """Record a hit when below ``limit`` and report the window state."""
        if self._redis is not None and self._cooldown_clock() >= self._redis_down_until:
            try:
                now = self._redis_clock()
                rkey = "pycaret:rl:" + hashlib.sha256(key.encode()).hexdigest()
                allowed, count, oldest = self._redis.eval(
                    _LUA_CONSUME, 1, rkey, now, window, limit, uuid.uuid4().hex
                )
                if isinstance(oldest, bytes):
                    oldest = oldest.decode()
                return RateLimitState(
                    allowed=bool(int(allowed)),
                    limit=limit,
                    remaining=max(0, limit - int(count)),
                    reset_after=max(1, math.ceil(float(oldest) + window - now)),
                )
            except Exception:  # noqa: BLE001 - degrade to memory
                self._redis_down_until = self._cooldown_clock() + self._REDIS_COOLDOWN
                if not self._outage_logged:
                    self._outage_logged = True
                    logger.warning("rate limiter: redis error, using memory", exc_info=True)
        now = self._mem_clock()
        with self._lock:
            entry = self._hits.pop(key, None)
            q = entry[0] if entry else deque()
            while q and q[0] <= now - window:
                q.popleft()
            allowed = len(q) < limit
            if allowed:
                q.append(now)
            self._hits[key] = (q, window)
            while len(self._hits) > self._max_keys:
                self._hits.pop(next(iter(self._hits)))
            oldest = q[0] if q else now
            return RateLimitState(
                allowed=allowed,
                limit=limit,
                remaining=max(0, limit - len(q)),
                reset_after=max(1, math.ceil(oldest + window - now)),
            )

    def _hit_redis(self, key: str, limit: int, window: float, mode: str = "hit") -> int:
        now = self._redis_clock()
        # Hash the subject so emails never appear in Redis key names.
        rkey = "pycaret:rl:" + hashlib.sha256(key.encode()).hexdigest()
        if mode == "check":
            oldest = self._redis.eval(_LUA_CHECK, 1, rkey, now, window, limit)
        elif mode == "record":
            self._redis.eval(_LUA_RECORD, 1, rkey, now, window, uuid.uuid4().hex)
            return 0
        else:
            oldest = self._redis.eval(_LUA, 1, rkey, now, window, limit, uuid.uuid4().hex)
        if oldest is None:
            return 0
        if isinstance(oldest, bytes):
            oldest = oldest.decode()
        return max(1, math.ceil(float(oldest) + window - now))

    def _hit_memory(self, key: str, limit: int, window: float, mode: str = "hit") -> int:
        now = self._mem_clock()
        with self._lock:
            self._calls += 1
            if self._calls % self._SWEEP_EVERY == 0:
                self._sweep(now)
            entry = self._hits.pop(key, None)  # re-insert below = most recent
            q = entry[0] if entry else deque()
            while q and q[0] <= now - window:
                q.popleft()
            retry = 0
            if mode == "record":
                q.append(now)
            elif len(q) >= limit:
                retry = max(1, math.ceil(q[0] + window - now))
            elif mode == "hit":
                q.append(now)
            self._hits[key] = (q, window)
            while len(self._hits) > self._max_keys:
                self._hits.pop(next(iter(self._hits)))
            return retry

    def _sweep(self, now: float) -> None:
        dead = [k for k, (q, w) in self._hits.items() if not q or q[-1] <= now - w]
        for k in dead:
            del self._hits[k]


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


def _normalize_ip(raw: str) -> str | None:
    """Return a canonical key for ``raw`` (IPv6 collapsed to its /64) or None."""
    try:
        addr = ipaddress.ip_address(raw.strip())
    except ValueError:
        return None
    if isinstance(addr, ipaddress.IPv6Address):
        if addr.ipv4_mapped is not None:
            return str(addr.ipv4_mapped)
        return str(ipaddress.ip_network(f"{addr}/64", strict=False).network_address) + "/64"
    return str(addr)


def client_ip(request: Request, settings: Settings | None = None) -> str:
    """Client address: socket peer, or forwarded-for only when trusted.

    With trust on, the entry ``forwarded_for_hops`` from the right is used. A
    header with fewer entries, or a non-IP token, falls back to the socket
    peer (the proxy's shared bucket) rather than anything client-controlled.
    """
    settings = settings or get_settings()
    peer = request.client.host if request.client else "unknown"
    peer_key = _normalize_ip(peer) or peer
    if not settings.trust_forwarded_for:
        return peer_key
    parts = [p.strip() for p in request.headers.get("x-forwarded-for", "").split(",") if p.strip()]
    hops = max(1, settings.forwarded_for_hops)
    if len(parts) < hops:
        return peer_key
    return _normalize_ip(parts[-hops]) or peer_key


def enforce_limit(request: Request, scope: str, subject: str, limit: int, window: int) -> None:
    """Raise 429 (with ``Retry-After``) when ``subject`` exceeded ``limit`` per ``window`` s."""
    settings = get_settings()
    if not settings.rate_limit_enabled or limit <= 0:
        return
    retry = get_rate_limiter(request).hit(f"{scope}:{subject}", limit, window)
    if retry:
        raise ApiError(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "too_many_requests_try_again_later",
            "too many requests, try again later",
            headers={"Retry-After": str(retry)},
        )


def peek_limit(request: Request, scope: str, subject: str, limit: int, window: int) -> int:
    """Seconds until ``subject`` drops below ``limit`` hits in ``window`` (0 = below it).

    Records nothing and never raises; 0 when limiting is off.
    """
    settings = get_settings()
    if not settings.rate_limit_enabled or limit <= 0:
        return 0
    return get_rate_limiter(request).hit(f"{scope}:{subject}", limit, window, mode="check")


def check_limit(request: Request, scope: str, subject: str, limit: int, window: int) -> None:
    """Raise 429 when ``subject`` already has ``limit`` hits in ``window``; records nothing."""
    retry = peek_limit(request, scope, subject, limit, window)
    if retry:
        raise ApiError(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "too_many_requests_try_again_later",
            "too many requests, try again later",
            headers={"Retry-After": str(retry)},
        )


def record_hit(request: Request, scope: str, subject: str, limit: int, window: int) -> None:
    """Count one hit for ``subject`` without checking (e.g. a failed login)."""
    settings = get_settings()
    if not settings.rate_limit_enabled or limit <= 0:
        return
    get_rate_limiter(request).hit(f"{scope}:{subject}", limit, window, mode="record")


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


def _rate_limit_headers(state: RateLimitState) -> dict[str, str]:
    return {
        "X-RateLimit-Limit": str(state.limit),
        "X-RateLimit-Remaining": str(state.remaining),
        "X-RateLimit-Reset": str(state.reset_after),
    }


def enforce_api_key_limit(request: Request, key_id: str) -> None:
    """Count one request for API key ``key_id``; 429 once its window is full.

    The window state is left on ``request.state.rate_limit_headers`` for
    :class:`RateLimitHeadersMiddleware` to put on the response.
    """
    settings = get_settings()
    limit = settings.rate_limit_api_key
    if not settings.rate_limit_enabled or limit <= 0:
        return
    state = get_rate_limiter(request).consume(
        f"apikey:{key_id}", limit, settings.rate_limit_api_key_window_seconds
    )
    headers = _rate_limit_headers(state)
    request.state.rate_limit_headers = headers
    if not state.allowed:
        raise ApiError(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "api_key_rate_limit_exceeded_retry_after",
            "API key rate limit exceeded, retry after the Retry-After delay",
            headers={**headers, "Retry-After": str(state.reset_after)},
        )


class RateLimitHeadersMiddleware:
    """Pure ASGI middleware adding ``X-RateLimit-*`` to API-key responses.

    Reads what :func:`enforce_api_key_limit` stored in the request state
    (``scope["state"]``, shared with ``request.state``); headers already set
    on the response (the 429 carries its own) are left alone. Pure ASGI so
    streaming and file responses get the headers too.
    """

    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        state = scope.setdefault("state", {})

        async def send_with_headers(message: Any) -> None:
            if message["type"] == "http.response.start":
                extra = state.get("rate_limit_headers")
                if extra:
                    raw = list(message.get("headers", []))
                    present = {k.lower() for k, _ in raw}
                    for name, value in extra.items():
                        if name.lower().encode() not in present:
                            raw.append((name.lower().encode(), value.encode()))
                    message = {**message, "headers": raw}
            await send(message)

        await self.app(scope, receive, send_with_headers)
