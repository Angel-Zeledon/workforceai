"""Ranking and tuning by the class the business acts on (audit H5).

Two classes with one under 10 % of the rows: PR-AUC (average precision of the
rare class) is measured, ranks the comparison and drives tuning. Two balanced
classes tune on AUC; more than two keep Accuracy.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest


def _frame(n: int = 600, cut: float = 1.9, seed: int = 0) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    x = rng.normal(size=n)
    label = np.where(x + rng.normal(scale=0.8, size=n) > cut, "fraud", "ok")
    return pd.DataFrame({"x": x, "z": rng.normal(size=n), "label": label})


def _fit(df: pd.DataFrame):
    from pycaret.tasks import ClassificationExperiment

    return ClassificationExperiment(target="label", session_id=1, n_jobs=1, fold=3).fit(df)


def test_rare_class_helpers():
    from pycaret.core.imbalance import RareClassAveragePrecision, pr_auc_scorer, rare_class
    from sklearn.linear_model import LogisticRegression
    from sklearn.metrics import average_precision_score

    rng = np.random.default_rng(0)
    X = rng.normal(size=(500, 1))
    y = (X[:, 0] + rng.normal(scale=0.8, size=500) > 1.9).astype(int)
    assert rare_class(y) == 1 and rare_class(1 - y) == 0
    assert rare_class(np.r_[np.zeros(50, int), np.ones(50, int)]) is None
    assert rare_class(np.r_[np.zeros(5, int), np.ones(5, int), np.full(200, 2)]) is None

    flipped = 1 - y  # the rare class is now the encoded 0
    model = LogisticRegression().fit(X, flipped)
    p1 = model.predict_proba(X)[:, 1]
    expected = average_precision_score(flipped == 0, 1 - p1)
    assert RareClassAveragePrecision(0)(flipped, p1) == pytest.approx(expected)
    assert pr_auc_scorer(0)(model, X, flipped) == pytest.approx(expected)


@pytest.mark.slow
def test_imbalanced_two_classes_rank_and_tune_by_pr_auc():
    from sklearn.metrics import average_precision_score

    df = _frame()
    assert (df["label"] == "fraud").mean() < 0.10
    exp = _fit(df)
    result = exp.compare_models(include=["lr", "dt"], verbose=False)
    board = result.leaderboard
    assert "PR-AUC" in board.columns
    assert list(board["PR-AUC"]) == sorted(board["PR-AUC"], reverse=True)

    tuned = exp.tune_model(result.best, n_iter=2, verbose=False)
    scorer = tuned.search.scoring
    assert not isinstance(scorer, str)
    assert scorer._score_func is average_precision_score
    # The fitted experiment with its extra metric still pickles.
    import pickle

    pickle.loads(pickle.dumps(exp._get_metric_registry()["prauc"]))


@pytest.mark.slow
def test_balanced_two_classes_tune_on_auc_and_multiclass_on_accuracy():
    exp = _fit(_frame(cut=0.0))
    assert "prauc" not in exp._get_metric_registry()
    created = exp.create_model("lr", verbose=False)
    assert exp.tune_model(created.pipeline, n_iter=2, verbose=False).search.scoring == "roc_auc"

    rng = np.random.default_rng(2)
    three = pd.DataFrame(
        {"x": rng.normal(size=300), "label": rng.choice(["a", "b", "c"], size=300)}
    )
    exp3 = _fit(three)
    lr3 = exp3.create_model("lr", verbose=False)
    assert exp3.tune_model(lr3.pipeline, n_iter=2, verbose=False).search.scoring == "accuracy"


def test_the_class_the_user_acts_on_comes_first():
    from pycaret.core.imbalance import rare_class

    y = np.r_[np.zeros(95, int), np.ones(5, int)]
    assert rare_class(y) == 1
    assert rare_class(y, positive=1) == 1
    # The user acts on the common class: nothing is rare, so AUC ranks.
    assert rare_class(y, positive=0) is None


@pytest.mark.slow
def test_positive_class_setting_drives_pr_auc_and_is_checked():
    from pycaret.core.errors import ConfigurationError
    from pycaret.tasks import ClassificationExperiment

    df = _frame()
    exp = ClassificationExperiment(
        target="label", session_id=1, n_jobs=1, fold=3, positive_class="fraud"
    ).fit(df)
    assert exp._default_classification_metric() == "PR-AUC"
    common = ClassificationExperiment(
        target="label", session_id=1, n_jobs=1, fold=3, positive_class="ok"
    ).fit(df)
    assert common._default_classification_metric() == "AUC"
    assert "prauc" not in common._get_metric_registry()
    with pytest.raises(ConfigurationError) as err:
        ClassificationExperiment(target="label", n_jobs=1, fold=3, positive_class="nope").fit(df)
    assert err.value.code == "positive_class_unknown"
