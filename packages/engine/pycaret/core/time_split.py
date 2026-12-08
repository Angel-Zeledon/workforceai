"""Out-of-time validation for classification and regression.

Business data are events with a date (an invoice, an order, a visit), and a
model trained on them is always used on the *next* period. A random train /
test split mixes months, so the holdout shares periods (and customers) with the
training rows and the score comes out optimistic. ``fold_strategy=
"time_holdout"`` with ``time_column=<date column>`` instead:

- keeps the most recent ``1 - train_size`` share of the rows (by date) as the
  holdout, which the model never sees while it learns;
- orders the training rows by date and cross-validates them with an expanding
  window (``TimeSeriesSplit``): every fold is scored on rows later than the
  ones it trained on.

Rows sharing the cut date all stay on one side, so one day is never split
between training and test. Rows with no readable date go to the training part
(they cannot be placed in time, so they never count as "the future").

The same cut is recomputed by the control plane when it scores a saved model
on its holdout (impact, charts, reports, retrain comparisons), so every number
a person sees is measured on the same recent rows.
"""

from __future__ import annotations

import warnings
from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd

from pycaret.core.errors import ConfigurationError

#: ``fold_strategy`` value for out-of-time validation (classification / regression).
TIME_HOLDOUT = "time_holdout"
#: More rows without a readable date than this share: the column is not a date.
MAX_UNREADABLE_SHARE = 0.5


def is_time_holdout(strategy: Any) -> bool:
    """True when ``strategy`` is the out-of-time strategy."""
    return isinstance(strategy, str) and strategy == TIME_HOLDOUT


def order_key(values: pd.Series) -> pd.Series:
    """``values`` as something that sorts in time: dates (``NaT`` if unreadable) or numbers.

    Numbers (a year, a week number, a Unix time) are used as they are; text is
    read as dates.
    """
    if pd.api.types.is_bool_dtype(values):
        return pd.Series(np.nan, index=values.index, dtype=float)
    if pd.api.types.is_numeric_dtype(values):
        return pd.to_numeric(values, errors="coerce").astype(float)
    if isinstance(values.dtype, pd.DatetimeTZDtype):
        return values.dt.tz_convert("UTC").dt.tz_localize(None)
    if pd.api.types.is_datetime64_any_dtype(values):
        return values
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        parsed = pd.to_datetime(values, errors="coerce", utc=True, format="mixed")
    return parsed.dt.tz_localize(None)


def _label(value: Any) -> str:
    if isinstance(value, pd.Timestamp):
        return value.date().isoformat() if value == value.normalize() else value.isoformat()
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


@dataclass(frozen=True)
class TimeCut:
    """Where the holdout starts. Positions are into the frame that was cut."""

    column: str
    #: Training rows, oldest first (rows without a date come first).
    train_positions: np.ndarray
    #: Holdout rows, oldest first.
    test_positions: np.ndarray
    train_from: str | None
    train_to: str | None
    test_from: str
    test_to: str
    unreadable: int

    def to_dict(self) -> dict[str, Any]:
        """JSON-safe description (what period was trained on and tested on)."""
        return {
            "strategy": TIME_HOLDOUT,
            "column": self.column,
            "train_from": self.train_from,
            "train_to": self.train_to,
            "test_from": self.test_from,
            "test_to": self.test_to,
            "train_rows": int(len(self.train_positions)),
            "test_rows": int(len(self.test_positions)),
            "rows_without_date": int(self.unreadable),
        }


