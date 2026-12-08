"""Process-local cache of data doctor reports, per data source version.

Keyed by the data source, then by ``(stamp, target, task, doctor version)``;
``stamp`` is the upload's ``(mtime_ns, size)`` or ``"remote"``. Cleared with the
profile cache (``invalidate_profile_cache``) whenever the data is refreshed,
replaced or deleted. Dismissals are never cached.
"""

from __future__ import annotations

import threading
from typing import Any

_LOCK = threading.Lock()
_CACHE: dict[str, dict[tuple, dict[str, Any]]] = {}
MAX_SOURCES = 256
MAX_VARIANTS = 8


def get(data_source_id: str, key: tuple) -> dict[str, Any] | None:
    with _LOCK:
        return (_CACHE.get(data_source_id) or {}).get(key)


def put(data_source_id: str, key: tuple, report: dict[str, Any]) -> None:
    with _LOCK:
        if data_source_id not in _CACHE and len(_CACHE) >= MAX_SOURCES:
            _CACHE.pop(next(iter(_CACHE)))
        variants = _CACHE.setdefault(data_source_id, {})
        if key not in variants and len(variants) >= MAX_VARIANTS:
            variants.pop(next(iter(variants)))
        variants[key] = report


def clear(data_source_id: str) -> None:
    with _LOCK:
        _CACHE.pop(data_source_id, None)
