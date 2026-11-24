"""Anomaly detectors that could not score new rows, and their coded failures."""

from __future__ import annotations

import cloudpickle
import numpy as np
import pandas as pd
import pytest
from pycaret.api.catalogue import model_cards
from pycaret.core.errors import ConfigurationError
from pycaret.core.tasks import TaskType
from pycaret.steps.compiler import compile_pipeline_spec
from pycaret.tasks import AnomalyExperiment


def _frame(n: int = 80) -> pd.DataFrame:
    rng = np.random.default_rng(0)
    return pd.DataFrame({"a": rng.normal(size=n), "b": rng.normal(size=n)})


def _fit(df: pd.DataFrame, model: str):
    spec = compile_pipeline_spec([], list(df.columns))
    exp = AnomalyExperiment(session_id=1, custom_preprocessing=spec).fit(df)
    return exp.create_model(model).pipeline


@pytest.mark.parametrize("model", [c.id for c in model_cards(TaskType.ANOMALY)])
def test_every_detector_scores_one_new_row(model):
    """A deployment receives one row at a time."""
    pipe = cloudpickle.loads(cloudpickle.dumps(_fit(_frame(), model)))
    one = pipe.predict(pd.DataFrame({"a": [0.0], "b": [0.1]}))
    assert list(one) in ([0], [1])
    assert len(pipe.predict(_frame(7))) == 7


@pytest.mark.parametrize("model", ["sod", "cof", "sos"])
def test_batch_only_detectors_judge_new_rows_against_the_training_data(model):
    pipe = _fit(_frame(), model)
    rows = pd.DataFrame({"a": [0.0, 60.0], "b": [0.0, -60.0]})
    scores = pipe.decision_function(rows)
    assert np.isfinite(scores).all()
    if model != "sod":  # subspace scores are not monotone in distance
        assert scores[1] > scores[0]
    alone = pipe.decision_function(rows.head(1))
    assert np.isfinite(alone).all()


@pytest.mark.parametrize("kind", ["int", "bool"])
def test_abod_accepts_whole_numbers_and_booleans(kind):
    rng = np.random.default_rng(0)
    df = pd.DataFrame({"a": rng.integers(0, 90, 60), "b": rng.integers(0, 90, 60)})
    if kind == "bool":
        df = pd.DataFrame({c: rng.random(60) > 0.5 for c in "abc"})
    pipe = _fit(df, "abod")
    assert len(pipe.predict(df.head(3))) == 3


def test_no_cluster_separation_is_coded():
    df = pd.DataFrame({"a": [1.5] * 40, "b": [2.0] * 40})
    with pytest.raises(ConfigurationError) as ei:
        _fit(df, "cluster")
    # Constant columns are now refused before any detector runs (clearer message).
    assert ei.value.code in ("data_no_usable_features", "model_no_cluster_separation")
