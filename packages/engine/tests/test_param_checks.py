"""Hard limits and impossible combinations of manual hyperparameters."""

from __future__ import annotations

import pytest

from pycaret.api.param_checks import allowed_values, clean_reason, probe_params
from pycaret.core.tasks import TaskType

CLS, REG = TaskType.CLASSIFICATION, TaskType.REGRESSION
CLU, ANO, TS = TaskType.CLUSTERING, TaskType.ANOMALY, TaskType.TIME_SERIES


@pytest.mark.parametrize(
    ("task", "model", "name", "value", "allowed"),
    [
        (CLS, "dt", "max_depth", 0, "≥ 1, None"),
        (CLS, "gbc", "learning_rate", -0.5, "≥ 0"),
        (REG, "en", "l1_ratio", 4.0, "0 – 1"),
        (REG, "svm", "C", 0.0, "> 0"),
        (CLU, "kmeans", "n_clusters", 0, "≥ 1"),
        (CLS, "xgboost", "learning_rate", -1.0, "> 0"),
        (CLS, "lightgbm", "num_leaves", 1, "2 – 131072"),
        (CLS, "catboost", "depth", 40, "1 – 16"),
        (CLS, "rf", "n_estimators", 10_000_000, "1 – 10000"),
        (ANO, "iforest", "contamination", 0.9, "> 0, ≤ 0.5"),
    ],
)
def test_out_of_range_values_say_what_is_allowed(task, model, name, value, allowed):
    assert allowed_values(task, model, name, value) == allowed


@pytest.mark.parametrize(
    ("task", "model", "name", "value"),
    [
        (CLS, "dt", "max_depth", None),
        (CLS, "dt", "max_depth", 3),
        (CLS, "lightgbm", "max_depth", -1),
        (CLS, "rf", "max_features", "sqrt"),
        (CLS, "mlp", "hidden_layer_sizes", [50, 20]),
        (CLS, "lr", "C", 1),
        (CLS, "lr", "nope", 1),
        (REG, "unknown", "x", 1),
    ],
)
def test_legal_values_pass(task, model, name, value):
    assert allowed_values(task, model, name, value) is None


def test_every_catalogue_default_is_legal():
    from pycaret.api.catalogue import _effective_defaults, model_containers

    bad = []
    for task in (CLS, REG, CLU, ANO, TS):
        for mid, container in model_containers(task).items():
            for name, value in _effective_defaults(container).items():
                found = allowed_values(task, mid, name, value)
                if found:
                    bad.append((task.value, mid, name, value, found))
    assert not bad


@pytest.mark.parametrize(
    ("task", "model", "params"),
    [
        (CLS, "lr", {"penalty": "l1", "solver": "lbfgs"}),
        (CLS, "rf", {"bootstrap": False, "oob_score": True}),
        (CLS, "xgboost", {"early_stopping_rounds": 5}),
        (CLS, "lightgbm", {"boosting_type": "rf"}),
        (CLS, "rbfsvm", {"kernel": "precomputed"}),
        (CLS, "nb", {"priors": [0.2, 0.2]}),
        (CLS, "svm", {"learning_rate": "constant", "eta0": 0.0}),
        (REG, "ridge", {"solver": "lbfgs", "positive": False}),
        (CLU, "hclust", {"linkage": "ward", "metric": "manhattan"}),
    ],
)
def test_impossible_combinations_are_found_before_training(task, model, params):
    reason = probe_params(task, model, params)
    assert reason and "Traceback" not in reason


@pytest.mark.parametrize(
    ("task", "model", "params"),
    [
        (CLS, "lr", {"penalty": "l1", "solver": "liblinear"}),
        (CLS, "rf", {"n_estimators": 9000}),
        (REG, "lasso", {"alpha": 1e6}),
        (REG, "lightgbm", {"objective": "poisson"}),
        (CLU, "kmeans", {"n_clusters": 3}),
        (CLU, "kmeans", {"n_clusters": 300}),
        (ANO, "knn", {"n_neighbors": 300}),
        (TS, "naive", {"strategy": "drift"}),
        (CLS, "lr", {}),
    ],
)
def test_legal_or_data_dependent_settings_are_not_blamed(task, model, params):
    """A setting that only the user's data can contradict is not a config error."""
    assert probe_params(task, model, params) is None


def test_reasons_carry_no_paths_or_stamps():
    xgb = (
        "[18:08:37] C:\\runner\\xgboost\\src\\objective\\regression_obj.cu:12: label must be "
        "positive for gamma regression.\nStack trace: 0x01"
    )
    assert clean_reason(ValueError(xgb)) == "label must be positive for gamma regression."
    lgbm = (
        "Check failed: (num_leaves) > (1) at D:\\a\\LightGBM\\src\\io\\config_auto.cpp, line 12 .\n"
    )
    assert "config_auto" not in clean_reason(ValueError(lgbm))
