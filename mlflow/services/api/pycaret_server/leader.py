"""Named leader leases for work that must run on one API replica at a time.

Two interchangeable backends share one small interface:

* **Redis** (``PYCARET_LEADER_REDIS_URL``, or ``PYCARET_REDIS_URL`` when
  ``PYCARET_RUNS_BACKEND=redis``): ``SET name token NX PX ttl`` takes the lease, a Lua
  script renews and another releases, both only while the stored token is ours
  (compare-and-delete), so a slow ex-leader can never extend or free a successor's lease.
* **Database** (default): one row per name in ``scheduler_leases`` taken with a single
  compare-and-set ``UPDATE`` (or an ``INSERT``), identical on SQLite and PostgreSQL.
  ``epoch`` grows by one every time the lease changes hands (a fencing counter).

Both also offer :meth:`LeaderBackend.claim`, a first-writer-wins marker used to make a
fire time at-most-once even if two processes briefly both believe they lead.

``try_acquire(name, ttl)`` takes the lease or renews it when we already hold it;
``renew`` only extends a lease we still hold; ``release`` gives it up. A Redis error
raises: callers treat it as "not the leader" (safe side: at-most-once beats at-least-once).
"""

from __future__ import annotations

import logging
import os
import socket
import threading
import time
import uuid
from abc import ABC, abstractmethod
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

_log = logging.getLogger(__name__)

#: Unique per process (and per restart): host, pid and a random suffix.
PROCESS_ID = f"{socket.gethostname()[:40]}:{os.getpid()}:{uuid.uuid4().hex[:8]}"

_KEY_PREFIX = "mlflow-es:leader:"


class LeaderBackend(ABC):
    """Interface every lease store implements."""

    kind = "abstract"

    @abstractmethod
    def acquire(self, name: str, holder: str, ttl_seconds: float) -> bool:
        """Take the lease, or renew it when ``holder`` already owns it."""

    @abstractmethod
    def renew(self, name: str, holder: str, ttl_seconds: float) -> bool:
        """Extend the lease only if ``holder`` still owns it and it has not expired."""

    @abstractmethod
    def release(self, name: str, holder: str) -> bool:
        """Free the lease if ``holder`` owns it."""

    @abstractmethod
    def holder(self, name: str) -> str | None:
        """Current live holder or ``None``."""

    @abstractmethod
    def claim(self, key: str, holder: str, ttl_seconds: float) -> bool:
        """``True`` for the first claim of ``key``; ``False`` for any later one."""


# ------------------------------------------------------------------ memory


class MemoryLeaderBackend(LeaderBackend):
    """In-process store (tests, and the reference semantics for the other two)."""

    kind = "memory"

    def __init__(self, clock: Callable[[], float] = time.time) -> None:
        self._clock = clock
        self._lock = threading.Lock()
        self._leases: dict[str, tuple[str, float]] = {}
        self._claims: dict[str, float] = {}

    def _live(self, name: str) -> tuple[str, float] | None:
        cur = self._leases.get(name)
        if cur is not None and cur[1] <= self._clock():
            self._leases.pop(name, None)
            return None
        return cur

    def acquire(self, name: str, holder: str, ttl_seconds: float) -> bool:
        with self._lock:
            cur = self._live(name)
            if cur is None or cur[0] == holder:
                self._leases[name] = (holder, self._clock() + ttl_seconds)
                return True
            return False

    def renew(self, name: str, holder: str, ttl_seconds: float) -> bool:
        with self._lock:
            cur = self._live(name)
            if cur is not None and cur[0] == holder:
                self._leases[name] = (holder, self._clock() + ttl_seconds)
                return True
            return False

    def release(self, name: str, holder: str) -> bool:
        with self._lock:
            cur = self._live(name)
            if cur is not None and cur[0] == holder:
                del self._leases[name]
                return True
            return False

    def holder(self, name: str) -> str | None:
        with self._lock:
            cur = self._live(name)
            return cur[0] if cur else None

    def claim(self, key: str, holder: str, ttl_seconds: float) -> bool:
        with self._lock:
            now = self._clock()
            exp = self._claims.get(key)
            if exp is not None and exp > now:
                return False
            self._claims[key] = now + ttl_seconds
            return True


# ------------------------------------------------------------------- redis

_RENEW_LUA = """
if redis.call('GET', KEYS[1]) == ARGV[1] then
  return redis.call('PEXPIRE', KEYS[1], ARGV[2])
end
return 0
"""

_RELEASE_LUA = """
if redis.call('GET', KEYS[1]) == ARGV[1] then
  return redis.call('DEL', KEYS[1])
end
return 0
"""


class RedisLeaderBackend(LeaderBackend):
    """Lease in one Redis key whose value is the holder's random token."""

    kind = "redis"

    def __init__(self, client: Any) -> None:
        self._r = client

    @staticmethod
    def _key(name: str) -> str:
        return f"{_KEY_PREFIX}{name}"

    @staticmethod
    def _px(ttl_seconds: float) -> int:
        return max(1, int(ttl_seconds * 1000))

    def acquire(self, name: str, holder: str, ttl_seconds: float) -> bool:
        if self._r.set(self._key(name), holder, nx=True, px=self._px(ttl_seconds)):
            return True
        return self.renew(name, holder, ttl_seconds)

    def renew(self, name: str, holder: str, ttl_seconds: float) -> bool:
        return bool(self._r.eval(_RENEW_LUA, 1, self._key(name), holder, self._px(ttl_seconds)))

    def release(self, name: str, holder: str) -> bool:
        return bool(self._r.eval(_RELEASE_LUA, 1, self._key(name), holder))

    def holder(self, name: str) -> str | None:
        v = self._r.get(self._key(name))
        if v is None:
            return None
        return v.decode() if isinstance(v, bytes) else str(v)

    def claim(self, key: str, holder: str, ttl_seconds: float) -> bool:
        return bool(self._r.set(f"{_KEY_PREFIX}claim:{key}", holder, nx=True, px=self._px(ttl_seconds)))


