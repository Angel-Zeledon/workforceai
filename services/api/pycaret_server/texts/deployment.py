"""Is a deployment a text classifier, and how was it built? (cached per pipeline id)

A pipeline is immutable, so the answer never changes. The marker is the
``text_features`` block that the feature job writes into the training data
source and the run dispatch copies into the run snapshot (so a deployment
survives deletion of the original CSV).
"""

from __future__ import annotations

import threading
from typing import Any

_lock = threading.Lock()
_cache: dict[str, dict[str, Any] | None] = {}


def text_features_of(db: Any, deployment: Any) -> dict[str, Any] | None:
    """``{text_column, model_id, model_sha256, dim, classes, max_tokens, max_chars}`` or None."""
    pid = getattr(deployment, "pipeline_id", None)
    if not pid:
        return None
    with _lock:
        if pid in _cache:
            return _cache[pid]
    from pycaret_server.db import DataSource, Pipeline, Run

    info: dict[str, Any] | None = None
    pipe = db.get(Pipeline, pid)
    run = db.get(Run, pipe.origin_run_id) if pipe is not None and pipe.origin_run_id else None
    snap = (run.snapshot or {}) if run is not None else {}
    block = snap.get("text_features")
    if not isinstance(block, dict):
        ds_id = snap.get("data_source_id")
        ds = db.get(DataSource, ds_id) if ds_id else None
        block = (ds.config or {}).get("text_features") if ds is not None else None
    if isinstance(block, dict) and block.get("model_id") and block.get("text_column"):
        info = dict(block)
    if pipe is not None:  # a missing row is not cached: it may appear later
        with _lock:
            _cache[pid] = info
    return info


def reset_cache() -> None:
    with _lock:
        _cache.clear()
