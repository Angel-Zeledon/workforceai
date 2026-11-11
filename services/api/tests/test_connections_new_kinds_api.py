"""API-level test proving the existing Connection flow needs zero new
routes for the new credentialed connector kinds.

``connections.py`` already dispatches generically by ``Connection.kind``
via ``get_driver(kind)`` — registering a driver in the factory is
supposed to be the *only* thing needed for
create-connection / test-connection / list-tables / register-as-
DataSource to work for a brand new kind. This test proves that claim for
``mysql`` (representative of every new SQL-ish kind) end-to-end through
the real HTTP routes, using a connection refused (port 1 on localhost —
fails fast, no DNS lookup, no live database) rather than a live server,
matching this repo's "no real credentials/services in tests" rule.
"""

from __future__ import annotations

from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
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


def test_datasource_kinds_lists_every_new_connector(client: TestClient) -> None:
    r = client.get("/api/v1/datasource-kinds")
    assert r.status_code == 200
    kinds = set(r.json()["kinds"])
    assert kinds >= {
        "csv_upload",
        "excel_upload",
        "parquet_upload",
        "postgres",
        "mysql",
        "sqlserver",
        "oracle",
        "redshift",
        "bigquery",
        "snowflake",
        "http",
    }


def test_mysql_connection_lifecycle_needs_no_new_routes(client: TestClient) -> None:
    tokens = _bootstrap(client)
    headers = _auth(tokens)
    ws_id = _workspace_id(client, headers)

    # Secret first (encrypted at rest, resolved by connections.py at test-time).
    r = client.post(
        f"/api/v1/workspaces/{ws_id}/secrets",
        headers=headers,
        json={"name": "mysql-pw", "kind": "postgres", "value": "s3cret"},
    )
    assert r.status_code == 201
    secret_id = r.json()["id"]

    r = client.post(
        f"/api/v1/workspaces/{ws_id}/connections",
        headers=headers,
        json={
            "name": "local-mysql",
            "kind": "mysql",
            "config": {"host": "127.0.0.1", "port": 1, "database": "orders", "user": "app"},
            "secret_id": secret_id,
        },
    )
    assert r.status_code == 201, r.text
    conn = r.json()
    assert conn["kind"] == "mysql"

    # test_connection dispatches to MySQLDriver.test_connection -- a
    # connection-refused (port 1) fails fast without a real MySQL server
    # and without hanging on a DNS lookup.
    r2 = client.post(f"/api/v1/workspaces/{ws_id}/connections/{conn['id']}/test", headers=headers)
    assert r2.status_code == 200
    body = r2.json()
    assert body["ok"] is False
    assert body["error"]

    # list_tables surfaces the driver's error as a 400, same contract as
    # the existing Postgres driver.
    r3 = client.get(f"/api/v1/workspaces/{ws_id}/connections/{conn['id']}/tables", headers=headers)
    assert r3.status_code == 400


def test_http_connection_kind_registers_without_new_routes(client: TestClient) -> None:
    tokens = _bootstrap(client)
    headers = _auth(tokens)
    ws_id = _workspace_id(client, headers)

    r = client.post(
        f"/api/v1/workspaces/{ws_id}/connections",
        headers=headers,
        json={
            "name": "some-api",
            "kind": "http",
            "config": {"url": "https://example.invalid/orders"},
        },
    )
    assert r.status_code == 201, r.text
    assert r.json()["kind"] == "http"


# ----------------------------------------------------------- Task 21 fixes


def test_datasource_kinds_exposes_honest_maturity_catalogue(client: TestClient) -> None:
    body = client.get("/api/v1/datasource-kinds").json()
    maturity = {row["kind"]: row["maturity"] for row in body["catalogue"]}
    assert set(maturity) == set(body["kinds"])
    stable = {"csv_upload", "excel_upload", "parquet_upload", "postgres", "mysql"}
    assert {k for k, m in maturity.items() if m == "stable"} == stable
    for kind in ("sqlserver", "oracle", "bigquery", "snowflake", "http", "redshift"):
        assert maturity[kind] == "experimental"


