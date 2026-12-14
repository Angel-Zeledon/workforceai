"""Rolling-origin backtest of a trained forecaster.

A backtest answers "how wrong would this model have been, had we used it at
several moments of the past?". The series is cut at ``windows`` moments (the
last window ends at the end of the series); at each one the model is cloned
and refitted on the history before it and asked for the next ``fh`` periods,
which are then compared with what really happened (an expanding window).

Prediction intervals come from the forecaster itself when it supports them
(``interval_method == "model"``). Otherwise they are built from the errors of
the backtest (``"empirical"``): the ``coverage`` quantile of the absolute error
at each step ahead, taken from the *other* windows so a window is never judged
by an interval that has seen its own error.

:func:`backtest` is pure (no database, no files) and works on any object with
``fit(y, X=None)`` and ``predict(fh, X=None)``; sktime is used only when
installed. A time budget can be given as a ``deadline`` (``time.monotonic``
value) that is checked between fits.
"""

from __future__ import annotations

import copy
import time
from typing import Any

import numpy as np
import pandas as pd

from pycaret_server.errors import ApiError

MIN_WINDOWS, MAX_WINDOWS = 2, 6
#: Most series shown for a multi-series model (the largest by volume).
MAX_PANEL_SERIES = 5
#: Rows of history sent back for the chart.
MAX_HISTORY = 300
#: Fewest rows the first window may train on.
MIN_TRAIN_ROWS = 8


def _round(value: float | None, digits: int = 6) -> float | None:
    if value is None or not np.isfinite(value):
        return None
    return round(float(value), digits)


def _stamp(ix: Any) -> str:
    """A date (or position) of a series index as text."""
    if isinstance(ix, pd.Period):
        return ix.to_timestamp().date().isoformat()
    if isinstance(ix, pd.Timestamp):
        return ix.date().isoformat()
    return str(ix)


def _stamps(index: pd.Index) -> list[str]:
    return [_stamp(i) for i in index]


def _clone(model: Any) -> Any:
    try:
        from sklearn.base import clone

        return clone(model)
    except Exception:  # noqa: BLE001 - not a scikit-learn style object
        return copy.deepcopy(model)


def _horizon(fh: int) -> Any:
    try:
        from sktime.forecasting.base import ForecastingHorizon
    except ImportError:  # sktime is optional here
        return list(range(1, fh + 1))
    return ForecastingHorizon(list(range(1, fh + 1)), is_relative=True)


def _first_column(pred: Any) -> pd.Series:
    if isinstance(pred, pd.DataFrame):
        pred = pred.iloc[:, 0]
    return pd.Series(pred)


def _supports_interval(model: Any) -> bool:
    """True when the forecaster can give its own prediction intervals."""
    if not hasattr(model, "predict_interval"):
        return False
    getter = getattr(model, "get_tag", None)
    if getter is None:
        return True
    try:
        return bool(getter("capability:pred_int", False, raise_error=False))
    except Exception:  # noqa: BLE001
        return False


def _fit(model: Any, y: pd.Series, X: pd.DataFrame | None) -> None:
    if X is not None:
        model.fit(y, X=X)
    else:
        model.fit(y)


def _model_interval(
    model: Any, horizon: Any, X: pd.DataFrame | None, coverage: float, fh: int
) -> tuple[np.ndarray, np.ndarray] | None:
    """Lower / upper bounds from the model, or ``None`` when it cannot give them."""
    if not _supports_interval(model):
        return None
    try:
        kwargs: dict[str, Any] = {"fh": horizon, "coverage": [coverage]}
        if X is not None:
            kwargs["X"] = X
        out = model.predict_interval(**kwargs)
        lower = np.asarray(out.iloc[:, 0], dtype=float)
        upper = np.asarray(out.iloc[:, 1], dtype=float)
    except Exception:  # noqa: BLE001 - fall back to the empirical interval
        return None
    if len(lower) != fh or len(upper) != fh:
        return None
    if not (np.isfinite(lower).all() and np.isfinite(upper).all()):
        return None
    return lower, upper


def _check_deadline(deadline: float | None) -> None:
    if deadline is not None and time.monotonic() > deadline:
        raise ApiError(
            504,
            "backtest_timed_out",
            "the backtest took too long; try fewer windows or a shorter series",
        )


def _min_train(seasonal_period: int | None) -> int:
    season = seasonal_period if isinstance(seasonal_period, int) and seasonal_period > 1 else 0
    return max(MIN_TRAIN_ROWS, 2 * season)


