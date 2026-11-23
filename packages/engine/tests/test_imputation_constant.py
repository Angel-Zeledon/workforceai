"""The imputation step's constant strategy coerces ``fill_value`` to the column dtype."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest
from pycaret.steps.compiler import StepValidationError, compile_pipeline_spec
from pycaret.steps.validation import check_step_specs


def _step(columns, fill):
    return [
        {
            "id": "imp",
            "type": "imputation",
            "columns": columns,
            "params": {"strategy": "constant", "fill_value": fill},
        }
    ]


def test_text_number_fills_a_float_column():
    df = pd.DataFrame({"x": [1.0, np.nan, 3.0], "z": [1.0, 2.0, 3.0]})
    pipe = compile_pipeline_spec(_step(["x"], "-1"), list(df.columns))
    out = pipe.fit_transform(df)
    assert out["x"].tolist() == [1.0, -1.0, 3.0]


def test_numeric_json_value_passes_validation_and_fills():
    check_step_specs(_step(["x"], -1))
    df = pd.DataFrame({"x": [1.0, np.nan, 3.0], "z": [1.0, 2.0, 3.0]})
    out = compile_pipeline_spec(_step(["x"], -1.5), list(df.columns)).fit_transform(df)
    assert out["x"].tolist() == [1.0, -1.5, 3.0]


def test_string_column_keeps_text_fill():
    from pycaret.steps.imputation import ImputationStep

    df = pd.DataFrame({"c": ["a", np.nan, "b"]})
    imp = ImputationStep.build({"strategy": "constant", "fill_value": "unknown"})
    assert imp.fit_transform(df)[:, 0].tolist() == ["a", "unknown", "b"]
    num = ImputationStep.build({"strategy": "constant", "fill_value": "-1"})
    assert num.fit_transform(pd.DataFrame({"i": [1, 2, 3]})).tolist() == [[1], [2], [3]]


def test_unparseable_fill_on_numeric_column_is_a_coded_error():
    df = pd.DataFrame({"x": [1.0, np.nan, 3.0], "z": [1.0, 2.0, 3.0]})
    pipe = compile_pipeline_spec(_step(["x"], "n/a"), list(df.columns))
    with pytest.raises(StepValidationError) as ei:
        pipe.fit_transform(df)
    assert ei.value.code == "step_fill_value_type"
    assert ei.value.params["fill_value"] == "n/a"


def _mixed():
    return pd.DataFrame({"n": [1.0, np.nan, 3.0], "c": ["a", np.nan, "b"]})


def test_mixed_selection_fills_each_column_by_its_type():
    from pycaret.steps.imputation import ImputationStep

    imp = ImputationStep.build({"strategy": "constant", "fill_value": "-1"})
    out = imp.fit_transform(_mixed())
    assert out[1, 0] == -1.0 and isinstance(out[1, 0], float)
    assert out[1, 1] == "-1"  # the text column gets the text form


def test_mixed_selection_with_text_fill_still_trains():
    from pycaret.steps.imputation import ImputationStep

    imp = ImputationStep.build({"strategy": "constant", "fill_value": "unknown"})
    out = imp.fit_transform(_mixed())  # an older saved spec: pre-change behaviour
    assert out[1, 0] == "unknown" and out[1, 1] == "unknown"


def test_numeric_fill_in_a_text_column_becomes_text():
    from pycaret.steps.imputation import ImputationStep

    imp = ImputationStep.build({"strategy": "constant", "fill_value": -1})
    out = imp.fit_transform(pd.DataFrame({"c": ["a", np.nan, "b"]}))
    assert out[:, 0].tolist() == ["a", "-1", "b"]
