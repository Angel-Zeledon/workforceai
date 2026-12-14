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
from collections import OrderedDict
from pathlib import Path
from typing import Any

import pandas as pd

_log = logging.getLogger("pycaret.serving")


def _loads(pickler: Any, blob: bytes) -> Any:
    """Unpickle a pipeline stored with cloudpickle (training) or ``joblib.dump`` (imports, exports).

    joblib's numpy framing is not plain pickle, so a joblib file is read by joblib.
    """
    try:
        return pickler.loads(blob)
    except Exception as first:  # noqa: BLE001
        try:
            import io

            import joblib

            return joblib.load(io.BytesIO(blob))
        except Exception:  # noqa: BLE001
            raise first from None


def _max_models() -> int:
    """``serving_cache_max_models`` (0 = unbounded)."""
    try:
        from pycaret_server.config import get_settings

        return int(get_settings().serving_cache_max_models)
    except Exception:  # noqa: BLE001
        return 0


class DeploymentRegistry:
    """Slug → loaded pipeline. All operations are thread-safe; prediction is
    hot-path so we trade a little lock contention for correctness."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        # slug -> (pipeline, source_path_when_loaded)
        self._loaded: OrderedDict[str, tuple[Any, str]] = OrderedDict()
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
                self._loaded.move_to_end(slug)
                return cached[0]
        pipe = self._load(path)
        with self._lock:
            self._loaded[slug] = (pipe, path)
            self._loaded.move_to_end(slug)
            cap = _max_models()
            while cap and len(self._loaded) > cap:
                self._loaded.popitem(last=False)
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
        preds, latency = score_rows(pipe, rows)
        with self._lock:
            self._latencies.setdefault(slug, []).append(latency)
            # Cap the rolling window at 100 to bound memory.
            if len(self._latencies[slug]) > 100:
                self._latencies[slug] = self._latencies[slug][-100:]
        return preds, latency

    def latency_window(self, slug: str) -> list[float]:
        """A copy of the rolling latency samples of ``slug`` (to restore after a dry run)."""
        with self._lock:
            return list(self._latencies.get(slug, []))

    def restore_latency_window(self, slug: str, window: list[float]) -> None:
        with self._lock:
            if window:
                self._latencies[slug] = list(window)
            else:
                self._latencies.pop(slug, None)

    def note_latency(self, slug: str, latency_ms: float) -> None:
        """Record a latency measured elsewhere (a dedicated serving runtime's answer)."""
        with self._lock:
            window = self._latencies.setdefault(slug, [])
            window.append(float(latency_ms))
            if len(window) > 100:
                self._latencies[slug] = window[-100:]

    def predict_frame(self, slug: str, path: str, df: pd.DataFrame) -> tuple[pd.DataFrame, float]:
        """Vectorised batch prediction over a DataFrame.

        Returns ``(result, latency_ms)`` where ``result`` has the same index
        as ``df`` and a ``prediction`` column, plus one
        ``probability_<class>`` column per class when the pipeline exposes
        ``predict_proba``. Used by file-based batch jobs, where the
        row-dict round trip of :meth:`predict` would dominate the runtime.
        """
        pipe = self.get(slug, path)
        df = conform_input(pipe, df)
        t0 = time.perf_counter()
        y = predict_typed(pipe, df)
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
        return pipeline_input_columns(self.get(slug, path))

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
        from pycaret_server.agents.trust import refuse_quarantine
        from pycaret_server.artifact_integrity import integrity

        refuse_quarantine(path)
        try:
            import cloudpickle
        except ImportError:
            import pickle as cloudpickle  # type: ignore[no-redef]
        if "://" in path:
            from pycaret_server.storage import get_object_store

            store = get_object_store()
            try:
                blob = store.get_bytes(path)
            except Exception as exc:  # noqa: BLE001
                raise FileNotFoundError(f"pipeline artifact not found: {path}") from exc
            try:
                sidecar = store.get_bytes(path + integrity.SIG_SUFFIX)
            except Exception:  # noqa: BLE001 - no signature stored (older artifact)
                sidecar = None
            integrity.verify(blob, sidecar, name=path)
            try:
                obj = _loads(cloudpickle, blob)
            except Exception as exc:  # noqa: BLE001
                raise FileNotFoundError(f"pipeline artifact not found: {path}") from exc
            return self._checked(obj)
        p = Path(path)
        if not p.is_file():
            raise FileNotFoundError(f"pipeline artifact not found: {path}")
        blob = p.read_bytes()
        sig = Path(str(p) + integrity.SIG_SUFFIX)
        integrity.verify(blob, sig.read_bytes() if sig.is_file() else None, name=path)
        return self._checked(_loads(cloudpickle, blob))

    @staticmethod
    def _checked(obj: Any) -> Any:
        """A model made of a user's ONNX file is only served where that is switched on."""
        if type(obj).__name__ == "OnnxPipeline":
            from pycaret_server.tracking import onnx_check

            onnx_check.require_enabled()
        if type(obj).__name__ in ("UploadedModel", "UploadedClassifier"):
            from pycaret_server.model_upload.service import require_servable

            require_servable(str(getattr(obj, "fmt", "")))
        return obj


def score_rows(pipe: Any, rows: list[dict]) -> tuple[list[dict], float]:
    """Score row-dicts with a loaded pipeline: ``(predictions, latency_ms)``.

    The one prediction contract shared by the in-process registry and the
    standalone serving runtime (``pycaret_server.serving_runtime``): each item is
    ``{"index", "prediction"}`` plus ``probabilities`` (class -> likelihood) when the
    pipeline exposes ``predict_proba``. Pipelines without probability support fall
    back silently: the UI just renders the bare prediction.
    """
    if not rows:
        raise ValueError("rows must be a non-empty list of record dicts")
    df = conform_input(pipe, pd.DataFrame.from_records(rows))
    t0 = time.perf_counter()
    y = predict_typed(pipe, df)
    # Pull probabilities when available: a deploy that *can* surface confidence
    # never silently drops it.
    proba = None
    classes: list | None = None
    if hasattr(pipe, "predict_proba"):
        try:
            proba = pipe.predict_proba(df)
            classes = list(getattr(pipe, "classes_", []))
        except Exception:  # noqa: BLE001 - best effort; bare predict still works
            proba = None
            classes = None
    latency = (time.perf_counter() - t0) * 1000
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


def ignored_columns_of(expected: list[str] | None, rows: list[dict]) -> list[str]:
    """Row keys a model with input columns ``expected`` was not trained on (first-seen order)."""
    if expected is None:
        return []
    known = set(expected)
    seen: dict[str, None] = {}
    for row in rows:
        if isinstance(row, dict):
            for key in row:
                if str(key) not in known:
                    seen.setdefault(str(key), None)
    return list(seen)


def load_pipeline(path: str) -> Any:
    """Load a stored pipeline the way the registry does (quarantine and ONNX guards included)."""
    return DeploymentRegistry()._load(path)


def pipeline_input_columns(pipe: Any) -> list[str] | None:
    """Feature names ``pipe`` was fitted on (``feature_names_in_`` of the
    pipeline or its first step), or ``None`` when it does not record them."""
    candidates = [pipe]
    steps = getattr(pipe, "steps", None)
    if steps:
        candidates.append(steps[0][1])
    for obj in candidates:
        names = getattr(obj, "feature_names_in_", None)
        if names is not None:
            return [str(n) for n in names]
    return None


def conform_input(pipe: Any, df: pd.DataFrame) -> pd.DataFrame:
    """Check ``df`` against the columns ``pipe`` was fitted on.

    A missing column raises :class:`~pycaret.core.errors.PredictSchemaError`
    (``predict_missing_columns``); extra columns are dropped and the rest put
    in training order, so a pipeline that would reject unseen feature names
    (or an extra id column) still scores the row. Pipelines that record no
    schema get ``df`` unchanged.
    """
    from pycaret.core.errors import PredictSchemaError

    expected = pipeline_input_columns(pipe)
    if expected is None:
        return df
    by_name = {str(c): c for c in df.columns}
    missing = [c for c in expected if c not in by_name]
    if missing:
        raise PredictSchemaError(
            f"the input is missing {len(missing)} column(s) the model was trained on: "
            + ", ".join(missing),
            code="predict_missing_columns",
            columns=missing,
            expected=expected,
        )
    out = df[[by_name[c] for c in expected]]
    out.columns = expected
    return out


def predict_typed(pipe: Any, df: pd.DataFrame) -> Any:
    """``pipe.predict(df)``, with the input errors of artifacts saved before
    automatic imputation turned into a typed ``PredictSchemaError``."""
    from pycaret.core.errors import PredictSchemaError

    try:
        return pipe.predict(df)
    except PredictSchemaError:
        raise
    except (ValueError, TypeError) as exc:
        typed = classify_input_error(exc, df)
        if typed is None:
            raise
        raise typed from exc


def classify_input_error(exc: BaseException, df: pd.DataFrame) -> Exception | None:
    """Map sklearn's raw input errors to a ``PredictSchemaError`` (or ``None``).

    New pipelines fill missing values themselves (``AutoImputer``); one saved
    before that rejects a row with a gap with ``Input X contains NaN``. A
    non-numeric value in a numeric column surfaces as ``could not convert
    string to float``.
    """
    import re

    from pycaret.core.errors import PredictSchemaError

    msg = str(exc)
    if "contains NaN" in msg or "cannot handle missing data" in msg:
        cols = [str(c) for c in df.columns if df[c].isna().any()]
        return PredictSchemaError(
            "the input has missing values in "
            + (", ".join(cols) or "some columns")
            + "; this model was trained before missing values were filled automatically, "
            "so fill them in or retrain the model",
            code="predict_missing_values",
            columns=cols,
        )
    m = re.search(r"could not convert string to float: (.*)$", msg.splitlines()[0] if msg else "")
    if m:
        value = m.group(1).strip().strip("'\"")[:80]
        return PredictSchemaError(
            f"the input has the value {value!r} where the model expects a number",
            code="predict_invalid_value",
            value=value,
        )
    return None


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
