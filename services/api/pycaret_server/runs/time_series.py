"""Shape a tabular upload into what the forecasting engine expects.

A CSV is read with a plain ``RangeIndex`` and its date column as text. The
forecasting engine needs the observations in time order, indexed by time.
The date column (named in the pipeline's forecast settings, or else the only
date-like column) becomes the sorted index. A dataset with no date column at
all is forecast in row order, the long-standing PyCaret behaviour for an
already-ordered series; that choice is reported in ``attrs["time_index"]`` so
callers record and show it. Everything else that could leave rows out of
time order raises ``TimeSeriesDataError`` with a plain-English message.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

import pandas as pd

from pycaret_server.api.profile_signals import datetime_like_columns


class TimeSeriesDataError(ValueError):
    """The data cannot be put in a reliable time order (shown to the user).

    ``code`` / ``params`` are the machine-readable twin of the English message
    (see :mod:`pycaret_server.errors`).
    """

    def __init__(self, message: str, *, code: str | None = None, **params: Any) -> None:
        super().__init__(message)
        self.code = code
        self.params = params


#: ``time_index`` values: sorted by a date column, or the rows' own order.
TIME_INDEX_DATE = "date_column"
TIME_INDEX_ROW_ORDER = "row_order"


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


def resolve_date_column(
    df: pd.DataFrame, target: str | None, explicit: str | None = None
) -> str | None:
    """The column that orders the series: ``explicit``, else the only date column.

    ``None`` when the dataset has no date-like column at all (row order is the
    time order). Several candidates without an explicit choice is an error.
    """
    if explicit:
        if explicit not in df.columns:
            raise TimeSeriesDataError(
                f"The date column {explicit!r} is not in this dataset. Pick another one in "
                "the forecast settings.",
                code="ts_date_column_missing",
                column=explicit,
            )
        if explicit == target:
            raise TimeSeriesDataError(
                f"{explicit!r} is the series being forecast; it cannot also be the date column.",
                code="ts_date_column_is_target",
                column=explicit,
            )
        return explicit
    candidates = [c for c in datetime_like_columns(df, _column_kinds(df)) if c != target]
    if not candidates:
        return None
    if len(candidates) > 1:
        names = ", ".join(repr(c) for c in candidates)
        raise TimeSeriesDataError(
            f"Several columns look like dates ({names}). Choose the one that orders the "
            "series as the date column in the forecast settings.",
            code="ts_date_column_ambiguous",
            columns=candidates,
        )
    return candidates[0]


def date_column_from_schema(schema: dict[str, Any] | None, target: str | None) -> str | None:
    """The date column :func:`resolve_date_column` would pick, judged from a dataset schema.

    Uses the stored column dtypes and sample rows, so a pipeline can be
    checked when it is saved, before any data is read. ``None`` unless exactly
    one column looks like a date: with none the series runs in row order, and
    with several the user must choose (reported at execute). The full data,
    read at execute and in the worker, stays the authority.
    """
    columns = [c for c in (schema or {}).get("columns") or [] if c.get("name")]
    names = [c["name"] for c in columns]
    if not names:
        return None
    kinds: list[dict[str, Any]] = []
    for c in columns:
        dtype = str(c.get("dtype") or "").lower()
        if dtype.startswith("datetime"):
            kind = "datetime"
        elif dtype in ("", "object", "string", "str") or dtype.startswith("string"):
            kind = "categorical"
        else:
            kind = "numeric"
        kinds.append({"name": c["name"], "kind": kind})
    rows = [r for r in (schema or {}).get("sample_rows") or [] if isinstance(r, dict)]
    sample = pd.DataFrame(rows, columns=names)
    candidates = [c for c in datetime_like_columns(sample, kinds) if c != target]
    return candidates[0] if len(candidates) == 1 else None


def check_steps_avoid_date_column(steps: Iterable[dict[str, Any]], date_column: str) -> None:
    """Steps cannot use the date column: it becomes the series' time index."""
    for step in steps:
        if step.get("enabled", True) and date_column in (step.get("columns") or []):
            raise TimeSeriesDataError(
                f"Step {step.get('id')!r} uses the date column {date_column!r}, which becomes "
                "the time index of the series and is not a feature. Remove it from that step.",
                code="ts_step_uses_date_column",
                step_id=step.get("id"),
                date_column=date_column,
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
    a fresh ``RangeIndex`` so relative forecast horizons still work. Without
    any date column the rows keep their file order on a ``RangeIndex``. The
    result's ``attrs["time_index"]`` says which (``TIME_INDEX_DATE`` /
    ``TIME_INDEX_ROW_ORDER``). Raises ``TimeSeriesDataError`` when several
    columns look like dates and none was chosen, a step uses the date column,
    or it has missing / unparseable values or duplicate timestamps.
    """
    column = resolve_date_column(df, target, date_column)
    if column is None:
        out = df.reset_index(drop=True)
        out.attrs["time_index"] = TIME_INDEX_ROW_ORDER
        return out
    check_steps_avoid_date_column(steps, column)
    raw = df[column]
    stamps = pd.to_datetime(raw, errors="coerce")
    bad = stamps.isna()
    if bad.any():
        first = raw[bad].iloc[0]
        raise TimeSeriesDataError(
            f"The date column {column!r} has {int(bad.sum())} empty or unreadable value(s) "
            f"(first: {first!r} in row {int(bad.to_numpy().argmax()) + 1}). Every row of a "
            "time series needs a valid date.",
            code="ts_date_values_invalid",
            column=column,
            n_bad=int(bad.sum()),
            first=str(first),
            row=int(bad.to_numpy().argmax()) + 1,
        )
    dup = stamps.duplicated(keep=False)
    if dup.any():
        first = stamps[dup].iloc[0]
        raise TimeSeriesDataError(
            f"The date column {column!r} has {int(stamps.duplicated().sum())} duplicate "
            f"timestamp(s) (for example {first}). A time series needs one row per point in "
            "time; aggregate the duplicates first.",
            code="ts_date_duplicates",
            column=column,
            n_duplicates=int(stamps.duplicated().sum()),
            example=str(first),
        )
    out = df.drop(columns=[column])
    out.index = pd.DatetimeIndex(stamps, name=column)
    out = out.sort_index()
    freq = pd.infer_freq(out.index) if len(out) >= 3 else None
    if freq is None:
        out = out.reset_index(drop=True)
    else:
        try:
            out.index = pd.DatetimeIndex(out.index, freq=freq).to_period()
        except (TypeError, ValueError):
            out.index = pd.DatetimeIndex(out.index, freq=freq)
    out.attrs["time_index"] = TIME_INDEX_DATE
    out.attrs["date_column"] = column
    return out
