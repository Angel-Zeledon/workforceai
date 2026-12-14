"""``Idempotency-Key`` support for the create-style public API routes.

A client that retries ``POST /experiments/{id}/runs`` or
``POST /deployments/{ref}/batch`` after a timeout must not queue the work
twice. Sending the same ``Idempotency-Key`` header makes the retry return the
resource the first request created (its *current* state) instead of a new
one, flagged with ``Idempotent-Replayed: true``.

Records are scoped per user and route and hold only the created resource id
plus a fingerprint of the request: reusing a key with a different request is a
422, and a retry that arrives while the first request is still running gets a
409. While a request runs its claim is a *pending* marker that lives only
``Settings.idempotency_pending_ttl_seconds`` (120 s by default, refreshed by
:meth:`Idempotency.touch` on long steps), so a request that crashed mid-way
blocks retries for at most that long; only a completed request is remembered
for ``Settings.idempotency_ttl_seconds`` (24 h).

Storage is Redis when ``PYCARET_RUNS_BACKEND=redis`` (shared by every API
process) and a bounded in-process dict otherwise (one process only: run a
single API worker without Redis). With Redis configured, a Redis error fails
the request with 503 rather than falling back to a second store, so a claim
and its completion can never land in different stores.
"""

from __future__ import annotations

import hashlib
import json
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass
from threading import Lock
from typing import Any, Protocol

from fastapi import HTTPException, Request, status

from pycaret_server.config import get_settings
from pycaret_server.errors import ApiError

logger = logging.getLogger(__name__)

HEADER = "Idempotency-Key"
REPLAYED_HEADER = "Idempotent-Replayed"
_MAX_KEY_LEN = 255
_PENDING = "__pending__"


class _Store(Protocol):
    def claim(self, key: str, value: str, ttl: int) -> str | None: ...
    def put(self, key: str, value: str, ttl: int) -> None: ...
    def delete(self, key: str) -> None: ...


class StoreUnavailable(Exception):
    """The configured store could not answer (Redis down)."""


class MemoryStore:
    """In-process store with TTLs, a periodic sweep and a hard size cap.

    Once ``max_rows`` is reached the oldest-written rows are evicted first,
    so memory stays bounded whatever a client sends.
    """

    _SWEEP_EVERY = 512

    def __init__(self, *, max_rows: int = 50_000, clock: Callable[[], float] | None = None) -> None:
        # key -> (expires_at, value); dict order = oldest write first.
        self._rows: dict[str, tuple[float, str]] = {}
        self._max_rows = max_rows
        self._clock = clock or time.monotonic
        self._calls = 0
        self._lock = Lock()

    def __len__(self) -> int:
        return len(self._rows)

    def _write(self, key: str, value: str, ttl: int, now: float) -> None:
        self._rows.pop(key, None)  # re-insert = newest
        self._rows[key] = (now + ttl, value)
        self._calls += 1
        if self._calls % self._SWEEP_EVERY == 0:
            for k in [k for k, (exp, _) in self._rows.items() if exp <= now]:
                del self._rows[k]
        while len(self._rows) > self._max_rows:
            self._rows.pop(next(iter(self._rows)))

    def claim(self, key: str, value: str, ttl: int) -> str | None:
        """Store ``value`` unless a live value exists; return that value."""
        with self._lock:
            now = self._clock()
            row = self._rows.get(key)
            if row is not None and row[0] > now:
                return row[1]
            self._write(key, value, ttl, now)
            return None

    def put(self, key: str, value: str, ttl: int) -> None:
        with self._lock:
            self._write(key, value, ttl, self._clock())

    def delete(self, key: str) -> None:
        with self._lock:
            self._rows.pop(key, None)


class RedisStore:
    """Redis-backed store; every client error raises :class:`StoreUnavailable`."""

    def __init__(self, client: Any) -> None:
        self._r = client

    def claim(self, key: str, value: str, ttl: int) -> str | None:
        for _attempt in range(3):
            try:
                if self._r.set(key, value, nx=True, ex=ttl):
                    return None
                existing = self._r.get(key)
            except Exception as exc:  # noqa: BLE001 - any client error
                raise StoreUnavailable from exc
            if existing is not None:
                return existing.decode() if isinstance(existing, bytes) else existing
            # Expired between SET NX and GET: try to claim again.
        raise StoreUnavailable("idempotency key kept expiring during claim")

    def put(self, key: str, value: str, ttl: int) -> None:
        try:
            self._r.set(key, value, ex=ttl)
        except Exception as exc:  # noqa: BLE001
            raise StoreUnavailable from exc

    def delete(self, key: str) -> None:
        try:
            self._r.delete(key)
        except Exception as exc:  # noqa: BLE001
            raise StoreUnavailable from exc


