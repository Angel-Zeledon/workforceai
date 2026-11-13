from __future__ import annotations

from io import BytesIO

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
    headers, _ws_id, project_id = _bootstrap_workspace_and_project(client)
    return headers, project_id


def _bootstrap_workspace_and_project(client: TestClient) -> tuple[dict, str, str]:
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
    project_id = r.json()["id"]
    return headers, ws_id, project_id


def _upload_csv_and_snapshot(client: TestClient, headers: dict, ws_id: str) -> tuple[str, str]:
    """Create a real ``DataSource`` + ``Dataset`` pair, returning both ids.

    ``PipelineSpec.dataset_id`` is a FK to ``datasets``; the ``DataSource``
    it belongs to is ``Dataset.data_source_id``. Building both here is the
    only way to exercise the real resolution the API now does server-side.
    """
    csv = b"amount,city,y\n1.0,paris,0\n2.0,berlin,1\n3.0,paris,0\n"
    r = client.post(
        f"/api/v1/workspaces/{ws_id}/data-sources/upload",
        files={"file": ("pipeline.csv", BytesIO(csv), "text/csv")},
        data={"name": "pipeline.csv"},
        headers=headers,
    )
    assert r.status_code in (200, 201), r.text
    data_source_id = r.json()["id"]

    r = client.post(f"/api/v1/data-sources/{data_source_id}/refresh", headers=headers)
    assert r.status_code == 201, r.text
    dataset = r.json()
    assert dataset["data_source_id"] == data_source_id
    return data_source_id, dataset["id"]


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


def test_list_pipeline_specs_filters_by_dataset_id(client: TestClient):
    """Finding 3: GET .../pipeline-specs must be filterable by dataset_id."""
    headers, project_id = _bootstrap_and_project(client)
    r1 = client.post(
        f"/api/v1/projects/{project_id}/pipeline-specs",
        json={
            "name": "A",
            "task": "classification",
            "target_column": "y",
            "dataset_id": "ds-1",
            "steps": [],
            "model_selection": {"mode": "single", "model_id": "lr"},
        },
        headers=headers,
    )
    assert r1.status_code == 201, r1.text
    r2 = client.post(
        f"/api/v1/projects/{project_id}/pipeline-specs",
        json={
            "name": "B",
            "task": "classification",
            "target_column": "y",
            "dataset_id": "ds-2",
            "steps": [],
            "model_selection": {"mode": "single", "model_id": "lr"},
        },
        headers=headers,
    )
    assert r2.status_code == 201, r2.text

    all_specs = client.get(f"/api/v1/projects/{project_id}/pipeline-specs", headers=headers).json()
    assert {s["name"] for s in all_specs} == {"A", "B"}

    filtered = client.get(
        f"/api/v1/projects/{project_id}/pipeline-specs?dataset_id=ds-1",
        headers=headers,
    ).json()
    assert len(filtered) == 1
    assert filtered[0]["name"] == "A"
    assert filtered[0]["dataset_id"] == "ds-1"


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
        json={
            "steps": [
                {
                    "id": "s1",
                    "type": "drop_columns",
                    "columns": ["id"],
                    "params": {},
                    "enabled": True,
                }
            ]
        },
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
        json={"available_columns": {"x": "numeric", "y": "numeric"}},
        headers=headers,
    )
    assert r2.status_code == 200
    body = r2.json()
    assert body["valid"] is False
    assert body["errors"][0]["step_id"] == "s1"


def test_validate_rejects_dtype_mismatch(client: TestClient):
    """Finding 2: /validate must flag a step whose applicable_dtypes don't
    match the actual dtype of the column(s) it targets — e.g. standard_scaler
    (applicable_dtypes=["numeric"]) pointed at a categorical column."""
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
                    "columns": ["city"],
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
        json={"available_columns": {"city": "categorical", "y": "numeric"}},
        headers=headers,
    )
    assert r2.status_code == 200
    body = r2.json()
    assert body["valid"] is False
    assert body["errors"][0]["step_id"] == "s1"


def test_validate_accepts_matching_dtype(client: TestClient):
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
                    "columns": ["amount"],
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
        json={"available_columns": {"amount": "numeric", "y": "numeric"}},
        headers=headers,
    )
    assert r2.status_code == 200
    assert r2.json()["valid"] is True


def test_create_pipeline_spec_rejects_time_series_task(client: TestClient):
    """Finding 1: TimeSeriesExperiment doesn't support custom_preprocessing,
    so Pipeline Studio must reject time_series specs at creation time with a
    clean 400 rather than letting a run crash on a raw TypeError."""
    headers, project_id = _bootstrap_and_project(client)
    r = client.post(
        f"/api/v1/projects/{project_id}/pipeline-specs",
        json={
            "name": "TS Pipeline",
            "task": "time_series",
            "target_column": "y",
            "steps": [],
            "model_selection": {"mode": "single", "model_id": "arima"},
        },
        headers=headers,
    )
    assert r.status_code == 400
    assert "time_series" in r.json()["detail"]


