"""Data preflight before a supervised trial trains, and a sanity check after.

Small, dirty or degenerate data used to reach scikit-learn and fail with an
English stack message (or worse, "succeed" with NaN metrics). Here the worker
first repairs what is safe to repair and records a *note* for each repair
(``{"code", "params"}``, rendered in the user's language by the web), and
refuses what cannot be trained on with a coded :class:`ApiError`:

* rows whose target is missing (or infinite) are dropped, noted;
* infinite feature values are treated as missing, noted;
* a target with a single value, or too few rows, is a coded error;
* a class with fewer members than the folds lowers the fold count, noted; a
  class too small to split at all is a coded error.

After training, :func:`sanitize_metrics` turns an empty or fully non-finite
metrics table into a coded failure and nulls (and flags) the non-finite ones.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pandas as pd
from fastapi import status

from pycaret_server.errors import ApiError

#: Fewer rows than this cannot be split into train / holdout / folds sensibly.
MIN_ROWS = 10
_SUPERVISED = ("classification", "regression")
_GROUP_STRATEGIES = ("groupkfold", "stratifiedgroupkfold")
_UNPROCESSABLE = status.HTTP_422_UNPROCESSABLE_ENTITY


@dataclass
class Preflight:
    """The (possibly repaired) frame, setup params and the notes to record."""

    df: pd.DataFrame
    setup_params: dict[str, Any]
    notes: list[dict[str, Any]] = field(default_factory=list)


def _note(code: str, **params: Any) -> dict[str, Any]:
    return {"code": code, "params": params}


def _as_int(value: Any) -> int | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return int(value) if float(value).is_integer() else None


def preflight_supervised(
    df: pd.DataFrame,
    target: str | None,
    task: str,
    setup_params: dict[str, Any],
    steps: list[Any] | None = None,
) -> Preflight:
    """Repair or refuse ``df`` for a classification / regression trial."""
    params = dict(setup_params)
    if task not in _SUPERVISED or not target or target not in df.columns:
        return Preflight(df, params)
    notes: list[dict[str, Any]] = []
    df = df.copy()

    if len(df.columns) < 2:
        raise ApiError(
            _UNPROCESSABLE,
            "data_no_features",
            f"the dataset has no feature columns besides the target {target!r}",
            target=target,
        )
    for step in steps or []:
        if (
            isinstance(step, dict)
            and step.get("enabled", True)
            and target in (step.get("columns") or [])
        ):
            raise ApiError(
                _UNPROCESSABLE,
                "step_column_is_target",
                f"step {step.get('id')}: it selects the target column {target!r}",
                step_id=str(step.get("id")),
                column=target,
            )

    # Infinite feature values: treat as missing (the imputers handle NaN).
    numeric = [c for c in df.select_dtypes(include="number").columns if c != target]
    if numeric:
        block = df[numeric]
        n_inf = int(np.isinf(block.to_numpy(dtype=float, na_value=np.nan)).sum())
        if n_inf:
            df[numeric] = block.replace([np.inf, -np.inf], np.nan)
            notes.append(_note("preflight_inf_as_missing", count=n_inf))

    # Rows without a usable target.
    y = df[target]
    if pd.api.types.is_numeric_dtype(y):
        y = y.replace([np.inf, -np.inf], np.nan)
        df[target] = y
    bad = y.isna()
    if bad.any():
        dropped = int(bad.sum())
        if dropped == len(df):
            raise ApiError(
                _UNPROCESSABLE,
                "data_target_all_missing",
                f"the target column {target!r} has no values",
                target=target,
            )
        df = df.loc[~bad]
        y = df[target]
        notes.append(
            _note("preflight_target_rows_dropped", dropped=dropped, total=len(df) + dropped)
        )

    rows = len(df)
    if y.nunique(dropna=True) < 2:
        only = y.dropna().iloc[0] if len(y.dropna()) else ""
        raise ApiError(
            _UNPROCESSABLE,
            "data_target_single_value",
            f"the target column {target!r} has a single value ({only!r}); there is nothing to learn",
            target=target,
            value=str(only),
        )

    train_size = params.get("train_size", 0.7)
    train_size = float(train_size) if isinstance(train_size, (int, float)) else 0.7
    train_size = train_size if 0 < train_size < 1 else 0.7
    n_train = int(math.floor(rows * train_size))
    if rows < MIN_ROWS or n_train < 4:
        raise ApiError(
            _UNPROCESSABLE,
            "data_too_few_rows",
            f"{rows} usable rows is too few to train and validate a model "
            f"(at least {MIN_ROWS} are needed)",
            rows=rows,
            minimum=MIN_ROWS,
        )

    is_clf = task == "classification"
    n_classes = int(y.nunique())
    if is_clf:
        counts = y.value_counts()
        singles = [str(k) for k, v in counts.items() if v < 2]
        if singles:
            raise ApiError(
                _UNPROCESSABLE,
                "data_class_too_small",
                f"classes {singles[:5]} have a single row each; every class needs at least 2",
                classes=singles[:5],
                minimum=2,
            )
        n_test = rows - n_train
        if n_test < n_classes or n_train < n_classes:
            raise ApiError(
                _UNPROCESSABLE,
                "data_too_few_rows",
                f"{rows} rows cannot cover {n_classes} classes in both the training and test sets",
                rows=rows,
                minimum=int(math.ceil(n_classes / min(train_size, 1 - train_size))),
            )

    requested = _as_int(params.get("fold", 10))
    grouped = params.get("fold_groups") or params.get("fold_strategy") in _GROUP_STRATEGIES
    if requested is not None and not grouped:
        cap, reason = requested, ""
        if n_train < cap:
            cap, reason = n_train, "rows"
        if is_clf and str(params.get("fold_strategy", "stratifiedkfold")) == "stratifiedkfold":
            smallest = int(counts.min())
            in_train = max(int(math.floor(smallest * train_size)), 1)
            if in_train < cap:
                cap, reason = in_train, "class"
        if cap < requested:
            if cap < 2:
                raise ApiError(
                    _UNPROCESSABLE,
                    "data_class_too_small",
                    "the smallest class is too small to cross-validate",
                    classes=[str(counts.idxmin())],
                    minimum=int(math.ceil(2 / train_size)),
                )
            params["fold"] = cap
            if reason == "rows":
                notes.append(
                    _note("preflight_folds_reduced_rows", requested=requested, used=cap, rows=rows)
                )
            else:
                notes.append(
                    _note(
                        "preflight_folds_reduced_class",
                        requested=requested,
                        used=cap,
                        smallest=int(counts.min()),
                    )
                )
    return Preflight(df, params, notes)


def sanitize_metrics(
    metrics: dict[str, Any] | None, task: str
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Check a finished trial's CV metrics (supervised tasks only).

    An empty table, or one with no finite number in it, raises a coded
    :class:`ApiError` so the trial is *failed* rather than "succeeded" with
    nothing to rank. Individually non-finite metrics are left out and named in a
    note.
    """
    if task not in _SUPERVISED:
        return dict(metrics or {}), []
    if not metrics:
        raise ApiError(
            _UNPROCESSABLE,
            "trial_metrics_empty",
            "the model could not be cross-validated, so it has no metrics "
            "(check its parameters against the number of rows)",
        )
    clean: dict[str, Any] = {}
    bad: list[str] = []
    finite = 0
    for key, value in metrics.items():
        if isinstance(value, (int, float, np.integer, np.floating)) and not isinstance(value, bool):
            if math.isfinite(float(value)):
                clean[key] = float(value) if not isinstance(value, int) else value
                finite += 1
            else:
                bad.append(str(key))
        else:
            clean[key] = value
    if finite == 0:
        raise ApiError(
            _UNPROCESSABLE,
            "trial_metrics_not_finite",
            f"every metric came out undefined ({', '.join(bad)}); the data cannot support this model",
            metrics=", ".join(bad),
        )
    notes = [_note("trial_metrics_not_finite_some", metrics=", ".join(bad))] if bad else []
    return clean, notes
