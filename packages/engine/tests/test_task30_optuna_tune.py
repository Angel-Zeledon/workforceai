"""Studio v2 Task 30 — Bayesian (optuna TPE) search in tune_model."""

from __future__ import annotations

import pytest

optuna = pytest.importorskip("optuna")

from pycaret.core.optuna_search import optuna_search_space  # noqa: E402


def _exp():
    import pycaret.datasets
    from pycaret.tasks import ClassificationExperiment

    df = pycaret.datasets.get_data("juice", verbose=False)
    return ClassificationExperiment(target="Purchase", session_id=42, n_jobs=1, fold=3).fit(df)


def test_space_from_registry_prefers_real_ranges():
    from types import SimpleNamespace

    from pycaret.internal.distributions import IntUniformDistribution, UniformDistribution

    container = SimpleNamespace(
        tune_grid={"a": [1, 2, 3], "c": ["x", "y"]},
        tune_distribution={
            "a": IntUniformDistribution(1, 10),
            "lr": UniformDistribution(1e-4, 1.0, log=True),
        },
    )
    space = optuna_search_space(container, None)
    assert isinstance(space["a"], optuna.distributions.IntDistribution)
    assert space["a"].low == 1 and space["a"].high == 10
    assert isinstance(space["lr"], optuna.distributions.FloatDistribution) and space["lr"].log
    assert isinstance(space["c"], optuna.distributions.CategoricalDistribution)


def test_custom_grid_rejects_scipy_samplers():
    from scipy.stats import uniform

    space = optuna_search_space(None, {"max_depth": [2, 3]})
    assert space["max_depth"].choices == (2, 3)
    with pytest.raises(ValueError, match="optuna search cannot use"):
        optuna_search_space(None, {"x": uniform(0, 1)})


@pytest.mark.slow
def test_optuna_search_records_history_and_respects_budget():
    from pycaret.core.optuna_search import OptunaSearch

    exp = _exp()
    created = exp.create_model("dt", verbose=False)
    tuned = exp.tune_model(
        created.pipeline,
        search_algorithm="optuna",
        n_iter=5,
        fixed_params=["criterion"],
        verbose=False,
    )
    assert isinstance(tuned.search, OptunaSearch)
    assert len(tuned.search.study.trials) == 5
    assert not tuned.search.stopped_by_timeout
    assert len(tuned.cv_results) == 5
    scores = [s for s in tuned.cv_results["mean_test_score"] if s is not None]
    assert max(scores) == pytest.approx(tuned.search.best_score_)
    assert "criterion" not in tuned.best_params  # fixed params are not searched
    assert tuned.metrics is not None and "Mean" in tuned.metrics.index
    model = tuned.pipeline.steps[-1][1]
    for k, v in tuned.best_params.items():
        assert model.get_params()[k] == v


@pytest.mark.slow
def test_optuna_timeout_stops_early_and_is_reported():
    exp = _exp()
    created = exp.create_model("dt", verbose=False)
    tuned = exp.tune_model(
        created.pipeline,
        search_algorithm="optuna",
        n_iter=200,
        timeout=1e-6,
        verbose=False,
    )
    # The first trial always runs; the deadline stops every later one.
    assert len(tuned.search.study.trials) == 1
    assert tuned.search.stopped_by_timeout


def test_optuna_rejects_bad_budget():
    from pycaret.core.optuna_search import run_optuna_search
    from sklearn.tree import DecisionTreeClassifier

    with pytest.raises(ValueError, match="n_trials"):
        run_optuna_search(
            DecisionTreeClassifier(),
            {},
            None,
            None,
            cv=2,
            scoring="accuracy",
            n_trials=0,
            timeout=None,
            seed=0,
            n_jobs=1,
        )


class _Flaky:
    """Classifier whose fit raises for ``mode="boom"``; predicts the majority class."""

    def __init__(self, mode: str = "ok"):
        self.mode = mode

    def get_params(self, deep: bool = True) -> dict:
        return {"mode": self.mode}

    def set_params(self, **params) -> _Flaky:
        for k, v in params.items():
            setattr(self, k, v)
        return self

    def fit(self, X, y):
        import numpy as np

        if self.mode == "boom":
            raise RuntimeError("boom")
        values, counts = np.unique(y, return_counts=True)
        self.majority_ = values[counts.argmax()]
        self.classes_ = values
        return self

    def predict(self, X):
        import numpy as np

        return np.full(len(X), self.majority_)

    def score(self, X, y):
        import numpy as np

        return float(np.mean(self.predict(X) == np.asarray(y)))


def _iris():
    from sklearn.datasets import load_iris

    return load_iris(return_X_y=True)


def _search(estimator, space, n_trials, seed=0):
    from pycaret.core.optuna_search import run_optuna_search

    X, y = _iris()
    return run_optuna_search(
        estimator,
        space,
        X,
        y,
        cv=3,
        scoring="accuracy",
        n_trials=n_trials,
        timeout=None,
        seed=seed,
        n_jobs=1,
    )


def test_a_failing_candidate_is_recorded_and_never_chosen():
    import warnings

    space = {"mode": optuna.distributions.CategoricalDistribution(["boom", "ok"])}
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")  # sklearn warns about each failed fit
        result = _search(_Flaky(), space, n_trials=10)
    states = result.cv_results_["state"]
    assert len(states) == 10 and "fail" in states and "complete" in states
    for row in result.history:
        if row["params"]["mode"] == "boom":
            assert row["state"] == "fail"
            assert row["mean_test_score"] is None and row["std_test_score"] is None
    failed = [t for t in result.study.trials if t.state == optuna.trial.TrialState.FAIL]
    assert len(failed) == states.count("fail")
    assert result.best_params_ == {"mode": "ok"}


def test_search_where_every_candidate_fails_raises_clearly():
    import warnings

    space = {"mode": optuna.distributions.CategoricalDistribution(["boom"])}
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        with pytest.raises(RuntimeError, match="no candidate produced a finite CV score"):
            _search(_Flaky(), space, n_trials=2)


def test_search_restores_optuna_log_level():
    from sklearn.tree import DecisionTreeClassifier

    optuna.logging.set_verbosity(optuna.logging.DEBUG)
    try:
        space = {"max_depth": optuna.distributions.IntDistribution(1, 4)}
        _search(DecisionTreeClassifier(random_state=0), space, n_trials=2)
        assert optuna.logging.get_verbosity() == optuna.logging.DEBUG
    finally:
        optuna.logging.set_verbosity(optuna.logging.WARNING)


@pytest.mark.slow
def test_same_session_id_gives_the_same_search():
    exp = _exp()
    created = exp.create_model("dt", verbose=False)
    runs = [
        exp.tune_model(created.pipeline, search_algorithm="optuna", n_iter=4, verbose=False)
        for _ in range(2)
    ]
    assert runs[0].best_params == runs[1].best_params
    assert runs[0].cv_results["params"].tolist() == runs[1].cv_results["params"].tolist()
    assert (
        runs[0].cv_results["mean_test_score"].tolist()
        == runs[1].cv_results["mean_test_score"].tolist()
    )
