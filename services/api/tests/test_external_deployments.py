"""External deployments: registration, scoped-key ingestion, monitoring reuse."""

from __future__ import annotations

from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

SCHEMA = {
    "columns": [{"name": "age", "dtype": "float64"}, {"name": "income", "dtype": "float64"}],
    "target": "y",
}
KEY_HEADER = "X-PyCaret-Monitor-Key"


@pytest.fixture
def client(tmp_path, monkeypatch) -> Generator[TestClient]:
    db_file = tmp_path / "ext.db"
    monkeypatch.setenv("PYCARET_DATABASE_URL", f"sqlite:///{db_file}")
    monkeypatch.setenv("PYCARET_JWT_SECRET", "test-secret-only-please")
    monkeypatch.setenv("PYCARET_ARTIFACT_DIR", str(tmp_path / "artifacts"))

    from pycaret_server.config import get_settings

    get_settings.cache_clear()
    from pycaret_server.db import session as sess_mod

    sess_mod.engine = create_engine(
        f"sqlite:///{db_file}", connect_args={"check_same_thread": False}, future=True
    )
    sess_mod.session_factory = sessionmaker(
        bind=sess_mod.engine, autocommit=False, autoflush=False, expire_on_commit=False
    )
    from pycaret_server.api.external_deployments import reset_rate_limits
    from pycaret_server.app import create_app
    from pycaret_server.db import Base
    from pycaret_server.runs.orchestrator import reset_orchestrator
    from pycaret_server.serving import reset_registry

    Base.metadata.create_all(sess_mod.engine)
    reset_orchestrator()
    reset_registry()
    reset_rate_limits()
    with TestClient(create_app()) as c:
        yield c
    reset_registry()
    reset_orchestrator()
    get_settings.cache_clear()


def _auth(tok: dict) -> dict:
    return {"Authorization": f"Bearer {tok['access_token']}"}


def _bootstrap(client: TestClient) -> tuple[dict, str]:
    r = client.post(
        "/api/v1/setup/bootstrap",
        json={
            "email": "admin@example.com",
            "password": "supersecret",
            "display_name": "Admin",
            "workspace_name": "Default",
        },
    )
    assert r.status_code == 201, r.text
    tok = r.json()
    ws = client.get("/api/v1/workspaces", headers=_auth(tok)).json()[0]["id"]
    return tok, ws


def _make_trial(ws: str) -> str:
    from pycaret_server.db import Trial, get_session

    s = get_session()
    try:
        t = Trial(workspace_id=ws, model_id="lr", kind="standard", status="succeeded")
        s.add(t)
        s.commit()
        return t.id
    finally:
        s.close()


def _set_schema(ext_id: str, schema: dict | None) -> None:
    from pycaret_server.db import ExternalDeployment, get_session

    s = get_session()
    try:
        s.get(ExternalDeployment, ext_id).input_schema = schema
        s.commit()
    finally:
        s.close()


def _register(client, tok, ws, name="prod-eu", schema=SCHEMA) -> dict:
    r = client.post(
        f"/api/v1/workspaces/{ws}/external-deployments",
        headers=_auth(tok),
        json={"name": name, "trial_id": _make_trial(ws), "platform": "aws-ecs"},
    )
    assert r.status_code == 201, r.text
    body = r.json()
    _set_schema(body["id"], schema)
    return body


def _rec(i: int, **over) -> dict:
    r = {
        "features": {"age": 30.0 + i, "income": 1000.0 + i},
        "prediction": i % 2,
        "request_id": f"req-{i}",
    }
    r.update(over)
    return r


def _post(client, ext, records, key=None, path="predictions"):
    return client.post(
        f"/api/v1/external-deployments/{ext['id']}/{path}",
        headers={KEY_HEADER: key or ext["key"]},
        json={"records": records},
    )


@pytest.fixture
def env(client):
    tok, ws = _bootstrap(client)
    return client, tok, ws


