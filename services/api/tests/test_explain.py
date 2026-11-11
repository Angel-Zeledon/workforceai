"""Tests for per-trial explainability and the overfit signal (Task 19)."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest
from sklearn.compose import ColumnTransformer
from sklearn.linear_model import LinearRegression, LogisticRegression
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder
from sklearn.tree import DecisionTreeClassifier, DecisionTreeRegressor


def _explain():
    """Load ``runs/explain.py`` standalone (it only needs numpy/pandas/sklearn).

    Importing ``pycaret_server.runs`` at test time pulls in the app/DB chain
    and freezes a default engine before the DB fixtures in other modules can
    bind their own, which breaks later API tests in the same session.
    """
    import importlib.util
    from pathlib import Path

    path = Path(__file__).resolve().parents[1] / "pycaret_server" / "runs" / "explain.py"
    spec = importlib.util.spec_from_file_location("_explain_under_test", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def compute_explainability(*a, **k):
    return _explain().compute_explainability(*a, **k)


def overfit_signal(*a, **k):
    return _explain().overfit_signal(*a, **k)


def resolve_metric(*a, **k):
    return _explain().resolve_metric(*a, **k)


def _synthetic(n: int = 600, flip: float = 0.2, seed: int = 0):
    """One signal column, several noise columns, one categorical noise column."""
    rng = np.random.RandomState(seed)
    X = pd.DataFrame(
        {
            "signal": rng.normal(size=n),
            "noise_a": rng.normal(size=n),
            "noise_b": rng.normal(size=n),
            "color": rng.choice(["red", "green", "blue"], size=n),
        }
    )
    y = (X["signal"] > 0).astype(int).to_numpy()
    flips = rng.rand(n) < flip
    y = np.where(flips, 1 - y, y)
    return X.iloc[: n // 2], y[: n // 2], X.iloc[n // 2 :], y[n // 2 :]


def _pipe(model) -> Pipeline:
    pre = ColumnTransformer(
        [("cat", OneHotEncoder(handle_unknown="ignore", sparse_output=False), ["color"])],
        remainder="passthrough",
    )
    return Pipeline([("pre", pre), ("model", model)])


def test_signal_column_ranks_first_on_original_columns() -> None:
    Xtr, ytr, Xte, yte = _synthetic(flip=0.05)
    pipe = _pipe(LogisticRegression(max_iter=500)).fit(Xtr, ytr)
    out = compute_explainability(pipe, Xtr, ytr, Xte, yte, is_classification=True, seed=1)
    cols = [r["column"] for r in out["importance"]]
    # Reported on the raw input columns, not one-hot intermediates.
    assert set(cols) == {"signal", "noise_a", "noise_b", "color"}
    assert cols[0] == "signal"
    assert {"column", "mean", "std"} <= set(out["importance"][0])


def test_overfit_flagged_for_deep_tree_not_for_linear() -> None:
    Xtr, ytr, Xte, yte = _synthetic(flip=0.2)
    tree = _pipe(DecisionTreeClassifier(random_state=0)).fit(Xtr, ytr)
    lin = _pipe(LogisticRegression(max_iter=500)).fit(Xtr, ytr)
    t = compute_explainability(tree, Xtr, ytr, Xte, yte, is_classification=True)["overfit"]
    lr = compute_explainability(lin, Xtr, ytr, Xte, yte, is_classification=True)["overfit"]
    assert t["metric"] == "Accuracy"
    assert t["flagged"] is True
    assert t["train"] > t["holdout"]
    assert lr["flagged"] is False


def test_deterministic_and_capped_sampling() -> None:
    Xtr, ytr, Xte, yte = _synthetic()
    pipe = _pipe(LogisticRegression(max_iter=500)).fit(Xtr, ytr)
    a = compute_explainability(pipe, Xtr, ytr, Xte, yte, is_classification=True, seed=3)
    b = compute_explainability(pipe, Xtr, ytr, Xte, yte, is_classification=True, seed=3)
    assert a["importance"] == b["importance"]


def test_overfit_signal_rules() -> None:
    assert overfit_signal("Accuracy", 0.95, 0.84)["flagged"] is True
    assert overfit_signal("Accuracy", 0.95, 0.86)["flagged"] is False
    assert overfit_signal("RMSE", 1.0, 1.21, higher_is_better=False)["flagged"] is True
    assert overfit_signal("RMSE", 1.0, 1.19, higher_is_better=False)["flagged"] is False


def test_shap_is_optional() -> None:
    pytest.importorskip("shap")
    Xtr, ytr, Xte, yte = _synthetic(flip=0.05)
    pipe = _pipe(DecisionTreeClassifier(max_depth=3, random_state=0)).fit(Xtr, ytr)
    out = compute_explainability(pipe, Xtr, ytr, Xte, yte, is_classification=True)
    assert out["shap"]


def test_no_shap_key_for_non_tree_model() -> None:
    Xtr, ytr, Xte, yte = _synthetic()
    pipe = _pipe(LogisticRegression(max_iter=500)).fit(Xtr, ytr)
    assert "shap" not in compute_explainability(pipe, Xtr, ytr, Xte, yte, is_classification=True)


def _synthetic_reg(n: int = 400, noise: float = 1.0, seed: int = 0):
    rng = np.random.RandomState(seed)
    X = pd.DataFrame(
        {
            "signal": rng.normal(size=n),
            "noise_a": rng.normal(size=n),
            "noise_b": rng.normal(size=n),
            "color": rng.choice(["red", "green", "blue"], size=n),
        }
    )
    y = 3.0 * X["signal"].to_numpy() + rng.normal(scale=noise, size=n)
    return X.iloc[: n // 2], y[: n // 2], X.iloc[n // 2 :], y[n // 2 :]


def test_regression_signal_ranks_first_and_overfit_flag() -> None:
    Xtr, ytr, Xte, yte = _synthetic_reg()
    lin = _pipe(LinearRegression()).fit(Xtr, ytr)
    tree = _pipe(DecisionTreeRegressor(random_state=0)).fit(Xtr, ytr)
    lo = compute_explainability(lin, Xtr, ytr, Xte, yte, is_classification=False)
    to = compute_explainability(tree, Xtr, ytr, Xte, yte, is_classification=False)
    assert lo["importance"][0]["column"] == "signal"
    assert lo["overfit"]["metric"] == "R2"
    assert lo["overfit"]["flagged"] is False
    assert to["overfit"]["flagged"] is True  # deep unpruned tree memorises train


def test_configured_error_metric_is_used_with_its_direction() -> None:
    assert resolve_metric("RMSE", False) == ("RMSE", "neg_root_mean_squared_error", False)
    assert resolve_metric("nonsense", False)[0] == "R2"
    assert resolve_metric(None, True)[0] == "Accuracy"
    assert resolve_metric("Prec.", True)[0] == "Prec."
    Xtr, ytr, Xte, yte = _synthetic_reg()
    tree = _pipe(DecisionTreeRegressor(random_state=0)).fit(Xtr, ytr)
    out = compute_explainability(tree, Xtr, ytr, Xte, yte, is_classification=False, metric="RMSE")
    sig = out["overfit"]
    assert sig["metric"] == "RMSE"
    assert sig["train"] < sig["holdout"]  # errors are positive values
    assert sig["flagged"] is True  # holdout > 1.2 x train


def test_shap_marked_transformed() -> None:
    pytest.importorskip("shap")
    Xtr, ytr, Xte, yte = _synthetic(flip=0.05)
    pipe = _pipe(DecisionTreeClassifier(max_depth=3, random_state=0)).fit(Xtr, ytr)
    out = compute_explainability(pipe, Xtr, ytr, Xte, yte, is_classification=True)
    assert out["shap_names"] == "transformed"
