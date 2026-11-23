"""``POST /pipeline-specs/{id}/preview-step``: the step editor's before/after sample."""

from __future__ import annotations

from io import BytesIO

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

CSV = b"amount,city,y\n1.0,paris,0\n2.0,berlin,1\n,paris,0\n4.0,rome,1\n"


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


def _setup(client: TestClient, *, with_dataset: bool = True) -> tuple[dict, str]:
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
    project_id = client.post(
        f"/api/v1/workspaces/{ws_id}/projects", json={"name": "P1"}, headers=headers
    ).json()["id"]
    dataset_id = None
    if with_dataset:
        r = client.post(
            f"/api/v1/workspaces/{ws_id}/data-sources/upload",
            files={"file": ("pipeline.csv", BytesIO(CSV), "text/csv")},
            data={"name": "pipeline.csv"},
            headers=headers,
        )
        assert r.status_code in (200, 201), r.text
        r = client.post(f"/api/v1/data-sources/{r.json()['id']}/refresh", headers=headers)
        assert r.status_code == 201, r.text
        dataset_id = r.json()["id"]
    r = client.post(
        f"/api/v1/projects/{project_id}/pipeline-specs",
        json={
            "name": "P",
            "task": "classification",
            "target_column": "y",
            "dataset_id": dataset_id,
            "steps": [],
            "model_selection": {"mode": "single", "model_id": "lr"},
        },
        headers=headers,
    )
    assert r.status_code == 201, r.text
    return headers, r.json()["id"]


def _step(step_id: str, type_: str, columns: list[str], **params) -> dict:
    return {"id": step_id, "type": type_, "columns": columns, "params": params, "enabled": True}


def test_preview_imputation_fills_missing_values(client: TestClient):
    headers, spec_id = _setup(client)
    r = client.post(
        f"/api/v1/pipeline-specs/{spec_id}/preview-step",
        json={
            "steps": [_step("s1", "imputation", ["amount"], strategy="mean")],
            "step_id": "s1",
            "rows": 4,
        },
        headers=headers,
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "ok"
    assert body["before"]["columns"] == ["amount"]
    assert [row[0] for row in body["before"]["rows"]] == [1.0, 2.0, None, 4.0]
    after = [row[0] for row in body["after"]["rows"]]
    assert after[2] == pytest.approx(7.0 / 3.0)
    # The target column never reaches the steps.
    assert "y" not in body["input_columns"]
    assert body["added_columns"] == []
    assert body["sample_rows"] == 4


def test_preview_one_hot_reports_new_columns(client: TestClient):
    headers, spec_id = _setup(client)
    r = client.post(
        f"/api/v1/pipeline-specs/{spec_id}/preview-step",
        json={"steps": [_step("s1", "one_hot_encoding", ["city"])], "step_id": "s1"},
        headers=headers,
    )
    body = r.json()
    assert body["status"] == "ok", body
    assert "city" in body["removed_columns"]
    assert len(body["added_columns"]) >= 2
    assert body["after"]["columns"] == body["added_columns"][: len(body["after"]["columns"])]


def test_preview_applies_earlier_steps_first(client: TestClient):
    headers, spec_id = _setup(client)
    steps = [
        _step("s1", "drop_columns", ["city"]),
        _step("s2", "standard_scaler", ["amount"]),
    ]
    r = client.post(
        f"/api/v1/pipeline-specs/{spec_id}/preview-step",
        json={"steps": steps, "step_id": "s2"},
        headers=headers,
    )
    body = r.json()
    assert body["status"] == "ok", body
    assert "city" not in body["input_columns"]
    assert body["before"]["columns"] == ["amount"]


def test_preview_flags_dtype_mismatch_as_invalid(client: TestClient):
    headers, spec_id = _setup(client)
    r = client.post(
        f"/api/v1/pipeline-specs/{spec_id}/preview-step",
        json={
            "steps": [_step("s1", "standard_scaler", ["city"])],
            "step_id": "s1",
            "available_columns": {"amount": "numeric", "city": "categorical"},
        },
        headers=headers,
    )
    body = r.json()
    assert body["status"] == "invalid"
    assert body["error"]["step_id"] == "s1"
    assert "categorical" in body["error"]["message"]


def test_preview_flags_consumed_column_as_invalid(client: TestClient):
    headers, spec_id = _setup(client)
    steps = [
        _step("s1", "drop_columns", ["city"]),
        _step("s2", "one_hot_encoding", ["city"]),
    ]
    r = client.post(
        f"/api/v1/pipeline-specs/{spec_id}/preview-step",
        json={"steps": steps, "step_id": "s2"},
        headers=headers,
    )
    body = r.json()
    assert body["status"] == "invalid"
    assert body["error"]["step_id"] == "s2"


def test_preview_does_not_save_anything(client: TestClient):
    headers, spec_id = _setup(client)
    client.post(
        f"/api/v1/pipeline-specs/{spec_id}/preview-step",
        json={"steps": [_step("s1", "standard_scaler", ["amount"])], "step_id": "s1"},
        headers=headers,
    )
    spec = client.get(f"/api/v1/pipeline-specs/{spec_id}", headers=headers).json()
    assert spec["steps"] == []
    assert spec["version"] == 1


def test_preview_unknown_step_id_is_422(client: TestClient):
    headers, spec_id = _setup(client)
    r = client.post(
        f"/api/v1/pipeline-specs/{spec_id}/preview-step",
        json={"steps": [_step("s1", "standard_scaler", ["amount"])], "step_id": "nope"},
        headers=headers,
    )
    assert r.status_code == 422


def test_preview_without_data_is_unavailable(client: TestClient):
    headers, spec_id = _setup(client, with_dataset=False)
    r = client.post(
        f"/api/v1/pipeline-specs/{spec_id}/preview-step",
        json={"steps": [_step("s1", "standard_scaler", ["amount"])], "step_id": "s1"},
        headers=headers,
    )
    assert r.status_code == 200
    assert r.json()["status"] == "unavailable"


def test_preview_requires_auth(client: TestClient):
    _headers, spec_id = _setup(client)
    r = client.post(
        f"/api/v1/pipeline-specs/{spec_id}/preview-step",
        json={"steps": [_step("s1", "standard_scaler", ["amount"])], "step_id": "s1"},
    )
    assert r.status_code == 401


def test_preview_shows_only_this_steps_effect(client: TestClient):
    """Text categories stay readable: automatic encoding is not part of the preview."""
    headers, spec_id = _setup(client)
    r = client.post(
        f"/api/v1/pipeline-specs/{spec_id}/preview-step",
        json={"steps": [_step("s1", "one_hot_encoding", ["city"])], "step_id": "s1", "rows": 4},
        headers=headers,
    )
    body = r.json()
    assert body["status"] == "ok", body
    values = [row[body["before"]["columns"].index("city")] for row in body["before"]["rows"]]
    assert all(v is None or isinstance(v, str) for v in values), values
