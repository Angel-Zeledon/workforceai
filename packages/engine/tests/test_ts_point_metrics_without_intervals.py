"""Time-series CV point metrics do not depend on prediction intervals.

A forecaster without prediction intervals (``polytrend``) used to get no CV
metrics at all: ``create_model`` asked for the 5% quantile as the point
forecast, which such forecasters cannot give, so every fold failed. Forecasters
that do have intervals were scored on that quantile instead of their point
forecast. Point metrics now come from ``predict()``; interval-only metrics
(``COVERAGE``) are left out when the forecaster has no intervals.
"""

from __future__ import annotations

import numpy as np
import pytest

POINT_METRICS = ("MASE", "RMSSE", "MAE", "RMSE", "MAPE", "SMAPE", "R2")


@pytest.fixture(scope="module")
def exp():
    import pycaret.datasets
    from pycaret.tasks import TimeSeriesExperiment

    df = pycaret.datasets.get_data("airline", verbose=False)
    return TimeSeriesExperiment(fh=12, session_id=42).fit(df)


@pytest.mark.slow
def test_forecaster_without_intervals_gets_point_metrics_only(exp):
    res = exp.create_model("polytrend", verbose=False)
    assert res.metrics is not None, "polytrend has no CV metrics"
    for name in POINT_METRICS:
        assert name in res.metrics.columns
        assert np.isfinite(res.metrics.loc["Mean", name]), name
    # Coverage needs intervals: omitted, not reported as a fake 0 or NaN.
    assert "COVERAGE" not in res.metrics.columns


@pytest.mark.slow
def test_point_metrics_score_the_point_forecast_not_a_quantile(exp):
    from pycaret.utils.time_series.forecasting.model_selection import get_folds
    from sklearn.metrics import mean_absolute_error
    from sktime.forecasting.naive import NaiveForecaster

    res = exp.create_model("naive", verbose=False)
    assert "COVERAGE" in res.metrics.columns  # naive has intervals

    y = exp._fit_state["y_train"]
    cv = exp._resolve_cv(None)
    maes = []
    for train, test in get_folds(cv, y):
        f = NaiveForecaster().fit(y.iloc[train], fh=cv.fh)
        maes.append(mean_absolute_error(y.iloc[test], f.predict()))
    assert res.metrics.loc["Mean", "MAE"] == pytest.approx(np.mean(maes), abs=1e-3)


@pytest.mark.slow
def test_holdout_metrics_have_rmse_and_omit_coverage_without_intervals(exp):
    res = exp.create_model("polytrend", verbose=False)
    pred = exp.predict_model(res.pipeline)
    assert pred.metrics is not None
    assert np.isfinite(float(pred.metrics["RMSE"].iloc[0]))
    assert "COVERAGE" not in pred.metrics.columns


def test_rmse_metric_runs_on_current_sklearn():
    from pycaret.containers.metrics.time_series import get_all_metric_containers

    rmse = get_all_metric_containers({}, raise_errors=False)["rmse"]
    assert rmse.score_func([1.0, 2.0], [1.0, 3.0], **rmse.args) == pytest.approx(0.5**0.5)
