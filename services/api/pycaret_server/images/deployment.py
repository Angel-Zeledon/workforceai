"""Is a deployment an image classifier, and how was it built?

A pipeline is immutable, so the answer for a pipeline id never changes and is
cached for the life of the process. The marker is the ``image_features`` block
that the feature job writes into the training data source's config (it names the
embedding model, so a deployment survives deletion of the images themselves).
"""

from __future__ import annotations

import threading
from typing import Any

_lock = threading.Lock()
_cache: dict[str, dict[str, Any] | None] = {}


def image_features_of(db: Any, deployment: Any) -> dict[str, Any] | None:
    """``{model_id, model_sha256, dim, classes, source_id}`` for an image deployment."""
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
    block = snap.get("image_features")
    if not isinstance(block, dict):
        ds_id = snap.get("data_source_id")
        ds = db.get(DataSource, ds_id) if ds_id else None
        block = (ds.config or {}).get("image_features") if ds is not None else None
    if isinstance(block, dict) and block.get("model_id"):
        info = dict(block)
    if pipe is not None:  # a missing row is not cached: it may appear later
        with _lock:
            _cache[pid] = info
    return info


def reset_cache() -> None:
    with _lock:
        _cache.clear()