def test_register_shows_key_once_and_stores_hash(env):
    client, tok, ws = env
    ext = _register(client, tok, ws)
    assert ext["key"].startswith("pcm_")
    assert ext["monitor_url"].endswith(f"/api/v1/external-deployments/{ext['id']}/predictions")
    got = client.get(f"/api/v1/external-deployments/{ext['id']}", headers=_auth(tok)).json()
    assert "key" not in got and got["key_active"] is True
    lst = client.get(f"/api/v1/workspaces/{ws}/external-deployments", headers=_auth(tok)).json()
    assert [e["id"] for e in lst] == [ext["id"]] and "key" not in lst[0]

    from pycaret_server.db import ExternalDeployment, get_session

    s = get_session()
    try:
        row = s.get(ExternalDeployment, ext["id"])
        assert row.key_hash != ext["key"] and len(row.key_hash) == 64
    finally:
        s.close()


def test_register_rejects_bad_platform_and_foreign_trial(env):
    client, tok, ws = env
    r = client.post(
        f"/api/v1/workspaces/{ws}/external-deployments",
        headers=_auth(tok),
        json={"name": "x", "trial_id": _make_trial(ws), "platform": "mainframe"},
    )
    assert r.status_code == 422
    r = client.post(
        f"/api/v1/workspaces/{ws}/external-deployments",
        headers=_auth(tok),
        json={"name": "x", "trial_id": "nope", "platform": "docker"},
    )
    assert r.status_code == 404


def test_management_requires_user_auth(env):
    client, tok, ws = env
    ext = _register(client, tok, ws)
    assert client.get(f"/api/v1/external-deployments/{ext['id']}").status_code == 401
    # The ingestion key is not a user credential.
    r = client.get(f"/api/v1/external-deployments/{ext['id']}", headers={KEY_HEADER: ext["key"]})
    assert r.status_code == 401


def test_ingest_ok_and_visible_in_monitoring_apis(env):
    client, tok, ws = env
    ext = _register(client, tok, ws)
    r = _post(client, ext, [_rec(i, probabilities={"0": 0.4, "1": 0.6}) for i in range(5)])
    assert r.status_code == 200, r.text
    assert r.json()["accepted"] == 5 and r.json()["rejected"] == 0

    dep = ext["deployment_id"]
    logs = client.get(f"/api/v1/deployments/{dep}/prediction-logs", headers=_auth(tok))
    assert logs.status_code == 200, logs.text
    assert len(logs.json()["items"]) == 5
    m = client.get(
        f"/api/v1/deployments/{dep}/metrics", params={"metric": "requests"}, headers=_auth(tok)
    )
    assert m.status_code == 200 and sum(p["value"] for p in m.json()["points"]) == 5
    got = client.get(f"/api/v1/external-deployments/{ext['id']}", headers=_auth(tok)).json()
    assert got["record_count"] == 5 and got["last_ingest_at"]


def test_drift_check_runs_on_external_logs(env):
    client, tok, ws = env
    ext = _register(client, tok, ws)
    assert _post(client, ext, [_rec(i) for i in range(120)]).json()["accepted"] == 120

    from pycaret_server.db import get_session
    from pycaret_server.drift_monitor import run_drift_check

    s = get_session()
    try:
        report = run_drift_check(s, ext["deployment_id"], tok_user_id(s))
        assert report is not None and report.sample_size > 0
    finally:
        s.close()
    r = client.get(f"/api/v1/deployments/{ext['deployment_id']}/drift-reports", headers=_auth(tok))
    assert r.status_code == 200 and len(r.json()) == 1


def tok_user_id(s) -> str:
    from sqlalchemy import text

    return s.execute(text("SELECT id FROM users LIMIT 1")).scalar_one()


def test_partial_accept_with_per_record_errors(env):
    client, tok, ws = env
    ext = _register(client, tok, ws)
    recs = [
        _rec(0),
        _rec(1, features={"age": 1.0}),  # missing income
        _rec(2, features={"age": 1.0, "income": 2.0, "bogus": 3}),  # unexpected
        {"features": {"age": 1.0, "income": 2.0}},  # no prediction
        _rec(4, timestamp="not-a-date"),
        "garbage",
        _rec(6),
    ]
    body = _post(client, ext, recs).json()
    assert body["accepted"] == 2 and body["rejected"] == 5
    assert sorted(e["index"] for e in body["errors"]) == [1, 2, 3, 4, 5]
    assert "missing columns: income" in body["errors"][0]["errors"][0]


def test_duplicate_request_id_is_idempotent(env):
    client, tok, ws = env
    ext = _register(client, tok, ws)
    assert _post(client, ext, [_rec(0)]).json()["accepted"] == 1
    body = _post(client, ext, [_rec(0), _rec(1)]).json()
    assert body["accepted"] == 1 and body["duplicates"] == 1


