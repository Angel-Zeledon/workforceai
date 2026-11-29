"""TEMPORARY diagnostic (removed before the end)."""

from __future__ import annotations

import io
import traceback

import numpy as np
import pytest
from test_onnx_pipelines import _auth, client  # noqa: F401

pytest.importorskip("skl2onnx")


def _feature_diff(pipeline, rows):
    import onnx
    from onnx import TensorProto as TP
    from onnx import helper as oh
    import onnxruntime as ort
    from pycaret_server.exports import onnx_export as E
    from pycaret_server.exports.onnx_graph import sanitize_inputs

    ctx = __import__("test_onnx_pipelines")._ctx(pipeline, rows, "regression")
    builder, cols, _est = E._compile(ctx, True)
    ins = [
        oh.make_tensor_value_info(f"__in_{i}__", TP.FLOAT if k == "num" else TP.STRING, [None, 1])
        for i, (_n, k) in enumerate(sanitize_inputs(ctx.columns))
    ]
    g = oh.make_graph(builder.nodes, "g", ins, [oh.make_tensor_value_info("pc_features", TP.DOUBLE, None)], initializer=builder.inits)
    m = oh.make_model(g, opset_imports=[oh.make_opsetid("", 21), oh.make_opsetid("ai.onnx.ml", 3)])
    m.ir_version = 10
    sess = ort.InferenceSession(m.SerializeToString())
    class _S:
        def get_inputs(self_inner):
            return sess.get_inputs()
    feed = E.onnx_feed(sess, rows)
    got = sess.run(None, feed)[0]
    pre = pipeline[:-1] if not hasattr(pipeline, "target_labels_") else pipeline
    want = pipeline[:-1].transform(rows)
    names = [c.name for c in cols]
    out = []
    if list(want.columns) != names:
        out.append(f"names differ: {list(want.columns)[:12]} vs {names[:12]}")
    else:
        diff = np.abs(want.to_numpy(dtype=float) - got)
        diff = np.where(np.isnan(want.to_numpy(dtype=float)) & np.isnan(got), 0, diff)
        for j, n in enumerate(names):
            if np.nanmax(diff[:, j]) > 1e-4 or np.isnan(diff[:, j]).any():
                out.append(f"{n}: max {np.nanmax(diff[:, j]):.3g}")
    return out


def test_diag(client) -> None:  # noqa: F811
    import joblib
    import test_onnx_pipelines as T
    from pycaret_server import use_case_data
    from pycaret_server.db import Trial
    from pycaret_server.db import session as sess_mod
    from pycaret_server.runs.orchestrator import get_orchestrator
    from pycaret_server.use_case_templates import TEMPLATES
    from sqlalchemy import select

    lines: list[str] = []
    headers, ws = _auth(client)
    for case_id in ("product-demand", "churn-prediction"):
        template = next(t for t in TEMPLATES if t.id == case_id)
        used = client.post(f"/api/v1/workspaces/{ws}/use-case-templates/{template.id}/use", headers=headers)
        frame, _ = use_case_data.generate(template.sample_dataset)
        sample = frame.sample(260, random_state=0).sort_index()
        records = sample.astype(object).where(sample.notna(), None).to_dict(orient="records")
        r = client.post(f"/api/v1/pipeline-specs/{used.json()['pipeline_spec_id']}/execute", json={"data_inline": records}, headers=headers)
        run_id = r.json()["id"]
        get_orchestrator().wait_for(run_id, timeout=300)
        with sess_mod.session_factory() as db:
            trials = [t for t in db.scalars(select(Trial).where(Trial.run_id == run_id)).all() if not t.is_baseline]
        features = frame.drop(columns=[template.target])
        rows = features.sample(200, random_state=0).reset_index(drop=True)
        for t in trials:
            base = f"/api/v1/runs/{run_id}/trials/{t.id}"
            resp = client.get(f"{base}/export/onnx", headers=headers)
            pipe = joblib.load(io.BytesIO(client.get(f"{base}/export/joblib", headers=headers).content))
            tag = f"{case_id}/{t.model_id}: http {resp.status_code}"
            if resp.status_code != 200:
                tag += " " + resp.text[:200]
            try:
                bad = _feature_diff(pipe, rows)
                tag += " features: " + ("ok" if not bad else "; ".join(bad[:4]))
            except BaseException as exc:  # noqa: BLE001
                tag += f" featurecheck {type(exc).__name__}: {str(exc)[:150]}"
            lines.append(tag)
    assert not lines, "\n" + "\n".join(lines[:22])
