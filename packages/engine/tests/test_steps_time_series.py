"""Pipeline Studio steps for forecasting: target-series vs exogenous transforms."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

pytest.importorskip("sktime")


def _step(step_id: str, step_type: str, columns: list[str], **params):
    return {"id": step_id, "type": step_type, "columns": columns, "params": params}


def _frame(n: int = 48) -> pd.DataFrame:
    rng = np.random.default_rng(0)
    idx = pd.period_range("2020-01", periods=n, freq="M")
    t = np.arange(n, dtype=float)
    return pd.DataFrame(
        {
            "sales": 100 + 2 * t + 10 * np.sin(t / 2) + rng.normal(0, 1, n),
            "promo": rng.integers(0, 2, n).astype(float),
            "price": 10 + rng.normal(0, 0.5, n),
        },
        index=idx,
    )


def test_scopes_follow_what_each_side_can_use():
    from pycaret.steps.time_series import time_series_scopes

    assert time_series_scopes("standard_scaler") == ["exogenous", "target"]
    assert time_series_scopes("log_transform") == ["exogenous", "target"]
    assert time_series_scopes("imputation") == ["exogenous"]
    assert time_series_scopes("one_hot_encoding") == ["exogenous"]
    assert time_series_scopes("target_encoding") == []
    assert time_series_scopes("feature_selection") == []
    assert time_series_scopes("tfidf") == []


def test_step_catalog_exposes_time_series_scopes():
    from pycaret.api.describe import list_steps

    cards = {c.id: c.to_dict() for c in list_steps()}
    assert cards["power_transformer"]["time_series_scopes"] == ["exogenous", "target"]
    assert cards["target_encoding"]["time_series_scopes"] == []


def test_split_rejects_invalid_steps():
    from pycaret.steps.compiler import StepValidationError
    from pycaret.steps.time_series import split_time_series_steps

    cols = ["sales", "promo", "price"]
    with pytest.raises(StepValidationError, match="cannot also transform other columns"):
        split_time_series_steps([_step("s1", "standard_scaler", ["sales", "price"])], cols, "sales")
    with pytest.raises(StepValidationError, match="cannot transform the target series"):
        split_time_series_steps([_step("s1", "imputation", ["sales"])], cols, "sales")
    with pytest.raises(StepValidationError, match="not available for time series"):
        split_time_series_steps([_step("s1", "feature_selection", ["price"])], cols, "sales")
    with pytest.raises(StepValidationError, match="do not exist"):
        split_time_series_steps([_step("s1", "standard_scaler", ["nope"])], cols, "sales")


def test_split_routes_steps_and_skips_disabled():
    from pycaret.steps.time_series import split_time_series_steps

    off = {**_step("s3", "feature_selection", ["price"]), "enabled": False}
    exo, tgt = split_time_series_steps(
        [_step("s1", "log_transform", ["sales"]), _step("s2", "minmax_scaler", ["price"]), off],
        ["sales", "promo", "price"],
        "sales",
    )
    assert [s["id"] for s in exo] == ["s2"]
    assert [s["id"] for s in tgt] == ["s1"]


def test_log_transform_is_invertible():
    from pycaret.steps.base import get_step

    t = get_step("log_transform").build({})
    x = np.array([[0.0], [1.5], [99.0]])
    np.testing.assert_allclose(t.inverse_transform(t.fit_transform(x)), x)


@pytest.mark.slow
def test_forecast_with_target_and_exogenous_preprocessing():
    from pycaret.steps.time_series import compile_time_series_spec
    from pycaret.tasks import TimeSeriesExperiment

    df = _frame()
    pre = compile_time_series_spec(
        [
            _step("tgt", "log_transform", ["sales"]),
            _step("exo", "standard_scaler", ["price", "promo"]),
        ],
        list(df.columns),
        "sales",
    )
    exp = TimeSeriesExperiment(
        target="sales",
        fh=6,
        fold=2,
        session_id=0,
        exogenous_preprocessing=pre.exogenous,
        target_preprocessing=pre.target,
    ).fit(df)
    result = exp.create_model("naive")
    assert result.metrics is not None and "Mean" in result.metrics.index
    pipe = result.pipeline
    names = [name for name, _ in pipe.steps]
    assert names[0] == "exogenous"
    inner = [name for name, _ in pipe.steps[-1][1].steps]
    assert inner == ["target", "model"]
    preds = exp.predict_model(pipe).predictions
    # Forecasts come back on the original (un-logged) scale.
    assert float(np.asarray(preds).ravel().mean()) > 50


@pytest.mark.slow
def test_forecast_without_preprocessing_keeps_minimal_pipeline():
    from pycaret.tasks import TimeSeriesExperiment

    df = _frame()[["sales"]]
    exp = TimeSeriesExperiment(target="sales", fh=3, fold=2, session_id=0).fit(df)
    pipe = exp.create_model("naive").pipeline
    assert [name for name, _ in pipe.steps] == ["forecaster"]


def test_anomaly_scores_go_through_the_pipeline_preprocessing():
    """Plots must score rows the way the detector was trained (Task 29 review)."""
    pytest.importorskip("pyod")
    from sklearn.pipeline import Pipeline
    from sklearn.preprocessing import StandardScaler

    from pycaret.plots.anomaly import _scores_and_labels
    from pyod.models.iforest import IForest

    rng = np.random.default_rng(0)
    X = pd.DataFrame({"a": rng.normal(1000, 50, 200), "b": rng.normal(0, 1, 200)})
    pipe = Pipeline([("scale", StandardScaler()), ("model", IForest(random_state=0))]).fit(X)
    scores, _labels = _scores_and_labels(pipe, X)
    np.testing.assert_allclose(scores, pipe.steps[-1][1].decision_scores_, rtol=1e-6)
