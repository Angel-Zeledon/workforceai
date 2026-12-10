"""Forecast backtest of a trained time-series model.

  POST /runs/{run_id}/trials/{trial_id}/forecast/backtest

Refits the trial's forecaster at several past moments and compares what it
would have said with what happened; also returns the future forecast with an
interval band. Nothing is stored. Same access as viewing the trial.
"""

from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from pycaret_server.api.runs import _trial_access
from pycaret_server.auth import CurrentUser
from pycaret_server.automl import ts_backtest as bt
from pycaret_server.config import get_settings
from pycaret_server.db import get_db
from pycaret_server.errors import ApiError, from_exception
from pycaret_server.ratelimit import enforce_limit

router = APIRouter(tags=["automl"])

#: Seconds one backtest may take (the work stops at the next fit after this).
BACKTEST_TIMEOUT_SECONDS = 20.0


class BacktestIn(BaseModel):
    windows: int = Field(3, ge=bt.MIN_WINDOWS, le=bt.MAX_WINDOWS, description="Past windows to test")
    coverage: float = Field(0.9, ge=0.5, le=0.99, description="Share of actuals the band should hold")


def _compute(
    pipeline: Any, df: Any, target: str, snap: dict[str, Any], body: BacktestIn, deadline: float
) -> dict[str, Any]:
    from pycaret_server.api.model_selection import DEFAULT_FH, time_series_choices
    from pycaret_server.runs.time_series import TimeSeriesDataError, prepare_time_series_frame

    setup = snap.get("setup_params") or {}
    try:
        fh = int(setup.get("fh", DEFAULT_FH))
    except (TypeError, ValueError):
        fh = DEFAULT_FH
    period = setup.get("seasonal_period")
    season = period if isinstance(period, int) and period > 1 else None
    choices = time_series_choices(setup)
    common = {"fh": fh, "windows": body.windows, "coverage": body.coverage}
    try:
        from pycaret_server.runs.panel import PanelForecaster

        if isinstance(pipeline, PanelForecaster):
            series = bt.panel_frames(df, target, choices)
            return bt.backtest_panel(
                pipeline, series, target, seasonal_period=season, deadline=deadline, **common
            )
        frame = prepare_time_series_frame(df, target, **choices)
    except TimeSeriesDataError as exc:
        raise from_exception(422, exc) from exc
    return bt.single_result(
        bt.backtest(pipeline, frame, target, seasonal_period=season, deadline=deadline, **common)
    )


@router.post(
    "/runs/{run_id}/trials/{trial_id}/forecast/backtest",
    summary="Backtest a forecasting model over several past windows",
)
def forecast_backtest(
    run_id: str,
    trial_id: str,
    body: BacktestIn,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Rolling-origin backtest: per-window MAE, MAPE, bias and interval coverage.

    Also returns the forecast of the periods after the last date with an
    interval band (when the model needs covariates whose future values are
    unknown, the future part is marked unavailable). Multi-series models are
    tested on their largest series with a bottom-up total check.
    """
    settings = get_settings()
    enforce_limit(
        request,
        "forecast-backtest",
        str(getattr(user, "id", "anon")),
        settings.rate_limit_model_report,
        settings.rate_limit_model_report_window_seconds,
    )
    run, trial = _trial_access(run_id, trial_id, user, db, "viewer", loads=True)
    snap = dict(run.snapshot or {})
    task = str(snap.get("task") or snap.get("task_type") or "").lower()
    if task != "time_series":
        raise ApiError(
            409, "backtest_not_time_series", "a backtest only applies to forecasting models"
        )
    if trial.status != "succeeded" or not trial.stored_path:
        raise ApiError(
            409,
            "backtest_trial_not_ready",
            "the model has not finished training, so it cannot be backtested yet",
        )
    target = snap.get("target")
    from pycaret_server.api.plots import _load_pipeline_artifact, load_run_frame

    df = load_run_frame(run, db)
    if df is None or not target or target not in df.columns:
        raise ApiError(
            409,
            "backtest_data_unavailable",
            "the data this model was trained on is no longer available",
        )
    stored_path = trial.stored_path
    db.close()

    deadline = time.monotonic() + BACKTEST_TIMEOUT_SECONDS
    pool = ThreadPoolExecutor(max_workers=1)
    try:
        future = pool.submit(
            lambda: _compute(_load_pipeline_artifact(stored_path), df, target, snap, body, deadline)
        )
        try:
            return future.result(timeout=BACKTEST_TIMEOUT_SECONDS + 2)
        except FutureTimeout as exc:
            raise ApiError(
                504,
                "backtest_timed_out",
                "the backtest took too long; try fewer windows or a shorter series",
            ) from exc
    finally:
        pool.shutdown(wait=False, cancel_futures=True)
