"""Is this algorithm suited to this data? Shown next to it before training.

The limits are read from the settings the algorithm will really use (the
registry's defaults plus the user's manual values), not from a hand-written
list per model: an algorithm that looks at 5 neighbours needs more than 5 rows
whatever its name is. Only two facts are tabulated: which algorithms compare
every pair of rows (they stop being practical at some size) and which need
strictly positive values.
"""

from __future__ import annotations

import math
from functools import lru_cache
from typing import Any

import pandas as pd
from pycaret.core.tasks import TaskType

Found = dict[str, Any]

#: Rows above which an algorithm that compares all pairs (or solves a full
#: matrix) is too slow or too big to be worth trying.
SLOW_ABOVE: dict[str, int] = {
    "gpc": 3000,
    "kr": 10000,
    "rbfsvm": 30000,
    "tr": 50000,
    "ap": 8000,
    "sc": 8000,
    "hclust": 30000,
    "optics": 30000,
    "meanshift": 20000,
    "sod": 3000,
    "sos": 8000,
    "cof": 8000,
    "abod": 50000,
}
_SLOW_REGRESSION_SVM = 30000
#: Needs each class (qda) or the whole data (lda, mcd) to have more rows than columns.
_COVARIANCE = {"qda", "lda", "mcd"}


def train_rows(rows: int, task: str, folds: int) -> int:
    """Rows the smallest training part of a run has."""
    if task in ("classification", "regression"):
        train = math.floor(rows * 0.7)
        folds = max(2, min(folds, max(train, 2)))
        return max(1, math.floor(train * (folds - 1) / folds))
    return rows


@lru_cache(maxsize=512)
def _defaults(task: TaskType, model_id: str) -> tuple[tuple[str, Any], ...]:
    from pycaret.api.catalogue import _effective_defaults, model_containers

    try:
        container = model_containers(task).get(model_id)
        return tuple(_effective_defaults(container).items()) if container is not None else ()
    except Exception:  # noqa: BLE001 - unknown settings judge nothing
        return ()


def _int(value: Any) -> int | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return int(value) if float(value).is_integer() else None


def _found(code: str, severity: str, fixes: list | None = None, **params: Any) -> Found:
    return {"code": code, "severity": severity, "params": params, "fixes": fixes or []}


def _set(model_id: str, param: str, value: Any) -> Found:
    return {"action": "set_param", "params": {"model_id": model_id, "param": param, "value": value}}


