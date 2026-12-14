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


# ───────────────────────────────────────── rollback, races, access


def _row_counts() -> dict[str, int]:
    from pycaret_server.db import Dataset, DataSource, Experiment, PipelineSpec, Project
    from pycaret_server.db import session as sess_mod

    with sess_mod.session_factory() as db:
        return {
            m.__name__: db.scalar(select(func.count()).select_from(m))
            for m in (DataSource, Dataset, Project, Experiment, PipelineSpec)
        }


def _outsider_headers(client: TestClient) -> dict:
    from pycaret_server.auth.passwords import hash_password
    from pycaret_server.db import User, get_session

    s = get_session()
    try:
        s.add(
            User(
                email="outsider@example.com",
                display_name="Outsider",
                password_hash=hash_password("outsiderpassword"),
                is_active=True,
            )
        )
        s.commit()
    finally:
        s.close()
    tok = client.post(
        "/api/v1/auth/login",
        json={"email": "outsider@example.com", "password": "outsiderpassword"},
    ).json()
    return {"Authorization": f"Bearer {tok['access_token']}"}


def test_quickstart_created_rows_and_steps(client: TestClient, bundled) -> None:
    from pycaret_server.db import Dataset, Experiment, PipelineSpec
    from pycaret_server.db import session as sess_mod

    headers, ws = _auth(client)
    body = client.post(
        f"/api/v1/workspaces/{ws}/quickstart/sample",
        json={"sample_name": "tiny"},
        headers=headers,
    ).json()
    assert body["project_name"] == "Sample - tiny"
    with sess_mod.session_factory() as db:
        spec = db.get(PipelineSpec, body["pipeline_spec_id"])
        assert spec.steps_json == []
        assert spec.model_selection_json == {"mode": "single", "model_id": "lr"}
        exp = db.get(Experiment, spec.experiment_id)
        assert (exp.task, exp.target) == ("classification", "b")
        ds = db.get(Dataset, body["dataset_id"])
        assert ds.row_count == 3
        assert [c["name"] for c in ds.schema_json["columns"]] == ["a", "b"]


def test_quickstart_mid_transaction_failure_leaves_nothing(
    client: TestClient, bundled, monkeypatch
) -> None:
    from pycaret_server.api import sample_data

    class _Boom:
        @staticmethod
        def uuid4():
            raise RuntimeError("boom")

    monkeypatch.setattr(sample_data, "uuid", _Boom)
    headers, ws = _auth(client)
    with pytest.raises(RuntimeError):
        client.post(
            f"/api/v1/workspaces/{ws}/quickstart/sample",
            json={"sample_name": "tiny"},
            headers=headers,
        )
    assert _row_counts() == {
        "DataSource": 0,
        "Dataset": 0,
        "Project": 0,
        "Experiment": 0,
        "PipelineSpec": 0,
    }


def test_quickstart_retries_once_on_name_race(client: TestClient, bundled, monkeypatch) -> None:
    from pycaret_server.api import sample_data

    headers, ws = _auth(client)
    url = f"/api/v1/workspaces/{ws}/quickstart/sample"
    assert client.post(url, json={"sample_name": "tiny"}, headers=headers).status_code == 201

    real = sample_data._unique_project_name
    calls = {"n": 0}

    def racy(db, workspace_id, base):
        calls["n"] += 1
        # First call "loses the race": hands back the already-taken name.
        return base if calls["n"] == 1 else real(db, workspace_id, base)

    monkeypatch.setattr(sample_data, "_unique_project_name", racy)
    r = client.post(url, json={"sample_name": "tiny"}, headers=headers)
    assert r.status_code == 201, r.text
    assert r.json()["project_name"] == "Sample - tiny (2)"
    assert calls["n"] == 2


def test_quickstart_name_race_gives_409_after_one_retry(
    client: TestClient, bundled, monkeypatch
) -> None:
    from pycaret_server.api import sample_data

    headers, ws = _auth(client)
    url = f"/api/v1/workspaces/{ws}/quickstart/sample"
    client.post(url, json={"sample_name": "tiny"}, headers=headers)
    before = _row_counts()
    monkeypatch.setattr(sample_data, "_unique_project_name", lambda db, w, base: base)
    r = client.post(url, json={"sample_name": "tiny"}, headers=headers)
    assert r.status_code == 409
    assert "try again" in r.json()["detail"]
    assert _row_counts() == before


