"""``dry_run``: a prediction call that validates and scores but records nothing."""

from __future__ import annotations

from test_batch_predictions import (  # noqa: F401
    _auth,
    _bootstrap,
    _make_deployment,
    client,
)

PREDICT = "/api/v1/deployments/batch-model-v1/predict"
ROW = {"age": 30, "income": 1.0, "score": 0.5}


def _state(dep_id_ws: str):
    from pycaret_server.db import session as sess_mod
    from pycaret_server.db.models import Deployment, PredictionLog
    from pycaret_server.serving import get_registry
    from sqlalchemy import func, select

    with sess_mod.session_factory() as db:
        d = db.scalar(select(Deployment).where(Deployment.endpoint_slug == "batch-model-v1"))
        n_logs = db.scalar(select(func.count()).select_from(PredictionLog))
        return (
            n_logs,
            d.inference_count,
            d.last_inference_at,
            d.p50_latency_ms,
            get_registry().latency_window("batch-model-v1"),
        )


def test_dry_run_scores_but_leaves_no_trace(client):  # noqa: F811
    tok, ws = _bootstrap(client)
    _make_deployment(ws)
    # One real call first, so the counters are non-trivial.
    assert client.post(PREDICT, json={"rows": [ROW]}, headers=_auth(tok)).status_code == 200
    before = _state(ws)
    assert before[0] == 1 and before[1] == 1

    for r in (
        client.post(PREDICT + "?dry_run=true", json={"rows": [ROW, ROW]}, headers=_auth(tok)),
        client.post(PREDICT, json={"rows": [ROW], "dry_run": True}, headers=_auth(tok)),
    ):
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["dry_run"] is True
        assert len(body["predictions"]) in (1, 2)
    assert _state(ws) == before

    # A real call is unchanged: no flag, and it is recorded.
    real = client.post(PREDICT, json={"rows": [ROW]}, headers=_auth(tok))
    assert "dry_run" not in real.json()
    assert _state(ws)[0] == 2


def test_dry_run_still_validates_input(client):  # noqa: F811
    tok, ws = _bootstrap(client)
    _make_deployment(ws)
    before = _state(ws)
    r = client.post(
        PREDICT + "?dry_run=true", json={"rows": [{"age": 30}]}, headers=_auth(tok)
    )
    assert r.status_code == 422, r.text
    assert _state(ws) == before  # a failed dry run leaves no error row or error_count either
