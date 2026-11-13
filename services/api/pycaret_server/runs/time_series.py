"""Shape a tabular upload into what the forecasting engine expects.

A CSV is read with a plain ``RangeIndex`` and its date column as text. The
forecasting engine needs the observations in time order, indexed by time.
Every forecasting run therefore needs exactly one date column — named in the
pipeline's forecast settings, or else detected — which becomes the sorted
index. Anything that would leave the rows out of time order raises
``TimeSeriesDataError`` with a plain-English message instead of silently
training on file order.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

import pandas as pd

from pycaret_server.api.profile_signals import datetime_like_columns


class TimeSeriesDataError(ValueError):
    """The data cannot be put in a reliable time order (shown to the user)."""


def _column_kinds(df: pd.DataFrame) -> list[dict[str, Any]]:
    kinds: list[dict[str, Any]] = []
    for name in df.columns:
        dtype = df[name].dtype
        if pd.api.types.is_datetime64_any_dtype(dtype):
            kind = "datetime"
        elif pd.api.types.is_object_dtype(dtype) or pd.api.types.is_string_dtype(dtype):
            kind = "categorical"
        else:
            kind = "numeric"
        kinds.append({"name": name, "kind": kind})
    return kinds


def resolve_date_column(df: pd.DataFrame, target: str | None, explicit: str | None = None) -> str:
    """The column that orders the series: ``explicit`` when given, else the only date column."""
    if explicit:
        if explicit not in df.columns:
            raise TimeSeriesDataError(
                f"The date column {explicit!r} is not in this dataset. Pick another one in "
                "the forecast settings."
            )
        if explicit == target:
            raise TimeSeriesDataError(
                f"{explicit!r} is the series being forecast; it cannot also be the date column."
            )
        return explicit
    candidates = [c for c in datetime_like_columns(df, _column_kinds(df)) if c != target]
    if not candidates:
        raise TimeSeriesDataError(
            "No date column was found. A time series needs one column of dates or timestamps "
            "(for example 2024-01-31) to put the rows in time order; add one to the dataset "
            "or choose it as the date column in the forecast settings."
        )
    if len(candidates) > 1:
        names = ", ".join(repr(c) for c in candidates)
        raise TimeSeriesDataError(
            f"Several columns look like dates ({names}). Choose the one that orders the "
            "series as the date column in the forecast settings."
        )
    return candidates[0]


def check_steps_avoid_date_column(steps: Iterable[dict[str, Any]], date_column: str) -> None:
    """Steps cannot use the date column: it becomes the series' time index."""
    for step in steps:
        if step.get("enabled", True) and date_column in (step.get("columns") or []):
            raise TimeSeriesDataError(
                f"Step {step.get('id')!r} uses the date column {date_column!r}, which becomes "
                "the time index of the series and is not a feature. Remove it from that step."
            )


def prepare_time_series_frame(
    df: pd.DataFrame,
    target: str | None,
    *,
    date_column: str | None = None,
    steps: Iterable[dict[str, Any]] = (),
) -> pd.DataFrame:
    """Return ``df`` sorted and indexed by its date column.

    With a regular frequency the index becomes a ``PeriodIndex`` (what
    seasonality detection reads); otherwise the rows keep their time order on
    a fresh ``RangeIndex`` so relative forecast horizons still work. Raises
    ``TimeSeriesDataError`` when there is no single date column, a step uses
    it, or it has missing / unparseable values or duplicate timestamps.
    """
    column = resolve_date_column(df, target, date_column)
    check_steps_avoid_date_column(steps, column)
    raw = df[column]
    stamps = pd.to_datetime(raw, errors="coerce")
    bad = stamps.isna()
    if bad.any():
        first = raw[bad].iloc[0]
        raise TimeSeriesDataError(
            f"The date column {column!r} has {int(bad.sum())} empty or unreadable value(s) "
            f"(first: {first!r} in row {int(bad.to_numpy().argmax()) + 1}). Every row of a "
            "time series needs a valid date."
        )
    dup = stamps.duplicated(keep=False)
    if dup.any():
        first = stamps[dup].iloc[0]
        raise TimeSeriesDataError(
            f"The date column {column!r} has {int(stamps.duplicated().sum())} duplicate "
            f"timestamp(s) (for example {first}). A time series needs one row per point in "
            "time; aggregate the duplicates first."
        )
    out = df.drop(columns=[column])
    out.index = pd.DatetimeIndex(stamps, name=column)
    out = out.sort_index()
    freq = pd.infer_freq(out.index) if len(out) >= 3 else None
    if freq is None:
        return out.reset_index(drop=True)
    try:
        out.index = pd.DatetimeIndex(out.index, freq=freq).to_period()
    except (TypeError, ValueError):
        out.index = pd.DatetimeIndex(out.index, freq=freq)
    return out
