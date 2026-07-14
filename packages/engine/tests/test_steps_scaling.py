"""Scaling and value-transform steps."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from pycaret.steps.base import get_step

SCALER_IDS = [
    "standard_scaler",
    "minmax_scaler",
    "robust_scaler",
    "maxabs_scaler",
    "normalizer",
    "quantile_transformer",
]


@pytest.fixture
def numeric_df():
    return pd.DataFrame({"x": [1.0, 2.0, 3.0, 4.0, 5.0], "y": [10.0, 20.0, 30.0, 40.0, 50.0]})


@pytest.mark.parametrize("step_id", SCALER_IDS)
def test_scaler_fits_and_transforms(step_id, numeric_df):
    step = get_step(step_id)
    tr = step.build({})
    tr.fit(numeric_df)
    out = tr.transform(numeric_df)
    assert out.shape == numeric_df.shape


def test_power_transformer_yeo_johnson_handles_negatives(numeric_df):
    step = get_step("power_transformer")
    df = numeric_df.copy()
    df["x"] = df["x"] - 3  # introduce negatives
    tr = step.build({"method": "yeo-johnson"})
    tr.fit(df)
    out = tr.transform(df)
    assert not np.isnan(out).any()


def test_log_transform_requires_positive_values(numeric_df):
    step = get_step("log_transform")
    tr = step.build({})
    tr.fit(numeric_df)
    out = tr.transform(numeric_df)
    assert np.allclose(np.asarray(out)[:, 0], np.log1p(numeric_df["x"].to_numpy()))


def test_all_scaling_steps_registered_with_param_schema():
    for step_id in [*SCALER_IDS, "power_transformer", "log_transform"]:
        card = get_step(step_id).to_card()
        assert card.category == "scaling"
        assert card.applicable_dtypes == ["numeric"]