def model_issues(
    df: pd.DataFrame,
    task: TaskType,
    target: str | None,
    model_id: str,
    params: dict[str, Any],
    rows: int,
) -> list[Found]:
    """Why ``model_id`` with ``params`` is a poor match for ``df`` (``rows`` to train on)."""
    settings = {**dict(_defaults(task, model_id)), **params}
    out: list[Found] = []
    if task == TaskType.TIME_SERIES:
        return _series_issues(df, target, model_id, settings, params, rows)
    features = max(1, len(df.columns) - (1 if target in df.columns else 0))

    neighbors = _int(settings.get("n_neighbors"))
    # pyod's "n" counts the row itself; sklearn's does not.
    reach = neighbors + 1 if neighbors and task == TaskType.ANOMALY else neighbors
    if neighbors and reach and reach > rows:
        fix = [_set(model_id, "n_neighbors", max(1, rows // 2))] if "n_neighbors" in params else []
        out.append(
            _found("model_neighbors_exceed_rows", "model", fix, neighbors=neighbors, rows=rows)
        )
    clusters = _int(settings.get("n_clusters"))
    if clusters and clusters > rows:
        fix = [_set(model_id, "n_clusters", max(2, rows // 5))] if "n_clusters" in params else []
        out.append(_found("model_clusters_exceed_rows", "model", fix, clusters=clusters, rows=rows))
    elif clusters == 1 and "n_clusters" in params and task == TaskType.CLUSTERING:
        out.append(
            _found("model_one_cluster", "warning", [_set(model_id, "n_clusters", 3)], clusters=1)
        )
    min_samples = _int(settings.get("min_samples"))
    if task == TaskType.CLUSTERING and min_samples and min_samples > rows:
        fix = [_set(model_id, "min_samples", 5)] if "min_samples" in params else []
        out.append(
            _found(
                "model_min_samples_exceed_rows", "model", fix, min_samples=min_samples, rows=rows
            )
        )
    components = _int(settings.get("n_components"))
    if task == TaskType.ANOMALY and components and components > min(rows, features):
        fix = [_set(model_id, "n_components", min(rows, features))] if params else []
        out.append(
            _found(
                "model_components_exceed_columns",
                "model",
                fix,
                components=components,
                columns=min(rows, features),
            )
        )
    coefs = _int(settings.get("n_nonzero_coefs"))
    if model_id == "omp" and coefs and coefs > features:
        fix = [_set(model_id, "n_nonzero_coefs", features)] if params else []
        out.append(
            _found(
                "model_components_exceed_columns",
                "model",
                fix,
                components=coefs,
                columns=features,
            )
        )
    child = _int(settings.get("min_child_samples"))
    if child and 2 * child > rows:
        # Not one split is possible: the model can only answer the average.
        out.append(
            _found(
                "model_leaf_needs_more_rows",
                "warning",
                [_set(model_id, "min_child_samples", max(1, rows // 10))],
                needed=2 * child,
                rows=rows,
            )
        )
    if model_id in _COVARIANCE:
        smallest = rows
        if model_id == "qda" and target in df.columns:
            share = float(df[target].value_counts(normalize=True).min())
            smallest = max(1, math.floor(rows * share))
        if smallest <= features:
            out.append(
                _found("model_more_columns_than_rows", "warning", columns=features, rows=smallest)
            )
    limit = SLOW_ABOVE.get(model_id)
    if model_id == "svm" and task in (TaskType.REGRESSION, TaskType.ANOMALY):
        limit = _SLOW_REGRESSION_SVM
    if limit and len(df) > limit:
        out.append(_found("model_slow_on_many_rows", "warning", rows=len(df), limit=limit))
    if (
        task == TaskType.REGRESSION
        and target in df.columns
        and _needs_positive_target(settings)
        and pd.api.types.is_numeric_dtype(df[target])
        and float(df[target].min()) < 0
    ):
        out.append(
            _found(
                "model_target_must_not_be_negative",
                "model",
                [{"action": "reset_params", "params": {"model_id": model_id}}],
            )
        )
    return out


def _needs_positive_target(settings: dict[str, Any]) -> bool:
    text = " ".join(
        str(settings.get(k) or "") for k in ("objective", "loss", "loss_function", "criterion")
    ).lower()
    return any(w in text for w in ("poisson", "gamma", "tweedie", "squaredlogerror"))


#: Forecasters the engine switches off for a series without a season.
_SEASONAL = {"snaive", "stlf"}


def _has_season(y: pd.Series) -> bool:
    from pycaret.core.experiment import Experiment

    try:
        return bool(Experiment._auto_detect_seasonality(y)[0])  # noqa: SLF001
    except Exception:  # noqa: BLE001 - undecided: let it train
        return True


def _series_issues(
    df: pd.DataFrame,
    target: str | None,
    model_id: str,
    settings: dict[str, Any],
    params: dict[str, Any],
    rows: int,
) -> list[Found]:
    out: list[Found] = []
    if model_id in _SEASONAL and target in df.columns and not _has_season(df[target]):
        out.append(_found("model_needs_season", "model"))
    sp = _int(params.get("sp"))
    if sp and 2 * sp > rows:
        out.append(
            _found(
                "model_season_exceeds_series",
                "model",
                [_set(model_id, "sp", max(1, rows // 3))],
                sp=sp,
                rows=rows,
            )
        )
    window = _int(params.get("window_length"))
    if window and window >= rows:
        out.append(
            _found(
                "model_window_exceeds_series",
                "model",
                [_set(model_id, "window_length", max(1, rows // 3))],
                window=window,
                rows=rows,
            )
        )
    multiplicative = any(
        str(params.get(k) or "").lower().startswith("mul") for k in ("seasonal", "trend", "error")
    )
    if multiplicative and target in df.columns:
        y = pd.to_numeric(df[target], errors="coerce")
        if float(y.min()) <= 0:
            out.append(
                _found(
                    "model_series_must_be_positive",
                    "model",
                    [{"action": "reset_params", "params": {"model_id": model_id}}],
                )
            )
    return out
