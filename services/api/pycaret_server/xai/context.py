"""What the explainers know about one trained model: its inputs, its holdout, a background sample.

Built on the what-if :class:`~pycaret_server.whatif.engine.Context` (input profiles, typed
frames, protected / id-like column rules) plus the model's holdout rows, which are the
background of every Shapley value, the rows of the PDP / ICE plots and the data of the
error analysis. Holdout rows are the run's own split, never logged production traffic.
Contexts are cached per stored model for ``CACHE_TTL_SECONDS``.
"""

from __future__ import annotations

import math
import threading
import time
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import numpy as np

from pycaret_server.whatif import engine as wi

MAX_HOLDOUT_ROWS = 5000
MAX_TRAIN_ROWS = 5000
DEFAULT_BACKGROUND_ROWS = 30
PREDICT_CHUNK = 20_000
CACHE_TTL_SECONDS = 600
CACHE_SIZE = 6


@dataclass
class ModelData:
    """A what-if context and the labelled rows used to explain and audit the model."""

    ctx: wi.Context
    X: Any  # holdout inputs (DataFrame, model input columns, <= MAX_HOLDOUT_ROWS)
    y: Any  # holdout target (Series aligned with X)
    X_train: Any | None = None  # training sample for the data-balance view
    y_train: Any | None = None
    key: str = ""

    @property
    def task(self) -> str:
        return self.ctx.task

    @property
    def features(self) -> list[str]:
        return list(self.ctx.features)

    def values(self, frame: Any | None = None) -> np.ndarray:
        """Object matrix (rows x features) of ``frame`` (default: the holdout)."""
        f = self.X if frame is None else frame
        return f[self.features].to_numpy(dtype=object, copy=True)

    def background(self, n: int = DEFAULT_BACKGROUND_ROWS, seed: int = 0) -> np.ndarray:
        """``n`` holdout rows (seeded), the reference the explanations are measured against."""
        vals = self.values()
        if len(vals) <= n:
            return vals
        idx = np.sort(np.random.RandomState(seed).choice(len(vals), size=n, replace=False))
        return vals[idx]


def build_model_data(
    *,
    pipe: Any,
    task: str,
    df: Any,
    target: str,
    X_train: Any,
    X_test: Any,
    y_train: Any,
    y_test: Any,
    classes: list[str] | None,
    priority: list[str] | None = None,
    key: str = "",
    seed: int = 0,
) -> ModelData:
    """Profile the inputs (what-if) and keep a seeded sample of the holdout and training rows."""
    ctx = wi.build_context(
        pipe=pipe,
        task=task,
        df=df,
        target=target,
        X_test=X_test,
        y_test=y_test,
        classes=classes,
        priority=priority,
    )

    def sample(X: Any, y: Any, cap: int) -> tuple[Any, Any]:
        X = X[[c for c in ctx.features if c in X.columns]]
        if len(X) > cap:
            idx = np.sort(np.random.RandomState(seed).choice(len(X), size=cap, replace=False))
            X, y = X.iloc[idx], y.iloc[idx]
        return X.reset_index(drop=True), y.reset_index(drop=True)

    Xh, yh = sample(X_test, y_test, MAX_HOLDOUT_ROWS)
    Xt, yt = sample(X_train, y_train, MAX_TRAIN_ROWS)
    return ModelData(ctx=ctx, X=Xh, y=yh, X_train=Xt, y_train=yt, key=key)


# ───────────────────────────────────────────────────────────── model output


def typed_frame(ctx: wi.Context, values: np.ndarray) -> Any:
    """A frame of ``values`` (rows x ctx.features) with the training dtypes."""
    return wi._frame(ctx, values)  # noqa: SLF001 - same casting rules as the what-if explorer


def explained_class(ctx: wi.Context, cls: str | None, fallback: Any = None) -> str | None:
    """The class whose probability is explained (``None`` for regression)."""
    if ctx.task != "classification":
        return None
    if cls is not None:
        return str(cls)
    if fallback is not None:
        return str(fallback)
    return ctx.classes[-1] if ctx.classes else None


def predict_labels(ctx: wi.Context, values: np.ndarray) -> list[Any]:
    """Predicted labels / values for an object matrix (chunked)."""
    from pycaret_server.serving import conform_input, predict_typed

    out: list[Any] = []
    for start in range(0, len(values), PREDICT_CHUNK):
        frame = conform_input(ctx.pipe, typed_frame(ctx, values[start : start + PREDICT_CHUNK]))
        out.extend(wi._clean(v) for v in list(predict_typed(ctx.pipe, frame)))  # noqa: SLF001
    return out


def output_fn(ctx: wi.Context, cls: str | None) -> Callable[[np.ndarray], np.ndarray]:
    """``f(values) -> float array``: P(``cls``) for classifiers, the prediction for regression."""
    from pycaret_server.serving import conform_input, predict_typed

    def proba_col(frame: Any) -> np.ndarray | None:
        if not hasattr(ctx.pipe, "predict_proba") or not ctx.classes or cls not in ctx.classes:
            return None
        try:
            p = np.asarray(ctx.pipe.predict_proba(frame), dtype=float)
        except Exception:  # noqa: BLE001 - fall back to the label
            return None
        if p.ndim != 2 or p.shape[1] != len(ctx.classes):
            return None
        return p[:, ctx.classes.index(cls)]

    def f(values: np.ndarray) -> np.ndarray:
        parts: list[np.ndarray] = []
        for start in range(0, len(values), PREDICT_CHUNK):
            frame = conform_input(ctx.pipe, typed_frame(ctx, values[start : start + PREDICT_CHUNK]))
            if ctx.task == "classification":
                col = proba_col(frame)
                if col is None:
                    labels = list(predict_typed(ctx.pipe, frame))
                    col = np.array([1.0 if str(wi._clean(v)) == cls else 0.0 for v in labels])  # noqa: SLF001
                parts.append(col)
            else:
                raw = predict_typed(ctx.pipe, frame)
                parts.append(
                    np.array(
                        [
                            float(v) if v is not None and math.isfinite(float(v)) else np.nan
                            for v in raw
                        ],
                        dtype=float,
                    )
                )
        return np.concatenate(parts) if parts else np.zeros(0)

    return f


# ───────────────────────────────────────────────────────────── cache

_cache: OrderedDict[str, tuple[float, ModelData]] = OrderedDict()
_lock = threading.Lock()


def cached(key: str, build: Callable[[], ModelData]) -> ModelData:
    """The cached :class:`ModelData` for ``key``, built on a miss."""
    with _lock:
        hit = _cache.get(key)
        if hit is not None and time.monotonic() - hit[0] <= CACHE_TTL_SECONDS:
            _cache.move_to_end(key)
            return hit[1]
        _cache.pop(key, None)
    md = build()
    with _lock:
        _cache[key] = (time.monotonic(), md)
        _cache.move_to_end(key)
        while len(_cache) > CACHE_SIZE:
            _cache.popitem(last=False)
    return md


def clear_cache() -> None:
    with _lock:
        _cache.clear()
