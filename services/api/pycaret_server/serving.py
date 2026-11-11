"""In-process deployment registry.

A thin LRU-style cache that loads a fitted pipeline from disk on first
prediction and keeps it in memory until the deployment is deleted or the
process recycles. No out-of-process worker, no remote protocol — the whole
point of 4.0's serving story is "the same FastAPI process answers /predict
against the pipeline that was just trained".

The registry is a singleton. Tests reset it via `reset_registry()`.
"""

from __future__ import annotations

import logging
import threading
import time
from pathlib import Path
from typing import Any

import pandas as pd

_log = logging.getLogger("pycaret.serving")


class DeploymentRegistry:
    """Slug → loaded pipeline. All operations are thread-safe; prediction is
    hot-path so we trade a little lock contention for correctness."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        # slug -> (pipeline, source_path_when_loaded)
        self._loaded: dict[str, tuple[Any, str]] = {}
        # slug -> rolling latency list (last 100). Kept tiny; full histogram
        # would require a richer dependency we don't want in core.
        self._latencies: dict[str, list[float]] = {}

    # ------------------------------------------------------------ load / evict

    def get(self, slug: str, path: str) -> Any:
        """Return the loaded pipeline, loading from `path` if needed.

        If the cached entry was loaded from a different path (e.g. the
        deployment repointed at a new Pipeline row), reload from disk.
        """
        with self._lock:
            cached = self._loaded.get(slug)
            if cached and cached[1] == path:
                return cached[0]
        pipe = self._load(path)
        with self._lock:
            self._loaded[slug] = (pipe, path)
        return pipe

    def evict(self, slug: str) -> None:
        with self._lock:
            self._loaded.pop(slug, None)
            self._latencies.pop(slug, None)

    def clear(self) -> None:
        with self._lock:
            self._loaded.clear()
            self._latencies.clear()

    # --------------------------------------------------------------- predict

    def predict(self, slug: str, path: str, rows: list[dict]) -> tuple[list[dict], float]:
        """Predict a batch of row-dicts. Returns (predictions, latency_ms).

        For classification pipelines that expose ``predict_proba`` we attach
        ``probabilities`` (per-class likelihoods) and ``classes`` (the class
        labels in column order) to every row of the response. Pipelines
        without probability support fall back silently — the UI just
        renders the bare prediction.
        """
        if not rows:
            raise ValueError("rows must be a non-empty list of record dicts")
        pipe = self.get(slug, path)
        df = pd.DataFrame.from_records(rows)
        t0 = time.perf_counter()
        y = pipe.predict(df)
        # Pull probabilities when available — we never want a deploy that
        # *can* surface confidence to silently drop it.
        proba = None
        classes: list | None = None
        if hasattr(pipe, "predict_proba"):
            try:
                proba = pipe.predict_proba(df)
                classes = list(getattr(pipe, "classes_", []))
            except Exception:  # noqa: BLE001 — best effort; bare predict still works
                proba = None
                classes = None
        latency = (time.perf_counter() - t0) * 1000
        with self._lock:
            self._latencies.setdefault(slug, []).append(latency)
            # Cap the rolling window at 100 to bound memory.
            if len(self._latencies[slug]) > 100:
                self._latencies[slug] = self._latencies[slug][-100:]
        preds: list[dict] = []
        for i, v in enumerate(y):
            row: dict = {"index": i, "prediction": _jsonify(v)}
            if proba is not None and i < len(proba):
                row["probabilities"] = {
                    str(_jsonify(c)): float(proba[i][j])
                    for j, c in enumerate(classes or range(len(proba[i])))
                }
            preds.append(row)
        return preds, latency

    def predict_frame(self, slug: str, path: str, df: pd.DataFrame) -> tuple[pd.DataFrame, float]:
        """Vectorised batch prediction over a DataFrame.

        Returns ``(result, latency_ms)`` where ``result`` has the same index
        as ``df`` and a ``prediction`` column, plus one
        ``probability_<class>`` column per class when the pipeline exposes
        ``predict_proba``. Used by file-based batch jobs, where the
        row-dict round trip of :meth:`predict` would dominate the runtime.
        """
        pipe = self.get(slug, path)
        t0 = time.perf_counter()
        y = pipe.predict(df)
        out = pd.DataFrame({"prediction": list(y)}, index=df.index)
        if hasattr(pipe, "predict_proba"):
            try:
                proba = pipe.predict_proba(df)
                classes = list(getattr(pipe, "classes_", range(proba.shape[1])))
                for j, c in enumerate(classes):
                    out[f"probability_{_jsonify(c)}"] = proba[:, j]
            except Exception:  # noqa: BLE001 — best effort; bare predict still works
                _log.warning(
                    "predict_proba failed for slug %r; probabilities omitted", slug, exc_info=True
                )
        return out, (time.perf_counter() - t0) * 1000

    def input_columns(self, slug: str, path: str) -> list[str] | None:
        """Feature names the loaded pipeline was fitted on, if it records them.

        Reads sklearn's ``feature_names_in_`` from the pipeline, falling back
        to its first step. ``None`` means the pipeline does not expose a
        schema (callers then skip column validation).
        """
        pipe = self.get(slug, path)
        candidates = [pipe]
        steps = getattr(pipe, "steps", None)
        if steps:
            candidates.append(steps[0][1])
        for obj in candidates:
            names = getattr(obj, "feature_names_in_", None)
            if names is not None:
                return [str(n) for n in names]
        return None

    def latency_percentiles(self, slug: str) -> tuple[float | None, float | None]:
        """Rough p50/p95 over the last 100 predictions. ``None`` until we have
        samples."""
        with self._lock:
            samples = list(self._latencies.get(slug, []))
        if not samples:
            return None, None
        samples.sort()
        n = len(samples)
        p50 = samples[int(n * 0.5)]
        p95 = samples[min(n - 1, int(n * 0.95))]
        return p50, p95

    # ------------------------------------------------------------- internals

    def _load(self, path: str) -> Any:
        """Unpickle a Pipeline. Phase 2 aware: routes ``file://`` /
        ``s3://`` URIs through the ObjectStore and falls back to a bare
        filesystem path for pre-Phase-2 DB rows."""
        try:
            import cloudpickle
        except ImportError:
            import pickle as cloudpickle  # type: ignore[no-redef]
        if "://" in path:
            from pycaret_server.storage import get_object_store

            try:
                return cloudpickle.loads(get_object_store().get_bytes(path))
            except Exception as exc:  # noqa: BLE001
                raise FileNotFoundError(f"pipeline artifact not found: {path}") from exc
        p = Path(path)
        if not p.is_file():
            raise FileNotFoundError(f"pipeline artifact not found: {path}")
        return cloudpickle.loads(p.read_bytes())


def _jsonify(v: Any) -> Any:
    """Best-effort conversion so sklearn's numpy outputs survive JSON."""
    try:
        import numpy as np

        if isinstance(v, np.generic):
            return v.item()
    except ImportError:
        pass
    return v


# -------------------------------------------------------------- singleton


_registry: DeploymentRegistry | None = None
_lock = threading.Lock()


def get_registry() -> DeploymentRegistry:
    global _registry
    with _lock:
        if _registry is None:
            _registry = DeploymentRegistry()
        return _registry


def reset_registry() -> None:
    """For test fixtures."""
    global _registry
    with _lock:
        if _registry is not None:
            _registry.clear()
            _registry = None
