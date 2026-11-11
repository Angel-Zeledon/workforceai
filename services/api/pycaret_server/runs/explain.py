"""Per-trial explainability: permutation importance, optional SHAP, overfit signal.

These signals are how non-ML users learn to trust (or distrust) a model, so
they are computed on the *full fitted pipeline* over the raw input frame:
importance therefore maps to the columns the user supplied, not to
one-hot/encoded intermediates. ``shap`` is an optional dependency and is
skipped silently when missing.
"""

from __future__ import annotations

import logging
from typing import Any

import numpy as np
import pandas as pd

_log = logging.getLogger(__name__)

MAX_HOLDOUT_ROWS = 5000
MAX_SHAP_ROWS = 200
N_REPEATS = 5
OVERFIT_ABS_GAP = 0.10
OVERFIT_ERROR_RATIO = 1.2

_TREE_NAME_HINTS = (
    "tree",
    "forest",
    "extratrees",
    "gradientboosting",
    "xgb",
    "lgbm",
    "lightgbm",
    "catboost",
    "adaboost",
)


def _sample(
    X: pd.DataFrame, y: Any, seed: int, cap: int = MAX_HOLDOUT_ROWS
) -> tuple[pd.DataFrame, np.ndarray]:
    """Deterministically sample at most ``cap`` rows (same rows for X and y)."""
    y_arr = np.asarray(y)
    if len(X) <= cap:
        return X, y_arr
    idx = np.random.RandomState(seed).choice(len(X), size=cap, replace=False)
    idx.sort()
    return X.iloc[idx], y_arr[idx]


def overfit_signal(
    metric: str,
    train: float,
    holdout: float,
    *,
    higher_is_better: bool = True,
) -> dict[str, Any]:
    """Build the overfit record.

    Higher-is-better metrics bounded by 1 (accuracy, R2): flagged when
    ``train - holdout > 0.10``. Error metrics (lower is better): flagged when
    ``holdout > 1.2 * train``.
    """
    if higher_is_better:
        flagged = (train - holdout) > OVERFIT_ABS_GAP
    else:
        flagged = holdout > OVERFIT_ERROR_RATIO * train
    return {
        "metric": metric,
        "train": float(train),
        "holdout": float(holdout),
        "flagged": bool(flagged),
    }


def _is_tree_model(estimator: Any) -> bool:
    name = type(estimator).__name__.lower()
    return any(h in name for h in _TREE_NAME_HINTS)


def _shap_summary(pipeline: Any, X_holdout: pd.DataFrame, seed: int) -> list[dict[str, Any]] | None:
    """Mean |SHAP| per transformed feature for tree models; None if unavailable."""
    try:
        import shap  # type: ignore[import-not-found]
    except ImportError:
        return None
    try:
        estimator = pipeline.steps[-1][1]
        if not _is_tree_model(estimator):
            return None
        pre = pipeline[:-1]
        sample = X_holdout.sample(min(len(X_holdout), MAX_SHAP_ROWS), random_state=seed)
        X_t = pre.transform(sample)
        names = (
            list(X_t.columns)
            if isinstance(X_t, pd.DataFrame)
            else [f"f{i}" for i in range(np.asarray(X_t).shape[1])]
        )
        values = shap.TreeExplainer(estimator).shap_values(X_t)
        arr = np.stack([np.abs(v) for v in values]) if isinstance(values, list) else np.abs(values)
        # Collapse every axis except the feature axis (last one matching len(names)).
        feat_axis = [i for i, s in enumerate(arr.shape) if s == len(names)][-1]
        other = tuple(i for i in range(arr.ndim) if i != feat_axis)
        mean_abs = arr.mean(axis=other)
        out = [{"feature": n, "mean_abs": float(v)} for n, v in zip(names, mean_abs, strict=True)]
        out.sort(key=lambda r: r["mean_abs"], reverse=True)
        return out
    except Exception:  # noqa: BLE001 - SHAP is best-effort
        _log.warning("SHAP summary failed", exc_info=True)
        return None


def compute_explainability(
    pipeline: Any,
    X_train: pd.DataFrame,
    y_train: Any,
    X_test: pd.DataFrame,
    y_test: Any,
    *,
    is_classification: bool,
    seed: int = 0,
) -> dict[str, Any]:
    """Compute importance (+ optional SHAP) and the overfit signal.

    ``y_train`` / ``y_test`` must be in the label space the pipeline predicts
    (integer-encoded for classification).
    """
    from sklearn.inspection import permutation_importance
    from sklearn.metrics import get_scorer

    scoring, metric_name = ("accuracy", "Accuracy") if is_classification else ("r2", "R2")
    Xh, yh = _sample(X_test, y_test, seed)
    Xt, yt = _sample(X_train, y_train, seed)

    res = permutation_importance(
        pipeline, Xh, yh, scoring=scoring, n_repeats=N_REPEATS, random_state=seed, n_jobs=1
    )
    importance = [
        {"column": str(c), "mean": float(m), "std": float(s)}
        for c, m, s in zip(Xh.columns, res.importances_mean, res.importances_std, strict=True)
    ]
    importance.sort(key=lambda r: r["mean"], reverse=True)

    scorer = get_scorer(scoring)
    out: dict[str, Any] = {
        "importance": importance,
        "overfit": overfit_signal(
            metric_name, scorer(pipeline, Xt, yt), scorer(pipeline, Xh, yh), higher_is_better=True
        ),
    }
    shap_vals = _shap_summary(pipeline, Xh, seed)
    if shap_vals is not None:
        out["shap"] = shap_vals
    return out


def explain_from_experiment(exp: Any, pipeline: Any, *, is_classification: bool) -> dict[str, Any]:
    """Adapter: pull raw splits (and encoded targets) out of a fitted experiment."""
    state = exp._fit_state  # noqa: SLF001
    y_train, y_test = state["y_train"], state["y_test"]
    enc = state.get("label_encoder")
    if is_classification and enc is not None:
        y_train, y_test = enc.transform(y_train), enc.transform(y_test)
    return compute_explainability(
        pipeline,
        state["X_train"],
        y_train,
        state["X_test"],
        y_test,
        is_classification=is_classification,
        seed=int(getattr(exp, "session_id", 0) or 0),
    )
