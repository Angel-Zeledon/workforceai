from __future__ import annotations

import pandas as pd
import pytest


@pytest.fixture
def df():
    return pd.DataFrame(
        {
            "Edad": [25, None, 40, 35],
            "Ciudad": ["A", "B", None, "A"],
            "Precio": [10.0, 20.0, 30.0, 40.0],
        }
    )


def test_drop_columns_build_returns_sklearn_drop_shorthand():
    from pycaret.steps.base import get_step

    step = get_step("drop_columns")
    assert step.build({}) == "drop"


def test_rename_columns_transforms_and_reports_names(df):
    from pycaret.steps.base import get_step

    step = get_step("rename_columns")
    tr = step.build({"mapping": {"Edad": "Age"}})
    tr.fit(df[["Edad"]])
    out = tr.transform(df[["Edad"]])
    assert list(out.columns) == ["Age"]
    assert tr.get_feature_names_out(["Edad"]) == ["Age"]


def test_change_dtype_casts_column(df):
    from pycaret.steps.base import get_step

    step = get_step("change_dtype")
    tr = step.build({"dtype": "str"})
    tr.fit(df[["Edad"]])
    out = tr.transform(df[["Edad"]])
    assert out["Edad"].dtype == object


def test_imputation_simple_mean_fills_numeric(df):
    from pycaret.steps.base import get_step

    step = get_step("imputation")
    tr = step.build({"strategy": "mean"})
    tr.fit(df[["Edad"]])
    out = tr.transform(df[["Edad"]])
    assert not pd.isna(out).any().any()


def test_imputation_registers_all_expected_param_choices():
    from pycaret.steps.base import get_step

    schema = get_step("imputation").param_schema()
    strategy_param = next(p for p in schema if p.name == "strategy")
    assert set(strategy_param.choices) == {"mean", "median", "most_frequent", "constant"}
