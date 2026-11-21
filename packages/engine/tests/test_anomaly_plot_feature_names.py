"""Anomaly plots score rows without sklearn's feature-names warning.

pyod detectors convert their training rows to a NumPy array, so their inner
sklearn estimator is fitted without feature names; handing it a DataFrame at
scoring time logged "X has feature names, but IsolationForest was fitted
without feature names" on every plot request.
"""

from __future__ import annotations

import warnings

import numpy as np
import pandas as pd
import pytest


def _frame() -> pd.DataFrame:
    rng = np.random.default_rng(0)
    df = pd.DataFrame(rng.normal(0, 1, (80, 3)), columns=["a", "b", "c"])
    df.loc[:3, "a"] = 9.0
    return df


def _feature_name_warnings(fn) -> list[str]:
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        fn()
    return [str(w.message) for w in caught if "feature names" in str(w.message)]


@pytest.mark.parametrize("wrap", [False, True], ids=["bare", "single-step-pipeline"])
def test_score_distribution_on_a_dataframe_warns_nothing(wrap):
    pytest.importorskip("pyod")
    from pycaret.plots.anomaly import _scores_and_labels, score_distribution
    from pyod.models.iforest import IForest
    from sklearn.pipeline import Pipeline

    df = _frame()
    det = IForest(random_state=0).fit(df)
    est = Pipeline([("iforest", det)]) if wrap else det
    assert _feature_name_warnings(lambda: score_distribution(est, df)) == []
    scores, labels = _scores_and_labels(est, df)
    np.testing.assert_allclose(scores, det.decision_scores_, rtol=1e-6)
    np.testing.assert_array_equal(labels, det.labels_)


@pytest.mark.slow
def test_engine_built_anomaly_pipeline_plots_without_warning():
    pytest.importorskip("pyod")
    from pycaret.plots.anomaly import _scores_and_labels, anomaly_map, score_distribution
    from pycaret.steps.compiler import compile_pipeline_spec
    from pycaret.tasks import AnomalyExperiment

    df = _frame()
    steps = [
        {"id": "s1", "type": "standard_scaler", "columns": ["a", "b"], "params": {}},
    ]
    for custom in (None, compile_pipeline_spec(steps, list(df.columns))):
        kwargs = {"custom_preprocessing": custom} if custom is not None else {}
        exp = AnomalyExperiment(session_id=0, **kwargs).fit(df)
        pipe = exp.create_model("iforest").pipeline
        found = _feature_name_warnings(
            lambda pipe=pipe: (score_distribution(pipe, df), anomaly_map(pipe, df))
        )
        assert found == []
        scores, _ = _scores_and_labels(pipe, df)
        np.testing.assert_allclose(scores, pipe.steps[-1][1].decision_scores_, rtol=1e-6)
