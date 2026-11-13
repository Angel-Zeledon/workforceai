from __future__ import annotations

import numpy as np
import pandas as pd
import pytest
from pycaret.api.describe import list_steps
from pycaret.steps.base import STEP_ALIASES, canonical_step_type, canonicalize_steps, get_step
from pycaret.steps.compiler import compile_pipeline_spec, simulate_schema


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


def test_svd_text_features_produces_dense_fixed_width(text_df):
    step = get_step("svd_text_features")
    tr = step.build({"n_components": 2})
    tr.fit(text_df["review"])
    out = tr.transform(text_df["review"])
    assert np.asarray(out).shape == (4, 2)


def test_svd_text_features_is_named_for_what_it_computes():
    card = get_step("svd_text_features").to_card()
    assert "embedding" not in card.name.lower()
    assert "SVD" in card.name
    assert "TruncatedSVD" in card.description


def test_legacy_embeddings_id_resolves_to_svd_text_features():
    assert STEP_ALIASES["embeddings"] == "svd_text_features"
    assert get_step("embeddings") is get_step("svd_text_features")
    assert canonical_step_type("embeddings") == "svd_text_features"
    assert canonical_step_type("tfidf") == "tfidf"


def test_catalogue_lists_new_id_not_the_alias():
    ids = [c.id for c in list_steps()]
    assert "svd_text_features" in ids
    assert "embeddings" not in ids


def test_canonicalize_steps_rewrites_only_retired_types_without_mutating():
    steps = [
        {"id": "s1", "type": "tfidf", "columns": ["review"]},
        {"id": "s2", "type": "embeddings", "columns": ["review"], "params": {"n_components": 2}},
    ]
    out = canonicalize_steps(steps)
    assert [s["type"] for s in out] == ["tfidf", "svd_text_features"]
    assert out[0] is steps[0]
    assert steps[1]["type"] == "embeddings"
    assert out[1]["params"] == {"n_components": 2}


def test_stored_spec_with_legacy_embeddings_type_still_compiles_and_runs(text_df):
    df = text_df.assign(n=[1.0, 2.0, 3.0, 4.0])
    steps = [
        {
            "id": "emb",
            "type": "embeddings",
            "columns": ["review"],
            "params": {"n_components": 2},
            "enabled": True,
        }
    ]
    assert simulate_schema(steps, list(df.columns), {"review": "text", "n": "numeric"}) == [
        "n",
        "<svd_text_features:emb>",
    ]
    out = compile_pipeline_spec(steps, list(df.columns)).fit_transform(df)
    assert out.shape == (4, 3)