def test_register_data_source_accepts_every_driver_kind_and_rejects_the_rest(
    client: TestClient,
) -> None:
    headers = _auth(_bootstrap(client))
    ws = _workspace_id(client, headers)
    url = f"/api/v1/workspaces/{ws}/data-sources"
    for kind in ("postgres", "mysql", "http", "snowflake"):
        r = client.post(url, headers=headers, json={"name": f"ds-{kind}", "kind": kind})
        assert r.status_code == 201, (kind, r.text)
    # No s3 driver exists, so s3 must not be registrable; uploads have their own routes.
    for kind in ("s3", "csv_upload", "nonsense"):
        r = client.post(url, headers=headers, json={"name": f"bad-{kind}", "kind": kind})
        assert r.status_code == 400, kind


def test_refresh_busts_the_remote_profile_cache(client: TestClient, monkeypatch) -> None:
    import pandas as pd

    from pycaret_server.datasources.base import SchemaDescription
    from pycaret_server.datasources.http_driver import HttpApiDriver

    calls = {"n": 0}

    def fake_read_full(self, *, config, secret_value):
        calls["n"] += 1
        return pd.DataFrame({"a": range(calls["n"] + 2)})

    def fake_introspect(self, *, config, secret_value, sample_rows=20):
        return SchemaDescription(columns=[], row_count=0, byte_count=None, sample_rows=[])

    monkeypatch.setattr(HttpApiDriver, "read_full", fake_read_full)
    monkeypatch.setattr(HttpApiDriver, "introspect", fake_introspect)

    headers = _auth(_bootstrap(client))
    ws = _workspace_id(client, headers)
    ds = client.post(
        f"/api/v1/workspaces/{ws}/data-sources",
        headers=headers,
        json={"name": "feed", "kind": "http", "config": {"url": "https://example.invalid/x"}},
    ).json()
    profile = f"/api/v1/data-sources/{ds['id']}/profile"

    first = client.get(profile, headers=headers).json()
    again = client.get(profile, headers=headers).json()
    assert calls["n"] == 1  # second load served from cache
    assert again == first

    assert (
        client.post(f"/api/v1/data-sources/{ds['id']}/refresh", headers=headers).status_code == 201
    )
    after = client.get(profile, headers=headers).json()
    assert calls["n"] == 2  # refresh dropped the cached entry
    assert after["shape"]["rows"] == 4


class _FakeDriver:
    """Records the config it was handed and returns a canned sample."""

    kind = "fake"
    last_config: dict | None = None

    def introspect(self, *, config, secret_value, sample_rows=20):
        from pycaret_server.datasources.base import SchemaDescription

        _FakeDriver.last_config = dict(config)
        rows = [{"a": i} for i in range(sample_rows)]
        return SchemaDescription(
            columns=[{"name": "a", "dtype": "int64", "nullable": True, "sample": 0}],
            row_count=100,
            byte_count=None,
            sample_rows=rows,
        )


def test_preview_and_register_by_query(client: TestClient, monkeypatch) -> None:
    from pycaret_server.api import connections as conn_mod

    tokens = _bootstrap(client)
    headers = _auth(tokens)
    ws_id = _workspace_id(client, headers)
    r = client.post(
        f"/api/v1/workspaces/{ws_id}/connections",
        headers=headers,
        json={"name": "pg", "kind": "postgres", "config": {"host": "h", "database": "d"}},
    )
    cid = r.json()["id"]
    monkeypatch.setattr(conn_mod, "get_driver", lambda kind: _FakeDriver())

    base = f"/api/v1/workspaces/{ws_id}/connections/{cid}/preview"
    r = client.post(base, headers=headers, json={"table": "public.orders", "limit": 3})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["row_count"] == 100 and len(body["sample_rows"]) == 3
    assert _FakeDriver.last_config["schema"] == "public"
    assert _FakeDriver.last_config["table"] == "orders"

    r = client.post(base, headers=headers, json={"query": "SELECT 1"})
    assert r.status_code == 200
    assert _FakeDriver.last_config["query"] == "SELECT 1"

    assert client.post(base, headers=headers, json={}).status_code == 400

    r = client.post(
        f"/api/v1/workspaces/{ws_id}/data-sources/from-connection",
        headers=headers,
        json={"connection_id": cid, "query": "SELECT 1", "name": "q1"},
    )
    assert r.status_code == 201, r.text
    assert r.json()["config"]["query"] == "SELECT 1"
    assert "table" not in r.json()["config"]