def _window_metrics(actual: np.ndarray, pred: np.ndarray) -> dict[str, float | None]:
    err = pred - actual
    nonzero = actual != 0
    mape = float(np.mean(np.abs(err[nonzero] / actual[nonzero])) * 100) if nonzero.any() else None
    return {
        "mae": _round(float(np.mean(np.abs(err)))),
        "mape": _round(mape, 4),
        "bias": _round(float(np.mean(err))),
    }


def _mean(values: list[float | None]) -> float | None:
    numbers = [v for v in values if v is not None]
    return _round(float(np.mean(numbers))) if numbers else None


def backtest(
    pipeline: Any,
    frame: pd.DataFrame,
    target: str,
    *,
    fh: int,
    windows: int,
    coverage: float,
    seasonal_period: int | None = None,
    future_X: pd.DataFrame | None = None,
    deadline: float | None = None,
) -> dict[str, Any]:
    """Backtest ``pipeline`` on ``frame`` (``target`` column plus optional covariates).

    ``fh`` steps are forecast in each of ``windows`` windows (2-6); the last
    window ends at the last row. Raises a coded 422 ``ApiError`` when the
    series is too short or the arguments are out of range, and a 422
    ``backtest_model_failed`` when the model cannot be refitted or asked for a
    forecast. ``future_X`` holds the covariate values of the ``fh`` periods
    after the last row; without it a model that uses covariates has no future
    forecast (``future.available`` is false with a ``reason_code``).
    """
    if not (MIN_WINDOWS <= windows <= MAX_WINDOWS):
        raise ApiError(
            422,
            "backtest_windows_out_of_range",
            f"the number of windows must be between {MIN_WINDOWS} and {MAX_WINDOWS}",
            minimum=MIN_WINDOWS,
            maximum=MAX_WINDOWS,
            windows=windows,
        )
    if not (0.5 <= coverage < 1):
        raise ApiError(
            422,
            "backtest_coverage_out_of_range",
            "the interval level must be between 50% and 99%",
            coverage=coverage,
        )
    if fh < 1:
        raise ApiError(422, "backtest_horizon_invalid", "the forecast horizon must be at least 1")
    y = frame[target].astype(float)
    n = len(y)
    needed = windows * fh + _min_train(seasonal_period)
    if n < needed:
        raise ApiError(
            422,
            "backtest_series_too_short",
            f"the series has {n} periods; {windows} windows of {fh} periods need at least "
            f"{needed}",
            have=n,
            needed=needed,
            windows=windows,
            horizon=fh,
        )
    exog = frame.drop(columns=[target])
    X_all: pd.DataFrame | None = exog if exog.shape[1] > 0 else None
    horizon = _horizon(fh)

    raw: list[dict[str, Any]] = []
    for k in range(windows):
        _check_deadline(deadline)
        origin = n - fh * (windows - k)
        y_train, y_test = y.iloc[:origin], y.iloc[origin : origin + fh]
        x_train = X_all.iloc[:origin] if X_all is not None else None
        x_test = X_all.iloc[origin : origin + fh] if X_all is not None else None
        model = _clone(pipeline)
        try:
            _fit(model, y_train, x_train)
            pred = _first_column(model.predict(fh=horizon, X=x_test) if x_test is not None
                                 else model.predict(fh=horizon))
        except ApiError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise ApiError(
                422,
                "backtest_model_failed",
                f"the model could not be refitted for the backtest: {type(exc).__name__}",
                reason=type(exc).__name__,
            ) from exc
        if len(pred) != fh:
            raise ApiError(
                422,
                "backtest_model_failed",
                "the model returned a forecast of the wrong length",
                reason="length",
            )
        interval = _model_interval(model, horizon, x_test, coverage, fh)
        raw.append(
            {
                "origin": origin,
                "dates": _stamps(y_test.index),
                "actual": y_test.to_numpy(dtype=float),
                "forecast": pred.to_numpy(dtype=float),
                "interval": interval,
            }
        )

    use_model = all(w["interval"] is not None for w in raw)
    method = "model" if use_model else "empirical"
    abs_err = np.vstack([np.abs(w["forecast"] - w["actual"]) for w in raw])  # windows x fh

    def empirical_width(rows: np.ndarray) -> np.ndarray:
        return np.quantile(rows, coverage, axis=0)

    out_windows: list[dict[str, Any]] = []
    for k, w in enumerate(raw):
        if use_model:
            lower, upper = w["interval"]
        else:
            others = np.delete(abs_err, k, axis=0)
            width = empirical_width(others)
            lower, upper = w["forecast"] - width, w["forecast"] + width
        inside = (w["actual"] >= lower) & (w["actual"] <= upper)
        out_windows.append(
            {
                "index": k + 1,
                "start": w["dates"][0],
                "end": w["dates"][-1],
                **_window_metrics(w["actual"], w["forecast"]),
                "coverage": _round(float(np.mean(inside)), 4),
                "dates": w["dates"],
                "actual": [_round(v) for v in w["actual"]],
                "forecast": [_round(v) for v in w["forecast"]],
                "lower": [_round(v) for v in lower],
                "upper": [_round(v) for v in upper],
            }
        )

    _check_deadline(deadline)
    future = _future(
        pipeline, y, X_all, future_X, horizon, fh, coverage, use_model, empirical_width(abs_err)
    )
    history = y.iloc[-MAX_HISTORY:]
    return {
        "fh": fh,
        "windows": windows,
        "coverage_target": coverage,
        "interval_method": method,
        "seasonal_period": seasonal_period,
        "target": target,
        "history": {"dates": _stamps(history.index), "values": [_round(v) for v in history]},
        "windows_detail": out_windows,
        "summary": {
            "mae": _mean([w["mae"] for w in out_windows]),
            "mape": _mean([w["mape"] for w in out_windows]),
            "bias": _mean([w["bias"] for w in out_windows]),
            "coverage": _mean([w["coverage"] for w in out_windows]),
        },
        "future": future,
    }


