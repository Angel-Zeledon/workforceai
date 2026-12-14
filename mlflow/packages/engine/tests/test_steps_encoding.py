from __future__ import annotations

import numpy as np
import pandas as pd
import pytest
from pycaret.steps.base import get_step


@pytest.fixture
def cat_df():
    return pd.DataFrame({"Ciudad": ["A", "B", "A", "C", "B", "A"]})


@pytest.fixture
def target():
    return pd.Series([1, 0, 1, 0, 0, 1], name="y")


def test_one_hot_encoding_expands_columns(cat_df):
    step = get_step("one_hot_encoding")
    tr = step.build({})
    tr.fit(cat_df)
    out = tr.transform(cat_df)
    assert np.asarray(out).shape[1] == 3  # A, B, C


def test_ordinal_encoding_returns_single_int_column(cat_df):
    step = get_step("ordinal_encoding")
    tr = step.build({})
    tr.fit(cat_df)
    out = tr.transform(cat_df)
    assert np.asarray(out).shape[1] == 1


def test_label_encoding_is_integer_coded(cat_df):
    step = get_step("label_encoding")
    tr = step.build({})
    tr.fit(cat_df)
    out = np.asarray(tr.transform(cat_df))
    assert set(np.unique(out)) <= {0.0, 1.0, 2.0}


def test_frequency_encoding_maps_to_counts(cat_df):
    step = get_step("frequency_encoding")
    tr = step.build({})
    tr.fit(cat_df)
    out = np.asarray(tr.transform(cat_df)).ravel()
    # "A" appears 3 times out of 6 rows -> 0.5
    assert out[0] == pytest.approx(0.5)


def test_target_encoding_uses_y_mean_per_category(cat_df, target):
    step = get_step("target_encoding")
    tr = step.build({"smoothing": 0.0})
    tr.fit(cat_df, target)
    out = np.asarray(tr.transform(cat_df)).ravel()
    # category "A" rows (idx 0, 2, 5) -> target mean 1.0
    assert out[0] == pytest.approx(1.0)


def test_binary_encoding_produces_log2_columns(cat_df):
    step = get_step("binary_encoding")
    tr = step.build({})
    tr.fit(cat_df)
    out = np.asarray(tr.transform(cat_df))
    # 3 categories -> ceil(log2(3)) = 2 binary columns
    assert out.shape[1] == 2


def test_ordinal_encoding_sorts_categories_and_description_says_so():
    step = get_step("ordinal_encoding")
    assert "first seen" not in step.description
    assert "alphabetical" in step.description
    tr = step.build({})
    tr.fit(pd.DataFrame({"c": ["z", "a", "m"]}))
    out = np.asarray(tr.transform(pd.DataFrame({"c": ["a", "m", "z", "new"]}))).ravel()
    assert out.tolist() == [0.0, 1.0, 2.0, -1.0]
