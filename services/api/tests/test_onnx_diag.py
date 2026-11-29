"""TEMPORARY diagnostic (removed before the end)."""

from __future__ import annotations

import io

import numpy as np
import pandas as pd
import pytest
from test_onnx_pipelines import _auth, client  # noqa: F401

pytest.importorskip("skl2onnx")


def test_diag(client) -> None:  # noqa: F811
    import joblib
    import onnx
    import onnxruntime as ort
    from onnx import TensorProto as TP
    from onnx import helper as oh
    from pycaret_server import use_case_data
    from pycaret_server.db import Trial
    from pycaret_server.db import session as sess_mod
    from pycaret_server.exports import onnx_export as E
    from pycaret_server.runs.orchestrator import get_orchestrator
    from pycaret_server.use_case_templates import TEMPLATES
    from sqlalchemy import select

    lines: list[str] = []
    headers, ws = _auth(client)
    template = next(t for t in TEMPLATES if t.id == "product-demand")
    used = client.post(f"/api/v1/workspaces/{ws}/use-case-templates/{template.id}/use", headers=headers).json()
    r = client.post(f"/api/v1/pipeline-specs/{used['pipeline_spec_id']}/execute", json={"data_source_id": used["data_source_id"]}, headers=headers)
    run_id = r.json()["id"]
    get_orchestrator().wait_for(run_id, timeout=600)
    with sess_mod.session_factory() as db:
        trials = [t for t in db.scalars(select(Trial).where(Trial.run_id == run_id)).all() if not t.is_baseline]
    frame, _ = use_case_data.generate(template.sample_dataset)
    inline = frame.drop(columns=[template.target]).sample(300, random_state=1).reset_index(drop=True)
    for t in trials:
        base = f"/api/v1/runs/{run_id}/trials/{t.id}"
        resp = client.get(f"{base}/export/onnx", headers=headers)
        tag = f"{t.model_id}: http {resp.status_code} {resp.text[:120] if resp.status_code != 200 else ''}"
        pipe = joblib.load(io.BytesIO(client.get(f"{base}/export/joblib", headers=headers).content))
        want = np.asarray(pipe.predict(inline)).astype(float)
        num = inline.select_dtypes("number")
        rounded = inline.copy()
        rounded[num.columns] = num.astype(np.float32).astype(np.float64)
        want_r = np.asarray(pipe.predict(rounded)).astype(float)
        tag += f" | pandas(f32-rounded inputs) vs pandas: bad={int(np.sum(np.abs(want_r-want) > 1e-3*(1+np.abs(want))))}"
        ctx = __import__("test_onnx_pipelines")._ctx(pipe, inline, "regression")
        try:
            m = onnx.load_model_from_string(E._build_model(ctx))
            m.graph.output.append(oh.make_tensor_value_info("pc_features", TP.FLOAT, None))
            sess = ort.InferenceSession(m.SerializeToString())
            out = sess.run(None, E.onnx_feed(sess, inline))
            got, feats = np.asarray(out[0]).ravel().astype(float), out[-1]
            est = pipe.steps[-1][1]
            from_feats = np.asarray(est.predict(feats.astype(np.float32))).astype(float)
            from_pd = np.asarray(est.predict(pipe[:-1].transform(inline))).astype(float)
            tag += f" | onnx vs sklearn(onnx feats): bad={int(np.sum(np.abs(got-from_feats) > 1e-3*(1+np.abs(got))))}"
            tag += f" | onnx vs pandas: bad={int(np.sum(np.abs(got-want) > 1e-3*(1+np.abs(want))))}"
            tag += f" | sklearn(onnx feats) vs pandas: bad={int(np.sum(np.abs(from_feats-want) > 1e-3*(1+np.abs(want))))}"
        except Exception as exc:  # noqa: BLE001
            tag += f" ERR {type(exc).__name__} {str(exc)[:150]}"
        lines.append(tag[:600])
    assert not lines, "\n" + "\n".join(lines[:22])
