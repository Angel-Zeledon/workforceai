from __future__ import annotations

import pandas as pd
import pytest
from pycaret.steps.compiler import (
    StepValidationError,
    _TextColumnAdapter,
    compile_pipeline_spec,
    simulate_schema,
)


def test_simulate_schema_tracks_drop_and_encode():
    steps = [
        {"id": "s1", "type": "drop_columns", "columns": ["id"], "params": {}, "enabled": True},
        {
            "id": "s2",
            "type": "one_hot_encoding",
            "columns": ["Ciudad"],
            "params": {},
            "enabled": True,
        },
    ]
    remaining = simulate_schema(steps, initial_columns=["id", "Ciudad", "Edad"])
    assert "id" not in remaining
    assert "Ciudad" not in remaining  # consumed by one-hot
    assert "Edad" in remaining
    assert any(c.startswith("<one_hot_encoding:") for c in remaining)


def test_simulate_schema_disabled_step_is_skipped():
    steps = [
        {"id": "s1", "type": "drop_columns", "columns": ["id"], "params": {}, "enabled": False},
    ]
    remaining = simulate_schema(steps, initial_columns=["id", "Edad"])
    assert "id" in remaining


def test_simulate_schema_raises_on_unknown_column():
    steps = [
        {
            "id": "s1",
            "type": "standard_scaler",
            "columns": ["does_not_exist"],
            "params": {},
            "enabled": True,
        },
    ]
    with pytest.raises(StepValidationError):
        simulate_schema(steps, initial_columns=["Edad"])


def test_simulate_schema_raises_on_column_consumed_by_earlier_step():
    steps = [
        {"id": "s1", "type": "drop_columns", "columns": ["Edad"], "params": {}, "enabled": True},
        {
            "id": "s2",
            "type": "standard_scaler",
            "columns": ["Edad"],
            "params": {},
            "enabled": True,
        },
    ]
    with pytest.raises(StepValidationError):
        simulate_schema(steps, initial_columns=["Edad"])


def test_compile_pipeline_spec_pipeline_a_from_porpuse_examples():
    """Dataset -> drop -> impute -> one-hot -> StandardScaler -> PCA -> [model]."""
    df = pd.DataFrame(
        {
            "id": [1, 2, 3, 4, 5, 6],
            "Ciudad": ["A", "B", "A", "C", "B", "A"],
            "Edad": [25.0, None, 40.0, 35.0, 28.0, 50.0],
            "Ingreso": [1000.0, 2000.0, 1500.0, 3000.0, 2500.0, 1800.0],
        }
    )
    steps = [
        {"id": "s1", "type": "drop_columns", "columns": ["id"], "params": {}, "enabled": True},
        {
            "id": "s2",
            "type": "imputation",
            "columns": ["Edad"],
            "params": {"strategy": "mean"},
            "enabled": True,
        },
        {
            "id": "s3",
            "type": "one_hot_encoding",
            "columns": ["Ciudad"],
            "params": {},
            "enabled": True,
        },
        {
            "id": "s4",
            "type": "standard_scaler",
            "columns": ["Ingreso"],
            "params": {},
            "enabled": True,
        },
    ]
    pipeline = compile_pipeline_spec(steps, initial_columns=list(df.columns))
    fitted = pipeline.fit_transform(df)
    assert fitted.shape[0] == 6


def test_compile_pipeline_spec_pipeline_c_no_scaling_passthrough():
    """Dataset -> [no scaling] -> [model]: an empty step list must compile
    to an identity-shaped pipeline (PORPUSE.md Pipeline C)."""
    df = pd.DataFrame({"x": [1.0, 2.0, 3.0]})
    pipeline = compile_pipeline_spec([], initial_columns=["x"])
    out = pipeline.fit_transform(df)
    assert out.shape == (3, 1)


def test_compile_pipeline_spec_tfidf_text_step_fits_and_transforms():
    """Regression test: compiling any text-category step used to crash in
    ``pipeline.set_output(transform="pandas")`` because ``_TextColumnAdapter``
    had no ``set_output`` method, so sklearn's recursive set_output-config
    could not reach the wrapped vectorizer."""
    df = pd.DataFrame(
        {
            "review": [
                "great product loved it",
                "terrible would not buy again",
                "average experience nothing special",
                "excellent quality highly recommend",
            ],
            "other": [1, 2, 3, 4],
        }
    )
    steps = [
        {
            "id": "s1",
            "type": "tfidf",
            "columns": ["review"],
            "params": {"max_features": 20},
            "enabled": True,
        },
    ]
    pipeline = compile_pipeline_spec(steps, initial_columns=["review", "other"])
    out = pipeline.fit_transform(df)
    assert out.shape[0] == 4


def test_compile_pipeline_spec_bag_of_words_text_step_fits_and_transforms():
    df = pd.DataFrame(
        {
            "review": [
                "great product loved it",
                "terrible would not buy again",
                "average experience nothing special",
            ],
        }
    )
    steps = [
        {
            "id": "s1",
            "type": "bag_of_words",
            "columns": ["review"],
            "params": {"max_features": 10},
            "enabled": True,
        },
    ]
    pipeline = compile_pipeline_spec(steps, initial_columns=["review"])
    out = pipeline.fit_transform(df)
    assert out.shape[0] == 3


def test_simulate_schema_rename_columns_scoped_to_step_columns():
    """``rename_columns``'s schema simulation must only apply mapping
    entries for names within the step's own ``columns`` list, matching the
    real ``ColumnTransformer`` which only ever hands the selected
    sub-frame to ``_RenameColumnsTransformer``."""
    steps = [
        {
            "id": "s1",
            "type": "rename_columns",
            "columns": ["Edad"],
            # "Ciudad" -> "City" mapping entry should be ignored: "Ciudad"
            # is not in this step's `columns`.
            "params": {"mapping": {"Edad": "Age", "Ciudad": "City"}},
            "enabled": True,
        },
    ]
    remaining = simulate_schema(steps, initial_columns=["Edad", "Ciudad"])
    assert remaining == ["Age", "Ciudad"]


def test_rename_columns_simulate_schema_matches_actual_execution():
    """The columns ``simulate_schema`` predicts for a ``rename_columns``
    step must match what ``compile_pipeline_spec``'s real pipeline
    actually produces on ``fit_transform``."""
    df = pd.DataFrame({"Edad": [25, 30], "Ciudad": ["A", "B"]})
    steps = [
        {
            "id": "s1",
            "type": "rename_columns",
            "columns": ["Edad"],
            "params": {"mapping": {"Edad": "Age", "Ciudad": "City"}},
            "enabled": True,
        },
    ]
    predicted = simulate_schema(steps, initial_columns=["Edad", "Ciudad"])
    pipeline = compile_pipeline_spec(steps, initial_columns=["Edad", "Ciudad"])
    out = pipeline.fit_transform(df)
    assert set(out.columns) == set(predicted)


def test_text_column_adapter_squeeze_raises_on_multiple_columns():
    """``_TextColumnAdapter`` is built for exactly one text column; if a
    text-category step is ever misconfigured with >1 column, it must raise
    a clear error rather than silently dropping data via ``iloc[:, 0]``."""
    df = pd.DataFrame({"a": ["x", "y"], "b": ["z", "w"]})
    with pytest.raises(ValueError, match="exactly one column"):
        _TextColumnAdapter._squeeze(df)
