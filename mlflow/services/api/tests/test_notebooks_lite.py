"""Browser (JupyterLite) notebook backend: config, settings, sessions, save conflicts, data sample."""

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
    monkeypatch.setenv("PYCARET_JWT_SECRET", "test-secret-32-bytes-long-string!!")
    monkeypatch.setenv("PYCARET_ARTIFACT_DIR", str(tmp_path / "artifacts"))
    monkeypatch.setenv("PYCARET_SECRETS_KEY", Fernet.generate_key().decode())
    # Browser backend: no container is ever spawned.
    monkeypatch.setenv("PYCARET_NOTEBOOK_BACKEND", "lite")
    monkeypatch.setenv("PYCARET_NOTEBOOK_ORIGIN", "https://notebooks.test")
    monkeypatch.setenv("PYCARET_NOTEBOOK_MAX_BYTES", "4096")
    monkeypatch.setenv("PYCARET_NOTEBOOK_SAMPLE_MAX_BYTES", "2048")

    from pycaret_server.config import get_settings

    get_settings.cache_clear()

    from pycaret_server.crypto import reset_for_tests

    reset_for_tests()

    from pycaret_server.notebooks import reset_for_tests as reset_nb_for_tests

    reset_nb_for_tests()

    from pycaret_server.db import session as sess_mod

    sess_mod.engine = create_engine(
        f"sqlite:///{db_file}",
        connect_args={"check_same_thread": False},
        future=True,
    )
    sess_mod.session_factory = sessionmaker(
        bind=sess_mod.engine,
        autocommit=False,
        autoflush=False,
        expire_on_commit=False,
    )

    from pycaret_server.app import create_app
    from pycaret_server.db import Base

    Base.metadata.create_all(sess_mod.engine)

    with TestClient(create_app()) as c:
        yield c

    reset_nb_for_tests()
    reset_for_tests()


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
    assert r.status_code == 201, r.text
    return r.json()


def _headers(tok: dict) -> dict:
    return {"Authorization": f"Bearer {tok['access_token']}"}


def _make_project(client: TestClient, headers: dict) -> tuple[str, str]:
    ws_id = client.get("/api/v1/workspaces", headers=headers).json()[0]["id"]
    p_id = client.post(
        f"/api/v1/workspaces/{ws_id}/projects",
        json={"name": "NB"},
        headers=headers,
    ).json()["id"]
    return ws_id, p_id


def _make_notebook(client: TestClient, headers: dict, p_id: str) -> str:
    r = client.post(
        f"/api/v1/projects/{p_id}/notebooks",
        json={"name": "scratch"},
        headers=headers,
    )
    assert r.status_code == 201, r.text
    return r.json()["id"]


NB = {"nbformat": 4, "nbformat_minor": 5, "metadata": {}, "cells": []}


def test_auth_config_exposes_origin_and_limits(client: TestClient) -> None:
    cfg = client.get("/api/v1/auth/config").json()
    assert cfg["notebook_backend"] == "lite"
    assert cfg["notebook_origin"] == "https://notebooks.test"
    assert cfg["notebook_max_bytes"] == 4096
    assert cfg["notebook_sample_max_bytes"] == 2048


def test_origin_validation() -> None:
    from pycaret_server.config import Settings

    assert Settings(notebook_origin="https://Notebooks.Test/").notebook_origin == (
        "https://notebooks.test"
    )
    for bad in (
        "https://x.test/path",
        "ftp://x.test",
        "https://*.x.test",
        "x.test",
        "https://u@x.test",
    ):
        with pytest.raises(ValueError, match="NOTEBOOK_ORIGIN"):
            Settings(notebook_origin=bad)


def test_prod_lite_needs_https_origin_and_is_allowed_with_open_signup() -> None:
    from pycaret_server.config import Settings

    base = {
        "environment": "prod",
        "jwt_secret": "x" * 64,
        "secrets_key": "k",
        "allow_public_signup": True,
        "smtp_host": "smtp.test",
        "public_base_url": "https://app.test",
        "notebook_backend": "lite",
    }
    assert Settings(**base, notebook_origin="https://nb.test").notebook_backend == "lite"
    with pytest.raises(ValueError, match="NOTEBOOK_ORIGIN is required"):
        Settings(**base)
    with pytest.raises(ValueError, match="https"):
        Settings(**base, notebook_origin="http://nb.test")


def test_sessions_answer_a_coded_error(client: TestClient) -> None:
    h = _headers(_bootstrap(client))
    _, p_id = _make_project(client, h)
    n_id = _make_notebook(client, h, p_id)
    r = client.post(f"/api/v1/notebooks/{n_id}/sessions", json={}, headers=h)
    assert r.status_code == 409
    assert r.json()["code"] == "notebook_sessions_unavailable_in_browser_mode"
    assert client.post("/api/v1/sessions/x/heartbeat", headers=h).status_code == 409
    assert client.delete("/api/v1/sessions/x", headers=h).status_code == 409
    assert client.get(f"/api/v1/notebooks/{n_id}/sessions", headers=h).json() == []


