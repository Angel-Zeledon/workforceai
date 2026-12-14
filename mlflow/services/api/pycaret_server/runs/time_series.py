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

import numpy as np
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
        # A date column with a typo in it is still the date column: the caller
        # reports (or leaves out) the bad rows instead of training on its text.
        almost = [c for c in df.columns if c != target and _mostly_dates(df[c])]
        return almost[0] if len(almost) == 1 else None
    if len(candidates) > 1:
        names = ", ".join(repr(c) for c in candidates)
        raise TimeSeriesDataError(
            f"Several columns look like dates ({names}). Choose the one that orders the "
            "series as the date column in the forecast settings.",
            code="ts_date_column_ambiguous",
            columns=candidates,
        )
    return candidates[0]


def _mostly_dates(s: pd.Series) -> bool:
    """Text of which at least 80% (but not all) reads as dates."""
    if not pd.api.types.is_object_dtype(s):
        return False
    text = s.dropna().astype(str)
    if len(text) < 5:
        return False
    plausible = text[text.str.contains(r"\d[-/:.]\d", regex=True)]
    if len(plausible) < 0.8 * len(text):
        return False
    return bool(pd.to_datetime(plausible, errors="coerce").notna().sum() >= 0.8 * len(text))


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


def _note(code: str, **params: Any) -> dict[str, Any]:
    return {"code": code, "params": params}


def numeric_target(y: pd.Series, target: str) -> tuple[pd.Series, list[dict[str, Any]]]:
    """The series as numbers (infinite values missing), or why it is not one."""
    from pycaret_server.runs.number_text import parse_number_text

    notes: list[dict[str, Any]] = []
    if pd.api.types.is_bool_dtype(y):
        y = y.astype(float)
    elif not pd.api.types.is_numeric_dtype(y):
        parsed = parse_number_text(y)
        if parsed is None:
            if not y.notna().any():
                raise TimeSeriesDataError(
                    f"The series {target!r} has no values.", code="ts_target_empty", target=target
                )
            examples = ", ".join(str(v)[:30] for v in y.dropna().unique()[:3])
            from pycaret_server.runs.number_text import text_among_numbers

            mixed = text_among_numbers(y)
            if mixed is not None:
                bad_examples = ", ".join(str(v)[:30] for v in y[mixed].unique()[:3])
                raise TimeSeriesDataError(
                    f"The series {target!r} is mostly numbers but {int(mixed.sum())} value(s) are "
                    f"not ({bad_examples}).",
                    code="ts_target_mostly_numbers",
                    target=target,
                    rows=int(mixed.sum()),
                    examples=bad_examples,
                )
            raise TimeSeriesDataError(
                f"The series {target!r} holds text ({examples}); a forecast needs numbers.",
                code="ts_target_not_numeric",
                target=target,
                examples=examples,
            )
        example = str(y.dropna().iloc[0])[:30]
        y = parsed
        notes.append(_note("preflight_target_read_as_number", target=target, example=example))
    y = y.astype(float)
    y = y.mask(~np.isfinite(y.to_numpy(na_value=np.nan)))
    if not y.notna().any():
        raise TimeSeriesDataError(
            f"The series {target!r} has no values.", code="ts_target_empty", target=target
        )
    if float(y.abs().max()) > LARGEST_VALUE:
        raise TimeSeriesDataError(
            f"The series {target!r} has values too large to compute errors with.",
            code="ts_target_too_large",
            target=target,
        )
    if 0 < float(y.abs().max()) < 1 / LARGEST_VALUE:
        raise TimeSeriesDataError(
            f"The series {target!r} has values too small to compute errors with.",
            code="ts_target_too_small",
            target=target,
        )
    return y, notes


#: Above this, squares overflow and every error metric is undefined.
LARGEST_VALUE = 1e100
_GRID_FREQS = ("h", "D", "B", "W", "MS", "ME", "QS", "QE", "YS", "YE")
#: A date grid with more than this share of holes is irregular, not gappy.
MAX_GAP_SHARE = 0.25


def _fill_missing_dates(
    out: pd.DataFrame, max_share: float = MAX_GAP_SHARE
) -> tuple[pd.DataFrame, int]:
    """``out`` on its regular calendar when only some dates are missing.

    ``max_share`` is the largest share of the calendar that may be missing:
    a quarter for measures that are interpolated, much more when a missing
    date means "nothing sold" (a slow product sells on few days).
    """
    grid = regular_grid(out.index, max_share)
    if grid is None:
        return out, 0
    filled = out.reindex(grid)
    filled.index.name = out.index.name
    return filled, len(grid) - len(out.index)


