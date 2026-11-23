"""A careless promote / register name is rejected with a coded 400, never a 500."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from pycaret_server.errors import ApiError
from pycaret_server.model_names import MAX_MODEL_NAME, clean_model_name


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
    with TestClient(create_app()) as c:
        yield c
    reset_orchestrator()


def test_clean_model_name_trims_and_limits():
    assert clean_model_name("  churn model ") == "churn model"
    for bad in (None, "", "   ", 5, ["x"]):
        with pytest.raises(ApiError) as e:
            clean_model_name(bad)
        assert e.value.code == "name_is_required"
    with pytest.raises(ApiError) as e:
        clean_model_name("x" * (MAX_MODEL_NAME + 1))
    assert e.value.code == "model_name_too_long"
    assert e.value.params == {"max": MAX_MODEL_NAME}
    assert clean_model_name("x" * MAX_MODEL_NAME) == "x" * MAX_MODEL_NAME


def test_registry_create_rejects_blank_and_long_names(client):
    r = client.post(
        "/api/v1/setup/bootstrap",
        json={
            "email": "admin@example.com",
            "password": "supersecret",
            "display_name": "Admin",
            "workspace_name": "Default",
        },
    )
    headers = {"Authorization": f"Bearer {r.json()['access_token']}"}
    ws = client.get("/api/v1/workspaces", headers=headers).json()[0]["id"]
    url = f"/api/v1/workspaces/{ws}/registered-models"
    for name, code in (("   ", "name_is_required"), ("x" * 200, "model_name_too_long")):
        r = client.post(url, json={"name": name}, headers=headers)
        assert r.status_code == 400, r.text
        assert code in r.text
    ok = client.post(url, json={"name": "  Churn  "}, headers=headers)
    assert ok.status_code == 201 and ok.json()["name"] == "Churn"