def test_blank_notebook_is_pyodide_and_save_detects_conflicts(client: TestClient) -> None:
    h = _headers(_bootstrap(client))
    _, p_id = _make_project(client, h)
    n_id = _make_notebook(client, h, p_id)
    first = client.get(f"/api/v1/notebooks/{n_id}/content", headers=h).json()
    assert first["sha256"] is None
    assert first["content"]["metadata"]["kernelspec"]["name"] == "python"

    url = f"/api/v1/notebooks/{n_id}/content"
    a = client.put(url, json={"content": NB, "base_sha256": None}, headers=h)
    assert a.status_code == 200, a.text
    sha_a = a.json()["sha256"]
    assert client.get(url, headers=h).json()["sha256"] == sha_a

    b = client.put(
        url, json={"content": {**NB, "metadata": {"v": 2}}, "base_sha256": sha_a}, headers=h
    )
    assert b.status_code == 200
    # A stale tab still holding sha_a loses, and learns the current digest.
    stale = client.put(url, json={"content": NB, "base_sha256": sha_a}, headers=h)
    assert stale.status_code == 409
    assert stale.json()["code"] == "notebook_version_conflict"
    assert stale.json()["params"]["current_sha256"] == b.json()["sha256"]
    # A "never saved" tab loses too; no base key is the legacy unconditional save.
    assert client.put(url, json={"content": NB, "base_sha256": None}, headers=h).status_code == 409
    assert client.put(url, json={"content": NB}, headers=h).status_code == 200


def test_save_size_limit(client: TestClient) -> None:
    h = _headers(_bootstrap(client))
    _, p_id = _make_project(client, h)
    n_id = _make_notebook(client, h, p_id)
    big = {**NB, "metadata": {"pad": "x" * 5000}}
    r = client.put(f"/api/v1/notebooks/{n_id}/content", json={"content": big}, headers=h)
    assert r.status_code == 413
    assert r.json()["code"] == "notebook_too_large"


def test_viewer_cannot_save(client: TestClient) -> None:
    h = _headers(_bootstrap(client))
    _, p_id = _make_project(client, h)
    n_id = _make_notebook(client, h, p_id)
    anon = client.put(f"/api/v1/notebooks/{n_id}/content", json={"content": NB})
    assert anon.status_code in (401, 403)


def _upload(client: TestClient, h: dict, csv: bytes) -> str:
    ws = client.get("/api/v1/workspaces", headers=h).json()[0]["id"]
    r = client.post(
        f"/api/v1/workspaces/{ws}/data-sources/upload",
        files={"file": ("d.csv", csv, "text/csv")},
        data={"name": "d"},
        headers=h,
    )
    assert r.status_code in (200, 201), r.text
    return r.json()["id"]


def test_data_sample_small_is_sent_whole(client: TestClient) -> None:
    h = _headers(_bootstrap(client))
    ds = _upload(client, h, b"a,b\n1,x\n2,y\n")
    r = client.get(f"/api/v1/data-sources/{ds}/notebook-sample", headers=h)
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/csv")
    assert r.headers["x-sample-truncated"] == "0"
    assert r.headers["x-sample-rows"] == "2"
    assert r.content.startswith(b"a,b")


def test_data_sample_is_capped(client: TestClient) -> None:
    h = _headers(_bootstrap(client))
    rows = "\n".join(f"{i},{'v' * 20}" for i in range(2000))
    ds = _upload(client, h, f"id,val\n{rows}\n".encode())
    r = client.get(f"/api/v1/data-sources/{ds}/notebook-sample", headers=h)
    assert r.status_code == 200
    assert len(r.content) <= 2048
    assert r.headers["x-sample-truncated"] == "1"
    assert 0 < int(r.headers["x-sample-rows"]) < 2000
    # A caller may ask for less, never more, than the server cap.
    small = client.get(f"/api/v1/data-sources/{ds}/notebook-sample?max_bytes=1100", headers=h)
    assert len(small.content) <= 1100
    big = client.get(f"/api/v1/data-sources/{ds}/notebook-sample?max_bytes=99999999", headers=h)
    assert len(big.content) <= 2048


def test_data_sample_unknown_source(client: TestClient) -> None:
    h = _headers(_bootstrap(client))
    r = client.get("/api/v1/data-sources/nope/notebook-sample", headers=h)
    assert r.status_code == 404


def test_default_save_limit_fits_the_proxy_body_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    """nginx refuses request bodies over 8m: a save must never be allowed to get there."""
    from pycaret_server.config import Settings

    monkeypatch.delenv("PYCARET_NOTEBOOK_MAX_BYTES", raising=False)
    assert Settings().notebook_max_bytes <= 7 * 1024 * 1024
    with pytest.raises(ValueError):
        Settings(notebook_max_bytes=8 * 1024 * 1024)