def test_pipeline_spec_response_exposes_data_source_id(client: TestClient):
    """``dataset_id`` alone forced the web client to scan every DataSource in
    the workspace to find the owning one. ``Dataset.data_source_id`` already
    holds the answer, so every route returning a ``PipelineSpecResponse``
    resolves it server-side."""
    headers, ws_id, project_id = _bootstrap_workspace_and_project(client)
    data_source_id, dataset_id = _upload_csv_and_snapshot(client, headers, ws_id)

    created = client.post(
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
    assert created.status_code == 201, created.text
    assert created.json()["dataset_id"] == dataset_id
    assert created.json()["data_source_id"] == data_source_id
    spec_id = created.json()["id"]
    family_id = created.json()["family_id"]

    # GET /pipeline-specs/{id}
    got = client.get(f"/api/v1/pipeline-specs/{spec_id}", headers=headers)
    assert got.status_code == 200, got.text
    assert got.json()["data_source_id"] == data_source_id

    # GET /projects/{id}/pipeline-specs
    listed = client.get(f"/api/v1/projects/{project_id}/pipeline-specs", headers=headers)
    assert listed.status_code == 200, listed.text
    assert [s["data_source_id"] for s in listed.json()] == [data_source_id]

    # PATCH /pipeline-specs/{id} — the new version inherits the dataset.
    patched = client.patch(
        f"/api/v1/pipeline-specs/{spec_id}",
        json={"name": "P2"},
        headers=headers,
    )
    assert patched.status_code == 201, patched.text
    assert patched.json()["version"] == 2
    assert patched.json()["data_source_id"] == data_source_id

    # GET /pipeline-specs/family/{id}/versions
    versions = client.get(f"/api/v1/pipeline-specs/family/{family_id}/versions", headers=headers)
    assert versions.status_code == 200, versions.text
    assert [v["data_source_id"] for v in versions.json()] == [data_source_id, data_source_id]


def test_data_source_id_is_null_without_a_resolvable_dataset(client: TestClient):
    """No ``dataset_id`` at all, or one whose ``Dataset`` row is gone, must
    serialise as ``data_source_id: null`` rather than blowing up."""
    headers, project_id = _bootstrap_and_project(client)

    no_dataset = client.post(
        f"/api/v1/projects/{project_id}/pipeline-specs",
        json={
            "name": "no-dataset",
            "task": "classification",
            "target_column": "y",
            "steps": [],
            "model_selection": {"mode": "single", "model_id": "lr"},
        },
        headers=headers,
    )
    assert no_dataset.status_code == 201, no_dataset.text
    assert no_dataset.json()["dataset_id"] is None
    assert no_dataset.json()["data_source_id"] is None

    dangling = client.post(
        f"/api/v1/projects/{project_id}/pipeline-specs",
        json={
            "name": "dangling-dataset",
            "task": "classification",
            "target_column": "y",
            "dataset_id": "does-not-exist",
            "steps": [],
            "model_selection": {"mode": "single", "model_id": "lr"},
        },
        headers=headers,
    )
    assert dangling.status_code == 201, dangling.text
    assert dangling.json()["dataset_id"] == "does-not-exist"
    assert dangling.json()["data_source_id"] is None

    listed = client.get(f"/api/v1/projects/{project_id}/pipeline-specs", headers=headers)
    assert listed.status_code == 200, listed.text
    assert {s["data_source_id"] for s in listed.json()} == {None}


# ------------------------------------------------- Task 33: text step rename


def _create_text_spec(client: TestClient, headers: dict, project_id: str, step_type: str) -> dict:
    r = client.post(
        f"/api/v1/projects/{project_id}/pipeline-specs",
        json={
            "name": f"text-{step_type}",
            "task": "classification",
            "target_column": "y",
            "steps": [
                {
                    "id": "s1",
                    "type": step_type,
                    "columns": ["review"],
                    "params": {"n_components": 2},
                    "enabled": True,
                }
            ],
            "model_selection": {"mode": "single", "model_id": "lr"},
        },
        headers=headers,
    )
    assert r.status_code == 201, r.text
    return r.json()


def test_legacy_embeddings_step_is_stored_under_its_new_id(client: TestClient):
    headers, project_id = _bootstrap_and_project(client)
    body = _create_text_spec(client, headers, project_id, "embeddings")
    assert body["steps"][0]["type"] == "svd_text_features"
    assert body["steps"][0]["params"] == {"n_components": 2}

    from pycaret_server.db import PipelineSpec
    from pycaret_server.db import session as sess_mod

    with sess_mod.session_factory() as db:
        assert db.get(PipelineSpec, body["id"]).steps_json[0]["type"] == "svd_text_features"


def test_spec_stored_with_legacy_embeddings_id_is_served_and_validated(client: TestClient):
    """A row written before the rename keeps working without a data migration."""
    headers, project_id = _bootstrap_and_project(client)
    body = _create_text_spec(client, headers, project_id, "svd_text_features")

    from pycaret_server.db import PipelineSpec
    from pycaret_server.db import session as sess_mod

    with sess_mod.session_factory() as db:
        row = db.get(PipelineSpec, body["id"])
        row.steps_json = [{**row.steps_json[0], "type": "embeddings"}]
        db.commit()

    r = client.get(f"/api/v1/pipeline-specs/{body['id']}", headers=headers)
    assert r.status_code == 200
    assert r.json()["steps"][0]["type"] == "svd_text_features"

    r = client.post(
        f"/api/v1/pipeline-specs/{body['id']}/validate",
        json={"available_columns": {"review": "text", "y": "numeric"}},
        headers=headers,
    )
    assert r.status_code == 200
    assert r.json()["valid"] is True


def test_validate_reports_missing_text_extra(client: TestClient, monkeypatch):
    from pycaret.steps import _sentence_embeddings as se

    monkeypatch.setattr(se, "sentence_transformers_installed", lambda: False)
    headers, project_id = _bootstrap_and_project(client)
    body = _create_text_spec(client, headers, project_id, "sentence_embeddings")

    r = client.post(
        f"/api/v1/pipeline-specs/{body['id']}/validate",
        json={"available_columns": {"review": "text", "y": "numeric"}},
        headers=headers,
    )
    assert r.status_code == 200
    out = r.json()
    assert out["valid"] is False
    assert out["errors"][0]["step_id"] == "s1"
    assert "pycaret[text]" in out["errors"][0]["message"]
