"""Compiled Studio pipelines always carry a missing-value strategy.

Regression tests for the bug-bash root causes "saved pipeline has no
imputer" (``Input X contains NaN`` from the estimator at predict time,
fixture ``rc01``) and "missing training features reach the estimator"
(``rc07``, ``rc18``, ``rc30``, ``rc31``, ``rc05``).
"""

from __future__ import annotations

import cloudpickle
import numpy as np
import pandas as pd
import pytest
from pycaret.core.errors import PredictSchemaError
from pycaret.steps.auto_impute import (
    INPUT_STEP_NAME,
    OUTPUT_STEP_NAME,
    AutoImputer,
)
from pycaret.steps.compiler import AUTO_PREP_STEP, compile_pipeline_spec


def _frame(n: int = 60, seed: int = 0) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    df = pd.DataFrame(
        {
            "num": rng.normal(size=n),
            "num_miss": rng.normal(size=n),
            "cnt": rng.integers(0, 9, n),
            "cat": rng.choice(["a", "b", "c"], n),
            "flag": rng.random(n) > 0.5,
            "allnull": [np.nan] * n,
        }
    )
    df.loc[rng.random(n) < 0.25, "num_miss"] = np.nan
    return df


# ---------------------------------------------------------------- the guard


def test_fill_values_are_learned_on_the_fit_rows_only():
    train = pd.DataFrame({"x": [1.0, 2.0, np.nan, 10.0], "c": ["a", "a", None, "b"]})
    guard = AutoImputer().fit(train)
    assert guard.fill_values_ == {"x": 2.0}  # categoricals are AutoFeaturePrep's (-1)
    out = guard.transform(pd.DataFrame({"x": [np.nan, 100.0], "c": [None, "zz"]}))
    assert out["x"].tolist() == [2.0, 100.0]
    assert out["c"].tolist() == [None, "zz"]  # left as is, never mode-filled


def test_every_column_gets_a_fill_even_when_complete_in_training():
    df = _frame()
    guard = AutoImputer().fit(df)
    rows = df.head(3).copy()
    rows.loc[rows.index[0], "num"] = np.nan  # complete in training, missing now
    rows.loc[rows.index[1], "cat"] = None
    out = guard.transform(rows)
    assert not out[["num", "num_miss", "cnt", "flag"]].isna().any().any()
    assert out.loc[rows.index[1], "cat"] is None
    assert out.loc[rows.index[0], "num"] == pytest.approx(df["num"].median())


def test_empty_training_column_is_left_alone_and_booleans_filled():
    df = _frame()
    guard = AutoImputer().fit(df)
    assert "allnull" not in guard.fill_values_  # no 0.0 constant: AutoFeaturePrep drops it
    rows = pd.DataFrame.from_records(
        [{"num": 1, "num_miss": None, "cnt": 2, "cat": "a", "flag": None, "allnull": None}]
    )
    out = guard.transform(rows)
    assert out["flag"].dtype == bool
    assert out["allnull"].isna().all()
    # Object-dtype empty column (a CSV): untouched whatever arrives later.
    empty = AutoImputer().fit(pd.DataFrame({"c": pd.Series([None, None], dtype=object)}))
    assert empty.transform(pd.DataFrame({"c": ["abc", None]}))["c"].tolist() == ["abc", None]


def test_bare_guard_can_fill_an_empty_column_with_a_constant():
    """Forecasting regressors without steps have no AutoFeaturePrep after the guard."""
    empty = AutoImputer(fill_empty=True).fit(
        pd.DataFrame({"c": pd.Series([None, None], dtype=object)})
    )
    assert empty.transform(pd.DataFrame({"c": ["abc", None]}))["c"].tolist() == [0.0, 0.0]


def test_schema_errors_are_typed():
    guard = AutoImputer().fit(_frame())
    with pytest.raises(PredictSchemaError) as exc:
        guard.transform(pd.DataFrame({"num": [1.0]}))
    assert exc.value.code == "predict_missing_columns"
    assert "cat" in exc.value.params["columns"]

    bad = _frame().head(2).astype({"num": object})
    bad.loc[bad.index[0], "num"] = "abc"
    with pytest.raises(PredictSchemaError) as exc:
        guard.transform(bad)
    assert exc.value.code == "predict_column_not_numeric"
    assert exc.value.params == {"column": "num", "value": "abc"}