def test_save_size_counts_utf8_bytes_not_escapes(client: TestClient) -> None:
    """Non-ASCII text is sized (and stored) as UTF-8, the way the browser counts it."""
    h = _headers(_bootstrap(client))
    _, p_id = _make_project(client, h)
    n_id = _make_notebook(client, h, p_id)
    # 1200 chars of 2 bytes each = 2400 UTF-8 bytes (< 4096); as 6-byte \uXXXX escapes
    # it would be 7200 and be refused although the browser measured it as fine.
    ok = {**NB, "metadata": {"pad": "é" * 1200}}
    r = client.put(f"/api/v1/notebooks/{n_id}/content", json={"content": ok}, headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["size_bytes"] < 4096
    got = client.get(f"/api/v1/notebooks/{n_id}/content", headers=h).json()
    assert got["content"]["metadata"]["pad"] == "é" * 1200


def test_content_names_who_wrote_it(client: TestClient) -> None:
    h = _headers(_bootstrap(client))
    _, p_id = _make_project(client, h)
    n_id = _make_notebook(client, h, p_id)
    url = f"/api/v1/notebooks/{n_id}/content"
    created_by = client.get(f"/api/v1/notebooks/{n_id}", headers=h).json()["created_by"]
    first = client.get(url, headers=h).json()
    assert first["created_by"] == created_by
    assert first["last_modified_by"] is None
    saved = client.put(url, json={"content": NB, "base_sha256": None}, headers=h)
    assert saved.json()["last_modified_by"] == created_by
    again = client.get(url, headers=h).json()
    assert again["last_modified_by"] == created_by
    assert client.get(f"/api/v1/notebooks/{n_id}", headers=h).json()["last_modified_by"] == (
        created_by
    )


def test_data_sample_is_rate_limited_per_user(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from pycaret_server.config import get_settings

    h = _headers(_bootstrap(client))
    ds = _upload(client, h, b"a,b\n1,x\n")
    monkeypatch.setenv("PYCARET_RATE_LIMIT_NOTEBOOK_SAMPLE", "2")
    get_settings.cache_clear()
    url = f"/api/v1/data-sources/{ds}/notebook-sample"
    assert client.get(url, headers=h).status_code == 200
    assert client.get(url, headers=h).status_code == 200
    third = client.get(url, headers=h)
    assert third.status_code == 429
    assert third.json()["code"] == "too_many_requests_try_again_later"


def test_data_sample_big_csv_is_cut_before_parsing_it_whole(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    import pandas as pd

    h = _headers(_bootstrap(client))
    rows = "\n".join(f"{i},{'v' * 20}" for i in range(2000))
    ds = _upload(client, h, f"id,val\n{rows}\n".encode())
    seen: list[int | None] = []
    real = pd.read_csv

    def spy(*a, **kw):  # noqa: ANN002, ANN003
        seen.append(kw.get("nrows"))
        return real(*a, **kw)

    monkeypatch.setattr(pd, "read_csv", spy)
    r = client.get(f"/api/v1/data-sources/{ds}/notebook-sample", headers=h)
    assert r.status_code == 200
    assert r.headers["x-sample-truncated"] == "1"
    assert seen and all(n is not None and n < 2000 for n in seen)


def test_data_sample_remote_source_is_not_read_whole(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A database source is asked for a bounded sample; read_full is never called."""
    from pycaret_server.datasources.base import SchemaDescription

    h = _headers(_bootstrap(client))
    ds_id = _upload(client, h, b"a\n1\n")
    from pycaret_server.db import DataSource
    from pycaret_server.db import session as sess_mod

    calls: dict[str, int] = {"introspect": 0, "read_full": 0}

    class Fake:
        def introspect(self, *, config, secret_value, sample_rows=20):  # noqa: ANN001, ANN201
            calls["introspect"] += 1
            calls["rows"] = sample_rows
            data = [{"a": i, "b": "x"} for i in range(5)]
            return SchemaDescription(
                columns=[], row_count=1_000_000, byte_count=None, sample_rows=data
            )

        def read_full(self, **_kw):  # noqa: ANN003, ANN201
            calls["read_full"] += 1
            raise AssertionError("whole table must not be read")

    with sess_mod.session_factory() as db:
        row = db.get(DataSource, ds_id)
        row.kind = "parquet"
        db.commit()
    monkeypatch.setattr("pycaret_server.datasources.get_driver", lambda kind: Fake())
    monkeypatch.setattr(
        "pycaret_server.api.connections.resolve_datasource_read",
        lambda db, ds: (ds.config or {}, None),
    )
    r = client.get(f"/api/v1/data-sources/{ds_id}/notebook-sample", headers=h)
    assert r.status_code == 200, r.text
    assert calls["read_full"] == 0 and calls["introspect"] == 1
    assert calls["rows"] <= 5000
    assert r.headers["x-sample-truncated"] == "1"
    assert r.headers["x-sample-rows"] == "5"
