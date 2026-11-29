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
    import onnxruntime as ort
    from pycaret_server import use_case_data
    from pycaret_server.db import Trial
    from pycaret_server.db import session as sess_mod
    from pycaret_server.exports import onnx_export as E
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
        inline = pd.DataFrame(records).drop(columns=[template.target])
        for t in trials[:3]:
            base = f"/api/v1/runs/{run_id}/trials/{t.id}"
            pipe = joblib.load(io.BytesIO(client.get(f"{base}/export/joblib", headers=headers).content))
            ctx = __import__("test_onnx_pipelines")._ctx(pipe, inline, "regression" if case_id == "product-demand" else "classification")
            tag = f"{case_id}/{t.model_id}:"
            try:
                data = E._build_model(ctx)
                sess = ort.InferenceSession(data)
                got = np.asarray(sess.run(None, E.onnx_feed(sess, inline))[0]).ravel().astype(float)
                want = np.asarray(pipe.predict(inline)).astype(float)
                bad = np.where(np.abs(got - want) > 1e-3 * (1 + np.abs(want)))[0]
                tag += f" rows={len(inline)} bad={len(bad)} maxdiff={np.max(np.abs(got-want)):.3g} dtypes={dict(inline.dtypes.astype(str))}" if len(bad) else " match"
                if len(bad):
                    i = int(bad[0])
                    tag += f" row{i}: got={got[i]:.4g} want={want[i]:.4g} {inline.iloc[i].to_dict()}"
            except Exception as exc:  # noqa: BLE001
                tag += f" {type(exc).__name__} {getattr(exc, 'params', '')}"
            lines.append(tag[:700])
    assert not lines, "\n" + "\n".join(lines[:22])
