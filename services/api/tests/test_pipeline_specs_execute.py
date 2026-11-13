from __future__ import annotations

import pytest
from _timeouts import scaled
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker


@pytest.fixture
def client(tmp_path, monkeypatch):
    db_file = tmp_path / "test.db"
    monkeypatch.setenv("PYCARET_DATABASE_URL", f"sqlite:///{db_file}")
    monkeypatch.setenv("PYCARET_JWT_SECRET", "test-secret-only")
    monkeypatch.setenv("PYCARET_ARTIFACT_DIR", str(tmp_path / "artifacts"))
    monkeypatch.setenv("PYCARET_RUNS_BACKEND", "inprocess")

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

    Base.metadata.create_all(sess_mod.engine)
    reset_orchestrator()
    app = create_app()
    with TestClient(app) as c:
        yield c
    reset_orchestrator()


def _bootstrap_and_project(client: TestClient) -> tuple[dict, str]:
    r = client.post(
        "/api/v1/setup/bootstrap",
        json={
            "email": "admin@example.com",
            "password": "supersecret",
            "display_name": "Admin",
            "workspace_name": "Default",
        },
    )
    tokens = r.json()
    headers = {"Authorization": f"Bearer {tokens['access_token']}"}
    ws_id = client.get("/api/v1/workspaces", headers=headers).json()[0]["id"]
    r = client.post(f"/api/v1/workspaces/{ws_id}/projects", json={"name": "P1"}, headers=headers)
    return headers, r.json()["id"]


def test_execute_pipeline_spec_runs_to_completion_with_custom_steps(client: TestClient):
    headers, project_id = _bootstrap_and_project(client)
    r = client.post(
        f"/api/v1/projects/{project_id}/pipeline-specs",
        json={
            "name": "Iris Pipeline",
            "task": "classification",
            "target_column": "target",
            "steps": [
                {
                    "id": "s1",
                    "type": "standard_scaler",
                    "columns": ["sepal length (cm)"],
                    "params": {},
                    "enabled": True,
                }
            ],
            "model_selection": {"mode": "single", "model_id": "lr"},
        },
        headers=headers,
    )
    spec_id = r.json()["id"]

    r2 = client.post(
        f"/api/v1/pipeline-specs/{spec_id}/execute",
        json={"sklearn_dataset": "iris"},
        headers=headers,
    )
    assert r2.status_code == 201, r2.text
    run_id = r2.json()["id"]
    assert r2.json()["pipeline_spec_id"] == spec_id
    assert r2.json()["pipeline_spec_version"] == 1

    from pycaret_server.runs.orchestrator import get_orchestrator

    get_orchestrator().wait_for(run_id, timeout=scaled(30))

    r3 = client.get(f"/api/v1/runs/{run_id}", headers=headers)
    assert r3.json()["status"] == "succeeded", r3.json()


def test_promoting_trial_from_pipeline_spec_run_carries_spec_linkage(client: TestClient):
    """Finding 4: a Pipeline promoted from a trial of a PipelineSpec-
    originated Run must carry the same pipeline_spec_id/version as that
    Run, so a deployed model traces back to its recipe."""
    headers, project_id = _bootstrap_and_project(client)
    r = client.post(
        f"/api/v1/projects/{project_id}/pipeline-specs",
        json={
            "name": "Iris Pipeline",
            "task": "classification",
            "target_column": "target",
            "steps": [],
            "model_selection": {"mode": "single", "model_id": "lr"},
        },
        headers=headers,
    )
    spec_id = r.json()["id"]

    r2 = client.post(
        f"/api/v1/pipeline-specs/{spec_id}/execute",
        json={"sklearn_dataset": "iris"},
        headers=headers,
    )
    assert r2.status_code == 201, r2.text
    run_id = r2.json()["id"]
    spec_version = r2.json()["pipeline_spec_version"]

    from pycaret_server.runs.orchestrator import get_orchestrator

    get_orchestrator().wait_for(run_id, timeout=scaled(30))

    r3 = client.get(f"/api/v1/runs/{run_id}", headers=headers)
    assert r3.json()["status"] == "succeeded", r3.json()

    trials = client.get(f"/api/v1/runs/{run_id}/trials", headers=headers).json()["items"]
    assert trials, "expected at least one trial"
    trial_id = trials[0]["id"]

    r4 = client.post(
        f"/api/v1/runs/{run_id}/trials/{trial_id}/promote",
        json={"name": "iris-lr"},
        headers=headers,
    )
    assert r4.status_code == 201, r4.text
    body = r4.json()
    assert body["pipeline_spec_id"] == spec_id
    assert body["pipeline_spec_version"] == spec_version


def test_promoting_trial_from_classic_run_leaves_spec_linkage_null(client: TestClient):
    """A promotion that didn't originate from a PipelineSpec execution must
    leave both columns None rather than erroring."""
    headers, project_id = _bootstrap_and_project(client)
    r_exp = client.post(
        f"/api/v1/projects/{project_id}/experiments",
        json={
            "name": "classic",
            "task": "classification",
            "target": "target",
            "setup_params": {"session_id": 42, "fold": 2, "verbose": False},
        },
        headers=headers,
    )
    assert r_exp.status_code == 201, r_exp.text
    experiment_id = r_exp.json()["id"]

    r_run = client.post(
        f"/api/v1/experiments/{experiment_id}/runs",
        json={
            "plan": "create",
            "model_id": "lr",
            "sklearn_dataset": "iris",
        },
        headers=headers,
    )
    assert r_run.status_code == 202, r_run.text
    run_id = r_run.json()["id"]

    from pycaret_server.runs.orchestrator import get_orchestrator

    get_orchestrator().wait_for(run_id, timeout=scaled(30))

    r3 = client.get(f"/api/v1/runs/{run_id}", headers=headers)
    assert r3.json()["status"] == "succeeded", r3.json()
    assert r3.json()["pipeline_spec_id"] is None

    trials = client.get(f"/api/v1/runs/{run_id}/trials", headers=headers).json()["items"]
    trial_id = trials[0]["id"]

    r4 = client.post(
        f"/api/v1/runs/{run_id}/trials/{trial_id}/promote",
        json={"name": "iris-lr-classic"},
        headers=headers,
    )
    assert r4.status_code == 201, r4.text
    body = r4.json()
    assert body["pipeline_spec_id"] is None
    assert body["pipeline_spec_version"] is None
