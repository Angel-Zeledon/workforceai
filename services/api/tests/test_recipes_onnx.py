"""The automatic recipe stages convert to ONNX and compute what sklearn computes."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import Pipeline


def _frame() -> tuple[pd.DataFrame, pd.Series]:
    rng = np.random.default_rng(0)
    X = pd.DataFrame(  # noqa: N806
        {
            "a": rng.normal(50, 10, 200),
            "b": rng.normal(-3, 0.5, 200),
            "flag": rng.integers(0, 2, 200).astype(float),
        }
    )
    y = pd.Series((X["a"] + 20 * X["flag"] > 60).astype(int))
    return X, y


@pytest.mark.parametrize("stage", ["scale", "shift"])
def test_auto_stages_convert_and_match_sklearn(stage: str) -> None:
    pytest.importorskip("skl2onnx")
    pytest.importorskip("onnx")
    ort = pytest.importorskip("onnxruntime")
    from pycaret.steps.recipes import AutoScaler, NonNegativeShift

    from pycaret_server.exports.common import ExportContext
    from pycaret_server.exports.onnx_export import render

    X, y = _frame()  # noqa: N806
    step = AutoScaler() if stage == "scale" else NonNegativeShift()
    pipeline = Pipeline([("recipe", step), ("model", LogisticRegression(max_iter=500))]).fit(X, y)

    ctx = ExportContext(
        run_id="r",
        trial_id="t",
        model_id="lr",
        task="classification",
        target="y",
        metrics={},
        params={},
        pipeline=pipeline,
        columns=[{"name": c, "dtype": "float64"} for c in X.columns],
        sample_row=X.iloc[0].to_dict(),
    )
    blob = render(ctx)

    session = ort.InferenceSession(blob, providers=["CPUExecutionProvider"])
    feed = {
        inp.name: X[col].to_numpy().astype(np.float64).reshape(-1, 1)
        for inp, col in zip(session.get_inputs(), X.columns, strict=True)
    }
    outputs = session.run(None, feed)
    assert np.array_equal(np.asarray(outputs[0]).ravel(), pipeline.predict(X))
    proba = np.asarray(pipeline.predict_proba(X), dtype=np.float64)
    assert np.allclose(proba, np.asarray(outputs[1], dtype=np.float64), atol=1e-4)
