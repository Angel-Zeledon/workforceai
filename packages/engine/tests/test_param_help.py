"""Parameter help: long description, valid range, and effect notes on cards."""

from __future__ import annotations

from pycaret.api.catalogue import _clean_rst, _long_description, model_card
from pycaret.api.param_knowledge import covered_names, effect_for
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
    assert _params("rf")["criterion"].valid_range == "one of: gini, entropy, log_loss"
    assert _params("lr")["C"].valid_range == "> 0"
    assert _params("knn")["n_neighbors"].valid_range == "None or an integer ≥ 1"


def test_family_override_changes_meaning() -> None:
    assert effect_for("gamma", "Trees & ensembles") != effect_for(
        "gamma", "Support vector machines"
    )
    assert effect_for("alpha", "Neural networks") != effect_for("alpha", "Linear models")


def test_effect_serialises() -> None:
    d = _params("knn")["n_neighbors"].to_dict()
    assert set(d["effect"]) == {"kind", "increase", "decrease"}
    assert "valid_range" in d and "long_description" in d


def test_docstring_fallback_and_rst_cleaning() -> None:
    assert docstring_valid_range('{"gini", "entropy"}, default="gini"') == "one of: gini, entropy"
    assert docstring_valid_range("int, default=3") is None
    assert docstring_valid_range("something exotic") is None
    assert _clean_rst("See :class:`~a.B` and ``x``.") == "See a.B and x."


def _p(task: TaskType, model_id: str, name: str):
    card = model_card(task, model_id)
    assert card is not None, model_id
    return next(p for p in card.hyperparameters if p.name == name)


REG, ANO, CLS = TaskType.REGRESSION, TaskType.ANOMALY, TaskType.CLASSIFICATION

BRIEF_NAMES = (
    "n_estimators max_depth min_samples_split min_samples_leaf max_features max_leaf_nodes "
    "min_impurity_decrease ccp_alpha bootstrap max_samples criterion learning_rate subsample "
    "colsample_bytree num_leaves min_child_samples min_child_weight reg_alpha reg_lambda gamma C "
    "alpha l1_ratio penalty fit_intercept tol max_iter solver kernel degree epsilon n_neighbors "
    "weights p leaf_size var_smoothing hidden_layer_sizes activation learning_rate_init "
    "batch_size n_clusters eps min_samples linkage contamination class_weight random_state"
).split()


def test_brief_names_are_covered() -> None:
    assert set(BRIEF_NAMES) <= covered_names()


def test_effect_kinds() -> None:
    assert _p(CLS, "rf", "criterion").effect["kind"] == "choice"
    assert set(_p(CLS, "rf", "criterion").effect["options"]) == {"gini", "entropy", "log_loss"}
    assert list(_p(CLS, "rf", "criterion").effect["options"]) == ["gini", "entropy", "log_loss"]
    assert _p(CLS, "rf", "bootstrap").effect["kind"] == "toggle"
    assert _p(CLS, "knn", "weights").effect["kind"] == "choice"
    assert _p(CLS, "rbfsvm", "kernel").effect["kind"] == "choice"
    assert effect_for("random_state")["kind"] == "note"
    # No increase/decrease story for pick-one or on/off parameters.
    for p in (_p(CLS, "rf", "criterion"), _p(CLS, "rf", "bootstrap")):
        assert "increase" not in p.effect


def test_regressor_criterion_options_follow_the_estimator() -> None:
    options = _p(REG, "rf", "criterion").effect["options"]
    assert "squared_error" in options and "gini" not in options


def test_misleading_names_do_not_get_the_generic_note() -> None:
    assert _p(REG, "lar", "eps").effect["kind"] == "note"
    assert _p(REG, "llar", "eps").effect["kind"] == "note"
    assert _p(ANO, "sos", "eps").effect is None
    assert "robust" in _p(REG, "huber", "epsilon").effect["increase"]
    assert _p(REG, "mlp", "epsilon").effect["kind"] == "note"
    assert _p(REG, "gbr", "alpha").effect is None
    assert _p(ANO, "sod", "alpha").effect is None
    assert _p(ANO, "histogram", "alpha").effect is None
    assert _p(ANO, "cluster", "alpha").effect is None
    assert _p(CLS, "lda", "tol").effect["kind"] == "note"
    assert _p(CLS, "qda", "tol").effect["kind"] == "note"
    assert "subset" in _p(REG, "ransac", "min_samples").effect["increase"].lower() or (
        "trial" in _p(REG, "ransac", "min_samples").effect["increase"]
    )
    assert _p(REG, "lr", "tol").effect is None
    assert _p(CLS, "gpc", "kernel").effect is None


def test_family_override_via_model_card() -> None:
    svm_gamma = _p(CLS, "rbfsvm", "gamma").effect
    tree_gamma = effect_for("gamma", "Trees & ensembles")
    assert svm_gamma != tree_gamma
    assert "branch" in tree_gamma["increase"]
    assert "boundary" in svm_gamma["increase"]


def test_valid_range_is_honest_about_unparsed_forms() -> None:
    assert _p(CLS, "mlp", "hidden_layer_sizes").valid_range == "tuple of integers ≥ 1"
    assert _p(CLS, "rf", "max_features").valid_range == (
        "None, a choice (sqrt, log2), an integer ≥ 1, or a fraction in (0, 1]"
    )
    assert (_p(CLS, "knn", "weights").valid_range or "").endswith("other forms")
    assert _p(CLS, "gpc", "kernel").valid_range is None


def test_docstring_fallback_drops_uninformative_ranges() -> None:
    assert docstring_valid_range("None") is None
    assert docstring_valid_range("int") is None
    assert docstring_valid_range("int or float") == "integer or number"


def test_long_description_cuts_at_sentence_and_cleans_roles() -> None:
    lines = [
        "Weight of :math:`x` in the :py:class:`~a.B` fit. " + "More words here. " * 80,
        "",
        "Ignored second paragraph.",
    ]
    text = _long_description(lines)
    assert ":math:" not in text and ":py:" not in text and "`" not in text
    assert text.endswith(".")
    assert len(text) <= 701
    assert _long_description(["The thing to do next:"]) == "The thing to do next"
    assert _long_description(["Does a thing. As follows:"]) == "Does a thing."
