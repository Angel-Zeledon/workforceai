"""Model catalogue: every task is populated, cards carry hyperparameters + family."""

from __future__ import annotations

import pytest
from pycaret.api.catalogue import model_card, model_cards
from pycaret.core.tasks import TaskType

TASKS = ["classification", "regression", "clustering", "anomaly", "time_series"]


@pytest.mark.parametrize("task", TASKS)
def test_catalogue_non_empty_with_family(task: str) -> None:
    cards = model_cards(TaskType(task))
    assert cards
    assert all(c.family for c in cards)
    assert all("family" in c.to_dict() for c in cards)


def test_rf_hyperparameters_and_family() -> None:
    card = model_card(TaskType("classification"), "rf")
    assert card is not None
    assert card.family == "Trees & ensembles"
    params = {p.name: p for p in card.hyperparameters}
    n = params["n_estimators"]
    assert n.kind == "int"
    assert n.default == 100
    assert n.minimum == 10
    assert n.maximum == 300
    crit = params["criterion"]
    assert crit.kind == "enum"
    assert {"gini", "entropy"} <= set(crit.choices or [])


def test_lr_family() -> None:
    card = model_card(TaskType("classification"), "lr")
    assert card is not None
    assert card.family == "Linear models"


def test_unknown_model_is_none() -> None:
    assert model_card(TaskType("classification"), "nope") is None


def test_default_contradicting_search_space_becomes_unknown() -> None:
    """rf max_features: str default beside a numeric range -> accept-anything."""
    card = model_card(TaskType.CLASSIFICATION, "rf")
    assert card is not None
    max_features = next(p for p in card.hyperparameters if p.name == "max_features")
    assert max_features.default == "sqrt"
    assert max_features.kind == "unknown"
    # Well-typed parameters keep their search-space kind.
    n_estimators = next(p for p in card.hyperparameters if p.name == "n_estimators")
    assert n_estimators.kind == "int"
