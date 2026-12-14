"""Target-aware Studio steps get y at setup fit (target_encoding outage)."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pycaret.steps  # noqa: F401  (registers the catalogue)
import pytest
from pycaret.steps.compiler import compile_pipeline_spec
from pycaret.tasks import ClassificationExperiment, RegressionExperiment

STEPS = [{"id": "te", "type": "target_encoding", "columns": ["cat"], "params": {}}]


def _frame(n: int = 80, labels=(0, 1)) -> pd.DataFrame:
    rng = np.random.default_rng(0)
    cat = rng.choice(["a", "b", "c", "d"], n)
    return pd.DataFrame(
        {
            "cat": cat,
            "num": rng.normal(size=n),
            "target": [labels[1] if c in ("a", "b") else labels[0] for c in cat],
        }
    )


def _pipeline(df: pd.DataFrame):
    return compile_pipeline_spec(STEPS, initial_columns=["cat", "num"])


@pytest.mark.parametrize("labels", [(0, 1), ("no", "yes")], ids=["int-labels", "string-labels"])
def test_classification_trains_with_target_encoding(labels) -> None:
    df = _frame(labels=labels)
    exp = ClassificationExperiment(
        target="target", session_id=0, n_jobs=1, fold=2, custom_preprocessing=_pipeline(df)
    )
    exp.fit(df)
    result = exp.create_model("lr")
    assert result.pipeline is not None
    # the encoder saw encoded labels (0/1), not strings
    te = exp.preprocess_pipeline.named_steps["te"].named_transformers_["te"]
    assert 0.0 <= te.global_mean_ <= 1.0


def test_regression_trains_with_target_encoding() -> None:
    df = _frame()
    df["target"] = df["target"].astype(float) * 3.0 + df["num"]
    exp = RegressionExperiment(
        target="target", session_id=0, n_jobs=1, fold=2, custom_preprocessing=_pipeline(df)
    )
    exp.fit(df)
    assert exp.create_model("lr").pipeline is not None


def test_target_encoder_fitted_on_training_rows_only() -> None:
    df = _frame()
    exp = ClassificationExperiment(
        target="target", session_id=0, n_jobs=1, fold=2, custom_preprocessing=_pipeline(df)
    )
    exp.fit(df)
    train_idx = exp._fit_state["X_train_transformed"].index
    test_idx = exp._fit_state["X_test"].index
    assert len(test_idx) > 0
    y_train = exp._fit_state["y_train_transformed"]
    te = exp.preprocess_pipeline.named_steps["te"].named_transformers_["te"]
    assert te.global_mean_ == pytest.approx(float(y_train.mean()))
    y_all = exp._fit_state["y_transformed"]
    assert te.global_mean_ != pytest.approx(float(y_all.mean()))
    assert set(train_idx).isdisjoint(test_idx)