def _future(
    pipeline: Any,
    y: pd.Series,
    X_all: pd.DataFrame | None,
    future_X: pd.DataFrame | None,
    horizon: Any,
    fh: int,
    coverage: float,
    use_model: bool,
    width: np.ndarray,
) -> dict[str, Any]:
    """The forecast of the ``fh`` periods after the last row, fitted on every row."""
    if X_all is not None and (future_X is None or len(future_X) < fh):
        return {"available": False, "reason_code": "future_needs_covariates"}
    x_future = future_X.iloc[:fh] if X_all is not None and future_X is not None else None
    model = _clone(pipeline)
    try:
        _fit(model, y, X_all)
        pred = _first_column(
            model.predict(fh=horizon, X=x_future) if x_future is not None else model.predict(fh=horizon)
        )
    except Exception:  # noqa: BLE001
        return {"available": False, "reason_code": "future_failed"}
    if len(pred) != fh:
        return {"available": False, "reason_code": "future_failed"}
    values = pred.to_numpy(dtype=float)
    interval = _model_interval(model, horizon, x_future, coverage, fh) if use_model else None
    if interval is None:
        lower, upper = values - width, values + width
    else:
        lower, upper = interval
    return {
        "available": True,
        "dates": _stamps(pred.index),
        "forecast": [_round(v) for v in values],
        "lower": [_round(v) for v in lower],
        "upper": [_round(v) for v in upper],
    }


# ---------------------------------------------------------------- many series


def _hierarchy(results: dict[str, dict[str, Any]], shares: dict[str, float]) -> dict[str, Any]:
    """Bottom-up check: do the series' forecasts add up to what the total did?

    There is no reconciliation: the forecast of the total is the plain sum of
    the series' forecasts, and ``gap_pct`` says how far that sum was from the
    summed actuals (positive: the sum was too high).
    """
    keys = list(results)
    out: dict[str, Any] = {"series_used": keys, "share_of_total_pct": None}
    if shares:
        out["share_of_total_pct"] = _round(100 * sum(shares.values()), 2)
    if len(keys) < 2:
        return {**out, "note_code": "hierarchy_single_series", "windows": [], "gap_pct": None}
    count = len(results[keys[0]]["windows_detail"])
    rows: list[dict[str, Any]] = []
    for i in range(count):
        parts = [results[k]["windows_detail"][i] for k in keys]
        if len({(p["start"], p["end"]) for p in parts}) != 1:
            return {**out, "note_code": "hierarchy_unaligned", "windows": [], "gap_pct": None}
        s = float(sum(sum(p["forecast"]) for p in parts))
        a = float(sum(sum(p["actual"]) for p in parts))
        rows.append(
            {
                "index": i + 1,
                "start": parts[0]["start"],
                "end": parts[0]["end"],
                "sum_of_series": _round(s),
                "total_actual": _round(a),
                "gap_pct": _round((s - a) / abs(a) * 100, 3) if a else None,
            }
        )
    s_all = float(sum(r["sum_of_series"] or 0 for r in rows))
    a_all = float(sum(r["total_actual"] or 0 for r in rows))
    out.update(
        {
            "note_code": "bottom_up_sum",
            "windows": rows,
            "sum_of_series": _round(s_all),
            "total_actual": _round(a_all),
            "gap_pct": _round((s_all - a_all) / abs(a_all) * 100, 3) if a_all else None,
        }
    )
    futures = [results[k]["future"] for k in keys]
    if all(f.get("available") for f in futures) and len({tuple(f["dates"]) for f in futures}) == 1:
        out["future_sum"] = {
            "dates": futures[0]["dates"],
            "forecast": [
                _round(float(sum(f["forecast"][j] for f in futures)))
                for j in range(len(futures[0]["dates"]))
            ],
        }
    return out


