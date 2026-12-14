"""An oversize grid falls back to random search unless the user forced it."""

from __future__ import annotations

import pytest
from fastapi import HTTPException
from pycaret.api.catalogue import tuning_space
from pycaret.core.tasks import TaskType

from pycaret_server.api.model_selection import (
    normalise_tuning,
    run_plan_from_selection,
    validate_model_selection,
)
from pycaret_server.errors import ApiError
from pycaret_server.tuning_limits import (
    GRID_FALLBACK_ITER,
    MAX_GRID_COMBINATIONS,
    grid_combinations,
)


def _big_grid_model() -> str:
    """A classification model whose full grid exceeds the server limit."""
    for model_id in ("rbfsvm", "rf", "et", "lightgbm", "xgboost", "mlp"):
        space = tuning_space(TaskType.CLASSIFICATION, model_id)
        if space and grid_combinations(space["grid_sizes"]) > MAX_GRID_COMBINATIONS:
            return model_id
    pytest.skip("no bundled model has an oversize grid")


def _selection(model_id: str, tuning: dict) -> dict:
    return {"models": [{"id": model_id, "mode": "auto", "params": {}, "tuning": tuning}]}


def test_oversize_grid_falls_back_to_random_search():
    model_id = _big_grid_model()
    sel = _selection(model_id, {"method": "grid", "folds": 3})
    validate_model_selection("classification", sel)  # does not raise
    tuning = sel["models"][0]["tuning"]
    assert tuning["method"] == "random"
    assert tuning["n_iter"] == GRID_FALLBACK_ITER
    assert tuning["fallback"]["from"] == "grid"
    assert tuning["fallback"]["reason"] == "grid_too_large"
    assert tuning["fallback"]["limit"] == MAX_GRID_COMBINATIONS
    assert tuning["fallback"]["combinations"] > MAX_GRID_COMBINATIONS
    # The worker gets the rewritten search and the reason.
    _plan, _mid, params = run_plan_from_selection(sel)
    planned = params["model_tuning"][model_id]
    assert planned["method"] == "random"
    assert planned["n_iter"] == GRID_FALLBACK_ITER
    assert planned["fallback"] == tuning["fallback"]


def test_forced_grid_still_fails_with_a_code():
    model_id = _big_grid_model()
    sel = _selection(model_id, {"method": "grid", "strict_grid": True})
    with pytest.raises(ApiError) as exc:
        validate_model_selection("classification", sel)
    assert exc.value.status_code == 422
    assert exc.value.code == "tuning_grid_too_large"
    assert exc.value.params["limit"] == MAX_GRID_COMBINATIONS
    assert exc.value.params["combinations"] > MAX_GRID_COMBINATIONS
    assert isinstance(exc.value, HTTPException)


def test_small_grid_is_left_alone():
    model_id = None
    for candidate in ("lr", "knn", "dt", "ridge", "nb", "lda", "qda"):
        space = tuning_space(TaskType.CLASSIFICATION, candidate)
        if space and 0 < grid_combinations(space["grid_sizes"]) <= MAX_GRID_COMBINATIONS:
            model_id = candidate
            break
    if model_id is None:
        pytest.skip("no small-grid model available")
    sel = _selection(model_id, {"method": "grid"})
    validate_model_selection("classification", sel)
    assert sel["models"][0]["tuning"] == {"method": "grid"}
    assert "fallback" not in normalise_tuning(sel["models"][0]["tuning"])


def test_manual_parameters_shrink_the_grid():
    """Fixing parameters manually removes them from the product, as the UI shows."""
    model_id = _big_grid_model()
    space = tuning_space(TaskType.CLASSIFICATION, model_id)
    sizes = space["grid_sizes"]
    fixed = list(sizes)[:-1]
    left = tuning_space(TaskType.CLASSIFICATION, model_id, fixed)["grid_sizes"]
    assert grid_combinations(left) == max(list(sizes.values())[-1], 1)