def regular_grid(
    index: pd.DatetimeIndex, max_share: float = MAX_GAP_SHARE
) -> pd.DatetimeIndex | None:
    """The regular calendar ``index`` sits on with some dates missing, if any.

    ``None`` when the dates are complete, too few, or fit no calendar with at
    most ``max_share`` of it missing.
    """
    if len(index) < 6:
        return None
    step = pd.Series(index[1:] - index[:-1]).mode()
    if step.empty:
        return None
    freqs: list[Any] = [*_GRID_FREQS]
    weekday = index[0].strftime("%a").upper()
    freqs.insert(3, f"W-{weekday}")
    if step.iloc[0] < pd.Timedelta(days=1):
        freqs.insert(0, step.iloc[0])
    for freq in freqs:
        try:
            grid = pd.date_range(index[0], index[-1], freq=freq)
        except (ValueError, TypeError, OverflowError):
            continue
        holes = len(grid) - len(index)
        if 0 < holes <= max_share * len(grid) and index.isin(grid).all():
            return grid
    return None


def _fill_series(
    out: pd.DataFrame, target: str, rule: str = "interpolate"
) -> tuple[pd.DataFrame, list[dict[str, Any]]]:
    """Complete the series: ends without a value go, holes follow ``rule``.

    ``zero``: a hole is a period with nothing sold. ``interpolate``: a hole
    is a reading nobody took, estimated from its neighbours.
    """
    notes: list[dict[str, Any]] = []
    valid = out[target].notna().to_numpy()
    if valid.all():
        return out, notes
    first, last = int(valid.argmax()), len(valid) - int(valid[::-1].argmax())
    ends = len(out) - (last - first)
    if ends:
        out = out.iloc[first:last]
        notes.append(_note("preflight_series_ends_dropped", dropped=ends))
    holes = int(out[target].isna().sum())
    if holes and rule == GAP_FILL_ZERO:
        out = out.assign(**{target: out[target].fillna(0.0)})
        notes.append(_note("preflight_series_gaps_zero", count=holes))
    elif holes:
        out = out.assign(
            **{target: out[target].interpolate(method="linear", limit_direction="both")}
        )
        notes.append(_note("preflight_series_gaps_filled", count=holes))
    return out, notes


#: How holes in a series are filled (``forecast.gap_fill``).
GAP_FILL_ZERO = "zero"
GAP_FILL_INTERPOLATE = "interpolate"
GAP_FILL_RULES = (GAP_FILL_ZERO, GAP_FILL_INTERPOLATE)
#: With the zero rule most of a slow product's calendar may be missing.
MAX_GAP_SHARE_ZERO = 0.9
#: From this share of zero periods on, demand is intermittent (Croston fits).
INTERMITTENT_ZERO_SHARE = 0.3

#: Words in a target's name that mean a flow counted per period (sales,
#: units, orders): a period with no row had none. Lower case, no accents.
_FLOW_WORDS = frozenset(
    {
        "sales",
        "sale",
        "sold",
        "units",
        "unit",
        "qty",
        "quantity",
        "orders",
        "order",
        "revenue",
        "turnover",
        "demand",
        "transactions",
        "tickets",
        "visits",
        "bookings",
        "ventas",
        "venta",
        "vendido",
        "vendidos",
        "vendidas",
        "unidades",
        "cantidad",
        "pedidos",
        "importe",
        "ingresos",
        "facturacion",
        "demanda",
        "transacciones",
        "reservas",
        "visitas",
        "consumo",
        "llamadas",
        "calls",
    }
)
#: Words that mean a level read at a moment (stock, price): a missing period
#: is an unknown reading, never a zero.
_LEVEL_WORDS = frozenset(
    {
        "stock",
        "inventory",
        "level",
        "price",
        "balance",
        "temperature",
        "rate",
        "existencias",
        "inventario",
        "nivel",
        "precio",
        "saldo",
        "temperatura",
        "tasa",
        "cotizacion",
        "tipo",
        "ocupacion",
        "occupancy",
    }
)


def _name_words(name: str) -> set[str]:
    import re
    import unicodedata

    plain = unicodedata.normalize("NFKD", str(name)).encode("ascii", "ignore").decode().lower()
    return set(re.split(r"[^a-z0-9]+", plain)) - {""}