def time_holdout_cut(values: pd.Series, train_size: float, *, column: str) -> TimeCut:
    """Cut ``values`` (the date column of the data) into training and holdout rows.

    Raises
    ------
    ConfigurationError
        When the column is mostly unreadable as dates, has a single date, or
        the cut leaves one side empty.
    """
    key = order_key(values).reset_index(drop=True)
    n = len(key)
    valid = key.notna()
    n_valid = int(valid.sum())
    unreadable = n - n_valid
    if n == 0 or n_valid == 0 or unreadable / n > MAX_UNREADABLE_SHARE:
        raise ConfigurationError(
            f"the column {column!r} does not hold readable dates for most rows "
            f"({unreadable} of {n} could not be read), so it can't order the data in time",
            code="cv_time_column_unreadable",
            column=column,
            unreadable=unreadable,
            rows=n,
        )
    distinct = key[valid].nunique()
    if distinct < 2:
        raise ConfigurationError(
            f"the column {column!r} has a single date, so there is no 'later period' to test on",
            code="cv_time_column_one_date",
            column=column,
        )
    try:
        share = float(train_size)
    except (TypeError, ValueError):
        share = 0.7
    share = min(max(share, 0.05), 0.95)
    k = min(max(1, round((1 - share) * n)), n_valid - 1)
    ordered = key[valid].sort_values(kind="mergesort")
    cut = ordered.iloc[n_valid - k]
    in_test = valid & (key >= cut)
    if int(in_test.sum()) >= n_valid:
        # The first date holds the cut: everything after it is the holdout.
        in_test = valid & (key > cut)
    if not in_test.any():
        raise ConfigurationError(
            f"the column {column!r} leaves no later rows to test on",
            code="cv_time_column_one_date",
            column=column,
        )
    test_keys = key[in_test]
    train_mask = ~in_test
    # Oldest first; rows without a date lead the training part.
    train_order = key[train_mask].sort_values(kind="mergesort", na_position="first")
    test_order = test_keys.sort_values(kind="mergesort")
    train_valid = key[train_mask & valid]
    return TimeCut(
        column=column,
        train_positions=train_order.index.to_numpy(),
        test_positions=test_order.index.to_numpy(),
        train_from=_label(train_valid.min()) if len(train_valid) else None,
        train_to=_label(train_valid.max()) if len(train_valid) else None,
        test_from=_label(test_keys.min()),
        test_to=_label(test_keys.max()),
        unreadable=unreadable,
    )


def check_time_settings(
    *, task_is_supervised: bool, strategy: Any, time_column: Any, fold_groups: Any, target: Any
) -> None:
    """Reject ``fold_strategy`` / ``time_column`` combinations that can't work."""
    if is_time_holdout(strategy):
        if not task_is_supervised:
            raise ConfigurationError(
                "fold_strategy='time_holdout' is for classification and regression",
                code="cv_time_holdout_task",
            )
        if not isinstance(time_column, str) or not time_column.strip():
            raise ConfigurationError(
                "fold_strategy='time_holdout' needs time_column, the column with each row's date",
                code="cv_time_holdout_needs_column",
            )
        if fold_groups is not None:
            raise ConfigurationError(
                "fold_strategy='time_holdout' can't be combined with fold_groups; "
                "pick one way to keep the test rows apart",
                code="cv_time_holdout_no_groups",
            )
        if target is not None and time_column == target:
            raise ConfigurationError(
                f"time_column {time_column!r} is the target column; pick the column with "
                "each row's date",
                code="cv_time_column_is_target",
                column=time_column,
            )
    elif time_column is not None:
        raise ConfigurationError(
            f"time_column is set but fold_strategy={strategy!r} ignores it; "
            "use fold_strategy='time_holdout'",
            code="cv_time_column_ignored",
            strategy=str(strategy),
        )


def holdout_split(
    X: pd.DataFrame,
    y: pd.Series,
    *,
    classification: bool,
    train_size: float = 0.7,
    seed: int = 0,
    fold_strategy: Any = None,
    time_column: str | None = None,
    groups: pd.Series | None = None,
) -> tuple[pd.DataFrame, pd.DataFrame, pd.Series, pd.Series, dict[str, Any] | None]:
    """``X_train, X_test, y_train, y_test, period`` as an experiment with these settings splits.

    For callers that score a saved model on its holdout without refitting an
    experiment. ``period`` describes the out-of-time cut (``None`` for a
    random or group split). ``time_column`` must be a column of ``X``.
    """
    from sklearn.model_selection import GroupShuffleSplit, train_test_split

    if is_time_holdout(fold_strategy) and time_column and time_column in X.columns:
        cut = time_holdout_cut(X[time_column], train_size, column=time_column)
        tr, te = cut.train_positions, cut.test_positions
        return X.iloc[tr], X.iloc[te], y.iloc[tr], y.iloc[te], cut.to_dict()
    if groups is not None:
        splitter = GroupShuffleSplit(n_splits=1, train_size=train_size, random_state=seed)
        tr, te = next(splitter.split(X, y, np.asarray(groups)))
        return X.iloc[tr], X.iloc[te], y.iloc[tr], y.iloc[te], None
    try:
        parts = train_test_split(
            X, y, train_size=train_size, random_state=seed, stratify=y if classification else None
        )
    except ValueError:  # a class too small to stratify
        parts = train_test_split(X, y, train_size=train_size, random_state=seed)
    X_train, X_test, y_train, y_test = parts
    return X_train, X_test, y_train, y_test, None
