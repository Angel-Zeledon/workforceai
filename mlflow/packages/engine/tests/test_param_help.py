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


CLU, TS = TaskType.CLUSTERING, TaskType.TIME_SERIES


def _text(effect: dict) -> str:
    return " ".join(
        [str(v) for k, v in effect.items() if isinstance(v, str)]
        + [str(v) for v in effect.get("options", {}).values()]
    ).lower()


def test_round2_factual_corrections() -> None:
    qda = _p(CLS, "qda", "tol").effect
    assert "warning" in qda["text"] and "does not change" in qda["text"]

    ridge = _p(REG, "ridge", "solver").effect["options"]
    assert "positive=true" in ridge["lbfgs"].lower()
    assert "l1" not in _text({"options": ridge}) and "shrinkage" not in _text({"options": ridge})
    lda = _p(CLS, "lda", "solver").effect["options"]
    assert "shrinkage" in lda["svd"]
    lr = _p(CLS, "lr", "solver").effect["options"]
    assert "no penalty" in lr["newton-cg"] and "elasticnet" in lr["saga"]

    boot = _p(ANO, "iforest", "bootstrap").effect
    assert "with replacement" in boot["on"] and "without replacement" in boot["off"]
    assert "all the rows" not in _text(boot)

    sc = _p(CLU, "sc", "gamma").effect
    assert not {"boundary", "overfit"} & set(_text(sc).replace(".", " ").split())
    assert "nearest_neighbors" in _p(CLU, "sc", "n_neighbors").effect["condition"]

    oc = _p(ANO, "svm", "kernel").effect["options"]
    assert "precomputed" not in oc and "normal data" in oc["linear"]

    kr = _p(REG, "kr", "kernel").effect["options"]
    assert kr["linear"].startswith("The default") and "default" not in kr["rbf"].lower()

    assert "slower" not in _text(_p(ANO, "iforest", "max_features").effect)
    assert "degree 2" in _p(TS, "polytrend", "degree").effect["increase"]


def test_conditions_are_attached() -> None:
    cases = [
        (CLS, "gbc", "tol", "n_iter_no_change"),
        (REG, "gbr", "tol", "n_iter_no_change"),
        (REG, "kr", "gamma", "linear kernel"),
        (REG, "omp", "tol", "n_nonzero_coefs"),
        (CLS, "et", "max_samples", "bootstrap"),
        (CLS, "rf", "max_samples", "bootstrap"),
        (CLS, "mlp", "learning_rate", "sgd"),
        (CLS, "mlp", "batch_size", "lbfgs"),
        (CLS, "lda", "tol", "svd"),
        (CLS, "lr", "l1_ratio", "elasticnet"),
        (CLU, "optics", "eps", "dbscan"),
        (CLU, "sc", "gamma", "affinity"),
    ]
    for task, model_id, name, needle in cases:
        effect = _p(task, model_id, name).effect
        assert effect is not None, (model_id, name)
        assert needle in effect["condition"], (model_id, name)
    assert "condition" not in _p(CLS, "rf", "n_estimators").effect


def test_unknown_choices_fall_back_to_no_option_map() -> None:
    from pycaret.api.catalogue import _resolve_effect

    # No estimator, no choices: the shared map must not be shown unfiltered.
    assert _resolve_effect("criterion", "Other", None, None, None) is None
    # A class-specific map is trustworthy on its own.
    assert _resolve_effect("kernel", "Anomaly detection", "OCSVM", None, None) is not None


def test_round3_corrections() -> None:
    lr = _p(CLS, "lr", "solver").effect["options"]
    assert "binary" not in lr["newton-cholesky"] and "memory" in lr["newton-cholesky"]
    assert "deprecated" in lr["liblinear"]

    for model_id in ("ridge",):
        for name in ("tol", "max_iter"):
            assert "sparse_cg" in _p(REG, model_id, name).effect["condition"]
    assert "sparse_cg" in _p(CLS, "ridge", "tol").effect["condition"]
    assert "minkowski" in _p(CLU, "dbscan", "p").effect["condition"]

    banned = {"boundary", "boundaries", "separate", "class", "classes"}
    for model_id, name in (
        ("svm", "kernel"),
        ("svm", "gamma"),
        ("svm", "degree"),
        ("kr", "gamma"),
        ("kr", "degree"),
    ):
        words = set(
            _text(_p(REG, model_id, name).effect).replace(".", " ").replace(",", " ").split()
        )
        assert not banned & words, (model_id, name)
    assert "straight-line" in _p(REG, "svm", "kernel").effect["options"]["linear"]

    assert "collinear" in _p(CLS, "qda", "tol").effect["text"]
    assert "not individual columns" in _p(CLS, "lda", "tol").effect["text"]
    assert "squared_epsilon_insensitive" in _p(CLS, "svm", "epsilon").effect["text"]
    assert "tiny clusters" in _p(CLU, "sc", "gamma").effect["increase"]
    assert "256" in _p(ANO, "iforest", "max_samples").effect["increase"]
    for task, model_id in ((CLS, "rbfsvm"), (REG, "svm"), (ANO, "svm")):
        assert "-1" in _p(task, model_id, "max_iter").effect["increase"]


def test_unbounded_real_interval_beside_other_forms_reads_once() -> None:
    """Regression: an unbounded real interval rendered as "a number number"."""
    assert _p(TaskType.CLUSTERING, "ap", "preference").valid_range == (
        "None, a number, or other forms"
    )