def default_gap_fill(target: str | None) -> str:
    """The fill rule a target's name suggests: ``zero`` for flows, else ``interpolate``.

    Sales exported from a till have no row for a day without sales, so that
    day is a zero. A level (stock, price) missing for a day is unknown and is
    interpolated. Names that say neither keep the interpolation. Recorded on
    new pipelines at creation and offered to older ones by the preflight;
    never applied to a pipeline that has no rule.
    """
    words = _name_words(target or "")
    if words & _LEVEL_WORDS:
        return GAP_FILL_INTERPOLATE
    if words & _FLOW_WORDS:
        return GAP_FILL_ZERO
    return GAP_FILL_INTERPOLATE


def _calendar_frame(index: Any, calendar: dict[str, Any]) -> pd.DataFrame:
    from pycaret.utils.calendars import calendar_features

    return calendar_features(
        index, str(calendar.get("country")), events=bool(calendar.get("events", True))
    )


def _with_calendar(out: pd.DataFrame, calendar: dict[str, Any] | None) -> pd.DataFrame:
    """``out`` plus the holiday / bridge-day / retail-event columns of its index."""
    if not calendar or not calendar.get("country"):
        return out
    features = _calendar_frame(out.index, calendar)
    kept = out.drop(columns=[c for c in features.columns if c in out.columns])
    joined = pd.concat([kept, features], axis=1)
    joined.attrs = dict(out.attrs)
    return joined


def _empty_cells_only(notes: list[dict[str, Any]], added: int) -> list[dict[str, Any]]:
    """Zero-fill notes without the ``added`` dates, which have a note of their own."""
    out = []
    for n in notes:
        if n["code"] == "preflight_series_gaps_zero":
            count = int(n["params"]["count"]) - added
            if count <= 0:
                continue
            n = _note("preflight_series_gaps_zero", count=count)
        out.append(n)
    return out


def _intermittency(out: pd.DataFrame, target: str | None) -> None:
    """Record the share of zero periods (``attrs["zero_share"]``)."""
    if target is None or target not in out.columns or not len(out):
        return
    out.attrs["zero_share"] = float((out[target] == 0).mean())


