"""``GET /deployments/{id}/prediction-logs`` carries the audit fields of each row."""

from __future__ import annotations

from test_batch_predictions import (  # noqa: F401
    _auth,
    _bootstrap,
    _make_deployment,
    client,
)

PREDICT = "/api/v1/deployments/batch-model-v1/predict"
ROW = {"age": 30, "income": 1.0, "score": 0.5}
TP = "00-4bf92f3577b34da6a3ce929d0e0e4736-00f067aa0ba902b7-01"


def _deployment_id(ws: str) -> str:
    from pycaret_server.db import session as sess_mod
    from pycaret_server.db.models import Deployment
    from sqlalchemy import select

    with sess_mod.session_factory() as db:
        return db.scalar(select(Deployment.id).where(Deployment.endpoint_slug == "batch-model-v1"))


def test_logs_expose_trace_id_and_input_hash(client):  # noqa: F811
    tok, ws = _bootstrap(client)
    _make_deployment(ws)
    r = client.post(PREDICT, json={"rows": [ROW]}, headers={**_auth(tok), "traceparent": TP})
    assert r.status_code == 200, r.text
    assert r.json()["trace_id"] == "4bf92f3577b34da6a3ce929d0e0e4736"

    logs = client.get(f"/api/v1/deployments/{_deployment_id(ws)}/prediction-logs", headers=_auth(tok))
    assert logs.status_code == 200, logs.text
    row = logs.json()["items"][0]
    assert row["trace_id"] == "4bf92f3577b34da6a3ce929d0e0e4736"
    assert isinstance(row["input_hash"], str) and len(row["input_hash"]) == 64
    assert "model_version_id" in row
