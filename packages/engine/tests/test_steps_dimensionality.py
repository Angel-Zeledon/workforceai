"""Dimensionality reduction and feature selection step tests."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from pycaret.steps.base import get_step


@pytest.fixture
def numeric_df():
    rng = np.random.default_rng(0)
    x1 = rng.normal(size=200)
    return pd.DataFrame(
        {
            "x1": x1,
            "x2": x1 * 2.0 + rng.normal(scale=0.01, size=200),  # near-duplicate of x1
            "x3": rng.normal(size=200),
            "constant": np.ones(200),
        }
    )


@pytest.fixture
def target():
    rng = np.random.default_rng(0)
    return pd.Series(rng.integers(0, 2, size=200), name="y")


def test_pca_reduces_to_n_components(numeric_df):
    step = get_step("pca")
    tr = step.build({"n_components": 2})
    tr.fit(numeric_df)
    out = tr.transform(numeric_df)
    assert np.asarray(out).shape[1] == 2


def test_low_variance_removal_drops_constant_column(numeric_df):
    step = get_step("low_variance_removal")
    tr = step.build({"threshold": 0.0})
    tr.fit(numeric_df)
    out = tr.transform(numeric_df)
    assert np.asarray(out).shape[1] == 3  # "constant" dropped


def test_correlation_removal_drops_one_of_correlated_pair(numeric_df):
    step = get_step("correlation_removal")
    tr = step.build({"threshold": 0.95})
    tr.fit(numeric_df)
    out = tr.transform(numeric_df)
    # x1/x2 are ~perfectly correlated; one of them should be dropped.
    assert np.asarray(out).shape[1] <= 3


def test_feature_selection_uses_target(numeric_df, target):
    step = get_step("feature_selection")
    tr = step.build({})
    tr.fit(numeric_df, target)
    out = tr.transform(numeric_df)
    assert np.asarray(out).shape[1] <= numeric_df.shape[1]
