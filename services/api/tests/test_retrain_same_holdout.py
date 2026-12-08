"""Scoring the current model and a candidate on the same held-out rows (audit H5).

A retrain decision must not compare a stored score (old data, maybe another
split) with the candidate's: both saved pipelines are scored, with one
formula, on the retrain run's own holdout - the newest rows when the run tests
on the most recent dates.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest
from sklearn.compose import ColumnTransformer
from sklearn.linear_model import LinearRegression, LogisticRegression, RidgeClassifier
from sklearn.metrics import accuracy_score, f1_score, roc_auc_score
from sklearn.pipeline import Pipeline

from pycaret_server.runs.same_holdout import (
    NotComparable,
    compare_on_run_holdout,
    metric_on,
    supported,
)

TIMED = {"fold_strategy": "time_holdout", "time_column": "day", "train_size": 0.75}


def _frame(n: int = 200, seed: int = 0) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    x = rng.normal(size=n)
    days = pd.date_range("2025-01-01", periods=n, freq="D").strftime("%Y-%m-%d")
    late = np.where(x + rng.normal(scale=0.7, size=n) > 0, "late", "on_time")
    df = pd.DataFrame({"day": days, "x": x, "noise": rng.normal(size=n), "target": late})
    return df.sample(frac=1.0, random_state=seed).reset_index(drop=True)


def _model(cols: list[str], est=None) -> Pipeline:
    df = _frame()
    pipe = Pipeline(
        [
            ("cols", ColumnTransformer([("keep", "passthrough", cols)])),
            ("est", est if est is not None else LogisticRegression()),
        ]
    )
    return pipe.fit(df.drop(columns=["target"]), df["target"])


@pytest.fixture
def stored(monkeypatch):
    """Model files by name, and the run's frame, without a database."""
    import pycaret_server.api.impact as impact

    models: dict[str, object] = {}
    frame: dict[str, object] = {}

    monkeypatch.setattr(impact, "_load_pipe", lambda path: models[path])
    monkeypatch.setattr(
        impact,
        "_holdout_frame",
        lambda run, db: (frame["df"], "target", {"setup_params": frame["setup"]}),
    )
    return models, frame


def test_both_models_are_scored_on_the_newest_rows(stored):
    models, frame = stored
    df = _frame()
    frame.update(df=df, setup=TIMED)
    models.update(cur=_model(["noise"]), cand=_model(["x"]))

    same = compare_on_run_holdout(None, object(), "cur", "cand", "AUC", "classification")

    newest = df.assign(d=pd.to_datetime(df["day"])).nlargest(50, "d")
    X, y = newest.drop(columns=["target", "d"]), newest["target"]
    assert same.rows == 50
    assert same.period["test_from"] == "2025-05-31" and same.period["test_to"] == "2025-07-19"
    pos = "on_time"  # the second of the sorted labels, as the engine
    for name, value in (("cur", same.current), ("cand", same.candidate)):
        proba = models[name].predict_proba(X)[:, list(models[name].classes_).index(pos)]
        assert value == pytest.approx(roc_auc_score(y == pos, proba))
    assert same.candidate > same.current  # the informative model wins on the same rows


def test_classification_metrics_match_sklearn():
    df = _frame(seed=3)
    X, y = df.drop(columns=["target"]), df["target"]
    model = _model(["x"])
    pred = model.predict(X)
    assert metric_on(model, X, y, "Accuracy", "classification") == pytest.approx(
        accuracy_score(y, pred)
    )
    assert metric_on(model, X, y, "F1", "classification") == pytest.approx(
        f1_score(y, pred, pos_label="on_time")
    )


def test_auc_needs_probabilities():
    df = _frame()
    model = _model(["x"], RidgeClassifier())
    with pytest.raises(NotComparable, match="no probabilities"):
        metric_on(model, df.drop(columns=["target"]), df["target"], "AUC", "classification")


def test_unknown_metric_or_task_is_not_comparable(stored):
    models, frame = stored
    frame.update(df=_frame(), setup={})
    models.update(cur=_model(["x"]), cand=_model(["x"]))
    assert supported("R2", "regression") and not supported("Silhouette", "clustering")
    with pytest.raises(NotComparable):
        compare_on_run_holdout(None, object(), "cur", "cand", "Custom", "classification")
    with pytest.raises(NotComparable, match="missing"):
        compare_on_run_holdout(None, object(), "cur", None, "AUC", "classification")


def test_a_model_that_breaks_on_the_new_data_is_not_comparable(stored):
    models, frame = stored
    frame.update(df=_frame().drop(columns=["noise"]), setup={})
    models.update(cur=_model(["noise"]), cand=_model(["x"]))
    with pytest.raises(NotComparable, match="scoring failed"):
        compare_on_run_holdout(None, object(), "cur", "cand", "Accuracy", "classification")


def test_regression_rmse():
    rng = np.random.default_rng(1)
    X = pd.DataFrame({"x": rng.normal(size=60)})
    y = 2 * X["x"] + rng.normal(scale=0.1, size=60)
    model = LinearRegression().fit(X, y)
    rmse = float(np.sqrt(np.mean((model.predict(X) - y) ** 2)))
    assert metric_on(model, X, y, "RMSE", "regression") == pytest.approx(rmse)


def test_pr_auc_is_the_average_precision_of_the_rare_class():
    from sklearn.metrics import average_precision_score

    rng = np.random.default_rng(4)
    n = 600
    x = rng.normal(size=n)
    label = np.where(x + rng.normal(scale=0.8, size=n) > 1.9, "fraud", "ok")
    X, y = pd.DataFrame({"x": x}), pd.Series(label)
    model = LogisticRegression().fit(X, y)
    proba = model.predict_proba(X)[:, list(model.classes_).index("fraud")]
    assert supported("PR-AUC", "classification")
    assert metric_on(model, X, y, "PR-AUC", "classification") == pytest.approx(
        average_precision_score(y == "fraud", proba)
    )


def test_pr_auc_follows_the_runs_positive_class():
    from sklearn.metrics import average_precision_score

    rng = np.random.default_rng(5)
    x = rng.normal(size=400)
    label = np.where(x + rng.normal(scale=0.8, size=400) > 1.9, "fraud", "ok")
    X, y = pd.DataFrame({"x": x}), pd.Series(label)
    model = LogisticRegression().fit(X, y)
    proba_ok = model.predict_proba(X)[:, list(model.classes_).index("ok")]
    got = metric_on(model, X, y, "PR-AUC", "classification", positive_class="ok")
    assert got == pytest.approx(average_precision_score(y == "ok", proba_ok))
