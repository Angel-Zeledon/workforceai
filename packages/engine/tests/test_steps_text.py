from __future__ import annotations

import numpy as np
import pandas as pd
import pytest
from pycaret.steps.base import get_step


@pytest.fixture
def text_df():
    return pd.DataFrame(
        {
            "review": [
                "great product loved it",
                "terrible experience would not buy again",
                "average quality nothing special",
                "great value great quality",
            ]
        }
    )


def test_tfidf_produces_numeric_matrix(text_df):
    step = get_step("tfidf")
    tr = step.build({"max_features": 20})
    tr.fit(text_df["review"])
    out = tr.transform(text_df["review"])
    assert np.asarray(out.todense() if hasattr(out, "todense") else out).shape[0] == 4


def test_bag_of_words_counts_are_nonnegative_integers(text_df):
    step = get_step("bag_of_words")
    tr = step.build({"max_features": 20})
    tr.fit(text_df["review"])
    out = tr.transform(text_df["review"])
    arr = np.asarray(out.todense() if hasattr(out, "todense") else out)
    assert (arr >= 0).all()


def test_embeddings_produces_dense_fixed_width(text_df):
    step = get_step("embeddings")
    tr = step.build({"n_components": 2})
    tr.fit(text_df["review"])
    out = tr.transform(text_df["review"])
    assert np.asarray(out).shape == (4, 2)
