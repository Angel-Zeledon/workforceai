"""Usage counts that back the delete-data-source warning."""

from __future__ import annotations

from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker


@pytest.fixture
def client(tmp_path, monkeypatch) -> Generator[TestClient]:
    """Fresh DB + app per test (same fixture pattern as test_api.py)."""
    db_file = tmp_path / "test.db"
    monkeypatch.setenv("PYCARET_DATABASE_URL", f"sqlite:///{db_file}")
    monkeypatch.setenv("PYCARET_JWT_SECRET", "test-secret-only")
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
        bind=sess_mod.engine, autocommit=False, autoflush=False, expire_on_commit=False
    )

    from pycaret_server.app import create_app
    from pycaret_server.db import Base

    Base.metadata.create_all(sess_mod.engine)

    app = create_app()
    with TestClient(app) as c:
        yield c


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
    assert r.status_code == 201
    return r.json()


def _auth(tok: dict) -> dict:
    return {"Authorization": f"Bearer {tok['access_token']}"}


def _workspace_id(client: TestClient, headers: dict) -> str:
    return client.get("/api/v1/workspaces", headers=headers).json()[0]["id"]


def test_usage_counts_experiments_analyses_and_schedules(client: TestClient) -> None:
    headers = _auth(_bootstrap(client))
    ws_id = _workspace_id(client, headers)
    ds = client.post(
        f"/api/v1/workspaces/{ws_id}/data-sources/upload",
        headers=headers,
        files={
            "file": ("a.csv", bytes([97, 44, 98, 10, 49, 44, 50, 10, 51, 44, 52, 10]), "text/csv")
        },
        data={"name": "tiny"},
    ).json()
    url = f"/api/v1/data-sources/{ds['id']}/usage"
    assert client.get(url, headers=headers).json() == {
        "experiments": 0,
        "analyses": 0,
        "schedules": 0,
    }

    p_id = client.post(
        f"/api/v1/workspaces/{ws_id}/projects", json={"name": "P"}, headers=headers
    ).json()["id"]

    from pycaret_server.db import Analysis, Experiment, ScheduledJob
    from pycaret_server.db import session as sess_mod

    with sess_mod.session_factory() as db:
        user_id = db.execute(text("select id from users")).scalar()
        exp = Experiment(
            project_id=p_id,
            name="e1",
            task="classification",
            data_source_id=ds["id"],
            created_by=user_id,
        )
        other = Experiment(project_id=p_id, name="e2", task="classification", created_by=user_id)
        db.add_all([exp, other])
        db.flush()
        db.add(
            Analysis(
                workspace_id=ws_id,
                project_id=p_id,
                name="a1",
                kind="ttest",
                data_source_id=ds["id"],
                created_by=user_id,
            )
        )
        db.add_all(
            [
                ScheduledJob(
                    workspace_id=ws_id,
                    kind="retrain",
                    target_id=exp.id,
                    schedule={"interval_seconds": 3600},
                ),
                ScheduledJob(
                    workspace_id=ws_id,
                    kind="retrain",
                    target_id=other.id,
                    schedule={"interval_seconds": 3600},
                ),
            ]
        )
        db.commit()

    assert client.get(url, headers=headers).json() == {
        "experiments": 1,
        "analyses": 1,
        "schedules": 1,
    }


def test_usage_unknown_source_is_404(client: TestClient) -> None:
    headers = _auth(_bootstrap(client))
    r = client.get("/api/v1/data-sources/nope/usage", headers=headers)
    assert r.status_code == 404
    assert r.json()["code"] == "data_source_not_found"
