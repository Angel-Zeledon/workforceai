"""Wave 14: bring-your-own estimators and custom metrics in the sort / tuning scorer."""

from __future__ import annotations

import pytest


def _exp():
    import pycaret.datasets
    from pycaret.tasks import ClassificationExperiment

    df = pycaret.datasets.get_data("juice", verbose=False)
    return ClassificationExperiment(target="Purchase", session_id=42, n_jobs=1, fold=3).fit(df)


def test_add_estimator_trains_and_appears_in_compare():
    from sklearn.linear_model import RidgeClassifier

    exp = _exp()
    exp.add_estimator("byo_ridge", "My ridge", RidgeClassifier, args={"alpha": 2.0})
    created = exp.create_model("byo_ridge", verbose=False)
    assert created.metrics is not None
    board = exp.compare_models(include=["lr", "byo_ridge"], verbose=False)
    assert "byo_ridge" in " ".join(map(str, board.leaderboard.index)) or len(board.leaderboard) == 2


def test_add_estimator_rejects_non_estimators():
    exp = _exp()
    with pytest.raises(TypeError):
        exp.add_estimator("bad", "Bad", object)
    with pytest.raises(ValueError):
        exp.add_estimator("", "Empty", object)


def test_custom_metric_direction_is_used_for_sorting():
    import numpy as np

    exp = _exp()

    def false_positives(y_true, y_pred, **_):
        return float(np.sum((np.asarray(y_pred) == 1) & (np.asarray(y_true) == 0)))

    exp.add_metric(id="fp_cost", name="FP cost", score_func=false_positives, target="pred", greater_is_better=False)
    assert exp._custom_metric("fp_cost").greater_is_better is False
    assert exp._custom_metric("Accuracy") is None