# ---------------------------------------------------------------- database


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


class DbLeaderBackend(LeaderBackend):
    """Lease rows in ``scheduler_leases`` (the always-available fallback)."""

    kind = "db"

    def __init__(self, clock: Callable[[], datetime] | None = None) -> None:
        self._clock = clock or (lambda: datetime.now(UTC))

    def acquire(self, name: str, holder: str, ttl_seconds: float, *, now: datetime | None = None) -> bool:
        from sqlalchemy import case, or_, update
        from sqlalchemy.exc import IntegrityError

        from pycaret_server.db import get_session
        from pycaret_server.pipedag.models import SchedulerLease as L

        now = now or self._clock()
        expires = now + timedelta(seconds=ttl_seconds)
        with get_session() as s:
            res = s.execute(
                update(L)
                .where(L.name == name, or_(L.holder == holder, L.expires_at < now))
                .values(
                    acquired_at=case((L.holder == holder, L.acquired_at), else_=now),
                    epoch=case((L.holder == holder, L.epoch), else_=L.epoch + 1),
                    holder=holder,
                    expires_at=expires,
                )
            )
            if res.rowcount:
                s.commit()
                return True
            s.add(L(name=name, holder=holder, acquired_at=now, expires_at=expires, epoch=1))
            try:
                s.commit()
                return True
            except IntegrityError:
                s.rollback()
                return False

    def renew(self, name: str, holder: str, ttl_seconds: float) -> bool:
        from sqlalchemy import update

        from pycaret_server.db import get_session
        from pycaret_server.pipedag.models import SchedulerLease as L

        now = self._clock()
        with get_session() as s:
            res = s.execute(
                update(L)
                .where(L.name == name, L.holder == holder, L.expires_at >= now)
                .values(expires_at=now + timedelta(seconds=ttl_seconds))
            )
            s.commit()
            return bool(res.rowcount)

    def release(self, name: str, holder: str) -> bool:
        from sqlalchemy import update

        from pycaret_server.db import get_session
        from pycaret_server.pipedag.models import SchedulerLease as L

        with get_session() as s:
            res = s.execute(
                update(L).where(L.name == name, L.holder == holder).values(expires_at=self._clock() - timedelta(seconds=1))
            )
            s.commit()
            return bool(res.rowcount)

    def holder(self, name: str) -> str | None:
        from pycaret_server.db import get_session
        from pycaret_server.pipedag.models import SchedulerLease as L

        with get_session() as s:
            row = s.get(L, name)
            if row is None or _aware(row.expires_at) <= self._clock():
                return None
            return row.holder

    def claim(self, key: str, holder: str, ttl_seconds: float) -> bool:
        from sqlalchemy.exc import IntegrityError

        from pycaret_server.db import get_session
        from pycaret_server.pipedag.models import SchedulerTick

        job_id, _, slot = key.rpartition("|")
        with get_session() as s:
            s.add(SchedulerTick(job_id=job_id, slot=slot, holder=holder, claimed_at=self._clock()))
            try:
                s.commit()
                return True
            except IntegrityError:
                s.rollback()
                return False


# ---------------------------------------------------------------- resolving

_backend: LeaderBackend | None = None
_backend_lock = threading.Lock()


def redis_url_for_leader() -> str | None:
    from pycaret_server.config import get_settings

    s = get_settings()
    explicit = getattr(s, "leader_redis_url", None)
    if explicit:
        return str(explicit)
    if s.runs_backend == "redis" and s.redis_url:
        return str(s.redis_url)
    return None


def get_backend() -> LeaderBackend:
    """Redis when a URL is configured and usable, else the database."""
    global _backend
    with _backend_lock:
        if _backend is None:
            url = redis_url_for_leader()
            if url:
                try:
                    import redis

                    _backend = RedisLeaderBackend(
                        redis.Redis.from_url(url, socket_timeout=1.0, socket_connect_timeout=1.0)
                    )
                except Exception:  # noqa: BLE001 - redis package missing / bad URL
                    _log.warning("leader lock: redis unavailable, using the database lease", exc_info=True)
            if _backend is None:
                _backend = DbLeaderBackend()
        return _backend


def set_backend(backend: LeaderBackend | None) -> None:
    """Install a backend (tests) or ``None`` to re-resolve from settings."""
    global _backend
    with _backend_lock:
        _backend = backend


def try_acquire(name: str, ttl: float, holder: str | None = None) -> bool:
    return get_backend().acquire(name, holder or PROCESS_ID, ttl)


def renew(name: str, ttl: float, holder: str | None = None) -> bool:
    return get_backend().renew(name, holder or PROCESS_ID, ttl)


def release(name: str, holder: str | None = None) -> bool:
    return get_backend().release(name, holder or PROCESS_ID)
