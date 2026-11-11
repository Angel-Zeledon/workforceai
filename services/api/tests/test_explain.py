"""Tests for per-trial explainability and the overfit signal (Task 19)."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest
from sklearn.compose import ColumnTransformer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder
from sklearn.tree import DecisionTreeClassifier

from pycaret_server.runs.explain import compute_explainability, overfit_signal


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