def test_numeric_strings_are_accepted_and_extra_columns_dropped():
    df = _frame()
    guard = AutoImputer().fit(df)
    rows = df.head(2).astype({"num": object})
    rows.loc[rows.index[0], "num"] = "1.5"
    rows["customer_id"] = [1, 2]
    out = guard.transform(rows)
    assert list(out.columns) == list(df.columns)
    assert out["num"].iloc[0] == 1.5


def test_excluded_and_text_columns():
    df = pd.DataFrame({"x": [1.0, np.nan, 3.0], "t": ["good", None, "bad"]})
    guard = AutoImputer(exclude=("x",), text_columns=("t",)).fit(df)
    out = guard.transform(df)
    assert out["x"].isna().sum() == 1
    assert out["t"].tolist() == ["good", "", "bad"]


def test_time_ordered_carries_the_last_value_forward():
    guard = AutoImputer(time_ordered=True).fit(pd.DataFrame({"x": [1.0, 2.0, 3.0, 100.0]}))
    out = guard.transform(pd.DataFrame({"x": [np.nan, 5.0, np.nan]}))
    assert out["x"].tolist() == [2.5, 5.0, 5.0]


# ------------------------------------------------------------- the compiler


def test_compiled_pipeline_order():
    """input guard -> bool_to_int -> user steps -> output guard -> auto_prepare."""
    steps = [{"id": "sc", "type": "standard_scaler", "columns": ["num"], "params": {}}]
    pipe = compile_pipeline_spec(steps, list(_frame().columns))
    assert [n for n, _ in pipe.steps] == [
        INPUT_STEP_NAME,
        "bool_to_int",
        "sc",
        OUTPUT_STEP_NAME,
        AUTO_PREP_STEP,
    ]
    # No user steps: nothing can introduce a NaN, so no output guard.
    assert [n for n, _ in compile_pipeline_spec([], ["num"]).steps] == [
        INPUT_STEP_NAME,
        "bool_to_int",
        AUTO_PREP_STEP,
    ]
    off = compile_pipeline_spec([], ["num"], auto_impute=False)
    assert [n for n, _ in off.steps] == ["bool_to_int", AUTO_PREP_STEP]


def test_missing_categories_and_all_null_columns_are_autoprep_s():
    """The guard does not mode-fill categoricals (BF1 maps them to -1) and does
    not turn an all-null column into a constant (BF1 drops it, with a note)."""
    df = _frame()
    pipe = compile_pipeline_spec([], list(df.columns))
    out = pipe.fit_transform(df)
    assert "allnull" not in out.columns
    prep = pipe.named_steps[AUTO_PREP_STEP]
    assert {"code": "all_null_dropped", "column": "allnull"} in prep.notes_
    rows = df.head(3).copy()
    rows.loc[rows.index[0], "cat"] = None
    rows.loc[rows.index[1], "cat"] = "UNSEEN"
    rows["allnull"] = ["junk", None, 5]  # whatever arrives for a dropped column
    got = pipe.transform(rows)
    assert not got.isna().any().any()
    assert got["cat"].iloc[0] == -1 and got["cat"].iloc[1] == -1


def test_user_imputation_step_keeps_its_strategy():
    df = pd.DataFrame({"x": [1.0, 2.0, np.nan, 9.0], "z": [1.0, np.nan, 3.0, 4.0]})
    steps = [
        {
            "id": "imp",
            "type": "imputation",
            "columns": ["x"],
            "params": {"strategy": "constant", "fill_value": -1},
        }
    ]
    pipe = compile_pipeline_spec(steps, list(df.columns))
    assert pipe.named_steps[INPUT_STEP_NAME].exclude == ("x",)
    out = pipe.fit_transform(df)
    assert out["x"].tolist() == [1.0, 2.0, -1.0, 9.0]
    assert out["z"].tolist() == [1.0, 3.0, 3.0, 4.0]  # z: median of the training rows


def test_output_guard_fills_nan_a_step_introduces():
    df = pd.DataFrame({"d": ["2020-01-01", "2020-02-01", None, "2020-04-01"], "x": [1.0] * 4})
    steps = [{"id": "de", "type": "date_extraction", "columns": ["d"], "params": {}}]
    pipe = compile_pipeline_spec(steps, list(df.columns))
    out = pipe.fit_transform(df)
    assert not out.isna().any().any()


# ---------------------------------------------------------- end to end


