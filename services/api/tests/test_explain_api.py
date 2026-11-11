"""API test: GET /trials/{id}/explain on a real fitted trial (Task 19)."""

from __future__ import annotations

from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker


@pytest.fixture
def client(tmp_path, monkeypatch) -> Generator[TestClient]:
    """Fresh DB + app + orchestrator per test."""
    db_file = tmp_path / "test.db"
    monkeypatch.setenv("PYCARET_DATABASE_URL", f"sqlite:///{db_file}")
    monkeypatch.setenv("PYCARET_JWT_SECRET", "test-secret-only-please")
    monkeypatch.setenv("PYCARET_ARTIFACT_DIR", str(tmp_path / "artifacts"))

    from pycaret_server.config import get_settings

    get_settings.cache_clear()

    from pycaret_server.db import session as sess_mod

    sess_mod.engine = create_engine(
        f"sqlite:///{db_file}",
        connect_args={"check_same_thread": False},
        future=True,
    )
    sess_mod.session_factory = sessionmaker(
        bind=sess_mod.engine,
        autocommit=False,
        autoflush=False,
        expire_on_commit=False,
    )

    from pycaret_server.app import create_app
    from pycaret_server.db import Base
    from pycaret_server.runs.broker import event_broker
    from pycaret_server.runs.orchestrator import reset_orchestrator

    Base.metadata.create_all(sess_mod.engine)
    reset_orchestrator()
    event_broker.clear()

    app = create_app()
    with TestClient(app) as c:
        yield c

    reset_orchestrator()
    event_broker.clear()


# ---------------------------------------------------------------- helpers


def _bootstrap(client: TestClient) -> dict:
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
    return r.json()


def _headers(tok: dict) -> dict:
    return {"Authorization": f"Bearer {tok['access_token']}"}


def _make_classification_experiment(client: TestClient, headers: dict) -> str:
    ws_id = client.get("/api/v1/workspaces", headers=headers).json()[0]["id"]
    p_id = client.post(
        f"/api/v1/workspaces/{ws_id}/projects",
        json={"name": "Iris"},
        headers=headers,
    ).json()["id"]
    r = client.post(
        f"/api/v1/projects/{p_id}/experiments",
        json={
            "name": "baseline",
            "task": "classification",
            "target": "target",
            "setup_params": {"session_id": 42, "fold": 2, "verbose": False},
        },
        headers=headers,
    )
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _create_fitted_trial(
    client: TestClient, headers: dict, model_id: str = "lr"
) -> tuple[str, str]:
    """Submit + wait a 'create' run against iris. Returns (run_id, trial_id)."""
    exp_id = _make_classification_experiment(client, headers)
    r = client.post(
        f"/api/v1/experiments/{exp_id}/runs",
        json={
            "plan": "create",
            "model_id": model_id,
            "sklearn_dataset": "iris",
            "plan_params": {"verbose": False},
        },
        headers=headers,
    )
    assert r.status_code == 202, r.text
    run_id = r.json()["id"]

    r = client.post(f"/api/v1/runs/{run_id}/wait?timeout_s=120", headers=headers)
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "succeeded", body.get("error")

    r = client.get(f"/api/v1/runs/{run_id}/trials", headers=headers)
    assert r.status_code == 200, r.text
    trials = r.json()["items"]
    assert len(trials) == 1, trials
    return run_id, trials[0]["id"]


# ---------------------------------------------------------------- tests


def test_trial_explain_endpoint(client: TestClient) -> None:
    headers = _headers(_bootstrap(client))
    _run_id, trial_id = _create_fitted_trial(client, headers)

    r = client.get(f"/api/v1/trials/{trial_id}/explain", headers=headers)
    assert r.status_code == 200, r.text
    body = r.json()
    assert len(body["importance"]) == 4  # iris has four input columns
    assert {"column", "mean", "std"} <= set(body["importance"][0])
    assert set(body["overfit"]) == {"metric", "train", "holdout", "flagged"}


def test_trial_explain_404_when_missing(client: TestClient) -> None:
    headers = _headers(_bootstrap(client))
    _run_id, trial_id = _create_fitted_trial(client, headers)

    from pycaret_server.db import session as sess_mod
    from pycaret_server.db.models import Trial

    with sess_mod.session_factory() as db:
        t = db.get(Trial, trial_id)
        t.explain = None
        db.commit()
    assert client.get(f"/api/v1/trials/{trial_id}/explain", headers=headers).status_code == 404
    assert client.get("/api/v1/trials/nope/explain", headers=headers).status_code == 404
