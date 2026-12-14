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


# Display name -> (sklearn scoring, higher_is_better). Error metrics use sklearn's
# ``neg_*`` scorers; their sign is flipped back so train/holdout read as errors.
_CLF_METRICS: dict[str, tuple[str, bool]] = {
    "Accuracy": ("accuracy", True),
    "AUC": ("roc_auc", True),
    "Recall": ("recall", True),
    "Prec.": ("precision", True),
    "F1": ("f1", True),
}
_REG_METRICS: dict[str, tuple[str, bool]] = {
    "R2": ("r2", True),
    "MAE": ("neg_mean_absolute_error", False),
    "MSE": ("neg_mean_squared_error", False),
    "RMSE": ("neg_root_mean_squared_error", False),
    "MAPE": ("neg_mean_absolute_percentage_error", False),
}
_ALIASES = {
    "accuracy": "Accuracy",
    "auc": "AUC",
    "roc_auc": "AUC",
    "recall": "Recall",
    "precision": "Prec.",
    "prec": "Prec.",
    "f1": "F1",
    "r2": "R2",
    "mae": "MAE",
    "mse": "MSE",
    "rmse": "RMSE",
    "mape": "MAPE",
}


def resolve_metric(name: str | None, is_classification: bool) -> tuple[str, str, bool]:
    """Map a configured primary metric to ``(display, sklearn_scoring, higher_is_better)``.

    Falls back to Accuracy / R2 (the engine defaults) when the name is unset or
    unknown.
    """
    table = _CLF_METRICS if is_classification else _REG_METRICS
    default = "Accuracy" if is_classification else "R2"
    key = str(name).strip() if name else default
    display = key if key in table else _ALIASES.get(key.lower().rstrip("."), default)
    if display not in table:
        display = default
    scoring, hib = table[display]
    return display, scoring, hib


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
        # Older shap: list of per-class (samples, features) arrays. Newer shap:
        # (samples, features) or (samples, features, classes). The feature axis
        # is always axis 1 of a single array.
        if isinstance(values, list):
            per_class = [np.abs(np.asarray(v)) for v in values]
            mean_abs = np.mean([v.mean(axis=0) for v in per_class], axis=0)
        else:
            arr = np.abs(np.asarray(values))
            mean_abs = arr.mean(axis=0) if arr.ndim == 2 else arr.mean(axis=(0, 2))
        if len(mean_abs) != len(names):
            return None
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
    metric: str | None = None,
) -> dict[str, Any]:
    """Compute importance (+ optional SHAP) and the overfit signal.

    ``metric`` is the run's configured primary metric (e.g. ``"RMSE"``); it
    defaults to Accuracy / R2.

    ``y_train`` / ``y_test`` must be in the label space the pipeline predicts
    (integer-encoded for classification).
    """
    from sklearn.inspection import permutation_importance
    from sklearn.metrics import get_scorer

    metric_name, scoring, higher_is_better = resolve_metric(metric, is_classification)
    if scoring == "roc_auc" and len(np.unique(np.asarray(y_train))) > 2:
        scoring = "roc_auc_ovr"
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
    sign = 1.0 if higher_is_better else -1.0  # neg_* scorers -> plain error values
    out: dict[str, Any] = {
        "status": "ok",
        "importance": importance,
        "overfit": overfit_signal(
            metric_name,
            sign * scorer(pipeline, Xt, yt),
            sign * scorer(pipeline, Xh, yh),
            higher_is_better=higher_is_better,
        ),
    }
    shap_vals = _shap_summary(pipeline, Xh, seed)
    if shap_vals is not None:
        # SHAP is computed per *transformed* feature (post-pipeline), unlike
        # ``importance`` which is on the original input columns.
        out["shap"] = shap_vals
        out["shap_names"] = "transformed"
    return out


def explain_from_experiment(
    exp: Any, pipeline: Any, *, is_classification: bool, metric: str | None = None
) -> dict[str, Any]:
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
        metric=metric,
    )
