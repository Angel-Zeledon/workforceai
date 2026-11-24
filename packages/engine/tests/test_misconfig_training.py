"""Configurations that used to train something else than what was asked for."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest
from pycaret.core.errors import ConfigurationError
from pycaret.tasks import ClassificationExperiment, ClusteringExperiment, TimeSeriesExperiment


def _frame(n: int = 40) -> pd.DataFrame:
    rng = np.random.default_rng(0)
    df = pd.DataFrame({"a": rng.normal(size=n), "b": rng.normal(size=n)})
    df["y"] = (df["a"] > 0).astype(int)
    return df


def test_clustering_settings_the_model_refuses_are_an_error_not_the_defaults():
    exp = ClusteringExperiment(session_id=1).fit(_frame()[["a", "b"]])
    with pytest.raises(ConfigurationError) as ei:
        exp.create_model("dbscan", not_a_setting=3)
    assert ei.value.code == "model_params_rejected"
    assert ei.value.params["model_id"] == "dbscan"


def test_forecaster_settings_the_model_refuses_are_an_error_not_the_defaults():
    y = pd.DataFrame({"y": np.arange(40.0)}, index=pd.period_range("2020-01", periods=40, freq="M"))
    exp = TimeSeriesExperiment(target="y", fh=3, fold=2, session_id=1).fit(y)
    with pytest.raises(ConfigurationError) as ei:
        exp.create_model("naive", not_a_setting=3)
    assert ei.value.code == "model_params_rejected"


class _Picky:
    """Fails on the fits numbered in ``bad`` (every one when empty)."""

    calls = 0
    bad: tuple[int, ...] = ()

    def fit(self, X, y):  # noqa: N803
        _Picky.calls += 1
        if not _Picky.bad or _Picky.calls in _Picky.bad:
            raise ValueError("picky: cannot learn from this fold")
        return self

    def predict(self, X):  # noqa: N803
        return np.zeros(len(X), dtype=int)


def test_failed_folds_are_reported_with_the_reason(monkeypatch):
    monkeypatch.setattr(_Picky, "bad", (2,))
    monkeypatch.setattr(_Picky, "calls", 0)
    exp = ClassificationExperiment(target="y", fold=3, session_id=1).fit(_frame())
    res = exp.create_model(_Picky())
    assert res.metrics is not None
    assert res.warnings == [
        {
            "code": "cv_folds_failed",
            "params": {"failed": 1, "total": 3, "reason": "picky: cannot learn from this fold"},
        }
    ]


def test_every_fold_failing_raises_the_models_own_reason():
    exp = ClassificationExperiment(target="y", fold=3, session_id=1).fit(_frame())
    with pytest.raises(ValueError, match="picky"):
        exp.create_model(_Picky())


def test_a_clean_fit_has_no_warnings():
    exp = ClassificationExperiment(target="y", fold=3, session_id=1).fit(_frame())
    assert exp.create_model("dt").warnings == []


def _series(n: int = 40, freq: str = "D") -> pd.DataFrame:
    rng = np.random.default_rng(0)
    idx = pd.period_range("2022-01-01", periods=n, freq=freq)
    return pd.DataFrame({"y": 50 + np.arange(n) + rng.normal(size=n)}, index=idx)


@pytest.mark.parametrize("model", ["ets", "exp_smooth"])
def test_smoothing_models_work_on_a_series_without_a_season(model):
    exp = TimeSeriesExperiment(target="y", fh=3, fold=2, session_id=1).fit(_series())
    res = exp.create_model(model)
    assert np.isfinite(res.metrics.loc["Mean", "MAE"])


@pytest.mark.parametrize("model", ["snaive", "stlf"])
def test_seasonal_models_say_they_need_a_season(model):
    exp = TimeSeriesExperiment(target="y", fh=3, fold=2, session_id=1).fit(_series())
    with pytest.raises(ConfigurationError) as ei:
        exp.create_model(model)
    assert ei.value.code == "model_needs_season"


def test_small_errors_are_not_rounded_to_zero():
    from pycaret.core.experiment import round_metrics

    df = pd.DataFrame({"MAE": [0.0000123456, 12.34567, 0.0, np.nan], "n": [1, 2, 3, 4]})
    out = round_metrics(df, 4)
    assert out["MAE"].tolist()[:3] == [1.235e-05, 12.3457, 0.0]
    assert np.isnan(out["MAE"].iloc[3])


def test_a_forecaster_that_fails_every_window_says_why():
    y = _series()
    exp = TimeSeriesExperiment(target="y", fh=3, fold=2, session_id=1).fit(y)
    from sktime.forecasting.naive import NaiveForecaster

    class Broken(NaiveForecaster):
        def _predict(self, fh, X=None):  # noqa: N803
            raise ValueError("broken: cannot look ahead")

    res = exp.create_model(Broken())
    assert res.warnings and res.warnings[0]["code"] == "cv_folds_failed"