def _store(request: Request) -> _Store:
    store = getattr(request.app.state, "idempotency_store", None)
    if store is None:
        settings = get_settings()
        if settings.runs_backend == "redis":
            import redis  # optional dependency; required by the redis backend

            store = RedisStore(
                redis.Redis.from_url(
                    settings.redis_url, socket_timeout=0.5, socket_connect_timeout=0.5
                )
            )
        else:
            store = MemoryStore()
        request.app.state.idempotency_store = store
    return store


def _unavailable() -> HTTPException:
    return ApiError(
        status.HTTP_503_SERVICE_UNAVAILABLE,
        "header_store_unavailable_retry_later",
        f"{HEADER} store unavailable; retry later",
        headers={"Retry-After": "5"},
        header=HEADER,
    )


@dataclass
class Idempotency:
    """Handle returned by :func:`begin`.

    ``replay_id`` is set when the key already created a resource; the route
    returns it, or calls :meth:`reclaim` when it no longer exists. Otherwise
    the route does its work, calling :meth:`touch` between long steps, then
    :meth:`complete` (or :meth:`release` when it fails).
    """

    replay_id: str | None = None
    _store: Any = None
    _key: str | None = None
    _fingerprint: str = ""
    _ttl: int = 0
    _pending_ttl: int = 0

    def _put(self, resource_id: str, ttl: int) -> None:
        if self._store is None or self._key is None:
            return
        value = json.dumps({"fp": self._fingerprint, "id": resource_id})
        try:
            self._store.put(self._key, value, ttl)
        except StoreUnavailable:
            # The pending marker then simply expires (short TTL).
            logger.warning("idempotency: store unavailable while writing a key")

    def touch(self) -> None:
        """Extend the pending marker by another pending TTL."""
        if self.replay_id is None:
            self._put(_PENDING, self._pending_ttl)

    def reclaim(self) -> None:
        """The replayed resource is gone: own the key again and create anew."""
        self.replay_id = None
        self._put(_PENDING, self._pending_ttl)

    def complete(self, resource_id: str) -> None:
        self._put(resource_id, self._ttl)

    def release(self) -> None:
        if self._store is None or self._key is None:
            return
        try:
            self._store.delete(self._key)
        except StoreUnavailable:
            logger.warning("idempotency: store unavailable while releasing a key")


def begin(
    request: Request, *, user_id: str, route: str, key: str | None, fingerprint: Any
) -> Idempotency:
    """Claim ``key`` for ``(user_id, route)``, or report what it already created.

    ``key`` ``None`` (header absent) disables the mechanism. Call it after the
    route's access checks so a replay never reveals a resource the caller may
    no longer see.
    """
    if key is None:
        return Idempotency()
    key = key.strip()
    if not key or len(key) > _MAX_KEY_LEN:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "header_must_be_1_max_key_len",
            f"{HEADER} must be 1-{_MAX_KEY_LEN} characters",
            header=HEADER,
            max_key_len=_MAX_KEY_LEN,
        )
    fp = hashlib.sha256(json.dumps(fingerprint, sort_keys=True, default=str).encode()).hexdigest()
    settings = get_settings()
    try:
        store = _store(request)
    except Exception as exc:  # noqa: BLE001 - missing redis package / bad URL
        logger.warning("idempotency: store unavailable", exc_info=True)
        raise _unavailable() from exc
    skey = "pycaret:idem:" + hashlib.sha256(f"{user_id}\0{route}\0{key}".encode()).hexdigest()
    handle = Idempotency(
        _store=store,
        _key=skey,
        _fingerprint=fp,
        _ttl=settings.idempotency_ttl_seconds,
        _pending_ttl=settings.idempotency_pending_ttl_seconds,
    )
    pending = json.dumps({"fp": fp, "id": _PENDING})
    try:
        existing = store.claim(skey, pending, settings.idempotency_pending_ttl_seconds)
    except StoreUnavailable as exc:
        logger.warning("idempotency: store unavailable", exc_info=True)
        raise _unavailable() from exc
    if existing is None:
        return handle
    row = json.loads(existing)
    if row.get("fp") != fp:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "header_was_already_used_with_a_different",
            f"{HEADER} was already used with a different request",
            header=HEADER,
        )
    if row.get("id") == _PENDING:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "a_request_with_this_header_is_still",
            f"a request with this {HEADER} is still being processed; retry shortly",
            headers={"Retry-After": "2"},
            header=HEADER,
        )
    handle.replay_id = row["id"]
    return handle
