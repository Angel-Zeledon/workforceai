"""Shape a tabular upload into what the forecasting engine expects.

A CSV is read with a plain ``RangeIndex`` and its date column as text. The
forecasting engine needs the observations in time order, indexed by time,
and only numeric exogenous columns; a date string left in ``X`` breaks every
forecaster that uses exogenous data. So when exactly one column is a clean
timestamp, it becomes the (sorted) index.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

import pandas as pd

from pycaret_server.api.profile_signals import datetime_like_columns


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


def prepare_time_series_frame(
    df: pd.DataFrame, target: str | None, keep: Iterable[str] = ()
) -> pd.DataFrame:
    """Index ``df`` by its timestamp column when there is exactly one.

    Columns in ``keep`` (referenced by Pipeline Studio steps) stay columns.
    The timestamp column is used only when it has no missing or duplicate
    values. With a regular frequency the index becomes a ``PeriodIndex``
    (what seasonality detection reads); otherwise the rows are kept in time
    order on a fresh ``RangeIndex`` so relative forecast horizons still work.
    Anything else returns ``df`` unchanged.
    """
    keep = set(keep)
    candidates = [
        c for c in datetime_like_columns(df, _column_kinds(df)) if c != target and c not in keep
    ]
    if len(candidates) != 1:
        return df
    column = candidates[0]
    stamps = pd.to_datetime(df[column], errors="coerce")
    if stamps.isna().any() or stamps.duplicated().any():
        return df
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