def test_no_schema_skips_column_validation(env):
    client, tok, ws = env
    ext = _register(client, tok, ws, schema=None)
    r = _post(client, ext, [{"features": {"anything": 1}, "prediction": "a"}])
    assert r.json()["accepted"] == 1


def test_key_scope_cannot_post_to_other_deployment(env):
    client, tok, ws = env
    a = _register(client, tok, ws, name="a")
    b = _register(client, tok, ws, name="b")
    assert _post(client, a, [_rec(0)], key=b["key"]).status_code == 401
    assert _post(client, b, [_rec(0)], key=a["key"]).status_code == 401
    assert _post(client, a, [_rec(0)]).status_code == 200
    # unknown id and missing header are also 401
    r = client.post("/api/v1/external-deployments/nope/predictions", json={"records": [_rec(0)]})
    assert r.status_code == 401
    r = client.post(f"/api/v1/external-deployments/{a['id']}/predictions", json={"records": []})
    assert r.status_code == 401


def test_revoke_and_rotate_take_effect_immediately(env):
    client, tok, ws = env
    ext = _register(client, tok, ws)
    assert _post(client, ext, [_rec(0)]).status_code == 200
    r = client.delete(f"/api/v1/external-deployments/{ext['id']}/key", headers=_auth(tok))
    assert r.status_code == 204
    assert _post(client, ext, [_rec(1)]).status_code == 401
    assert _post(client, ext, [_rec(1)], path="actuals").status_code == 401

    rot = client.post(f"/api/v1/external-deployments/{ext['id']}/rotate-key", headers=_auth(tok))
    new_key = rot.json()["key"]
    assert new_key != ext["key"]
    assert _post(client, ext, [_rec(1)]).status_code == 401  # old key
    assert _post(client, ext, [_rec(1)], key=new_key).status_code == 200


def test_actuals_attach_by_request_id(env):
    client, tok, ws = env
    ext = _register(client, tok, ws)
    _post(client, ext, [_rec(0), _rec(1)])
    r = _post(
        client,
        ext,
        [{"request_id": "req-0", "actual": 1}, {"request_id": "ghost", "actual": 0}, {"x": 1}],
        path="actuals",
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["updated"] == 1 and body["not_found"] == ["ghost"] and body["rejected"] == 1

    from sqlalchemy import select

    from pycaret_server.db import PredictionLog, get_session

    s = get_session()
    try:
        row = s.scalar(select(PredictionLog).where(PredictionLog.request_id == "req-0"))
        assert row.meta["actual"] == 1 and row.meta["source"] == "external"
    finally:
        s.close()


def test_limits_records_and_body_size(env, monkeypatch):
    client, tok, ws = env
    ext = _register(client, tok, ws)
    assert _post(client, ext, [_rec(i) for i in range(1001)]).status_code == 413
    assert _post(client, ext, "nope").status_code == 400

    from pycaret_server.config import get_settings

    monkeypatch.setenv("PYCARET_MONITOR_INGEST_MAX_BODY_BYTES", "200")
    get_settings.cache_clear()
    assert _post(client, ext, [_rec(i) for i in range(20)]).status_code == 413


def test_rate_limit_returns_429_with_retry_after(env, monkeypatch):
    client, tok, ws = env
    ext = _register(client, tok, ws)
    from pycaret_server.config import get_settings

    monkeypatch.setenv("PYCARET_MONITOR_INGEST_RECORDS_PER_MINUTE", "10")
    get_settings.cache_clear()
    assert _post(client, ext, [_rec(i) for i in range(8)]).status_code == 200
    r = _post(client, ext, [_rec(i) for i in range(100, 108)])
    assert r.status_code == 429 and int(r.headers["Retry-After"]) >= 1


def test_delete_removes_registration_and_logs(env):
    client, tok, ws = env
    ext = _register(client, tok, ws)
    _post(client, ext, [_rec(0)])
    url = f"/api/v1/external-deployments/{ext['id']}"
    assert client.delete(url, headers=_auth(tok)).status_code == 204
    assert client.get(url, headers=_auth(tok)).status_code == 404
    assert _post(client, ext, [_rec(1)]).status_code == 401
