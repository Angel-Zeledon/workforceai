"""Many series in one dataset: one per product (SKU), store or channel.

A shop's export is long: ``date, sku, units``. Each value of the series
column (``forecast.series_column``) is its own series. Every series is put on
the shared calendar of the data and prepared alone by
:func:`pycaret_server.runs.time_series.prepare_time_series_frame`, so the gap
rule applies per series: with ``zero``, a product with no row on a day sold
nothing that day, also after its last sale up to the end of the data.

The same algorithm is then trained on every series (see
:func:`fit_panel`); nothing is shared between series and nothing is kept
between calls. How many series one run trains is capped
(:func:`series_cap`): the evaluation accounts of the hosted service have a
fixed, visible cap and a licensed install sets its own. Over the cap the
largest series (by total) are kept and a note says how many were left out.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pandas as pd

from pycaret_server.runs.time_series import (
    DUPLICATE_RULES,
    GAP_FILL_INTERPOLATE,
    GAP_FILL_ZERO,
    INTERMITTENT_ZERO_SHARE,
    MAX_GAP_SHARE_ZERO,
    TIME_INDEX_DATE,
    TimeSeriesDataError,
    _merge_duplicates,
    _note,
    _with_calendar,
    check_steps_avoid_date_column,
    numeric_target,
    parse_dates,
    prepare_time_series_frame,
    regular_grid,
    resolve_date_column,
)

#: Most series kept in a trial's per-series table (the rest are counted).
MAX_SERIES_ROWS = 1000


@dataclass
class Panel:
    """The prepared series of a dataset with a series column."""

    column: str
    target: str
    date_column: str
    series: dict[str, pd.DataFrame]
    total_series: int
    cap: int | None
    capped: list[str] = field(default_factory=list)
    too_short: list[str] = field(default_factory=list)
    notes: list[dict[str, Any]] = field(default_factory=list)
    calendar: dict[str, Any] | None = None

    def total(self) -> pd.DataFrame:
        """The series added up per date (what the Forecast tab and report show)."""
        parts = [frame[self.target].rename(key) for key, frame in self.series.items()]
        wide = pd.concat(parts, axis=1).sort_index()
        out = wide.sum(axis=1, min_count=1).to_frame(self.target)
        out.index.name = self.date_column
        out = _with_calendar(out, self.calendar)
        out.attrs["time_index"] = TIME_INDEX_DATE
        out.attrs["date_column"] = self.date_column
        out.attrs["series_column"] = self.column
        out.attrs["notes"] = list(self.notes)
        shares = [float((f[self.target] == 0).mean()) for f in self.series.values() if len(f)]
        out.attrs["zero_share"] = float(np.median(shares)) if shares else 0.0
        out.attrs["intermittent_series"] = sum(s >= INTERMITTENT_ZERO_SHARE for s in shares)
        out.attrs["series_count"] = len(self.series)
        out.attrs["series_total"] = self.total_series
        out.attrs["series_cap"] = self.cap
        return out


def series_cap(db: Any, workspace_id: str | None) -> int:
    """How many series one forecasting run of this workspace may train.

    The install's ``forecast_max_series``, lowered by the hosted plan's
    ``max_forecast_series`` when billing is on (evaluation accounts).
    """
    from pycaret_server.config import get_settings

    cap = int(get_settings().forecast_max_series)
    if db is None or not workspace_id or not get_settings().billing_enabled:
        return cap
    from pycaret_server.billing.plans import effective_plan, limits_for
    from pycaret_server.db import Workspace

    ws = db.get(Workspace, workspace_id)
    limits = limits_for(effective_plan(ws)) if ws is not None else None
    plan_cap = getattr(limits, "max_forecast_series", None) if limits is not None else None
    return min(cap, int(plan_cap)) if plan_cap else cap


def _key(value: Any) -> str:
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


def _check_series_column(
    df: pd.DataFrame, target: str | None, column: str, steps: Iterable[dict[str, Any]]
) -> None:
    if column not in df.columns:
        raise TimeSeriesDataError(
            f"The series column {column!r} is not in this dataset. Pick another one in the "
            "forecast settings.",
            code="ts_series_column_missing",
            column=column,
        )
    if column == target:
        raise TimeSeriesDataError(
            f"{column!r} is the value being forecast; it cannot also name the series.",
            code="ts_series_column_is_target",
            column=column,
        )
    for step in steps:
        if step.get("enabled", True) and column in (step.get("columns") or []):
            raise TimeSeriesDataError(
                f"Step {step.get('id')!r} uses the series column {column!r}, which only says "
                "which series a row belongs to. Remove it from that step.",
                code="ts_step_uses_series_column",
                step_id=step.get("id"),
                column=column,
            )


def prepare_panel(
    df: pd.DataFrame,
    target: str | None,
    series_column: str,
    *,
    date_column: str | None = None,
    steps: Iterable[dict[str, Any]] = (),
    duplicates: str | None = None,
    bad_dates: str | None = None,
    drop_text: bool = False,
    gap_fill: str = GAP_FILL_INTERPOLATE,
    calendar: dict[str, Any] | None = None,
    cap: int | None = None,
    min_rows: int = 0,
) -> Panel:
    """Split ``df`` by ``series_column`` and prepare every series on the shared calendar.

    Raises ``TimeSeriesDataError`` (coded) when the series column or the
    dates are unusable, when a series repeats a date and no merge rule was
    chosen, or when no series is long enough (``min_rows``).
    """
    steps = list(steps)
    if not target or target not in df.columns:
        raise TimeSeriesDataError(
            f"The series {target!r} has no values.", code="ts_target_empty", target=str(target)
        )
    _check_series_column(df, target, series_column, steps)
    column = resolve_date_column(df.drop(columns=[series_column]), target, date_column)
    if column is None:
        raise TimeSeriesDataError(
            "Several series need a date column to line them up. Choose it in the forecast "
            "settings.",
            code="ts_series_needs_dates",
            column=series_column,
        )
    check_steps_avoid_date_column(steps, column)
    notes: list[dict[str, Any]] = []
    keys = df[series_column]
    missing_key = keys.isna() | (keys.astype(str).str.strip() == "")
    if missing_key.any():
        notes.append(_note("preflight_series_key_missing", dropped=int(missing_key.sum())))
        df = df.loc[~missing_key]
    if drop_text:
        from pycaret_server.runs.number_text import text_among_numbers

        text_rows = text_among_numbers(df[target])
        if text_rows is not None:
            notes.append(
                _note("preflight_target_text_dropped", dropped=int(text_rows.sum()), target=target)
            )
            df = df.loc[~text_rows]
    y, kept = numeric_target(df[target], target)
    notes += kept
    df = df.assign(**{target: y, series_column: df[series_column].map(_key)})

    stamps = parse_dates(df[column])
    bad = stamps.isna()
    if bad.any() and bad_dates == "drop" and not bad.all():
        notes.append(_note("preflight_bad_dates_dropped", dropped=int(bad.sum())))
        df, stamps = df.loc[~bad], stamps[~bad]
        bad = stamps.isna()
    if bad.any():
        raw = df[column]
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
    df = df.assign(**{column: stamps})

    # Largest series first, so a cap keeps the ones that matter most.
    totals = df[target].abs().groupby(df[series_column], sort=False).sum()
    order = sorted(totals.index, key=lambda k: (-float(totals[k]), k))
    capped: list[str] = []
    if cap is not None and len(order) > cap:
        capped = order[cap:]
        order = order[:cap]
        notes.append(_note("preflight_series_capped", kept=cap, total=len(totals), cap=cap))
        df = df.loc[df[series_column].isin(order)]

    # The shared calendar: every date any kept series has, completed when a
    # regular calendar fits (a slow product alone could look irregular).
    dates = pd.DatetimeIndex(df[column].drop_duplicates()).sort_values()
    grid = None
    if len(dates) >= 3 and pd.infer_freq(dates) is not None:
        grid = dates
    elif len(dates) >= 3:
        grid = regular_grid(dates, MAX_GAP_SHARE_ZERO)
    end = dates[-1] if len(dates) else None

    series: dict[str, pd.DataFrame] = {}
    too_short: list[str] = []
    merged = 0
    zero_dates = 0
    tally: dict[str, dict[str, Any]] = {}
    groups = dict(tuple(df.groupby(series_column, sort=False)))
    for key in order:
        sub = groups[key].drop(columns=[series_column])
        sub_stamps = sub[column]
        dup = sub_stamps.duplicated(keep=False)
        if dup.any() and duplicates in DUPLICATE_RULES:
            merged += int(sub_stamps.duplicated().sum())
            sub, sub_stamps = _merge_duplicates(sub, column, target, sub_stamps, duplicates)
            sub = sub.assign(**{column: sub_stamps.to_numpy()})
        elif dup.any():
            first = sub_stamps[dup].iloc[0]
            raise TimeSeriesDataError(
                f"The series {key!r} has {int(sub_stamps.duplicated().sum())} rows that share "
                f"a date (for example {first}). Choose how to merge them (sum for sales) in the "
                "forecast settings.",
                code="ts_series_date_duplicates",
                series=key,
                n_duplicates=int(sub_stamps.duplicated().sum()),
                example=str(first),
            )
        if gap_fill == GAP_FILL_ZERO and grid is not None and end is not None:
            # A day without a row is a day without sales, up to the end of the data.
            span = grid[(grid >= sub[column].min()) & (grid <= end)]
            indexed = sub.set_index(column).sort_index()
            added = ~span.isin(indexed.index)
            if added.any():
                full = indexed.reindex(span)
                others = [c for c in full.columns if c != target]
                if others:
                    filled = full[others].ffill().bfill()
                    full.loc[added, others] = filled.loc[added, others]
                full.loc[added, target] = 0.0
                zero_dates += int(added.sum())
                indexed = full
            sub = indexed.rename_axis(column).reset_index()
        prepared = prepare_time_series_frame(
            sub, target, date_column=column, gap_fill=gap_fill, calendar=calendar
        )
        for n in prepared.attrs.get("notes") or []:
            _tally(tally, n)
        if len(prepared) < min_rows:
            too_short.append(key)
            continue
        series[key] = prepared
    if merged:
        notes.append(_note("preflight_duplicate_dates_merged", merged=merged))
    if zero_dates:
        notes.append(_note("preflight_dates_filled_zero", count=zero_dates))
    notes += list(tally.values())
    if too_short:
        notes.append(_note("preflight_series_too_short", count=len(too_short), needed=min_rows))
    if not series:
        raise TimeSeriesDataError(
            f"No series has the {min_rows} dates these forecast settings need. Lower the "
            "horizon or the number of folds.",
            code="ts_series_all_too_short",
            needed=min_rows,
            series=len(order),
        )
    return Panel(
        column=series_column,
        target=target,
        date_column=column,
        series=series,
        total_series=len(totals),
        cap=cap,
        capped=capped,
        too_short=too_short,
        notes=notes,
        calendar=calendar,
    )


def _tally(tally: dict[str, dict[str, Any]], note: dict[str, Any]) -> None:
    """Add up per-series notes of one code (counts summed, other params kept)."""
    code = note["code"]
    if code == "preflight_dates_filled_zero":
        return  # the panel's own calendar fill is counted once, above
    seen = tally.get(code)
    if seen is None:
        tally[code] = {"code": code, "params": dict(note["params"])}
        return
    for name, value in note["params"].items():
        if isinstance(value, int) and isinstance(seen["params"].get(name), int):
            seen["params"][name] += value


# ------------------------------------------------------------------ training


@dataclass
class PanelForecaster:
    """One fitted forecaster per series; forecasts add up to the total.

    Pickled as the trial's model. ``predict`` returns the total over the
    series (what the Forecast tab compares with the total series);
    :meth:`predict_by_series` returns each series' own forecast.
    """

    series_column: str
    forecasters: dict[str, Any]
    holdout_X: dict[str, Any] = field(default_factory=dict)

    def predict_by_series(self, fh: Any = None, X: Any = None) -> pd.DataFrame:
        """Long table ``series, period, y_pred`` (``X`` is ignored: each series keeps its own)."""
        rows = []
        for key, model in self.forecasters.items():
            kwargs: dict[str, Any] = {"fh": fh}
            own_x = self.holdout_X.get(key)
            if own_x is not None:
                kwargs["X"] = own_x
            pred = model.predict(**kwargs)
            if isinstance(pred, pd.DataFrame):
                pred = pred.iloc[:, 0]
            rows.append(
                pd.DataFrame({"series": key, "period": pred.index, "y_pred": pred.to_numpy()})
            )
        if not rows:
            return pd.DataFrame(columns=["series", "period", "y_pred"])
        return pd.concat(rows, ignore_index=True)

    def predict(self, fh: Any = None, X: Any = None) -> pd.Series:
        """The forecasts of all series added up per period."""
        long = self.predict_by_series(fh)
        return long.groupby("period", sort=True)["y_pred"].sum()


def fit_panel(
    panel: Panel,
    fit_one: Callable[[str, pd.DataFrame], tuple[Any, dict[str, Any]]],
    *,
    fh: int,
) -> tuple[PanelForecaster, dict[str, Any], dict[str, Any]]:
    """Train ``fit_one(key, frame) -> (model, metrics)`` on every series.

    Returns the panel model, the metrics averaged over the series that
    trained (the trial's leaderboard row) and the per-series record stored
    on the trial (``params._series``). A series whose fit fails is listed
    with its reason; the trial fails only when none trains.
    """
    forecasters: dict[str, Any] = {}
    holdout_x: dict[str, Any] = {}
    rows: list[dict[str, Any]] = []
    failed: list[dict[str, Any]] = []
    first_error: Exception | None = None
    for key, frame in panel.series.items():
        try:
            model, metrics = fit_one(key, frame)
        except Exception as exc:  # noqa: BLE001 - one bad series does not sink the others
            first_error = first_error or exc
            failed.append({"series": key, "error": f"{type(exc).__name__}: {exc}"[:300]})
            continue
        forecasters[key] = model
        exog = frame.drop(columns=[panel.target])
        if exog.shape[1] > 0:
            holdout_x[key] = exog.iloc[-fh:]
        y = frame[panel.target]
        rows.append(
            {
                "series": key,
                "points": len(frame),
                "total": float(y.sum()),
                "zero_share": round(float((y == 0).mean()), 4),
                "metrics": metrics,
            }
        )
    if not forecasters:
        raise first_error or RuntimeError("no series could be trained")
    names = sorted({m for r in rows for m in r["metrics"]})
    mean: dict[str, Any] = {}
    for name in names:
        values = [r["metrics"].get(name) for r in rows]
        numbers = [float(v) for v in values if isinstance(v, (int, float)) and np.isfinite(v)]
        mean[name] = float(np.mean(numbers)) if numbers else None
    rows.sort(key=lambda r: -r["total"])
    record = {
        "column": panel.column,
        "total": panel.total_series,
        "trained": len(rows),
        "cap": panel.cap,
        "capped": len(panel.capped),
        "too_short": len(panel.too_short),
        "failed": failed[:50],
        "intermittent": sum(r["zero_share"] >= INTERMITTENT_ZERO_SHARE for r in rows),
        "rows": rows[:MAX_SERIES_ROWS],
    }
    return PanelForecaster(panel.column, forecasters, holdout_x), mean, record
