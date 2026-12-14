"""Use-case template gallery: registry validity, listing and one-click use."""

from __future__ import annotations

import csv
from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient
from pycaret.api.catalogue import model_containers
from pycaret.core.tasks import TaskType
from pycaret.steps.compiler import simulate_schema
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import sessionmaker

from pycaret_server.use_case_templates import TEMPLATES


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


def test_every_template_points_at_real_data() -> None:
    from pycaret_server.api.sample_data import _datasets_dir, _read_catalog

    catalog = {s.name: s for s in _read_catalog()}
    ids = [t.id for t in TEMPLATES]
    assert len(ids) == len(set(ids)) == 13
    for t in TEMPLATES:
        sample = catalog.get(t.sample_dataset)
        assert sample is not None and sample.available, t.id
        with (_datasets_dir() / f"{t.sample_dataset}.csv").open(encoding="utf-8-sig") as f:
            columns = next(csv.reader(f))
        if t.target is not None:
            assert t.target in columns, t.id
        else:
            assert t.task in ("clustering", "anomaly"), t.id
        task = TaskType(t.task)
        known = model_containers(task)
        assert t.algorithms and all(a in known for a in t.algorithms), t.id
        # The registry's columns are exactly the file's header, in order.
        assert [c.name for c in t.columns] == columns, t.id
        # Steps reference existing columns and compile against the schema.
        simulate_schema(t.steps_list(), columns)
        assert t.version >= 1 and t.title and t.description


def test_list_templates(client: TestClient) -> None:
    headers, _ = _auth(client)
    r = client.get("/api/v1/use-case-templates", headers=headers)
    assert r.status_code == 200
    assert {t["id"] for t in r.json()} == {t.id for t in TEMPLATES}
    assert client.get("/api/v1/use-case-templates").status_code == 401


@pytest.mark.parametrize("template", TEMPLATES, ids=lambda t: t.id)
def test_use_template_creates_project_dataset_pipeline(client: TestClient, template) -> None:
    from pycaret_server.db import Experiment
    from pycaret_server.db import session as sess_mod

    headers, ws = _auth(client)
    r = client.post(
        f"/api/v1/workspaces/{ws}/use-case-templates/{template.id}/use", headers=headers
    )
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["template_version"] == template.version
    spec = client.get(f"/api/v1/pipeline-specs/{body['pipeline_spec_id']}", headers=headers).json()
    assert spec["dataset_id"] == body["dataset_id"]
    with sess_mod.session_factory() as db:
        exp = db.get(Experiment, spec["experiment_id"])
        assert (exp.task, exp.target) == (template.task, template.target)
    assert [s["type"] for s in spec["steps"]] == [s["type"] for s in template.steps]
    assert spec["model_selection"].get("forecast") == template.forecast
    assert [m["id"] for m in spec["model_selection"]["models"]] == list(template.algorithms)
    # Named after the case (the version is a badge, not part of the name) and
    # ranked by the metric the case recommends.
    assert spec["name"] == template.title
    if template.task in ("anomaly", "clustering"):
        assert "sort" not in spec["model_selection"]
    else:
        assert spec["model_selection"]["sort"] == template.metric


def test_unknown_template_404_and_viewer_403(client: TestClient) -> None:
    from pycaret_server.auth import create_access_token, hash_password
    from pycaret_server.db import Project, User, WorkspaceMember
    from pycaret_server.db import session as sess_mod

    headers, ws = _auth(client)
    url = f"/api/v1/workspaces/{ws}/use-case-templates"
    assert client.post(f"{url}/nope/use", headers=headers).status_code == 404

    with sess_mod.session_factory() as db:
        u = User(
            email="viewer@example.com",
            display_name="Viewer",
            password_hash=hash_password("supersecret"),
            is_active=True,
            is_superuser=False,
        )
        db.add(u)
        db.flush()
        db.add(WorkspaceMember(workspace_id=ws, user_id=u.id, role="viewer"))
        db.commit()
        uid = u.id
    vh = {
        "Authorization": f"Bearer {create_access_token(user_id=uid, email='viewer@example.com', is_superuser=False)}"
    }
    assert client.post(f"{url}/churn-prediction/use", headers=vh).status_code == 403
    with sess_mod.session_factory() as db:
        assert db.scalar(select(func.count()).select_from(Project)) == 0


def test_repeat_call_creates_a_second_project(client: TestClient) -> None:
    headers, ws = _auth(client)
    url = f"/api/v1/workspaces/{ws}/use-case-templates/churn-prediction/use"
    a = client.post(url, headers=headers).json()
    b = client.post(url, headers=headers).json()
    assert a["project_id"] != b["project_id"]
    assert a["data_source_id"] == b["data_source_id"]
    assert b["project_name"].endswith("(2)")


def test_non_member_gets_403_even_for_unknown_workspace(client: TestClient) -> None:
    from pycaret_server.auth import create_access_token, hash_password
    from pycaret_server.db import User
    from pycaret_server.db import session as sess_mod

    headers, ws = _auth(client)
    with sess_mod.session_factory() as db:
        u = User(
            email="out@example.com",
            display_name="Out",
            password_hash=hash_password("supersecret"),
            is_active=True,
            is_superuser=False,
        )
        db.add(u)
        db.commit()
        uid = u.id
    oh = {
        "Authorization": f"Bearer {create_access_token(user_id=uid, email='out@example.com', is_superuser=False)}"
    }
    path = "use-case-templates/churn-prediction/use"
    assert client.post(f"/api/v1/workspaces/{ws}/{path}", headers=oh).status_code == 403
    assert client.post(f"/api/v1/workspaces/nope/{path}", headers=oh).status_code == 403
    assert client.post(f"/api/v1/workspaces/nope/{path}", headers=headers).status_code == 404


def test_missing_sample_csv_is_410_without_side_effects(client: TestClient, monkeypatch) -> None:
    from pycaret_server.api import sample_data
    from pycaret_server.db import DataSource, Project
    from pycaret_server.db import session as sess_mod

    headers, ws = _auth(client)
    real = sample_data._read_catalog()
    broken = [s.model_copy(update={"available": False}) for s in real]
    monkeypatch.setattr("pycaret_server.api.use_case_templates._read_catalog", lambda: broken)
    r = client.post(
        f"/api/v1/workspaces/{ws}/use-case-templates/churn-prediction/use", headers=headers
    )
    assert r.status_code == 410
    with sess_mod.session_factory() as db:
        assert db.scalar(select(func.count()).select_from(Project)) == 0
        assert db.scalar(select(func.count()).select_from(DataSource)) == 0
