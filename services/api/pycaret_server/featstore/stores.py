"""Online store backends: the application database table, or Redis.

Both keep, per feature view, the newest values of every entity keyed by its canonical entity
key (see ``definition.entity_key``). A view picks its backend (``FeatureView.online_store``):

``db``
    Table ``feature_online_rows`` (indexed on ``(feature_view_id, entity_key)``): one indexed
    read per lookup, nothing else to run.
``redis``
    One Redis hash per view and *generation* (``mymlflow:fs:<workspace>:<view>:<generation>``,
    field = entity key, value = compact JSON). A refresh writes the next generation in full,
    switches ``FeatureView.redis_generation`` in the same database transaction that records the
    refresh and then deletes the old hash, so readers see the old or the new set, never half.
    A lookup is one ``HMGET``.

A small in-process cache (:class:`RowCache`) sits in front of both for hot keys
(``feature_cache_seconds``); it is keyed by the view's refresh time, so a refresh makes every
older entry unreachable at once.
"""

from __future__ import annotations

import json
import logging
import threading
import time
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from fastapi import status
from sqlalchemy import delete, insert, select
from sqlalchemy.orm import Session

from pycaret_server.config import get_settings
from pycaret_server.db import FeatureOnlineRow, FeatureView
from pycaret_server.errors import ApiError

_log = logging.getLogger(__name__)

KINDS = ("db", "redis")
_CHUNK = 500
_WRITE_CHUNK = 1000


@dataclass
class OnlineValue:
    """What a lookup returns for one entity."""

    values: dict[str, Any]
    event_at: datetime | None = None
    materialized_at: datetime | None = None


@dataclass
class Record:
    """One entity to publish."""

    entity_key: str
    values: dict[str, Any]
    event_at: datetime | None = None


@dataclass
class Published:
    """Outcome of replacing a view's whole set."""

    deleted: int = 0
    finalize: Callable[[], None] = field(default=lambda: None)
    abort: Callable[[], None] = field(default=lambda: None)


def _aware(v: datetime | None) -> datetime | None:
    if v is not None and v.tzinfo is None:
        return v.replace(tzinfo=UTC)
    return v


def _iso(v: datetime | None) -> str | None:
    v = _aware(v)
    return v.isoformat() if v is not None else None


def _parse(v: str | None) -> datetime | None:
    if not v:
        return None
    try:
        return _aware(datetime.fromisoformat(v))
    except ValueError:
        return None


# ------------------------------------------------------------------- the cache


