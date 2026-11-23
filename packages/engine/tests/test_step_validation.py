"""Coded, dataset-free validation of Pipeline Studio step specs."""

from __future__ import annotations

import pandas as pd
import pytest
from pycaret.steps.compiler import StepValidationError, compile_pipeline_spec, simulate_schema
from pycaret.steps.validation import check_step_specs


def _step(type_: str, id_: str = "s1", columns=None, **params):
    return {"id": id_, "type": type_, "columns": columns or ["a"], "params": params}


def _code(steps, cols=("a", "b")):
    with pytest.raises(StepValidationError) as ei:
        simulate_schema(steps, list(cols))
    return ei.value


def test_unknown_step_type_is_coded():
    e = _code([_step("bogus_step")])
    assert e.code == "step_unknown_type" and e.params["step_type"] == "bogus_step"


def test_missing_id_and_type_are_coded():
    assert _code([{"type": "standard_scaler", "columns": ["a"]}]).code == "step_missing_id"
    assert _code([{"id": "x", "columns": ["a"]}]).code == "step_missing_type"


def test_duplicate_ids_are_coded():
    e = _code([_step("standard_scaler", "x"), _step("minmax_scaler", "x", ["b"])])
    assert e.code == "step_duplicate_id" and e.params["step_id"] == "x"


def test_not_a_list_or_object():
    with pytest.raises(StepValidationError) as ei:
        check_step_specs([3])
    assert ei.value.code == "step_invalid_shape"


def test_param_range_type_and_choice():
    e = _code([_step("tfidf", max_features=0)])
    assert (e.code, e.params["field"], e.params["allowed"]) == (
        "step_param_out_of_range",
        "max_features",
        ">= 1",
    )
    assert _code([_step("tfidf", max_features=-5)]).code == "step_param_out_of_range"
    assert _code([_step("pca", n_components="x")]).code == "step_param_type"
    assert _code([_step("pca", n_components=1.5)]).code == "step_param_type"
    assert _code([_step("power_transformer", method="nope")]).code == "step_param_choice"
    assert _code([_step("imputation", strategy="avg")]).code == "step_param_choice"
    assert _code([_step("winsorization", limits=0.9)]).code == "step_param_out_of_range"
    assert _code([_step("low_variance_removal", threshold=-1)]).code == "step_param_out_of_range"
    assert _code([_step("change_dtype", dtype="int128")]).code == "step_param_choice"


def test_pca_components_cannot_exceed_selected_columns():
    e = _code([_step("pca", n_components=5, columns=["a", "b"])])
    assert e.code == "step_components_exceed_columns"
    assert (e.params["n_components"], e.params["n_columns"]) == (5, 2)


def test_text_step_needs_one_column():
    assert _code([_step("tfidf", columns=["a", "b"])]).code == "step_text_needs_one_column"


def test_rename_collisions():
    e = _code([_step("rename_columns", mapping={"a": "b"}, columns=["a"])])
    assert e.code == "step_rename_collision" and e.params["name"] == "b"
    e = _code([_step("rename_columns", mapping={"a": "z", "b": "z"}, columns=["a", "b"])])
    assert e.code == "step_rename_collision"
    assert _code([_step("rename_columns", mapping={"a": 3})]).code == "step_param_type"


def test_valid_specs_pass_and_disabled_params_are_skipped():
    steps = [
        _step("standard_scaler"),
        {**_step("pca", "s2", ["a", "b"], n_components=99), "enabled": False},
    ]
    assert simulate_schema(steps, ["a", "b"])


def test_error_survives_pickle():
    import pickle

    e = _code([_step("bogus_step")])
    e2 = pickle.loads(pickle.dumps(e))  # noqa: S301
    assert (e2.code, e2.params, e2.step_id) == (e.code, e.params, e.step_id)


def test_empty_vocabulary_is_coded_at_fit():
    # Documents of several symbol-only words (so the column is still read as
    # text) hold no word-like token: the vectorizer is left with an empty vocabulary.
    df = pd.DataFrame({"t": ["! ? ! ? !"] * 30})
    pipe = compile_pipeline_spec(
        [{"id": "s1", "type": "tfidf", "columns": ["t"], "params": {}}], ["t"]
    )
    with pytest.raises(StepValidationError) as ei:
        pipe.fit(df)
    assert ei.value.code == "step_text_empty_vocabulary" and ei.value.step_id == "s1"


def test_svd_with_too_small_vocabulary_is_coded():
    df = pd.DataFrame({"t": [f"alpha beta gamma delta word{i}" for i in range(30)]})
    pipe = compile_pipeline_spec(
        [
            {
                "id": "s9",
                "type": "svd_text_features",
                "columns": ["t"],
                "params": {"n_components": 50},
            }
        ],
        ["t"],
    )
    with pytest.raises(StepValidationError) as ei:
        pipe.fit(df)
    assert ei.value.code == "step_svd_vocabulary_too_small"
    assert ei.value.params["n_components"] == 50


def test_text_step_tolerates_missing_and_non_string_cells():
    df = pd.DataFrame({"t": ["alpha beta", None, float("nan"), 5, "beta gamma"] * 4})
    pipe = compile_pipeline_spec(
        [{"id": "s1", "type": "tfidf", "columns": ["t"], "params": {}}], ["t"]
    )
    assert len(pipe.fit_transform(df)) == 20