def prepare_time_series_frame(
    df: pd.DataFrame,
    target: str | None,
    *,
    date_column: str | None = None,
    steps: Iterable[dict[str, Any]] = (),
    duplicates: str | None = None,
    bad_dates: str | None = None,
    drop_text: bool = False,
    gap_fill: str | None = None,
    calendar: dict[str, Any] | None = None,
    series_column: str | None = None,
    series_cap: int | None = None,
    series_min_rows: int = 0,
) -> pd.DataFrame:
    """Return ``df`` sorted and indexed by its date column.

    With a regular frequency the index becomes a ``PeriodIndex`` (what
    seasonality detection reads); otherwise the rows keep their time order on
    a fresh ``RangeIndex`` so relative forecast horizons still work. Without
    any date column the rows keep their file order on a ``RangeIndex``. The
    result's ``attrs["time_index"]`` says which (``TIME_INDEX_DATE`` /
    ``TIME_INDEX_ROW_ORDER``) and ``attrs["notes"]`` what was repaired: text
    numbers read as numbers, missing dates of a regular calendar added, missing
    values interpolated. ``duplicates`` (``mean`` / ``sum`` / ``last``) merges
    rows with the same date and ``bad_dates="drop"`` leaves out rows without a
    readable one; both are the user's choice. Raises ``TimeSeriesDataError``
    when several columns look like dates and none was chosen, a step uses the
    date column, the target is not a number, or the dates have missing /
    unparseable values or duplicates and no choice was made.

    ``gap_fill`` (``zero`` / ``interpolate``) says what a missing date or
    empty value of the series means. Unset means ``interpolate``, so a
    pipeline saved before the setting existed keeps its results; new
    pipelines record the rule their target's name suggests when they are
    created (:func:`default_gap_fill`). ``calendar`` (``{"country": "MX", "events": true}``)
    adds holiday, bridge-day and retail-event columns from the dates. With a
    ``series_column`` the data holds many series (one per SKU or store); the
    result is then their total per date, see
    :func:`pycaret_server.runs.panel.prepare_panel`.
    """
    rule = gap_fill if gap_fill in GAP_FILL_RULES else GAP_FILL_INTERPOLATE
    if series_column:
        from pycaret_server.runs.panel import prepare_panel

        return prepare_panel(
            df,
            target,
            series_column,
            date_column=date_column,
            steps=steps,
            duplicates=duplicates,
            bad_dates=bad_dates,
            drop_text=drop_text,
            gap_fill=rule,
            calendar=calendar,
            cap=series_cap,
            min_rows=series_min_rows,
        ).total()
    notes: list[dict[str, Any]] = []
    column = resolve_date_column(df, target, date_column)
    if column is None and calendar and calendar.get("country"):
        raise TimeSeriesDataError(
            "Holidays need dates: choose the date column in the forecast settings, or turn "
            "the holiday calendar off.",
            code="ts_calendar_needs_dates",
        )
    if target is not None and target in df.columns:
        if drop_text:
            from pycaret_server.runs.number_text import text_among_numbers

            text_rows = text_among_numbers(df[target])
            if text_rows is not None:
                notes.append(
                    _note(
                        "preflight_target_text_dropped",
                        dropped=int(text_rows.sum()),
                        target=target,
                    )
                )
                df = df.loc[~text_rows]
        y, kept = numeric_target(df[target], target)
        notes += kept
        df = df.assign(**{target: y})
    if column is None:
        out = df.reset_index(drop=True)
        if target is not None and target in out.columns:
            out, filled = _fill_series(out, target, rule)
            out, notes = out.reset_index(drop=True), [*notes, *filled]
        out.attrs["time_index"] = TIME_INDEX_ROW_ORDER
        out.attrs["notes"] = notes
        out.attrs["gap_fill"] = rule
        _intermittency(out, target)
        return out
    check_steps_avoid_date_column(steps, column)
    raw = df[column]
    stamps = parse_dates(raw)
    bad = stamps.isna()
    if bad.any() and bad_dates == "drop" and not bad.all():
        notes.append(_note("preflight_bad_dates_dropped", dropped=int(bad.sum())))
        df, raw, stamps = df.loc[~bad], raw[~bad], stamps[~bad]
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
    if dup.any() and duplicates in DUPLICATE_RULES:
        merged = int(stamps.duplicated().sum())
        df, stamps = _merge_duplicates(df, column, target, stamps, duplicates)
        notes.append(_note("preflight_duplicate_dates_merged", merged=merged))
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
    holes = 0
    if freq is None:
        share = MAX_GAP_SHARE_ZERO if rule == GAP_FILL_ZERO else MAX_GAP_SHARE
        out, holes = _fill_missing_dates(out, share)
        if holes and rule == GAP_FILL_ZERO:
            notes.append(_note("preflight_dates_filled_zero", count=holes))
        elif holes:
            notes.append(_note("preflight_dates_filled", count=holes))
        if holes:
            freq = pd.infer_freq(out.index)
    if target is not None and target in out.columns:
        out, filled = _fill_series(out, target, rule)
        notes += _empty_cells_only(filled, holes) if rule == GAP_FILL_ZERO else filled
    if freq is None:
        if len(out) >= 3:
            notes.append(_note("preflight_irregular_dates", column=column))
        out = _with_calendar(out, calendar)
        out = out.reset_index(drop=True)
    else:
        try:
            out.index = pd.DatetimeIndex(out.index, freq=freq).to_period()
        except (TypeError, ValueError):
            out.index = pd.DatetimeIndex(out.index, freq=freq)
        out = _with_calendar(out, calendar)
    out.attrs["gap_fill"] = rule
    _intermittency(out, target)
    out.attrs["time_index"] = TIME_INDEX_DATE
    out.attrs["date_column"] = column
    out.attrs["notes"] = notes
    return out


#: How rows with the same date become one (the user's choice).
DUPLICATE_RULES = ("mean", "sum", "last")


def _merge_duplicates(
    df: pd.DataFrame, column: str, target: str | None, stamps: pd.Series, rule: str
) -> tuple[pd.DataFrame, pd.Series]:
    """One row per date: ``rule`` for the series, the last value of the rest."""
    how = {c: "last" for c in df.columns if c != column}
    if target in how:
        how[target] = rule
    out = df.drop(columns=[column]).groupby(stamps.to_numpy()).agg(how)
    out = out.reset_index(names=column)
    return out, pd.Series(pd.to_datetime(out[column]), index=out.index)


def parse_dates(raw: pd.Series) -> pd.Series:
    """``raw`` as timestamps; ``202001`` / ``20200131`` / ``2020`` are dates, not epochs."""
    if pd.api.types.is_integer_dtype(raw):
        text = raw.astype(str)
        for length, fmt in ((8, "%Y%m%d"), (6, "%Y%m"), (4, "%Y")):
            if (text.str.len() == length).all():
                return pd.to_datetime(text, format=fmt, errors="coerce")
    return pd.to_datetime(raw, errors="coerce")
