"""API-level tests for the new Excel/Parquet upload routes.

Exercises ``POST .../data-sources/upload-excel`` and
``.../upload-parquet`` end-to-end through the FastAPI TestClient (real
openpyxl/pyarrow — no mocking), then confirms the generic
``dataset_profile`` branch in ``data_sources.py`` (which dispatches
through ``get_driver(ds.kind).read_full(...)``) works unmodified for
both new kinds, exactly as it already does for ``postgres``/``s3``.
"""

from __future__ import annotations

import io
from collections.abc import Generator

import pandas as pd
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

openpyxl = pytest.importorskip("openpyxl")
pyarrow = pytest.importorskip("pyarrow")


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


def _excel_bytes() -> bytes:
    buf = io.BytesIO()
    with pd.ExcelWriter(buf) as writer:
        pd.DataFrame({"a": [1, 2, 3], "b": ["x", "y", "z"]}).to_excel(
            writer, sheet_name="Sheet1", index=False
        )
        pd.DataFrame({"c": [9, 8]}).to_excel(writer, sheet_name="Sheet2", index=False)
    return buf.getvalue()


def _parquet_bytes() -> bytes:
    buf = io.BytesIO()
    pd.DataFrame({"a": [1, 2, 3], "b": ["x", "y", "z"]}).to_parquet(buf)
    return buf.getvalue()


def test_upload_excel_registers_datasource_and_profiles(client: TestClient) -> None:
    tokens = _bootstrap(client)
    headers = _auth(tokens)
    ws_id = _workspace_id(client, headers)

    r = client.post(
        f"/api/v1/workspaces/{ws_id}/data-sources/upload-excel",
        headers=headers,
        files={"file": ("book.xlsx", _excel_bytes(), "application/vnd.ms-excel")},
        data={"name": "orders-excel"},
    )
    assert r.status_code == 201, r.text
    ds = r.json()
    assert ds["kind"] == "excel_upload"
    assert ds["config"]["sheet_names"] == ["Sheet1", "Sheet2"]
    assert ds["config"]["sheet_name"] == "Sheet1"
    assert ds["config"]["columns"] == ["a", "b"]

    profile = client.get(f"/api/v1/data-sources/{ds['id']}/profile", headers=headers)
    assert profile.status_code == 200, profile.text
    body = profile.json()
    assert body["shape"] == {"rows": 3, "cols": 2}


def test_upload_excel_with_explicit_sheet(client: TestClient) -> None:
    tokens = _bootstrap(client)
    headers = _auth(tokens)
    ws_id = _workspace_id(client, headers)

    r = client.post(
        f"/api/v1/workspaces/{ws_id}/data-sources/upload-excel",
        headers=headers,
        files={"file": ("book.xlsx", _excel_bytes(), "application/vnd.ms-excel")},
        data={"name": "orders-sheet2", "sheet_name": "Sheet2"},
    )
    assert r.status_code == 201, r.text
    ds = r.json()
    assert ds["config"]["sheet_name"] == "Sheet2"
    assert ds["config"]["columns"] == ["c"]


def test_upload_parquet_registers_datasource_and_profiles(client: TestClient) -> None:
    tokens = _bootstrap(client)
    headers = _auth(tokens)
    ws_id = _workspace_id(client, headers)

    r = client.post(
        f"/api/v1/workspaces/{ws_id}/data-sources/upload-parquet",
        headers=headers,
        files={"file": ("data.parquet", _parquet_bytes(), "application/octet-stream")},
        data={"name": "orders-parquet"},
    )
    assert r.status_code == 201, r.text
    ds = r.json()
    assert ds["kind"] == "parquet_upload"
    assert ds["config"]["columns"] == ["a", "b"]
    assert ds["config"]["rows"] == 3

    profile = client.get(f"/api/v1/data-sources/{ds['id']}/profile", headers=headers)
    assert profile.status_code == 200, profile.text
    assert profile.json()["shape"] == {"rows": 3, "cols": 2}


def test_upload_excel_rejects_duplicate_name(client: TestClient) -> None:
    tokens = _bootstrap(client)
    headers = _auth(tokens)
    ws_id = _workspace_id(client, headers)
    payload = {
        "files": {"file": ("book.xlsx", _excel_bytes(), "application/vnd.ms-excel")},
        "data": {"name": "dup"},
    }
    r1 = client.post(
        f"/api/v1/workspaces/{ws_id}/data-sources/upload-excel", headers=headers, **payload
    )
    assert r1.status_code == 201
    r2 = client.post(
        f"/api/v1/workspaces/{ws_id}/data-sources/upload-excel", headers=headers, **payload
    )
    assert r2.status_code == 409


def test_upload_excel_rejects_garbage_file(client: TestClient) -> None:
    tokens = _bootstrap(client)
    headers = _auth(tokens)
    ws_id = _workspace_id(client, headers)
    r = client.post(
        f"/api/v1/workspaces/{ws_id}/data-sources/upload-excel",
        headers=headers,
        files={"file": ("book.xlsx", b"not an excel file", "application/vnd.ms-excel")},
        data={"name": "bad"},
    )
    assert r.status_code == 400


def test_delete_data_source_removes_uploaded_file(client: TestClient) -> None:
    tokens = _bootstrap(client)
    headers = _auth(tokens)
    ws_id = _workspace_id(client, headers)

    r = client.post(
        f"/api/v1/workspaces/{ws_id}/data-sources/upload-parquet",
        headers=headers,
        files={"file": ("data.parquet", _parquet_bytes(), "application/octet-stream")},
        data={"name": "to-delete"},
    )
    ds = r.json()
    from pycaret_server.datasources.uploads import local_file

    # ``config['path']`` is an object-store URI now, not a bare path — on the
    # local backend it still resolves to a real file.
    uri = ds["config"]["path"]
    assert uri.startswith("file://")
    assert local_file(uri) is not None

    r2 = client.delete(f"/api/v1/data-sources/{ds['id']}", headers=headers)
    assert r2.status_code == 204
    assert local_file(uri) is None
