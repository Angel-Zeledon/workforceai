"""Parameter help: long description, valid range, and effect notes on cards."""

from __future__ import annotations

from pycaret.api.catalogue import _clean_rst, model_card
from pycaret.api.param_knowledge import effect_for
from pycaret.api.param_ranges import docstring_valid_range
from pycaret.core.tasks import TaskType


def _params(model_id: str) -> dict:
    card = model_card(TaskType.CLASSIFICATION, model_id)
    assert card is not None
    return {p.name: p for p in card.hyperparameters}


def test_rf_n_estimators_has_effect_and_range() -> None:
    p = _params("rf")["n_estimators"]
    assert p.valid_range == "integer ≥ 1"
    assert p.effect is not None
    assert p.effect["increase"] and p.effect["decrease"]
    assert "trees" in p.long_description


def test_parameter_without_note_has_no_effect() -> None:
    uncovered = [p for p in _params("rf").values() if effect_for(p.name) is None]
    assert uncovered, "expected at least one rf parameter without a curated note"
    assert all(p.effect is None for p in uncovered)
    assert effect_for("definitely_not_a_param") is None


def test_long_description_exceeds_first_sentence() -> None:
    p = _params("lr")["C"]
    assert p.description
    assert len(p.long_description) > len(p.description)
    assert "`" not in p.long_description


def test_enum_and_open_ranges_render_readably() -> None:
    assert _params("rf")["criterion"].valid_range == "one of: entropy, gini, log_loss"
    assert _params("lr")["C"].valid_range == "> 0"
    assert _params("knn")["n_neighbors"].valid_range == "None or integer ≥ 1"


def test_family_override_changes_meaning() -> None:
    assert effect_for("gamma", "Trees & ensembles") != effect_for(
        "gamma", "Support vector machines"
    )
    assert effect_for("alpha", "Neural networks") != effect_for("alpha", "Linear models")


def test_effect_serialises() -> None:
    d = _params("knn")["n_neighbors"].to_dict()
    assert set(d["effect"]) == {"increase", "decrease"}
    assert "valid_range" in d and "long_description" in d


def test_docstring_fallback_and_rst_cleaning() -> None:
    assert docstring_valid_range('{"gini", "entropy"}, default="gini"') == "one of: gini, entropy"
    assert docstring_valid_range("int, default=3") == "integer"
    assert docstring_valid_range("something exotic") is None
    assert _clean_rst("See :class:`~a.B` and ``x``.") == "See a.B and x."