class RowCache:
    """A bounded, short-lived cache of online values (hits and misses) for hot keys."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._data: OrderedDict[tuple[str, str, str], tuple[float, OnlineValue | None]] = OrderedDict()
        self.hits = 0
        self.misses = 0

    @staticmethod
    def _ttl() -> float:
        return float(get_settings().feature_cache_seconds)

    @staticmethod
    def token(view: FeatureView) -> str:
        return f"{view.online_store}:{view.redis_generation}:{_iso(view.last_materialized_at)}"

    def get(self, view: FeatureView, key: str) -> tuple[bool, OnlineValue | None]:
        if self._ttl() <= 0:
            return False, None
        k = (view.id, self.token(view), key)
        with self._lock:
            hit = self._data.get(k)
            if hit is None or hit[0] < time.monotonic():
                if hit is not None:
                    self._data.pop(k, None)
                self.misses += 1
                return False, None
            self.hits += 1
            return True, hit[1]

    def put(self, view: FeatureView, key: str, value: OnlineValue | None) -> None:
        ttl = self._ttl()
        cap = int(get_settings().feature_cache_max_entries)
        if ttl <= 0 or cap <= 0:
            return
        with self._lock:
            self._data[(view.id, self.token(view), key)] = (time.monotonic() + ttl, value)
            if len(self._data) > cap:
                for _ in range(max(1, cap // 10)):
                    self._data.popitem(last=False)

    def invalidate(self, view_id: str) -> None:
        with self._lock:
            for k in [k for k in self._data if k[0] == view_id]:
                self._data.pop(k, None)

    def clear(self) -> None:
        with self._lock:
            self._data.clear()
            self.hits = self.misses = 0

    def stats(self) -> dict[str, int]:
        with self._lock:
            return {"entries": len(self._data), "hits": self.hits, "misses": self.misses}


CACHE = RowCache()


# --------------------------------------------------------------------- the db


class DbStore:
    kind = "db"

    def fetch(self, db: Session, view: FeatureView, keys: list[str]) -> dict[str, OnlineValue]:
        out: dict[str, OnlineValue] = {}
        uniq = sorted(set(keys))
        for i in range(0, len(uniq), _CHUNK):
            chunk = uniq[i : i + _CHUNK]
            for row in db.scalars(
                select(FeatureOnlineRow).where(
                    FeatureOnlineRow.feature_view_id == view.id,
                    FeatureOnlineRow.entity_key.in_(chunk),
                )
            ):
                out[row.entity_key] = OnlineValue(
                    dict(row.values or {}), _aware(row.event_at), _aware(row.materialized_at)
                )
        return out

    def publish(self, db: Session, view: FeatureView, records: list[Record], now: datetime) -> Published:
        import uuid

        old_keys = set(
            db.scalars(
                select(FeatureOnlineRow.entity_key).where(FeatureOnlineRow.feature_view_id == view.id)
            ).all()
        )
        db.execute(delete(FeatureOnlineRow).where(FeatureOnlineRow.feature_view_id == view.id))
        rows = [
            {
                "id": str(uuid.uuid4()),
                "feature_view_id": view.id,
                "workspace_id": view.workspace_id,
                "entity_key": r.entity_key,
                "values": r.values,
                "event_at": r.event_at,
                "materialized_at": now,
            }
            for r in records
        ]
        for i in range(0, len(rows), _WRITE_CHUNK):
            db.execute(insert(FeatureOnlineRow), rows[i : i + _WRITE_CHUNK])
        return Published(deleted=len(old_keys - {r.entity_key for r in records}))

    def upsert(self, db: Session, view: FeatureView, records: list[Record], now: datetime) -> int:
        """Insert or update ``records`` (already merged by the caller); returns how many keys are new."""
        import uuid

        existing = {
            row.entity_key: row
            for row in db.scalars(
                select(FeatureOnlineRow).where(
                    FeatureOnlineRow.feature_view_id == view.id,
                    FeatureOnlineRow.entity_key.in_([r.entity_key for r in records]),
                )
            )
        }
        added = 0
        for r in records:
            row = existing.get(r.entity_key)
            if row is None:
                db.add(
                    FeatureOnlineRow(
                        id=str(uuid.uuid4()),
                        feature_view_id=view.id,
                        workspace_id=view.workspace_id,
                        entity_key=r.entity_key,
                        values=r.values,
                        event_at=r.event_at,
                        materialized_at=now,
                    )
                )
                added += 1
            else:
                row.values = r.values
                row.event_at = r.event_at
                row.materialized_at = now
        db.flush()
        return added

    def clear(self, db: Session, view: FeatureView) -> None:
        db.execute(delete(FeatureOnlineRow).where(FeatureOnlineRow.feature_view_id == view.id))

    def count(self, db: Session, view: FeatureView) -> int:
        from sqlalchemy import func

        return int(
            db.scalar(
                select(func.count())
                .select_from(FeatureOnlineRow)
                .where(FeatureOnlineRow.feature_view_id == view.id)
            )
            or 0
        )

    def sample_keys(self, db: Session, view: FeatureView, n: int) -> list[str]:
        return list(
            db.scalars(
                select(FeatureOnlineRow.entity_key).where(FeatureOnlineRow.feature_view_id == view.id).limit(n)
            ).all()
        )


# ------------------------------------------------------------------- redis


def redis_url() -> str | None:
    """The Redis the feature store uses: ``feature_redis_url``, else the platform Redis when it runs one."""
    s = get_settings()
    if s.feature_redis_url:
        return s.feature_redis_url
    return s.redis_url if s.runs_backend == "redis" else None


def _new_client(url: str) -> Any:
    from pycaret_server.serving_ops.streams.sources import SourceUnavailable, redis_client

    try:
        return redis_client(url)
    except SourceUnavailable as exc:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "featstore_redis_unavailable",
            "Redis is not available for the online store on this server (no Redis address configured, "
            "or the redis package is missing)",
        ) from exc


#: Tests replace this to run against an in-memory fake.
_client_factory: Callable[[str], Any] = _new_client
_clients: dict[str, Any] = {}
_clients_lock = threading.Lock()


def redis_client() -> Any:
    url = redis_url()
    if not url:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "featstore_redis_unavailable",
            "Redis is not available for the online store on this server (no Redis address configured, "
            "or the redis package is missing)",
        )
    with _clients_lock:
        c = _clients.get(url)
        if c is None:
            c = _client_factory(url)
            _clients[url] = c
        return c


def reset_clients() -> None:
    with _clients_lock:
        _clients.clear()


def redis_status() -> dict[str, Any]:
    """``{available, reason}`` for the backends endpoint (pings Redis)."""
    url = redis_url()
    if not url:
        return {"available": False, "reason": "not_configured"}
    try:
        import importlib.util

        if _client_factory is _new_client and importlib.util.find_spec("redis") is None:
            return {"available": False, "reason": "package_missing"}
        redis_client().ping()
    except ApiError:
        return {"available": False, "reason": "package_missing"}
    except Exception:  # noqa: BLE001
        return {"available": False, "reason": "unreachable"}
    return {"available": True, "reason": None}


def _hash_name(view: FeatureView, generation: int | None = None) -> str:
    g = view.redis_generation if generation is None else generation
    return f"mymlflow:fs:{view.workspace_id}:{view.id}:{g}"


def _encode(r: Record, now: datetime) -> str:
    return json.dumps(
        {"v": r.values, "e": _iso(r.event_at), "m": _iso(now)}, separators=(",", ":"), default=str
    )


def _decode(raw: Any) -> OnlineValue | None:
    if raw is None:
        return None
    try:
        text = raw.decode() if isinstance(raw, bytes | bytearray) else raw
        d = json.loads(text)
    except (ValueError, UnicodeDecodeError):
        return None
    return OnlineValue(dict(d.get("v") or {}), _parse(d.get("e")), _parse(d.get("m")))


class RedisStore:
    kind = "redis"

    def fetch(self, db: Session, view: FeatureView, keys: list[str]) -> dict[str, OnlineValue]:
        out: dict[str, OnlineValue] = {}
        if not view.redis_generation:
            return out
        uniq = sorted(set(keys))
        r = redis_client()
        name = _hash_name(view)
        try:
            for i in range(0, len(uniq), _CHUNK):
                chunk = uniq[i : i + _CHUNK]
                for k, raw in zip(chunk, r.hmget(name, chunk), strict=True):
                    v = _decode(raw)
                    if v is not None:
                        out[k] = v
        except ApiError:
            raise
        except Exception as exc:  # noqa: BLE001 - a Redis outage must not look like "no data"
            _log.warning("online store read of %s failed", view.id, exc_info=True)
            raise ApiError(
                status.HTTP_503_SERVICE_UNAVAILABLE,
                "featstore_redis_unreachable",
                "the online store (Redis) could not be reached; try again in a moment",
            ) from exc
        return out

    def publish(self, db: Session, view: FeatureView, records: list[Record], now: datetime) -> Published:
        r = redis_client()
        old_gen = view.redis_generation
        new_gen = old_gen + 1
        new_name, old_name = _hash_name(view, new_gen), _hash_name(view, old_gen)
        try:
            r.unlink(new_name)  # a leftover of an earlier failed refresh
            for i in range(0, len(records), _WRITE_CHUNK):
                chunk = records[i : i + _WRITE_CHUNK]
                r.hset(new_name, mapping={c.entity_key: _encode(c, now) for c in chunk})
            deleted = 0
            if old_gen:
                new_keys = {c.entity_key for c in records}
                for field_name, _v in r.hscan_iter(old_name, count=1000):
                    k = field_name.decode() if isinstance(field_name, bytes) else field_name
                    if k not in new_keys:
                        deleted += 1
        except ApiError:
            raise
        except Exception as exc:  # noqa: BLE001
            _log.warning("online store write of %s failed", view.id, exc_info=True)
            try:
                r.unlink(new_name)
            except Exception:  # noqa: BLE001
                pass
            raise ApiError(
                status.HTTP_503_SERVICE_UNAVAILABLE,
                "featstore_redis_unreachable",
                "the online store (Redis) could not be reached; try again in a moment",
            ) from exc
        view.redis_generation = new_gen

        def finalize() -> None:
            if old_gen:
                try:
                    r.unlink(old_name)
                except Exception:  # noqa: BLE001
                    _log.warning("could not delete the old online generation of %s", view.id)

        def abort() -> None:
            try:
                r.unlink(new_name)
            except Exception:  # noqa: BLE001
                pass

        return Published(deleted=deleted, finalize=finalize, abort=abort)

    def upsert(self, db: Session, view: FeatureView, records: list[Record], now: datetime) -> int:
        r = redis_client()
        if not view.redis_generation:
            view.redis_generation = 1
        name = _hash_name(view)
        added = 0
        try:
            for i in range(0, len(records), _WRITE_CHUNK):
                chunk = records[i : i + _WRITE_CHUNK]
                added += int(r.hset(name, mapping={c.entity_key: _encode(c, now) for c in chunk}) or 0)
        except Exception as exc:  # noqa: BLE001
            _log.warning("online store upsert of %s failed", view.id, exc_info=True)
            raise ApiError(
                status.HTTP_503_SERVICE_UNAVAILABLE,
                "featstore_redis_unreachable",
                "the online store (Redis) could not be reached; try again in a moment",
            ) from exc
        return added

    def clear(self, db: Session, view: FeatureView) -> None:
        if not view.redis_generation:
            return
        try:
            redis_client().unlink(_hash_name(view))
        except Exception:  # noqa: BLE001 - nothing to serve either way
            _log.warning("could not clear the online store of %s", view.id)
        view.redis_generation = 0

    def count(self, db: Session, view: FeatureView) -> int:
        if not view.redis_generation:
            return 0
        return int(redis_client().hlen(_hash_name(view)) or 0)

    def sample_keys(self, db: Session, view: FeatureView, n: int) -> list[str]:
        if not view.redis_generation:
            return []
        out: list[str] = []
        for field_name, _v in redis_client().hscan_iter(_hash_name(view), count=max(10, n)):
            out.append(field_name.decode() if isinstance(field_name, bytes) else field_name)
            if len(out) >= n:
                break
        return out


_DB = DbStore()
_REDIS = RedisStore()


def store_for(view: FeatureView) -> DbStore | RedisStore:
    return _REDIS if view.online_store == "redis" else _DB


def fetch_cached(db: Session, view: FeatureView, keys: list[str]) -> dict[str, OnlineValue]:
    """Online values by key through the cache (a miss is cached too)."""
    out: dict[str, OnlineValue] = {}
    todo: list[str] = []
    for k in sorted(set(keys)):
        hit, val = CACHE.get(view, k)
        if hit:
            if val is not None:
                out[k] = val
        else:
            todo.append(k)
    if todo:
        got = store_for(view).fetch(db, view, todo)
        for k in todo:
            CACHE.put(view, k, got.get(k))
        out.update(got)
    return out