def backtest_panel(
    model: Any,
    series: dict[str, pd.DataFrame],
    target: str,
    *,
    fh: int,
    windows: int,
    coverage: float,
    seasonal_period: int | None = None,
    top_n: int = MAX_PANEL_SERIES,
    deadline: float | None = None,
) -> dict[str, Any]:
    """Backtest the largest ``top_n`` series of a multi-series model.

    ``model.forecasters`` maps a series name to its fitted forecaster and
    ``series`` the same names to their prepared frames. A series too short for
    the windows is left out (listed in ``skipped``); when none fits, the
    series-too-short error is raised.
    """
    keys = [k for k in series if k in getattr(model, "forecasters", {})]
    keys.sort(key=lambda k: -float(series[k][target].abs().sum()))
    keys = keys[: max(1, min(top_n, MAX_PANEL_SERIES))]
    grand = sum(float(f[target].abs().sum()) for f in series.values()) or 0.0
    results: dict[str, dict[str, Any]] = {}
    shares: dict[str, float] = {}
    skipped: list[dict[str, Any]] = []
    first_error: ApiError | None = None
    for key in keys:
        try:
            results[key] = backtest(
                model.forecasters[key],
                series[key],
                target,
                fh=fh,
                windows=windows,
                coverage=coverage,
                seasonal_period=seasonal_period,
                deadline=deadline,
            )
        except ApiError as exc:
            if exc.status_code == 504:
                raise
            first_error = first_error or exc
            skipped.append({"series": key, "reason_code": exc.code})
            continue
        shares[key] = float(series[key][target].abs().sum()) / grand if grand else 0.0
    if not results:
        raise first_error or ApiError(
            422, "backtest_series_too_short", "no series is long enough for the backtest"
        )
    methods = {r["interval_method"] for r in results.values()}
    first = next(iter(results.values()))
    return {
        "mode": "panel",
        "fh": fh,
        "windows": windows,
        "coverage_target": coverage,
        "interval_method": "model" if methods == {"model"} else "empirical",
        "seasonal_period": seasonal_period,
        "target": target,
        "series": [{"series": k, **r} for k, r in results.items()],
        "skipped": skipped,
        "summary": {
            name: _mean([r["summary"][name] for r in results.values()])
            for name in first["summary"]
        },
        "hierarchy": _hierarchy(results, shares),
    }


def single_result(result: dict[str, Any]) -> dict[str, Any]:
    """Mark a :func:`backtest` result as the single-series shape."""
    return {"mode": "single", **result}


def panel_frames(df: pd.DataFrame, target: str, choices: dict[str, Any]) -> dict[str, pd.DataFrame]:
    """The prepared frame of every series, from the choices stored with a run.

    ``choices`` is ``time_series_choices(setup)`` (it names the series column).
    """
    from pycaret_server.runs.panel import prepare_panel
    from pycaret_server.runs.time_series import GAP_FILL_INTERPOLATE, GAP_FILL_RULES

    gap = choices.get("gap_fill")
    return prepare_panel(
        df,
        target,
        choices["series_column"],
        date_column=choices.get("date_column"),
        duplicates=choices.get("duplicates"),
        bad_dates=choices.get("bad_dates"),
        drop_text=bool(choices.get("drop_text")),
        gap_fill=gap if gap in GAP_FILL_RULES else GAP_FILL_INTERPOLATE,
        calendar=choices.get("calendar"),
        cap=choices.get("series_cap"),
        min_rows=choices.get("series_min_rows", 0),
    ).series
