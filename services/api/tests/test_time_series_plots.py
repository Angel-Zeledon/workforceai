"""Time-series run plots are wired (no 501) and render from a fitted forecaster."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

pytest.importorskip("sktime")  # noqa: E402
from fastapi import HTTPException  # noqa: E402

from pycaret_server.api.plots import _compute_run_plot  # noqa: E402


@pytest.fixture
def series_frame() -> pd.DataFrame:
    idx = pd.date_range("2020-01-31", periods=48, freq="ME")
    t = np.arange(48)
    y = 100 + t * 0.5 + 8 * np.sin(2 * np.pi * t / 12)
    return pd.DataFrame({"date": idx.strftime("%Y-%m-%d"), "sales": y})


@pytest.fixture
def forecaster(series_frame):
    from sktime.forecasting.naive import NaiveForecaster

    from pycaret_server.runs.time_series import prepare_time_series_frame

    frame = prepare_time_series_frame(series_frame, "sales")
    y_train = frame["sales"].iloc[:-6]
    model = NaiveForecaster(strategy="last", sp=1)
    model.fit(y_train)
    return model


SNAP = {"setup_params": {"fh": 6}}


@pytest.mark.parametrize(
    "kind", ["forecast", "residual_diagnostics", "decomposition", "acf", "pacf"]
)
def test_time_series_plot_kinds_render(kind, forecaster, series_frame):
    fig = _compute_run_plot("time_series", kind, forecaster, series_frame, "sales", SNAP)
    assert len(fig.to_dict()["data"]) > 0


def test_time_series_plot_too_short_for_horizon(forecaster, series_frame):
    with pytest.raises(HTTPException) as exc:
        _compute_run_plot(
            "time_series",
            "acf",
            forecaster,
            series_frame.head(5),
            "sales",
            {"setup_params": {"fh": 12}},
        )
    assert exc.value.status_code == 400