def _rows_with_gaps(df: pd.DataFrame) -> pd.DataFrame:
    rows = df.drop(columns=["y"], errors="ignore").head(4).copy()
    rows.loc[rows.index[0], "num"] = np.nan
    rows.loc[rows.index[1], "cat"] = None
    rows.loc[rows.index[2], "cat"] = "UNSEEN_LEVEL"
    rows.loc[rows.index[3], "num_miss"] = np.nan
    return rows


@pytest.mark.parametrize("task", ["classification", "regression"])
def test_linear_model_trains_and_predicts_with_missing_values(task):
    """rc07 (NaN in training features) + rc01 (NaN at predict) for a linear model."""
    from pycaret.tasks import ClassificationExperiment, RegressionExperiment

    df = _frame()
    df["y"] = (df["num"] > 0).astype(int) if task == "classification" else df["num"] * 2
    steps = [{"id": "oh", "type": "one_hot_encoding", "columns": ["cat"], "params": {}}]
    features = [c for c in df.columns if c != "y"]
    cls = ClassificationExperiment if task == "classification" else RegressionExperiment
    exp = cls(
        target="y",
        session_id=0,
        n_jobs=1,
        fold=2,
        custom_preprocessing=compile_pipeline_spec(steps, features),
    ).fit(df)
    model = exp.create_model("lr")
    pipe = cloudpickle.loads(cloudpickle.dumps(model.pipeline))  # what a deployment loads
    preds = pipe.predict(_rows_with_gaps(df))
    assert len(preds) == 4 and not pd.isna(pd.Series(preds)).any()
    rows = pd.DataFrame.from_records(
        [{"num": None, "num_miss": None, "cnt": None, "cat": None, "flag": None, "allnull": None}]
    )
    assert len(pipe.predict(rows)) == 1


def test_pca_step_on_a_column_with_missing_values():
    """rc18: a NaN-intolerant user step no longer sees the gap."""
    from pycaret.tasks import RegressionExperiment

    df = _frame()[["num", "num_miss", "cnt"]]
    df["y"] = df["num"] * 3
    steps = [
        {"id": "p", "type": "pca", "columns": ["num", "num_miss"], "params": {"n_components": 1}}
    ]
    exp = RegressionExperiment(
        target="y",
        session_id=0,
        n_jobs=1,
        fold=2,
        custom_preprocessing=compile_pipeline_spec(steps, ["num", "num_miss", "cnt"]),
    ).fit(df)
    pipe = exp.create_model("lr").pipeline
    assert len(pipe.predict(pd.DataFrame({"num": [np.nan], "num_miss": [1.0], "cnt": [2]}))) == 1


@pytest.mark.parametrize(("task", "model_id"), [("clustering", "kmeans"), ("anomaly", "iforest")])
def test_unsupervised_trains_and_predicts_with_missing_values(task, model_id):
    """rc30 / rc31 (NaN in training) + rc01 / rc22 (NaN at predict)."""
    from pycaret.tasks import AnomalyExperiment, ClusteringExperiment

    df = _frame()[["num", "num_miss", "cnt"]]
    cls = ClusteringExperiment if task == "clustering" else AnomalyExperiment
    exp = cls(
        session_id=0, n_jobs=1, custom_preprocessing=compile_pipeline_spec([], list(df.columns))
    ).fit(df)
    pipe = exp.create_model(model_id).pipeline
    rows = pd.DataFrame({"num": [np.nan, 1.0], "num_miss": [0.5, np.nan], "cnt": [None, 3]})
    assert len(pipe.predict(rows)) == 2


def test_forecaster_with_missing_exogenous_values():
    """rc05: exogenous NaN no longer reaches a reduction forecaster."""
    from pycaret.tasks import TimeSeriesExperiment

    n = 36
    idx = pd.period_range("2020-01", periods=n, freq="M")
    rng = np.random.default_rng(0)
    df = pd.DataFrame(
        {"y": 10 + np.sin(np.arange(n)) + rng.normal(scale=0.1, size=n), "x": rng.normal(size=n)},
        index=idx,
    )
    df.loc[df.index[[3, 10, 20]], "x"] = np.nan
    df["allnull"] = np.nan
    exp = TimeSeriesExperiment(target="y", fh=3, fold=2, session_id=0, n_jobs=1).fit(df)
    model = exp.create_model("lr_cds_dt")
    assert model is not None
