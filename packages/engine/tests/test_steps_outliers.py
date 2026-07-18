from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from pycaret.steps.base import get_step


@pytest.fixture
def df_with_outlier():
    return pd.DataFrame({"x": [10.0, 11.0, 12.0, 13.0, 1000.0]})


def test_winsorization_clips_extreme_values(df_with_outlier):
    step = get_step("winsorization")
    tr = step.build({"limits": 0.1})
    tr.fit(df_with_outlier)
    out = np.asarray(tr.transform(df_with_outlier)).ravel()
    assert out.max() < 1000.0


def test_outlier_treatment_iqr_clips_to_bounds(df_with_outlier):
    step = get_step("outlier_treatment")
    tr = step.build({"method": "clip"})
    tr.fit(df_with_outlier)
    out = np.asarray(tr.transform(df_with_outlier)).ravel()
    assert out.max() < 1000.0
    assert len(out) == len(df_with_outlier)  # clip keeps row count
