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
_UNSUPERVISED = ("clustering", "anomaly")
#: Reserved setup-param key: leave out the rows of classes with a single row.
DROP_RARE_KEY = "_drop_rare_classes"
#: Reserved setup-param key: leave out the rows whose target is not a number.
DROP_TEXT_KEY = "_drop_text_targets"
#: More distinct values than this is not a category to predict...
MAX_CLASSES = 20
#: ...when each of them has fewer rows than this on average.
MIN_ROWS_PER_CLASS = 5
#: Above this, squares overflow and every error metric is undefined.
LARGEST_TARGET = 1e100
#: Below this, squares underflow to zero and every model looks perfect.
SMALLEST_TARGET = 1e-100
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


def preflight_unsupervised(df: pd.DataFrame, task: str) -> Preflight:
    """Refuse data a clustering / anomaly trial cannot learn anything from."""
    rows = len(df)
    if rows < MIN_ROWS:
        raise ApiError(
            _UNPROCESSABLE,
            "data_too_few_rows_unsupervised",
            f"{rows} rows is too few to find groups or anomalies (at least {MIN_ROWS} are needed)",
            rows=rows,
            minimum=MIN_ROWS,
        )
    if len(df.drop_duplicates()) == 1:
        raise ApiError(
            _UNPROCESSABLE,
            "data_rows_identical",
            f"the {rows} rows are identical; there is nothing to tell apart",
            rows=rows,
        )
    df, notes = _inf_as_missing(df, None)
    return Preflight(df, {}, notes)


def _inf_as_missing(df: pd.DataFrame, target: str | None) -> tuple[pd.DataFrame, list]:
    """Infinite and absurdly large feature values become missing, noted."""
    from pycaret.steps.auto_impute import unusable_numbers

    numeric = [c for c in df.select_dtypes(include="number").columns if c != target]
    count = 0
    out = df
    for c in numeric:
        bad = unusable_numbers(df[c])
        if bad.any():
            out = out.copy() if out is df else out
            out[c] = df[c].astype(float).mask(bad)
            count += int(bad.sum())
    return out, ([_note("preflight_inf_as_missing", count=count)] if count else [])


def _examples(values: pd.Series) -> str:
    """Up to three different values, short, for a sentence."""
    return ", ".join(str(v)[:30] for v in values.dropna().unique()[:3])


def _check_target_kind(y: pd.Series, target: str, task: str) -> tuple[pd.Series, list]:
    """``y`` ready to train on, or the reason it cannot be predicted as ``task``."""
    from pycaret.steps.dtypes import infer_kind

    from pycaret_server.runs.number_text import parse_number_text, text_among_numbers

    notes: list[dict[str, Any]] = []
    few_values = int(y.nunique(dropna=True)) <= MAX_CLASSES
    if infer_kind(y) == "datetime" and not (task == "classification" and few_values):
        raise ApiError(
            _UNPROCESSABLE,
            "data_target_is_date",
            f"the target column {target!r} holds dates, which cannot be predicted directly",
            target=target,
        )
    if task == "regression":
        if pd.api.types.is_bool_dtype(y):
            y = y.astype(int)
        elif not pd.api.types.is_numeric_dtype(y):
            parsed = parse_number_text(y)
            if parsed is None:
                mixed = text_among_numbers(y)
                if mixed is not None:
                    raise ApiError(
                        _UNPROCESSABLE,
                        "data_target_mostly_numbers",
                        f"the target column {target!r} is mostly numbers but {int(mixed.sum())} "
                        f"row(s) are not ({_examples(y[mixed])})",
                        target=target,
                        rows=int(mixed.sum()),
                        examples=_examples(y[mixed]),
                    )
                examples = [str(v)[:30] for v in y.dropna().unique()[:3]]
                raise ApiError(
                    _UNPROCESSABLE,
                    "data_target_is_text",
                    f"the target column {target!r} holds text ({', '.join(examples)}); "
                    "regression predicts a number",
                    target=target,
                    examples=", ".join(examples),
                )
            example = str(y.dropna().iloc[0])[:30]
            y = parsed
            notes.append(_note("preflight_target_read_as_number", target=target, example=example))
        if float(y.abs().max()) > LARGEST_TARGET:
            raise ApiError(
                _UNPROCESSABLE,
                "data_target_too_large",
                f"the target column {target!r} has values too large to compute errors with",
                target=target,
            )
        biggest = float(y.abs().max())
        if 0 < biggest < SMALLEST_TARGET:
            raise ApiError(
                _UNPROCESSABLE,
                "data_target_too_small",
                f"the target column {target!r} has values too small to compute errors with",
                target=target,
            )
        if y.nunique(dropna=True) == 2:
            values = sorted(y.dropna().unique())
            notes.append(
                _note(
                    "preflight_target_two_values",
                    target=target,
                    first=f"{values[0]:g}",
                    second=f"{values[1]:g}",
                )
            )
        return y, notes
    n, classes = len(y.dropna()), int(y.nunique(dropna=True))
    if classes > MAX_CLASSES and n / max(classes, 1) < MIN_ROWS_PER_CLASS:
        if pd.api.types.is_numeric_dtype(y) or parse_number_text(y) is not None:
            raise ApiError(
                _UNPROCESSABLE,
                "data_target_looks_continuous",
                f"the target column {target!r} has {classes} different numbers in {n} rows: "
                "that is a quantity to estimate, not a category",
                target=target,
                classes=classes,
                rows=n,
            )
        raise ApiError(
            _UNPROCESSABLE,
            "data_target_looks_like_id",
            f"the target column {target!r} has {classes} different values in {n} rows, too few "
            "rows of each to learn from",
            target=target,
            classes=classes,
            rows=n,
        )
    return y, notes


