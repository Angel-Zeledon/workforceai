"""Preflight of a forecasting run: the series, its dates and the horizon.

Split from :mod:`pycaret_server.runs.run_preflight`, which owns the ``Issue``
type and passes its constructors in.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from typing import Any

import pandas as pd
from fastapi import status

from pycaret_server.api.model_selection import min_rows_for_forecast, time_series_choices
from pycaret_server.errors import ApiError
from pycaret_server.runs.time_series import (
    GAP_FILL_INTERPOLATE,
    GAP_FILL_ZERO,
    INTERMITTENT_ZERO_SHARE,
    TIME_INDEX_ROW_ORDER,
    TimeSeriesDataError,
    default_gap_fill,
    numeric_target,
    prepare_time_series_frame,
)

_UNPROCESSABLE = status.HTTP_422_UNPROCESSABLE_ENTITY
#: Fewer points than this and any accuracy is a rough guess.
SHORT_SERIES = 24


def _fix(action: str, **params: Any) -> dict[str, Any]:
    return {"action": action, "params": params}


def time_series_issues(
    df: pd.DataFrame,
    target: str | None,
    setup: dict[str, Any],
    steps: list[dict[str, Any]],
    block: Callable[..., Any],
    from_exception: Callable[..., Any],
    warn: Callable[..., Any],
    selected: Iterable[str] = (),
) -> tuple[pd.DataFrame, list[Any]]:
    """The frame the worker would train on, and what is wrong with it.

    ``selected`` are the chosen algorithms: Croston is suggested for
    intermittent demand, and algorithms that ignore the extra columns
    (holidays, promotions) are named.
    """
    selected = list(selected)
    if not target or target not in df.columns:
        return df, [
            block(
                ApiError(
                    _UNPROCESSABLE,
                    "data_target_missing_column",
                    f"the target column {target!r} is not in this dataset",
                    target=str(target or ""),
                ),
                [_fix("pick_target")],
            )
        ]
    try:
        # The series itself first: "not a number" outranks a date problem.
        choices = time_series_choices(setup)
        if not choices["drop_text"]:  # with the choice, the frame below skips those rows
            numeric_target(df[target], target)
        frame = prepare_time_series_frame(df, target, steps=steps, **choices)
    except TimeSeriesDataError as e:
        return df, [from_exception(e, _date_fixes(e, df, target))]
    issues: list[Any] = [
        warn(n["code"], fixes=_NOTE_FIXES.get(n["code"]), **n["params"])
        for n in frame.attrs.get("notes") or []
    ]
    issues += _series_and_demand_issues(frame, target, selected, warn)
    issues += _looks_like_sales(df, target, steps, choices, warn)
    rows = len(frame)
    if "fh" in setup and "fold" in setup:
        needed = min_rows_for_forecast(setup)
        if rows < needed:
            issues.append(
                block(
                    ApiError(
                        _UNPROCESSABLE,
                        "a_forecast_horizon_of_setup_with_setup2",
                        f"a forecast horizon of {setup['fh']} with {setup['fold']} folds needs at "
                        f"least {needed} rows; this dataset has {rows}. Lower the horizon or the "
                        "number of folds.",
                        setup=setup["fh"],
                        setup2=setup["fold"],
                        needed=needed,
                        rows=rows,
                    ),
                    _length_fixes(setup, rows),
                )
            )
            return frame, issues
    y = frame[target]
    if rows < SHORT_SERIES:
        issues.append(warn("data_short_series", rows=rows))
    if y.nunique() == 1:
        issues.append(warn("data_constant_series", target=target, value=f"{y.iloc[0]:g}"))
    elif bool((y == 0).any()) and frame.attrs.get("zero_share", 0) < INTERMITTENT_ZERO_SHARE:
        issues.append(warn("data_target_zeros_mape", zeros=int((y == 0).sum())))
    if frame.attrs.get("time_index") == TIME_INDEX_ROW_ORDER:
        numeric_dates = _columns_of_numeric_dates(df, target)
        issues.append(
            warn(
                "data_no_date_column",
                fixes=[_fix("set_date_column", column=c) for c in numeric_dates[:2]],
            )
        )
    return frame, issues


#: A gap-filling note offers the other rule.
_NOTE_FIXES: dict[str, list[dict[str, Any]]] = {
    "preflight_dates_filled_zero": [_fix("set_gap_fill", rule=GAP_FILL_INTERPOLATE)],
    "preflight_series_gaps_zero": [_fix("set_gap_fill", rule=GAP_FILL_INTERPOLATE)],
    "preflight_dates_filled": [_fix("set_gap_fill", rule=GAP_FILL_ZERO)],
    "preflight_series_gaps_filled": [_fix("set_gap_fill", rule=GAP_FILL_ZERO)],
}


def _series_and_demand_issues(
    frame: pd.DataFrame, target: str, selected: list[str], warn: Callable[..., Any]
) -> list[Any]:
    """Many series found, intermittent demand, and algorithms blind to extra columns."""
    issues: list[Any] = []
    croston = (
        [] if "croston" in selected else [_fix("add_model", model_id="croston", name="Croston")]
    )
    if frame.attrs.get("series_column"):
        issues.append(
            warn(
                "data_series_found",
                column=frame.attrs["series_column"],
                series=int(frame.attrs.get("series_total") or 0),
                used=int(frame.attrs.get("series_count") or 0),
                cap=int(frame.attrs.get("series_cap") or 0),
            )
        )
        intermittent = int(frame.attrs.get("intermittent_series") or 0)
        if intermittent:
            issues.append(
                warn(
                    "data_intermittent_series",
                    fixes=croston,
                    count=intermittent,
                    total=int(frame.attrs.get("series_count") or 0),
                )
            )
    elif frame.attrs.get("zero_share", 0) >= INTERMITTENT_ZERO_SHARE:
        share = round(100 * float(frame.attrs["zero_share"]))
        issues.append(warn("data_intermittent_demand", fixes=croston, share=f"{share}%"))
    extra = [c for c in frame.columns if c != target]
    blind = _models_ignoring_exogenous(selected) if extra else []
    if blind:
        issues.append(
            warn(
                "data_models_ignore_exogenous",
                fixes=[_fix("remove_model", model_id=m) for m in blind],
                models=", ".join(blind),
                columns=", ".join(str(c) for c in extra[:6]),
            )
        )
    return issues


_ZERO_NOTES = ("preflight_dates_filled_zero", "preflight_series_gaps_zero")


def _looks_like_sales(
    df: pd.DataFrame,
    target: str,
    steps: list[dict[str, Any]],
    choices: dict[str, Any],
    warn: Callable[..., Any],
) -> list[Any]:
    """A pipeline with no gap rule whose target is named like sales, and has holes.

    Pipelines saved before the rule existed keep estimating missing days;
    this says that those days probably sold nothing and offers the switch.
    """
    if choices.get("gap_fill") or default_gap_fill(target) != GAP_FILL_ZERO:
        return []
    try:
        zero = prepare_time_series_frame(
            df, target, steps=steps, **{**choices, "gap_fill": GAP_FILL_ZERO}
        )
    except TimeSeriesDataError:
        return []
    holes = sum(
        int(n["params"].get("count") or 0)
        for n in zero.attrs.get("notes") or []
        if n["code"] in _ZERO_NOTES
    )
    if not holes:
        return []
    return [
        warn(
            "data_gaps_look_like_sales",
            fixes=[_fix("set_gap_fill", rule=GAP_FILL_ZERO)],
            column=str(target),
            count=holes,
        )
    ]


def _models_ignoring_exogenous(selected: list[str]) -> list[str]:
    """Chosen forecasters that do not read extra columns (sktime's own tag)."""
    from pycaret.api.traits import algorithm_traits
    from pycaret.core.tasks import TaskType

    out = []
    for model_id in selected:
        try:
            uses = algorithm_traits(TaskType.TIME_SERIES, model_id).uses_exogenous
        except Exception:  # noqa: BLE001 - an unknown model is not judged
            continue
        if not uses:
            out.append(model_id)
    return out


def _series_column_candidates(df: pd.DataFrame, target: str | None, date: str) -> list[str]:
    """Text columns that tell apart rows sharing a date (a SKU or store column)."""
    if date not in df.columns:
        return []
    repeated = int(df.duplicated([date]).sum())
    out = []
    for c in df.columns:
        if c in (date, target) or pd.api.types.is_numeric_dtype(df[c]):
            continue
        if 1 < df[c].nunique() < len(df) and int(df.duplicated([date, c]).sum()) < repeated:
            out.append(str(c))
    return out[:2]


def _date_fixes(
    e: TimeSeriesDataError, df: pd.DataFrame | None = None, target: str | None = None
) -> list[dict[str, Any]]:
    params = e.params or {}
    if e.code == "ts_date_column_ambiguous":
        return [_fix("set_date_column", column=c) for c in (params.get("columns") or [])[:3]]
    if e.code == "ts_date_duplicates":
        series = (
            _series_column_candidates(df, target, str(params.get("column")))
            if df is not None
            else []
        )
        return [
            *[_fix("set_series_column", column=c) for c in series],
            _fix("set_duplicates", rule="mean"),
            _fix("set_duplicates", rule="sum"),
        ]
    if e.code == "ts_series_date_duplicates":
        return [_fix("set_duplicates", rule="sum"), _fix("set_duplicates", rule="mean")]
    if e.code in ("ts_series_column_missing", "ts_series_column_is_target"):
        return [_fix("clear_series_column")]
    if e.code == "ts_calendar_needs_dates":
        return [_fix("clear_calendar")]
    if e.code == "ts_date_values_invalid":
        return [_fix("drop_bad_dates", rows=params.get("n_bad")), _fix("clear_date_column")]
    if e.code in ("ts_date_column_missing", "ts_date_column_is_target"):
        return [_fix("clear_date_column")]
    if e.code == "ts_target_mostly_numbers":
        return [_fix("drop_text_targets", rows=params.get("rows"), scope="forecast"), _fix("pick_target")]
    if e.code == "ts_step_uses_date_column":
        return [_fix("open_step", step_id=str(params.get("step_id")))]
    return [_fix("pick_target")]


def _length_fixes(setup: dict[str, Any], rows: int) -> list[dict[str, Any]]:
    fixes = []
    fh, fold = int(setup["fh"]), int(setup["fold"])
    best = (rows - 1) // (fold + 1)
    if best >= 1:
        fixes.append(_fix("set_horizon", fh=best))
    fewer = (rows - 1) // fh - 1
    if 2 <= fewer < fold:
        fixes.append(_fix("set_forecast_folds", fold=fewer))
    if not fixes and (rows - 1) // 3 >= 1:
        fixes.append(_fix("set_horizon", fh=(rows - 1) // 3, fold=2))
    return fixes or [_fix("change_data")]


def _columns_of_numeric_dates(df: pd.DataFrame, target: str) -> list[str]:
    """Integer columns that read as dates (``202401``, ``20240131``, ``2024``)."""
    out = []
    for c in df.columns:
        s = df[c]
        if c == target or not pd.api.types.is_integer_dtype(s) or s.nunique() != len(s):
            continue
        low, high = int(s.min()), int(s.max())
        for start, end, fmt in (
            (19000101, 21001231, "%Y%m%d"),
            (190001, 210012, "%Y%m"),
            (1900, 2100, "%Y"),
        ):
            if (
                low >= start
                and high <= end
                and pd.to_datetime(s.astype(str), format=fmt, errors="coerce").notna().all()
            ):
                out.append(str(c))
                break
    return out
