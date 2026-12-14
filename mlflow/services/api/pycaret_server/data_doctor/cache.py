"""Process-local cache of data doctor reports, per data source version.

Keyed by the data source, then by ``(stamp, target, task, doctor version)``;
``stamp`` is the upload's ``(mtime_ns, size)`` or ``"remote"``. Cleared with the
profile cache (``invalidate_profile_cache``) whenever the data is refreshed,
replaced or deleted. Dismissals are never cached.
"""

from __future__ import annotations

import threading
import time
from typing import Any

_LOCK = threading.Lock()
_CACHE: dict[str, dict[tuple, dict[str, Any]]] = {}
MAX_SOURCES = 256
MAX_VARIANTS = 8
#: (data source, key) -> monotonic time stored; only consulted when a TTL is set.
_AT: dict[tuple[str, tuple], float] = {}


def _ttl(key: tuple) -> int:
    """Seconds an entry may live: only for the stamps that cannot detect a change."""
    from pycaret_server.config import get_settings

    ttl = int(get_settings().shared_cache_ttl_seconds)
    stamp = key[0] if key else None
    weak = stamp == "remote" or (isinstance(stamp, tuple) and stamp[:1] == (0,))
    return ttl if weak else 0


def get(data_source_id: str, key: tuple) -> dict[str, Any] | None:
    ttl = _ttl(key)
    with _LOCK:
        hit = (_CACHE.get(data_source_id) or {}).get(key)
        if hit is not None and ttl and time.monotonic() - _AT.get((data_source_id, key), 0.0) > ttl:
            return None
        return hit


def put(data_source_id: str, key: tuple, report: dict[str, Any]) -> None:
    with _LOCK:
        if data_source_id not in _CACHE and len(_CACHE) >= MAX_SOURCES:
            _CACHE.pop(next(iter(_CACHE)))
        variants = _CACHE.setdefault(data_source_id, {})
        if key not in variants and len(variants) >= MAX_VARIANTS:
            variants.pop(next(iter(variants)))
        variants[key] = report
        _AT[(data_source_id, key)] = time.monotonic()


def clear(data_source_id: str) -> None:
    with _LOCK:
        _CACHE.pop(data_source_id, None)
        for k in [k for k in _AT if k[0] == data_source_id]:
            _AT.pop(k, None)
