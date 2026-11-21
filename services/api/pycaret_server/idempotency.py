"""``Idempotency-Key`` support for the create-style public API routes.

A client that retries ``POST /experiments/{id}/runs`` or
``POST /deployments/{ref}/batch`` after a timeout must not queue the work
twice. Sending the same ``Idempotency-Key`` header makes the retry return the
resource the first request created (its *current* state) instead of a new
one, flagged with ``Idempotent-Replayed: true``.

Records are scoped per user and route, live ``Settings.idempotency_ttl_seconds``
(24 h by default) and hold only the created resource id plus a fingerprint of
the request: reusing a key with a different body is a 422, and a retry that
arrives while the first request is still running gets a 409. Storage is Redis
when ``PYCARET_RUNS_BACKEND=redis`` (shared by every API process) and an
in-process dict otherwise; a Redis error degrades to the in-process store
rather than failing the request.
"""

from __future__ import annotations

import hashlib
import json
import logging
import time
from dataclasses import dataclass
from threading import Lock
from typing import Any

from fastapi import HTTPException, Request, status

from pycaret_server.config import get_settings

logger = logging.getLogger(__name__)

HEADER = "Idempotency-Key"
REPLAYED_HEADER = "Idempotent-Replayed"
_MAX_KEY_LEN = 255
_PENDING = "__pending__"


class _MemoryStore:
    def __init__(self) -> None:
        self._rows: dict[str, tuple[float, str]] = {}
        self._lock = Lock()

    def _live(self, key: str) -> str | None:
        row = self._rows.get(key)
        if row is None or row[0] <= time.monotonic():
            self._rows.pop(key, None)
            return None
        return row[1]

    def claim(self, key: str, value: str, ttl: int) -> str | None:
        """Store ``value`` unless a live value exists; return that value."""
        with self._lock:
            existing = self._live(key)
            if existing is not None:
                return existing
            self._rows[key] = (time.monotonic() + ttl, value)
            return None

    def put(self, key: str, value: str, ttl: int) -> None:
        with self._lock:
            self._rows[key] = (time.monotonic() + ttl, value)

    def delete(self, key: str) -> None:
        with self._lock:
            self._rows.pop(key, None)


class _RedisStore:
    def __init__(self, client: Any, fallback: _MemoryStore) -> None:
        self._r = client
        self._fallback = fallback

    def claim(self, key: str, value: str, ttl: int) -> str | None:
        try:
            if self._r.set(key, value, nx=True, ex=ttl):
                return None
            existing = self._r.get(key)
            return existing.decode() if isinstance(existing, bytes) else existing
        except Exception:  # noqa: BLE001 - degrade, never fail the request
            logger.warning("idempotency: redis error, using memory", exc_info=True)
            return self._fallback.claim(key, value, ttl)

    def put(self, key: str, value: str, ttl: int) -> None:
        try:
            self._r.set(key, value, ex=ttl)
        except Exception:  # noqa: BLE001
            self._fallback.put(key, value, ttl)

    def delete(self, key: str) -> None:
        try:
            self._r.delete(key)
        except Exception:  # noqa: BLE001
            self._fallback.delete(key)


def _store(request: Request) -> _MemoryStore | _RedisStore:
    store = getattr(request.app.state, "idempotency_store", None)
    if store is None:
        settings = get_settings()
        memory = _MemoryStore()
        store = memory
        if settings.runs_backend == "redis":
            try:
                import redis  # optional dependency; only for the redis backend

                client = redis.Redis.from_url(
                    settings.redis_url, socket_timeout=0.5, socket_connect_timeout=0.5
                )
                store = _RedisStore(client, memory)
            except Exception:  # noqa: BLE001
                logger.warning("idempotency: redis unavailable, using memory", exc_info=True)
        request.app.state.idempotency_store = store
    return store


@dataclass
class Idempotency:
    """Handle returned by :func:`begin`.

    ``replay_id`` is set when the key was already used for this request; the
    route returns that resource. Otherwise the route does its work and calls
    :meth:`complete` (or :meth:`release` when it fails).
    """

    replay_id: str | None = None
    _store: Any = None
    _key: str | None = None
    _fingerprint: str = ""
    _ttl: int = 0

    def complete(self, resource_id: str) -> None:
        if self._store is not None and self._key is not None:
            value = json.dumps({"fp": self._fingerprint, "id": resource_id})
            self._store.put(self._key, value, self._ttl)

    def release(self) -> None:
        if self._store is not None and self._key is not None:
            self._store.delete(self._key)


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
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            f"{HEADER} must be 1-{_MAX_KEY_LEN} characters",
        )
    fp = hashlib.sha256(json.dumps(fingerprint, sort_keys=True, default=str).encode()).hexdigest()
    ttl = get_settings().idempotency_ttl_seconds
    store = _store(request)
    skey = "pycaret:idem:" + hashlib.sha256(f"{user_id}\0{route}\0{key}".encode()).hexdigest()
    existing = store.claim(skey, json.dumps({"fp": fp, "id": _PENDING}), ttl)
    if existing is None:
        return Idempotency(_store=store, _key=skey, _fingerprint=fp, _ttl=ttl)
    row = json.loads(existing)
    if row.get("fp") != fp:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            f"{HEADER} was already used with a different request",
        )
    if row.get("id") == _PENDING:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"a request with this {HEADER} is still being processed; retry shortly",
        )
    return Idempotency(replay_id=row["id"])
