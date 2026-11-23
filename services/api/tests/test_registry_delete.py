"""DELETE /registered-models/{id}: guards for production versions and deployments."""

from __future__ import annotations

from collections.abc import Generator

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker


@pytest.fixture
def client(tmp_path, monkeypatch) -> Generator[TestClient]:
    db_file = tmp_path / "test.db"
    monkeypatch.setenv("PYCARET_DATABASE_URL", f"sqlite:///{db_file}")
    monkeypatch.setenv("PYCARET_JWT_SECRET", "test-secret-only-please")
    monkeypatch.setenv("PYCARET_ARTIFACT_DIR", str(tmp_path / "artifacts"))
    monkeypatch.setenv("PYCARET_SECRETS_KEY", Fernet.generate_key().decode())

    from pycaret_server.config import get_settings

    get_settings.cache_clear()

    from pycaret_server.crypto import reset_for_tests

    reset_for_tests()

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
    with TestClient(create_app()) as c:
        yield c
    reset_for_tests()


def _setup(client: TestClient) -> tuple[dict, str, str, str]:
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
    headers = {"Authorization": f"Bearer {tok['access_token']}"}
    ws_id = client.get("/api/v1/workspaces", headers=headers).json()[0]["id"]
    m = client.post(
        f"/api/v1/workspaces/{ws_id}/registered-models", json={"name": "churn"}, headers=headers
    )
    assert m.status_code in (200, 201), m.text
    me = client.get("/api/v1/auth/me", headers=headers).json()
    return headers, ws_id, m.json()["id"], me["id"]


def test_delete_model_ok(client: TestClient) -> None:
    headers, _ws, model_id, _uid = _setup(client)
    assert (
        client.delete(f"/api/v1/registered-models/{model_id}", headers=headers).status_code == 204
    )
    assert client.get(f"/api/v1/registered-models/{model_id}", headers=headers).status_code == 404


def test_delete_model_409_when_deployed(client: TestClient) -> None:
    from pycaret_server.db import Deployment
    from pycaret_server.db import session as sess_mod

    headers, ws_id, model_id, user_id = _setup(client)
    with sess_mod.session_factory() as db:
        db.add(
            Deployment(
                workspace_id=ws_id,
                registered_model_id=model_id,
                endpoint_slug="churn-live",
                created_by=user_id,
            )
        )
        db.commit()
    r = client.delete(f"/api/v1/registered-models/{model_id}", headers=headers)
    assert r.status_code == 409, r.text
    body = r.json()
    assert body["code"] == "registered_model_has_deployments"
    assert body["params"] == {"count": 1}


def test_list_and_get_expose_current_version_number(client: TestClient) -> None:
    from pycaret_server.db import RegisteredModel, RegisteredModelVersion
    from pycaret_server.db import session as sess_mod

    headers, ws_id, model_id, user_id = _setup(client)
    with sess_mod.session_factory() as db:
        v = RegisteredModelVersion(
            registered_model_id=model_id,
            version=3,
            stored_path="x",
            sha256="0" * 64,
            size_bytes=1,
            status="staging",
        )
        db.add(v)
        db.flush()
        db.get(RegisteredModel, model_id).current_version_id = v.id
        db.commit()
    listed = client.get(f"/api/v1/workspaces/{ws_id}/registered-models", headers=headers).json()
    assert listed[0]["current_version"] == 3
    got = client.get(f"/api/v1/registered-models/{model_id}", headers=headers).json()
    assert got["current_version"] == 3
