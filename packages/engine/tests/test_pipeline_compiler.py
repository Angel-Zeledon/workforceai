from __future__ import annotations

import pandas as pd
import pytest
from pycaret.steps.compiler import StepValidationError, compile_pipeline_spec, simulate_schema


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
