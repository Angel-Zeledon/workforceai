"""Studio v2 Task 17 — grid search, fixed params and scipy sampling in tune_model."""

from __future__ import annotations

import pytest
from pycaret.api.catalogue import model_containers, tuning_space
from pycaret.core.supervised import _grid_size, _random_search_space
from pycaret.core.tasks import TaskType


def _exp():
    import pycaret.datasets
    from pycaret.tasks import ClassificationExperiment

    df = pycaret.datasets.get_data("juice", verbose=False)
    return ClassificationExperiment(target="Purchase", session_id=42, n_jobs=1, fold=3).fit(df)


def test_random_space_samples_within_distribution_bounds():
    from types import SimpleNamespace

    import numpy as np
    from pycaret.internal.distributions import (
        CategoricalDistribution,
        IntUniformDistribution,
        UniformDistribution,
    )

    container = SimpleNamespace(
        tune_grid={"fallback": [1, 2]},
        tune_distribution={
            "u": UniformDistribution(0.5, 2.0),
            "lu": UniformDistribution(1e-4, 1e-1, log=True),
            "i": IntUniformDistribution(1, 5),
            "li": IntUniformDistribution(2, 64, log=True),
            "c": CategoricalDistribution(["a", "b"]),
        },
    )
    space = _random_search_space(container)
    rng = np.random.RandomState(0)
    u = space["u"].rvs(size=300, random_state=rng)
    assert u.min() >= 0.5 and u.max() <= 2.0 and u.max() - u.min() > 1.0
    lu = space["lu"].rvs(size=300, random_state=rng)
    assert lu.min() >= 1e-4 and lu.max() <= 1e-1
    assert (lu < 1e-2).sum() > 50  # log-uniform: a third of draws per decade
    i = space["i"].rvs(size=500, random_state=rng)
    assert set(np.unique(i)) == {1, 2, 3, 4, 5}  # both endpoints reachable
    assert np.issubdtype(np.asarray(i).dtype, np.integer)
    li = np.asarray(space["li"].rvs(size=300, random_state=rng))
    assert li.min() >= 2 and li.max() <= 64 and np.issubdtype(li.dtype, np.integer)
    assert space["c"] == ["a", "b"] and space["fallback"] == [1, 2]
    # real container: C is a sampler, not grid points
    lr = _random_search_space(model_containers(TaskType.CLASSIFICATION)["lr"])
    assert hasattr(lr["C"], "rvs")


def test_tuning_space_excludes_fixed():
    full = tuning_space(TaskType.CLASSIFICATION, "lr")
    assert full is not None and "C" in full["params"]
    fixed = tuning_space(TaskType.CLASSIFICATION, "lr", fixed=["C"])
    assert fixed is not None and "C" not in fixed["params"]
    assert tuning_space(TaskType.CLASSIFICATION, "nope") is None
    assert _grid_size({"a": [1, 2], "b": [1, 2, 3]}) == 6


@pytest.mark.slow
def test_grid_search_runs_and_reports_params():
    from sklearn.model_selection import GridSearchCV

    exp = _exp()
    created = exp.create_model("dt", verbose=False)
    tuned = exp.tune_model(
        created.pipeline,
        search_algorithm="grid",
        custom_grid={"max_depth": [2, 3], "criterion": ["gini", "entropy"]},
        verbose=False,
    )
    assert isinstance(tuned.search, GridSearchCV)
    assert len(tuned.cv_results) == 4
    assert set(tuned.best_params) == {"max_depth", "criterion"}


@pytest.mark.slow
def test_fixed_params_are_not_searched_and_grid_is_capped():
    exp = _exp()
    created = exp.create_model("dt", verbose=False)
    tuned = exp.tune_model(
        created.pipeline,
        search_algorithm="grid",
        custom_grid={"max_depth": [2, 3], "criterion": ["gini", "entropy"]},
        fixed_params=["criterion"],
        verbose=False,
    )
    assert set(tuned.best_params) == {"max_depth"}
    with pytest.raises(ValueError, match="combinations"):
        exp.tune_model(
            created.pipeline,
            search_algorithm="grid",
            custom_grid={"max_depth": [1, 2, 3], "min_samples_leaf": [1, 2, 3]},
            max_grid_size=5,
            verbose=False,
        )
    with pytest.raises(ValueError, match="search_algorithm"):
        exp.tune_model(created.pipeline, search_algorithm="bayes", verbose=False)


def test_max_grid_size_default_has_one_source():
    import inspect

    from pycaret.core.supervised import DEFAULT_MAX_GRID_SIZE, SupervisedExperiment

    for fn in (
        SupervisedExperiment.tune_model,
        SupervisedExperiment._tune_model_supervised_native,
    ):
        assert inspect.signature(fn).parameters["max_grid_size"].default == DEFAULT_MAX_GRID_SIZE
