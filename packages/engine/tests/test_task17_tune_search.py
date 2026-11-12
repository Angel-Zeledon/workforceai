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


def test_random_space_uses_scipy_for_distributions():
    container = model_containers(TaskType.CLASSIFICATION)["lr"]
    space = _random_search_space(container)
    assert "C" in space
    assert hasattr(space["C"], "rvs")  # a sampler, not the discrete grid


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
