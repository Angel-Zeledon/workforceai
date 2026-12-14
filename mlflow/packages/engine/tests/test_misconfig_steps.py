"""Steps and columns that fit the data badly: no crash, no silently perfect score."""

from __future__ import annotations

import cloudpickle
import numpy as np
import pandas as pd
import pytest
from pycaret.core.errors import ConfigurationError
from pycaret.steps.base import STEP_REGISTRY, get_step
from pycaret.steps.compiler import StepValidationError, compile_pipeline_spec
from pycaret.tasks import ClassificationExperiment, ClusteringExperiment, RegressionExperiment
from sklearn.base import clone


def _step(kind: str, cols: list[str], **params) -> dict:
    return {"id": "s1", "type": kind, "columns": cols, "params": params, "enabled": True}


def _frame(n: int = 60) -> pd.DataFrame:
    rng = np.random.default_rng(0)
    df = pd.DataFrame({c: rng.normal(size=n) for c in "abc"})
    df["y"] = df["a"] + rng.normal(scale=0.1, size=n)
    return df


def test_feature_selection_works_for_a_continuous_target():
    df = _frame()
    spec = compile_pipeline_spec([_step("feature_selection", ["a", "b", "c"])], ["a", "b", "c"])
    out = spec.fit_transform(df[["a", "b", "c"]], df["y"])
    assert "a" in [str(c) for c in out.columns] and out.shape[1] == 2
    assert cloudpickle.loads(cloudpickle.dumps(spec)).transform(df[["a", "b", "c"]]).shape == (
        60,
        2,
    )


def test_feature_selection_is_cloneable_and_still_classifies():
    tr = clone(get_step("feature_selection").build({}))
    df = _frame()
    tr.fit(df[["a", "b", "c"]], (df["y"] > 0).astype(int))
    assert tr.get_support().sum() == 2


@pytest.mark.parametrize("kind", ["feature_selection", "target_encoding"])
def test_steps_that_need_a_target_say_so(kind):
    assert STEP_REGISTRY[kind].requires_target
    with pytest.raises(StepValidationError) as ei:
        get_step(kind).build({}).fit(pd.DataFrame({"a": [1, 2, 3]}))
    assert ei.value.code == "step_needs_target"


def test_target_encoding_of_an_id_column_does_not_leak_the_answer():
    rng = np.random.default_rng(1)
    n = 120
    df = pd.DataFrame({"code": [f"id{i}" for i in range(n)], "x": rng.normal(size=n)})
    df["y"] = rng.integers(0, 2, n)  # pure noise: nothing can predict it
    spec = compile_pipeline_spec([_step("target_encoding", ["code"])], ["code", "x"])
    exp = ClassificationExperiment(
        target="y", fold=3, session_id=0, custom_preprocessing=spec, n_jobs=1
    ).fit(df)
    acc = exp.create_model("dt").metrics.loc["Mean", "Accuracy"]
    assert acc < 0.75


def test_target_encoding_of_new_rows_uses_every_training_row():
    X = pd.DataFrame({"c": ["a", "a", "b", "b", "a", "b"]})  # noqa: N806
    y = pd.Series([1, 1, 0, 0, 1, 0])
    tr = get_step("target_encoding").build({"smoothing": 0.0})
    tr.fit_transform(X, y)
    assert tr.transform(pd.DataFrame({"c": ["a", "b", "new"]})).ravel().tolist() == [1.0, 0.0, 0.5]


@pytest.mark.parametrize("k", [["same"] * 40, [7.0] * 40, [np.nan] * 40])
def test_no_usable_column_is_one_clear_error(k):
    df = pd.DataFrame({"k": k, "y": np.arange(40) % 2})
    with pytest.raises(ConfigurationError) as ei:
        ClassificationExperiment(
            target="y", custom_preprocessing=compile_pipeline_spec([], ["k"]), session_id=0
        ).fit(df)
    assert ei.value.code == "data_no_usable_features"
    with pytest.raises(ConfigurationError) as ei:
        ClusteringExperiment(
            custom_preprocessing=compile_pipeline_spec([], ["k"]), session_id=0
        ).fit(df[["k"]])
    assert ei.value.code == "data_no_usable_features"


def test_infinite_and_absurdly_large_values_are_missing_at_fit_and_predict():
    df = _frame()
    df.loc[0, "a"] = np.inf
    df["b"] = df["b"] * 1e300
    df.loc[1, "c"] = 1e300
    spec = compile_pipeline_spec([], ["a", "b", "c"])
    exp = RegressionExperiment(
        target="y", fold=2, session_id=0, custom_preprocessing=spec, n_jobs=1
    ).fit(df)
    pipe = exp.create_model("dt").pipeline
    rows = pd.DataFrame({"a": [np.inf, 1.0], "b": [1e305, 0.0], "c": [-np.inf, 2.0]})
    assert np.isfinite(pipe.predict(rows)).all()


def test_infinite_values_in_a_scaled_column_and_in_clustering():
    df = _frame()[["a", "b", "c"]]
    df.loc[0, "a"] = np.inf
    spec = compile_pipeline_spec([_step("standard_scaler", ["a"])], ["a", "b", "c"])
    exp = ClusteringExperiment(custom_preprocessing=spec, session_id=0).fit(df)
    assert exp.create_model("kmeans").pipeline is not None
