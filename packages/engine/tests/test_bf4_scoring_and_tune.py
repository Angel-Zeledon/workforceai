"""Bug-bash group bf4: group column at predict, predict-less clusterers, MLP tuning."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest
from pycaret.tasks import ClassificationExperiment, ClusteringExperiment, RegressionExperiment


def _frame(n: int = 120) -> pd.DataFrame:
    rng = np.random.default_rng(3)
    df = pd.DataFrame(rng.normal(size=(n, 2)), columns=["a", "b"])
    df["patient"] = [f"p{i % 12}" for i in range(n)]
    df["y"] = (df["a"] > 0).astype(int)
    return df


@pytest.mark.parametrize("custom", [False, True])
def test_group_column_is_ignored_at_predict(custom):
    df = _frame()
    kw = {}
    if custom:
        from sklearn.pipeline import Pipeline

        kw["custom_preprocessing"] = Pipeline([("p", "passthrough")])
    exp = ClassificationExperiment(
        target="y", session_id=1, n_jobs=1, fold=3,
        fold_strategy="groupkfold", fold_groups="patient", **kw,
    ).fit(df)  # fmt: skip
    pipe = exp.create_model("dt").pipeline
    with_group = pipe.predict(df.drop(columns="y").head(10))
    without = pipe.predict(df.drop(columns=["y", "patient"]).head(10))
    assert list(with_group) == list(without)


@pytest.mark.parametrize("model_id", ["sc", "hclust", "dbscan", "optics", "kmeans"])
def test_every_clusterer_can_label_new_rows(model_id):
    rng = np.random.default_rng(0)
    blobs = np.vstack([rng.normal(0, 0.3, (40, 2)), rng.normal(5, 0.3, (40, 2))])
    df = pd.DataFrame(blobs, columns=["x", "y"])
    exp = ClusteringExperiment(session_id=1, n_jobs=1).fit(df)
    res = exp.create_model(model_id)
    new = pd.DataFrame([[0.0, 0.0], [5.0, 5.0]], columns=["x", "y"])
    labels = res.pipeline.predict(new)
    assert len(labels) == 2
    assert not pd.isna(pd.Series(labels)).any()
    assert hasattr(res.pipeline.steps[-1][1], "labels_")  # assign_model still works


@pytest.mark.parametrize("model_id", ["dbscan", "optics"])
def test_density_clusterers_label_far_points_as_noise(model_id):
    rng = np.random.default_rng(0)
    blobs = np.vstack([rng.normal(0, 0.3, (40, 2)), rng.normal(5, 0.3, (40, 2))])
    df = pd.DataFrame(blobs, columns=["x", "y"])
    exp = ClusteringExperiment(session_id=1, n_jobs=1).fit(df)
    pipe = exp.create_model(model_id).pipeline
    far = pd.DataFrame([[100.0, 100.0], [2.5, 2.5]], columns=["x", "y"])
    assert list(pipe.predict(far)) == [-1, -1]
    # Training rows keep their (non-noise) label.
    est = pipe.steps[-1][1].estimator
    clustered = np.flatnonzero(est.labels_ != -1)
    assert clustered.size
    again = pipe.predict(df.iloc[clustered])
    assert list(again) == list(est.labels_[clustered])


@pytest.mark.parametrize(
    "cls,target", [(ClassificationExperiment, "y"), (RegressionExperiment, "r")]
)
def test_tune_model_mlp(cls, target):
    df = _frame(100).drop(columns="patient")
    if target == "r":
        df["r"] = df["a"] * 2
        df = df.drop(columns="y")
    exp = cls(target=target, session_id=1, n_jobs=1, fold=2).fit(df)
    res = exp.tune_model("mlp", n_iter=2, fold=2)
    assert "hidden_layer_size_0" in res.best_params
