"""Data at scale over HTTP: limits, materialize, profile, sample preview, partitioned batch."""

from __future__ import annotations

import time
from collections.abc import Generator

import numpy as np
import pandas as pd
import pytest
from _timeouts import scaled
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from test_batch_predictions import FEATURES, _auth, _bootstrap, _make_deployment

pytest.importorskip("pyarrow")

API = "/api/v1"


@pytest.fixture
def client(tmp_path, monkeypatch) -> Generator[TestClient]:
    db_file = tmp_path / "scale.db"
    monkeypatch.setenv("PYCARET_DATABASE_URL", f"sqlite:///{db_file}")
    monkeypatch.setenv("PYCARET_JWT_SECRET", "test-secret-only-please")
    monkeypatch.setenv("PYCARET_ARTIFACT_DIR", str(tmp_path / "artifacts"))
    monkeypatch.setenv("PYCARET_SCALE_LOCAL_CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.setenv("PYCARET_SCALE_PARTITION_ROWS", "1000")
    monkeypatch.setenv("PYCARET_SCALE_BATCH_PARTITION_ROWS", "1000")
    monkeypatch.setenv("PYCARET_RATE_LIMIT_ENABLED", "false")

    from pycaret_server.config import get_settings

    get_settings.cache_clear()
    from pycaret_server.db import session as sess_mod

    sess_mod.engine = create_engine(
        f"sqlite:///{db_file}", connect_args={"check_same_thread": False}, future=True
    )
    sess_mod.session_factory = sessionmaker(
        bind=sess_mod.engine, autocommit=False, autoflush=False, expire_on_commit=False
    )
    from pycaret_server.app import create_app
    from pycaret_server.db import Base
    from pycaret_server.runs.orchestrator import reset_orchestrator
    from pycaret_server.scale import service
    from pycaret_server.serving import reset_registry

    Base.metadata.create_all(sess_mod.engine)
    reset_orchestrator()
    reset_registry()
    service.reset_for_tests()
    with TestClient(create_app()) as c:
        yield c
    service.reset_for_tests()
    reset_registry()
    reset_orchestrator()


def _upload(client, tok, ws, rows: int = 3500) -> str:
    rng = np.random.default_rng(2)
    df = pd.DataFrame(rng.normal(size=(rows, 3)), columns=FEATURES)
    df["y"] = np.where(rng.random(rows) < 0.1, "yes", "no")
    r = client.post(
        f"{API}/workspaces/{ws}/data-sources/upload",
        headers=_auth(tok),
        files={"file": ("big.csv", df.to_csv(index=False).encode(), "text/csv")},
        data={"name": "big"},
    )
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _wait_ready(client, tok, dataset_id: str) -> dict:
    deadline = time.time() + scaled(60)
    while time.time() < deadline:
        body = client.get(f"{API}/scale-datasets/{dataset_id}", headers=_auth(tok)).json()
        if body["status"] in ("ready", "failed"):
            return body
        time.sleep(0.2)
    raise AssertionError("materialization did not finish")


def _ready_dataset(client, tok, ws) -> tuple[str, str]:
    src = _upload(client, tok, ws)
    r = client.post(f"{API}/data-sources/{src}/scale/materialize", headers=_auth(tok), json={})
    assert r.status_code == 202, r.text
    body = _wait_ready(client, tok, r.json()["id"])
    assert body["status"] == "ready", body
    return src, body["id"]


def test_limits_report_caps_engines_and_backends(client):
    tok, ws = _bootstrap(client)
    r = client.get(f"{API}/workspaces/{ws}/scale/limits", headers=_auth(tok))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["max_rows"] > 0 and body["memory_budget_bytes"] > 0
    assert {e["name"] for e in body["engines"]} >= {"duckdb", "pyarrow", "dask", "ray", "spark"}
    assert [b["name"] for b in body["backends"]] == ["queue", "ray", "dask"]


def test_routes_need_a_login(client):
    assert client.get(f"{API}/data-sources/x/scale").status_code == 401
    assert client.get(f"{API}/scale-datasets/x").status_code == 401
    assert client.post(f"{API}/batch-jobs/x/resume").status_code == 401


def test_unknown_ids_answer_coded_404s(client):
    tok, _ws = _bootstrap(client)
    r = client.get(f"{API}/scale-datasets/nope", headers=_auth(tok))
    assert r.status_code == 404 and r.json()["code"] == "scale_dataset_not_found"
    r = client.get(f"{API}/data-sources/nope/scale", headers=_auth(tok))
    assert r.status_code == 404 and r.json()["code"] == "data_source_not_found"


def test_materialize_then_profile_sample_and_delete(client):
    tok, ws = _bootstrap(client)
    src, ds_id = _ready_dataset(client, tok, ws)
    info = client.get(f"{API}/data-sources/{src}/scale", headers=_auth(tok)).json()
    assert info["active"]["id"] == ds_id and info["active"]["rows"] == 3500
    assert info["active"]["partitions"] >= 3 and info["active"]["memory"]["fits_in_memory"] is True

    prof = client.get(f"{API}/scale-datasets/{ds_id}/profile", headers=_auth(tok)).json()
    assert prof["rows"] == 3500 and prof["cached"] is False
    again = client.get(f"{API}/scale-datasets/{ds_id}/profile", headers=_auth(tok)).json()
    assert again["cached"] is True

    r = client.post(
        f"{API}/scale-datasets/{ds_id}/sample-preview",
        headers=_auth(tok),
        json={"rows": 500, "task": "classification", "target": "y"},
    )
    assert r.status_code == 200, r.text
    assert r.json()["strategy"] == "stratified" and r.json()["sample_rows"] == 500
    bad = client.post(
        f"{API}/scale-datasets/{ds_id}/sample-preview",
        headers=_auth(tok),
        json={"rows": 500, "strategy": "stratified"},
    )
    assert bad.status_code == 422 and bad.json()["code"] == "scale_sample_needs_target"

    assert client.delete(f"{API}/scale-datasets/{ds_id}", headers=_auth(tok)).status_code == 204
    assert client.get(f"{API}/scale-datasets/{ds_id}", headers=_auth(tok)).status_code == 404


def test_materialize_validates_on_cap_and_the_row_cap_fails_loudly(client, monkeypatch):
    tok, ws = _bootstrap(client)
    src = _upload(client, tok, ws, rows=3000)
    r = client.post(
        f"{API}/data-sources/{src}/scale/materialize", headers=_auth(tok), json={"on_cap": "x"}
    )
    assert r.status_code == 422 and r.json()["code"] == "scale_on_cap_invalid"

    monkeypatch.setenv("PYCARET_SCALE_EXTRACT_MAX_ROWS", "1500")
    from pycaret_server.config import get_settings

    get_settings.cache_clear()
    r = client.post(f"{API}/data-sources/{src}/scale/materialize", headers=_auth(tok), json={})
    body = _wait_ready(client, tok, r.json()["id"])
    assert body["status"] == "failed" and body["error"]["code"] == "scale_extract_cap_exceeded"

    r = client.post(
        f"{API}/data-sources/{src}/scale/materialize",
        headers=_auth(tok),
        json={"on_cap": "truncate"},
    )
    body = _wait_ready(client, tok, r.json()["id"])
    assert body["status"] == "ready" and body["rows"] == 1500 and body["truncated"] is True


def test_pushdown_is_refused_for_a_file_source(client):
    tok, ws = _bootstrap(client)
    src = _upload(client, tok, ws, rows=100)
    r = client.post(
        f"{API}/data-sources/{src}/scale/pushdown-preview",
        headers=_auth(tok),
        json={"columns": ["age"]},
    )
    assert r.status_code == 422 and r.json()["code"] == "scale_pushdown_unsupported"


def test_partitioned_batch_scores_every_row_and_can_resume(client):
    tok, ws = _bootstrap(client)
    _src, ds_id = _ready_dataset(client, tok, ws)
    dep = _make_deployment(ws)
    r = client.post(
        f"{API}/deployments/{dep}/batch/partitioned",
        headers=_auth(tok),
        json={"scale_dataset_id": ds_id, "partition_rows": 1000},
    )
    assert r.status_code == 202, r.text
    batch_id = r.json()["id"]
    deadline = time.time() + scaled(90)
    body = {}
    while time.time() < deadline:
        body = client.get(f"{API}/batch-jobs/{batch_id}/partitions", headers=_auth(tok)).json()
        if body["status"] in ("succeeded", "failed"):
            break
        time.sleep(0.3)
    assert body["status"] == "succeeded", body
    assert body["progress"]["partitions"] == 4 and body["progress"]["rows_scored"] == 3500
    assert body["output_dataset_id"]

    done = client.post(f"{API}/batch-jobs/{batch_id}/resume", headers=_auth(tok))
    assert done.status_code == 409 and done.json()["code"] == "scale_batch_already_done"


def test_partitioned_batch_input_is_validated(client):
    tok, ws = _bootstrap(client)
    dep = _make_deployment(ws)
    r = client.post(f"{API}/deployments/{dep}/batch/partitioned", headers=_auth(tok), json={})
    assert r.status_code == 422 and r.json()["code"] == "scale_batch_input_required"
    r = client.post(
        f"{API}/deployments/{dep}/batch/partitioned",
        headers=_auth(tok),
        json={"scale_dataset_id": "nope"},
    )
    assert r.status_code == 404 and r.json()["code"] == "scale_dataset_not_found"
    r = client.get(f"{API}/batch-jobs/nope/partitions", headers=_auth(tok))
    assert r.status_code == 404


def test_evaluation_caps_reach_the_workspace_limits(client, monkeypatch):
    from pycaret_server.config import PlanLimits

    assert PlanLimits().max_scale_rows is None
    tok, ws = _bootstrap(client)
    base = client.get(f"{API}/workspaces/{ws}/scale/limits", headers=_auth(tok)).json()
    assert base["max_rows"] <= 200_000_000 and base["max_batch_rows"] > 0


def test_run_scale_for_a_run_without_a_sample_says_so(client):
    tok, _ws = _bootstrap(client)
    r = client.get(f"{API}/runs/nope/scale", headers=_auth(tok))
    assert r.status_code == 404
