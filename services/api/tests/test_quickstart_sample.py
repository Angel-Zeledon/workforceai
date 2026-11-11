"""One-click sample quickstart: project + data source + dataset + pipeline."""

from __future__ import annotations

from collections.abc import Generator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import sessionmaker


@pytest.fixture
def client(tmp_path, monkeypatch) -> Generator[TestClient]:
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
    with TestClient(create_app()) as c:
        yield c


@pytest.fixture
def bundled(tmp_path, monkeypatch) -> Generator[Path]:
    from pycaret_server.api import sample_data

    root = tmp_path / "datasets"
    root.mkdir()
    (root / "index.csv").write_text(
        "Dataset,Data Types,Default Task,Target Variable 1,Target Variable 2,"
        "# Instances,# Attributes,Missing Values\n"
        "tiny,Multivariate,Classification (Binary),b,None,3,2,N\n"
        "clus,Multivariate,Clustering,None,None,3,2,N\n",
        encoding="utf-8",
    )
    (root / "tiny.csv").write_bytes(b"a,b\n1,x\n2,y\n3,z\n")
    (root / "clus.csv").write_bytes(b"a,b\n1,x\n2,y\n3,z\n")
    monkeypatch.setenv("PYCARET_SAMPLE_DATASETS_DIR", str(root))
    sample_data._read_catalog.cache_clear()
    yield root
    sample_data._read_catalog.cache_clear()


def _auth(client: TestClient) -> tuple[dict, str]:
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
    ws_id = client.get("/api/v1/workspaces", headers=headers).json()[0]["id"]
    return headers, ws_id


def test_quickstart_creates_everything(client: TestClient, bundled) -> None:
    headers, ws = _auth(client)
    r = client.post(
        f"/api/v1/workspaces/{ws}/quickstart/sample",
        json={"sample_name": "tiny"},
        headers=headers,
    )
    assert r.status_code == 201, r.text
    body = r.json()
    spec = client.get(f"/api/v1/pipeline-specs/{body['pipeline_spec_id']}", headers=headers).json()
    assert spec["data_source_id"] == body["data_source_id"]
    assert spec["dataset_id"] == body["dataset_id"]
    projects = client.get(f"/api/v1/workspaces/{ws}/projects", headers=headers).json()
    assert [p["id"] for p in projects] == [body["project_id"]]


def test_quickstart_twice_reuses_data_source_and_renames_project(
    client: TestClient, bundled
) -> None:
    headers, ws = _auth(client)
    url = f"/api/v1/workspaces/{ws}/quickstart/sample"
    a = client.post(url, json={"sample_name": "tiny"}, headers=headers).json()
    b = client.post(url, json={"sample_name": "tiny"}, headers=headers).json()
    assert a["data_source_id"] == b["data_source_id"]
    assert a["project_name"] != b["project_name"]


def test_quickstart_rejects_unsupervised_sample_without_side_effects(
    client: TestClient, bundled
) -> None:
    from pycaret_server.db import DataSource, Project
    from pycaret_server.db import session as sess_mod

    headers, ws = _auth(client)
    r = client.post(
        f"/api/v1/workspaces/{ws}/quickstart/sample",
        json={"sample_name": "clus"},
        headers=headers,
    )
    assert r.status_code == 400
    with sess_mod.session_factory() as db:
        assert db.scalar(select(func.count()).select_from(DataSource)) == 0
        assert db.scalar(select(func.count()).select_from(Project)) == 0


def test_quickstart_unknown_sample_404(client: TestClient, bundled) -> None:
    headers, ws = _auth(client)
    r = client.post(
        f"/api/v1/workspaces/{ws}/quickstart/sample",
        json={"sample_name": "nope"},
        headers=headers,
    )
    assert r.status_code == 404