def test_quickstart_non_member_403_and_unknown_workspace_404(client: TestClient, bundled) -> None:
    headers, ws = _auth(client)
    other = _outsider_headers(client)
    url = f"/api/v1/workspaces/{ws}/quickstart/sample"
    assert client.post(url, json={"sample_name": "tiny"}, headers=other).status_code == 403
    r = client.post(
        "/api/v1/workspaces/nope/quickstart/sample",
        json={"sample_name": "tiny"},
        headers=headers,
    )
    assert r.status_code == 404


def test_quickstart_unreadable_csv_header_fails_clearly(
    client: TestClient, bundled, monkeypatch
) -> None:
    from pycaret_server.api import sample_data

    real_open = Path.open

    def flaky(self, *a, **k):
        if self.name == "tiny.csv" and "r" in (a[0] if a else k.get("mode", "r")) and not a[1:]:
            raise OSError("disk gone")
        return real_open(self, *a, **k)

    headers, ws = _auth(client)
    monkeypatch.setattr(sample_data.Path, "open", flaky)
    r = client.post(
        f"/api/v1/workspaces/{ws}/quickstart/sample",
        json={"sample_name": "tiny"},
        headers=headers,
    )
    assert r.status_code == 500
    assert "tiny" in r.json()["detail"]


# ───────────────────────────────────────── onboarding


def test_onboarding_counts_and_succeeded_run(client: TestClient, bundled) -> None:
    from pycaret_server.db import PipelineSpec, Run
    from pycaret_server.db import session as sess_mod

    headers, ws = _auth(client)
    url = f"/api/v1/workspaces/{ws}/onboarding"
    assert client.get(url, headers=headers).json() == {
        "datasets": 0,
        "pipelines": 0,
        "runs": 0,
        "succeeded_run_id": None,
        "first_project_id": None,
        "first_pipeline_spec_id": None,
    }
    body = client.post(
        f"/api/v1/workspaces/{ws}/quickstart/sample",
        json={"sample_name": "tiny"},
        headers=headers,
    ).json()
    assert client.get(url, headers=headers).json() == {
        "datasets": 1,
        "pipelines": 1,
        "runs": 0,
        "succeeded_run_id": None,
        "first_project_id": body["project_id"],
        "first_pipeline_spec_id": body["pipeline_spec_id"],
    }
    with sess_mod.session_factory() as db:
        spec = db.get(PipelineSpec, body["pipeline_spec_id"])
        uid = spec.created_by
        db.add(Run(experiment_id=spec.experiment_id, status="running", created_by=uid))
        ok = Run(experiment_id=spec.experiment_id, status="succeeded", created_by=uid)
        db.add(ok)
        db.commit()
        ok_id = ok.id
    out = client.get(url, headers=headers).json()
    assert out["runs"] == 2
    assert out["succeeded_run_id"] == ok_id


def test_onboarding_datasets_counts_all_data_source_kinds(client: TestClient, bundled) -> None:
    from pycaret_server.db import DataSource
    from pycaret_server.db import session as sess_mod

    headers, ws = _auth(client)
    url = f"/api/v1/workspaces/{ws}/onboarding"
    with sess_mod.session_factory() as db:
        uid = client.get("/api/v1/auth/me", headers=headers).json()["id"]
        for name, kind in [
            ("a", "csv_upload"),
            ("b", "excel_upload"),
            ("c", "parquet_upload"),
            ("d", "postgres"),
        ]:
            db.add(DataSource(workspace_id=ws, name=name, kind=kind, config={}, created_by=uid))
        db.commit()
    assert client.get(url, headers=headers).json()["datasets"] == 4
    listed = client.get(f"/api/v1/workspaces/{ws}/data-sources", headers=headers).json()
    assert len(listed) == 4


def test_onboarding_non_member_403(client: TestClient, bundled) -> None:
    _headers, ws = _auth(client)
    other = _outsider_headers(client)
    assert client.get(f"/api/v1/workspaces/{ws}/onboarding", headers=other).status_code == 403
    assert client.get("/api/v1/workspaces/nope/onboarding", headers=_headers).status_code == 404