def _merge_spelling(y: pd.Series) -> tuple[pd.Series, list]:
    """Text classes that differ only in surrounding spaces are one class."""
    if pd.api.types.is_numeric_dtype(y) or pd.api.types.is_bool_dtype(y):
        return y, []
    clean = y.map(lambda v: v.strip() if isinstance(v, str) else v)
    before, after = int(y.nunique()), int(clean.nunique())
    if after == before:
        return y, []
    return clean, [_note("preflight_target_spaces_merged", before=before, after=after)]


def preflight_supervised(
    df: pd.DataFrame,
    target: str | None,
    task: str,
    setup_params: dict[str, Any],
    steps: list[Any] | None = None,
) -> Preflight:
    """Repair or refuse ``df`` for a classification / regression trial."""
    params = dict(setup_params)
    drop_rare = bool(params.pop(DROP_RARE_KEY, False))
    drop_text = bool(params.pop(DROP_TEXT_KEY, False))
    if task in _UNSUPERVISED:
        pre = preflight_unsupervised(df, task)
        return Preflight(pre.df, params, pre.notes)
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
    df, inf_notes = _inf_as_missing(df, target)
    notes += inf_notes

    # Rows whose target is text in a column of numbers: the user's choice to skip them.
    y = df[target]
    if drop_text and task == "regression":
        from pycaret_server.runs.number_text import text_among_numbers

        text_rows = text_among_numbers(y)
        if text_rows is not None:
            notes.append(
                _note("preflight_target_text_dropped", dropped=int(text_rows.sum()), target=target)
            )
            df = df.loc[~text_rows]
            y = df[target]

    # Rows without a usable target.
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

    y, kind_notes = _check_target_kind(y, target, task)
    notes += kind_notes
    if task == "classification":
        y, spelling = _merge_spelling(y)
        notes += spelling
    df = df.assign(**{target: y})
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
        if singles and drop_rare and n_classes - len(singles) >= 2:
            df = df.loc[~y.astype(str).isin(singles)]
            y = df[target]
            rows, n_train = len(df), int(math.floor(len(df) * train_size))
            counts, n_classes = y.value_counts(), int(y.nunique())
            notes.append(
                _note(
                    "preflight_rare_classes_dropped",
                    classes=", ".join(singles[:5]),
                    dropped=len(singles),
                )
            )
            singles = []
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
    """Check a finished trial's CV metrics (supervised and forecasting tasks).

    An empty table, or one with no finite number in it, raises a coded
    :class:`ApiError` so the trial is *failed* rather than "succeeded" with
    nothing to rank. Individually non-finite metrics are left out and named in a
    note.
    """
    if task not in (*_SUPERVISED, "time_series"):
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
