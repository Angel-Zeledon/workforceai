from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker


@pytest.fixture
def client(tmp_path, monkeypatch):
    db_file = tmp_path / "test.db"
    monkeypatch.setenv("PYCARET_DATABASE_URL", f"sqlite:///{db_file}")
    monkeypatch.setenv("PYCARET_JWT_SECRET", "test-secret-only")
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

    from pycaret_server.app import create_app
    from pycaret_server.db import Base

    Base.metadata.create_all(sess_mod.engine)
    app = create_app()
    with TestClient(app) as c:
        yield c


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
    r = client.post(
        f"/api/v1/workspaces/{ws_id}/projects", json={"name": "P1"}, headers=headers
    )
    project_id = r.json()["id"]
    return headers, project_id


def test_create_pipeline_spec_creates_backing_experiment(client: TestClient):
    headers, project_id = _bootstrap_and_project(client)
    r = client.post(
        f"/api/v1/projects/{project_id}/pipeline-specs",
        json={
            "name": "My Pipeline",
            "task": "classification",
            "target_column": "y",
            "steps": [],
            "model_selection": {"mode": "single", "model_id": "lr"},
        },
        headers=headers,
    )
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["version"] == 1
    assert body["name"] == "My Pipeline"
    assert body["experiment_id"]


def test_patch_pipeline_spec_creates_new_version(client: TestClient):
    headers, project_id = _bootstrap_and_project(client)
    r = client.post(
        f"/api/v1/projects/{project_id}/pipeline-specs",
        json={
            "name": "P",
            "task": "classification",
            "target_column": "y",
            "steps": [],
            "model_selection": {"mode": "single", "model_id": "lr"},
        },
        headers=headers,
    )
    spec_id = r.json()["id"]
    family_id = r.json()["family_id"]

    r2 = client.patch(
        f"/api/v1/pipeline-specs/{spec_id}",
        json={"steps": [{"id": "s1", "type": "drop_columns", "columns": ["id"], "params": {}, "enabled": True}]},
        headers=headers,
    )
    assert r2.status_code == 201, r2.text
    assert r2.json()["version"] == 2
    assert r2.json()["family_id"] == family_id
    assert r2.json()["id"] != spec_id

    versions = client.get(
        f"/api/v1/pipeline-specs/family/{family_id}/versions", headers=headers
    ).json()
    assert [v["version"] for v in versions] == [1, 2]


def test_validate_rejects_unknown_column(client: TestClient):
    headers, project_id = _bootstrap_and_project(client)
    r = client.post(
        f"/api/v1/projects/{project_id}/pipeline-specs",
        json={
            "name": "P",
            "task": "classification",
            "target_column": "y",
            "steps": [
                {
                    "id": "s1",
                    "type": "standard_scaler",
                    "columns": ["nope"],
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
        f"/api/v1/pipeline-specs/{spec_id}/validate",
        json={"available_columns": ["x", "y"]},
        headers=headers,
    )
    assert r2.status_code == 200
    body = r2.json()
    assert body["valid"] is False
    assert body["errors"][0]["step_id"] == "s1"
