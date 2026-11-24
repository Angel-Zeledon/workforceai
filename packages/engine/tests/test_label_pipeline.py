"""A saved classifier answers with the labels it was trained on."""

from __future__ import annotations

import cloudpickle
import numpy as np
import pandas as pd
import pytest
from pycaret.classification import ClassificationExperiment
from pycaret.core.label_pipeline import LabelPipeline, with_original_labels, without_labels
from pycaret.regression import RegressionExperiment
from sklearn.base import clone
from sklearn.model_selection import cross_val_score
from sklearn.pipeline import Pipeline


def _frame(labels: list) -> pd.DataFrame:
    rng = np.random.default_rng(0)
    x = rng.normal(size=90)
    cut = np.quantile(x, np.linspace(0, 1, len(labels) + 1)[1:-1])
    y = np.asarray(labels, dtype=object)[np.digitize(x, cut)]
    return pd.DataFrame({"x": x, "z": rng.normal(size=90), "y": pd.Series(y).infer_objects()})


def _fit(df: pd.DataFrame):
    exp = ClassificationExperiment(target="y", fold=3, n_jobs=1, session_id=1)
    exp.fit(df)
    model = exp.create_model("lr").pipeline
    return exp, model


@pytest.mark.parametrize(
    "labels", [["no", "yes"], ["a", "b", "c"], [1, 2], [False, True], [10.0, 20.0, 30.0]]
)
def test_saved_model_predicts_the_original_labels(labels):
    df = _frame(labels)
    exp, model = _fit(df)
    assert set(np.unique(model.predict(df))) <= set(range(len(labels)))  # encoded

    saved = cloudpickle.loads(cloudpickle.dumps(with_original_labels(model, exp)))
    X = df.drop(columns="y")
    assert isinstance(saved, LabelPipeline) and isinstance(saved, Pipeline)
    pred = saved.predict(X)
    assert set(pred.tolist()) <= set(labels)
    assert (pred == df["y"].to_numpy()).mean() > 0.8
    assert list(saved.classes_) == labels
    assert saved.predict_proba(X).shape == (90, len(labels))
    assert saved.score(X, df["y"]) == pytest.approx((pred == df["y"].to_numpy()).mean())


def test_a_target_that_is_already_coded_is_left_alone():
    exp, model = _fit(_frame([0, 1]))
    assert with_original_labels(model, exp) is model


def test_regression_is_left_alone():
    df = pd.DataFrame({"x": np.arange(40.0), "y": np.arange(40.0) * 2 + 1})
    exp = RegressionExperiment(target="y", fold=3, n_jobs=1, session_id=1)
    exp.fit(df)
    model = exp.create_model("lr").pipeline
    assert with_original_labels(model, exp) is model


def test_a_refit_or_clone_learns_from_what_it_is_given():
    df = _frame(["no", "yes"])
    exp, model = _fit(df)
    saved = with_original_labels(model, exp)
    X, y = df.drop(columns="y"), df["y"]
    assert set(clone(saved).fit(X, y).predict(X)) == {"no", "yes"}
    assert cross_val_score(saved, X, y, cv=3).mean() > 0.8
    assert set(np.unique(without_labels(saved).predict(X))) == {0, 1}
    saved.fit(X, (y == "yes").astype(int))
    assert set(np.unique(saved.predict(X))) == {0, 1}
