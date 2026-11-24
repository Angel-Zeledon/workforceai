"""Preflight of a forecasting run: the series, its dates and the horizon.

Split from :mod:`pycaret_server.runs.run_preflight`, which owns the ``Issue``
type and passes its constructors in.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pandas as pd
from fastapi import status

from pycaret_server.api.model_selection import min_rows_for_forecast, time_series_choices
from pycaret_server.errors import ApiError
from pycaret_server.runs.time_series import (
    TIME_INDEX_ROW_ORDER,
    TimeSeriesDataError,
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
) -> tuple[pd.DataFrame, list[Any]]:
    """The frame the worker would train on, and what is wrong with it."""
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
        return df, [from_exception(e, _date_fixes(e))]
    issues: list[Any] = [warn(n["code"], **n["params"]) for n in frame.attrs.get("notes") or []]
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
    elif bool((y == 0).any()):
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


def _date_fixes(e: TimeSeriesDataError) -> list[dict[str, Any]]:
    params = e.params or {}
    if e.code == "ts_date_column_ambiguous":
        return [_fix("set_date_column", column=c) for c in (params.get("columns") or [])[:3]]
    if e.code == "ts_date_duplicates":
        return [
            _fix("set_duplicates", rule="mean"),
            _fix("set_duplicates", rule="sum"),
        ]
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
