"""Automatic per-dtype handling: columns a spec leaves raw still reach the estimator as numbers."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest
from sklearn.linear_model import LogisticRegression

from pycaret.steps.compiler import (
    AUTO_PREP_STEP,
    StepDtypeError,
    compile_pipeline_spec,
    simulate_schema,
)
from pycaret.steps.dtypes import infer_kind, kind_from_schema_column


@pytest.fixture
def frame() -> pd.DataFrame:
    n = 40
    return pd.DataFrame(
        {
            "num": np.arange(n, dtype=float),
            "cat": list("abcd") * 10,
            "flag": [True, False] * 20,
            "when": pd.date_range("2020-01-01", periods=n).astype(str),
            "story": [
                f"this is a long free text sentence number {i} with many words" for i in range(n)
            ],
            "empty": [np.nan] * n,
            "const": ["x"] * n,
        }
    )


def test_infer_kind_resolves_object_columns_by_sampling(frame):
    kinds = {c: infer_kind(frame[c]) for c in frame}
    assert kinds == {
        "num": "numeric",
        "cat": "categorical",
        "flag": "boolean",
        "when": "datetime",
        "story": "text",
        "empty": "empty",
        "const": "categorical",
    }


def test_kind_from_schema_column_uses_samples_for_object():
    rows = [{"d": "2021-03-01"}, {"d": "2021-03-02"}]
    assert kind_from_schema_column({"name": "d", "dtype": "object"}, rows) == "datetime"
    assert kind_from_schema_column({"name": "d", "dtype": "object"}, []) is None
    assert kind_from_schema_column({"name": "x", "dtype": "int64"}, []) == "numeric"


def test_no_steps_still_gives_a_numeric_frame(frame):
    pipe = compile_pipeline_spec([], list(frame.columns))
    out = pipe.fit_transform(frame)
    assert all(pd.api.types.is_numeric_dtype(t) for t in out.dtypes)
    assert not out.isna().any().any()
    assert {"num", "cat", "flag", "when_year", "when_month"} <= set(out.columns)
    assert not {"story", "empty", "const", "when"} & set(out.columns)
    LogisticRegression().fit(out, [0, 1] * 20)


def test_notes_record_every_automatic_decision(frame):
    pipe = compile_pipeline_spec([], list(frame.columns))
    pipe.fit(frame)
    codes = {(n["code"], n["column"]) for n in pipe.named_steps[AUTO_PREP_STEP].notes_}
    assert ("all_null_dropped", "empty") in codes
    assert ("constant_dropped", "const") in codes
    assert ("text_dropped", "story") in codes
    assert ("categorical_encoded", "cat") in codes
    assert ("date_expanded", "when") in codes


def test_unseen_and_missing_categories_encode_to_minus_one(frame):
    pipe = compile_pipeline_spec([], list(frame.columns))
    pipe.fit(frame)
    probe = frame.head(2).copy()
    probe["cat"] = ["zzz", None]
    out = pipe.transform(probe)
    assert out["cat"].tolist() == [-1.0, -1.0]


def test_numeric_step_on_wrong_columns_skips_them_instead_of_crashing(frame):
    steps = [
        {"id": "s", "type": "standard_scaler", "columns": ["num", "cat", "when", "flag"]},
        {"id": "w", "type": "winsorization", "columns": ["num", "flag"]},
        {"id": "i", "type": "imputation", "columns": ["cat"], "params": {"strategy": "mean"}},
        {"id": "t", "type": "tfidf", "columns": ["num"]},
        {"id": "d", "type": "date_extraction", "columns": ["cat"]},
    ]
    out = compile_pipeline_spec(steps, list(frame.columns)).fit_transform(frame)
    assert abs(out["num"].mean()) < 1e-9  # scaled
    assert all(pd.api.types.is_numeric_dtype(t) for t in out.dtypes)


def test_date_extraction_runs_on_date_strings(frame):
    steps = [{"id": "d", "type": "date_extraction", "columns": ["when"]}]
    out = compile_pipeline_spec(steps, list(frame.columns)).fit_transform(frame)
    assert "when_dayofweek" in out.columns


def test_simulate_schema_raises_typed_dtype_error():
    steps = [{"id": "s", "type": "standard_scaler", "columns": ["cat"]}]
    with pytest.raises(StepDtypeError) as exc:
        simulate_schema(steps, ["cat"], column_dtypes={"cat": "categorical"})
    assert (exc.value.step_id, exc.value.column, exc.value.dtype) == ("s", "cat", "categorical")
    assert exc.value.step_type == "standard_scaler"
    assert "numeric" in exc.value.accepted


def test_simulate_schema_accepts_booleans_for_numeric_steps_and_mean_imputation_rules():
    ok = [{"id": "s", "type": "standard_scaler", "columns": ["b"]}]
    simulate_schema(ok, ["b"], column_dtypes={"b": "boolean"})
    bad = [{"id": "i", "type": "imputation", "columns": ["c"], "params": {"strategy": "mean"}}]
    with pytest.raises(StepDtypeError):
        simulate_schema(bad, ["c"], column_dtypes={"c": "categorical"})
    good = [
        {"id": "i", "type": "imputation", "columns": ["c"], "params": {"strategy": "most_frequent"}}
    ]
    simulate_schema(good, ["c"], column_dtypes={"c": "categorical"})
