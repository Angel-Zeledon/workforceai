"""Prediction input that does not fit the model: coded 422s, not raw sklearn text.

A Studio pipeline (``compile_pipeline_spec``) fills missing values itself, so
rows with NaN / ``None`` / unseen categories score; a missing column or a
non-numeric value in a numeric column is a coded 422 on the deployment
predict endpoint and the same ``code`` on a failed batch job. An artifact
saved before automatic imputation (no ``AutoImputer`` inside) still loads;
its NaN rejection becomes the coded ``predict_missing_values``.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
from test_batch_predictions import (  # noqa: F401
    _auth,
    _bootstrap,
    _csv,
    _make_deployment,
    _post,
    _wait,
    client,
)

PREDICT = "/api/v1/deployments/batch-model-v1/predict"


def _studio_model():
    """A pipeline shaped like a Studio trial artifact: compiled spec + model."""
    from pycaret.steps.compiler import compile_pipeline_spec
    from sklearn.linear_model import LogisticRegression

    rng = np.random.default_rng(0)
    n = 80
    X = pd.DataFrame(
        {
            "age": rng.normal(40, 10, n),
            "income": rng.normal(size=n),
            "city": rng.choice(["a", "b", "c"], n),
        }
    )
    X.loc[rng.random(n) < 0.2, "income"] = np.nan  # gaps in training too
    y = (X["age"] > 40).astype(int)
    steps = [{"id": "oh", "type": "one_hot_encoding", "columns": ["city"], "params": {}}]
    pipe = compile_pipeline_spec(steps, list(X.columns))
    pipe.steps.append(("model", LogisticRegression()))
    return pipe.fit(X, y)


def _predict(client, tok, rows):  # noqa: F811
    return client.post(PREDICT, json={"rows": rows}, headers=_auth(tok))


def test_rows_with_missing_values_and_unseen_categories_score(client):  # noqa: F811
    tok, ws = _bootstrap(client)
    _make_deployment(ws, model_obj=_studio_model())
    rows = [
        {"age": None, "income": 0.1, "city": "a"},
        {"age": 30, "income": None, "city": None},
        {"age": 50, "city": "never-seen", "income": None},
        {"age": "41", "income": 1, "city": "b", "customer_id": 7},  # numeric string, extra col
    ]
    r = _predict(client, tok, rows)
    assert r.status_code == 200, r.text
    preds = r.json()["predictions"]
    assert len(preds) == 4
    assert all(p["prediction"] in (0, 1) for p in preds)
    assert r.json()["ignored_columns"] == ["customer_id"]


def test_missing_column_is_a_coded_422(client):  # noqa: F811
    tok, ws = _bootstrap(client)
    _make_deployment(ws, model_obj=_studio_model())
    r = _predict(client, tok, [{"age": 30, "city": "a"}])
    assert r.status_code == 422, r.text
    body = r.json()
    assert body["code"] == "predict_missing_columns"
    assert body["params"]["columns"] == ["income"]
    assert body["params"]["expected"] == ["age", "income", "city"]


def test_non_numeric_value_is_a_coded_422(client):  # noqa: F811
    tok, ws = _bootstrap(client)
    _make_deployment(ws, model_obj=_studio_model())
    r = _predict(client, tok, [{"age": "forty", "income": 1.0, "city": "a"}])
    assert r.status_code == 422, r.text
    assert r.json()["code"] == "predict_column_not_numeric"
    assert r.json()["params"] == {"column": "age", "value": "forty"}


def test_pre_imputation_artifact_still_loads_and_nan_is_coded(client):  # noqa: F811
    """The default deployment here is a plain sklearn pipeline with no imputer."""
    tok, ws = _bootstrap(client)
    _make_deployment(ws)
    ok = _predict(client, tok, [{"age": 1.0, "income": 2.0, "score": 3.0, "extra": "x"}])
    assert ok.status_code == 200, ok.text
    r = _predict(client, tok, [{"age": None, "income": 2.0, "score": 3.0}])
    assert r.status_code == 422, r.text
    assert r.json()["code"] == "predict_missing_values"
    assert r.json()["params"]["columns"] == ["age"]
    r = _predict(client, tok, [{"age": "x", "income": 2.0, "score": 3.0}])
    assert r.status_code == 422, r.text
    assert r.json()["code"] == "predict_invalid_value"
    r = _predict(client, tok, [{"age": 1.0, "income": 2.0}])
    assert r.status_code == 422, r.text
    assert r.json()["code"] == "predict_missing_columns"


def test_batch_job_with_gaps_succeeds_and_bad_values_carry_a_code(client):  # noqa: F811
    tok, ws = _bootstrap(client)
    dep = _make_deployment(ws, model_obj=_studio_model())
    df = pd.DataFrame(
        {"age": [30.0, None, 50.0], "income": [None, 1.0, 2.0], "city": ["a", None, "zz"]}
    )
    done = _wait(client, tok, _post(client, tok, dep, "gaps.csv", _csv(df)).json()["id"])
    assert done["status"] == "succeeded", done

    bad = df.fillna({"age": 1.0}).astype({"age": object})
    bad.loc[0, "age"] = "forty"
    done = _wait(client, tok, _post(client, tok, dep, "bad.csv", _csv(bad)).json()["id"])
    assert done["status"] == "failed"
    assert done["error_details"]["code"] == "predict_column_not_numeric"
    assert done["error_details"]["params"] == {"column": "age", "value": "forty"}


def test_onnx_export_skips_the_auto_stages():
    """skl2onnx has no converter for ``AutoImputer`` / ``BoolToInt`` / a pass-through
    ``AutoFeaturePrep``: the export leaves them out."""
    import pytest

    pytest.importorskip("skl2onnx")
    ort = pytest.importorskip("onnxruntime")
    from pycaret.steps.auto_impute import AutoImputer
    from pycaret.steps.compiler import compile_pipeline_spec
    from sklearn.linear_model import LogisticRegression

    from pycaret_server.exports import onnx_export
    from pycaret_server.exports.common import ExportContext

    rng = np.random.default_rng(0)
    X = pd.DataFrame({"a": rng.normal(size=60), "b": rng.normal(size=60)})
    y = (X["a"] > 0).astype(int)
    steps = [{"id": "sc", "type": "standard_scaler", "columns": ["a", "b"], "params": {}}]
    pipe = compile_pipeline_spec(steps, list(X.columns))
    pipe.steps.append(("model", LogisticRegression()))
    pipe.fit(X, y)
    assert isinstance(pipe.steps[0][1], AutoImputer)

    ctx = ExportContext(
        run_id="r",
        trial_id="t",
        model_id="lr",
        task="classification",
        target="y",
        metrics={},
        params={},
        pipeline=pipe,
        columns=[{"name": "a", "dtype": "float64"}, {"name": "b", "dtype": "float64"}],
    )
    session = ort.InferenceSession(onnx_export.render(ctx), providers=["CPUExecutionProvider"])
    feed = {
        inp.name: X[col].to_numpy(dtype=np.float64).reshape(-1, 1)
        for inp, col in zip(session.get_inputs(), X.columns, strict=True)
    }
    onnx_pred = np.asarray(session.run(None, feed)[0]).ravel()
    assert np.array_equal(onnx_pred.astype(int), pipe.predict(X).astype(int))
