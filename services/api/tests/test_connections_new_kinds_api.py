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


@pytest.fixture
def _private_egress(monkeypatch):
    """Open the egress guard's self-hosted switch (cleared again afterwards)."""
    from pycaret_server.config import get_settings

    monkeypatch.setenv("PYCARET_ALLOW_PRIVATE_EGRESS", "true")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def test_mysql_connection_lifecycle_needs_no_new_routes(
    client: TestClient, _private_egress: None
) -> None:
    # The refused-port probe below dials loopback, so the private-egress
    # switch is on: the driver, not the guard, reports the failure.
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
    import importlib.util

    if importlib.util.find_spec("pymysql") is not None:
        # A refused port is a reachability problem, reported as such.
        assert body["error_code"] in {"host_unreachable", "timeout"}, body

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
    stable = {"csv_upload", "excel_upload", "parquet_upload", "derived", "postgres", "mysql"}
    assert {k for k, m in maturity.items() if m == "stable"} == stable
    for kind in ("sqlserver", "oracle", "bigquery", "snowflake", "http", "redshift"):
        assert maturity[kind] == "experimental"
    assert maturity["holded"] == "beta" and maturity["klaviyo"] == "experimental"


def test_register_data_source_accepts_every_driver_kind_and_rejects_the_rest(
    client: TestClient,
) -> None:
    headers = _auth(_bootstrap(client))
    ws = _workspace_id(client, headers)
    url = f"/api/v1/workspaces/{ws}/data-sources"
    # Every kind with a registered driver is registrable (s3 has the object-storage driver).
    for kind in ("postgres", "mysql", "http", "snowflake", "s3"):
        r = client.post(url, headers=headers, json={"name": f"ds-{kind}", "kind": kind})
        assert r.status_code == 201, (kind, r.text)
    # Uploads have their own routes; unknown kinds have no driver.
    for kind in ("csv_upload", "nonsense"):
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
    assert calls["n"] == 2  # a refresh copies the data: one more read
    after = client.get(profile, headers=headers).json()
    assert calls["n"] == 3  # and dropped the cached profile
    assert after["shape"]["rows"] == 5


class _FakeDriver:
    """Records the config it was handed and returns a canned sample."""

    kind = "fake"
    last_config: dict | None = None
    rows_returned = 100

    def read_full(self, *, config, secret_value):
        import pandas as pd

        _FakeDriver.last_config = dict(config)
        return pd.DataFrame({"a": range(5)})

    def introspect(self, *, config, secret_value, sample_rows=20):
        from pycaret_server.datasources.base import SchemaDescription

        _FakeDriver.last_config = dict(config)
        # A misbehaving driver returns more than asked; the route must cap it.
        rows = [{"a": i} for i in range(self.rows_returned)]
        return SchemaDescription(
            columns=[{"name": "a", "dtype": "int64", "nullable": True, "sample": 0}],
            row_count=100,
            byte_count=None,
            sample_rows=rows,
        )


def _setup_conn(client: TestClient, monkeypatch, kind: str = "postgres"):
    from pycaret_server.api import connections as conn_mod

    tokens = _bootstrap(client)
    headers = _auth(tokens)
    ws_id = _workspace_id(client, headers)
    r = client.post(
        f"/api/v1/workspaces/{ws_id}/connections",
        headers=headers,
        json={"name": "pg", "kind": kind, "config": {"host": "h", "database": "d"}},
    )
    cid = r.json()["id"]
    monkeypatch.setattr(conn_mod, "get_driver", lambda k: _FakeDriver())
    return headers, ws_id, cid


def test_preview_and_register_by_query(client: TestClient, monkeypatch) -> None:
    headers, ws_id, cid = _setup_conn(client, monkeypatch)
    base = f"/api/v1/workspaces/{ws_id}/connections/{cid}/preview"

    r = client.post(base, headers=headers, json={"table": "public.orders", "limit": 3})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["row_count"] == 100
    assert len(body["sample_rows"]) == 3  # capped even if the driver over-returns
    assert _FakeDriver.last_config["schema"] == "public"
    assert _FakeDriver.last_config["table"] == "orders"
    assert "query" not in _FakeDriver.last_config

    r = client.post(base, headers=headers, json={"query": "SELECT 1"})
    assert r.status_code == 200
    assert _FakeDriver.last_config["query"] == "SELECT 1"
    assert "table" not in _FakeDriver.last_config

    r = client.post(
        f"/api/v1/workspaces/{ws_id}/data-sources/from-connection",
        headers=headers,
        json={"connection_id": cid, "query": "SELECT 1", "name": "q1"},
    )
    assert r.status_code == 201, r.text
    assert r.json()["config"]["query"] == "SELECT 1"
    assert "table" not in r.json()["config"]


def test_table_pick_pops_stale_query_from_connection_config(
    client: TestClient, monkeypatch
) -> None:
    headers, ws_id, cid = _setup_conn(client, monkeypatch)
    # A connection config that (wrongly) carries a query must not leak into a table source.
    from pycaret_server.db import Connection
    from pycaret_server.db import session as sess_mod

    with sess_mod.session_factory() as db:
        c = db.get(Connection, cid)
        c.config = {**c.config, "query": "SELECT secret FROM t"}
        db.commit()
    r = client.post(
        f"/api/v1/workspaces/{ws_id}/data-sources/from-connection",
        headers=headers,
        json={"connection_id": cid, "table": "public.orders"},
    )
    assert r.status_code == 201, r.text
    assert "query" not in r.json()["config"]


@pytest.mark.parametrize(
    "query",
    [
        "SELECT 1 -- LIMIT bypass",
        "SELECT 1 /* c */",
        "SELECT 1; DROP TABLE t",
        "SELECT 1;",
        "DELETE FROM t",
        "WITH d AS (DELETE FROM t RETURNING *) SELECT * FROM d",
        "SELECT * INTO new_t FROM t",
        "x" * 20_001,
    ],
)
def test_unsafe_queries_are_rejected_422(client: TestClient, monkeypatch, query: str) -> None:
    headers, ws_id, cid = _setup_conn(client, monkeypatch)
    _FakeDriver.last_config = None
    for url, body in (
        (f"/api/v1/workspaces/{ws_id}/connections/{cid}/preview", {"query": query}),
        (
            f"/api/v1/workspaces/{ws_id}/data-sources/from-connection",
            {"connection_id": cid, "query": query},
        ),
    ):
        r = client.post(url, headers=headers, json=body)
        assert r.status_code == 422, (url, r.text)
    assert _FakeDriver.last_config is None  # never reached the driver


def test_table_and_query_together_is_422(client: TestClient, monkeypatch) -> None:
    headers, ws_id, cid = _setup_conn(client, monkeypatch)
    url = f"/api/v1/workspaces/{ws_id}/connections/{cid}/preview"
    r = client.post(url, headers=headers, json={"table": "t", "query": "SELECT 1"})
    assert r.status_code == 422
    assert "not both" in r.text
    assert client.post(url, headers=headers, json={}).status_code == 422


def test_driver_errors_are_sanitised(client: TestClient, monkeypatch) -> None:
    from pycaret_server.api import connections as conn_mod

    headers, ws_id, cid = _setup_conn(client, monkeypatch)

    class _Boom(_FakeDriver):
        def introspect(self, **_kw):
            raise RuntimeError(
                'connection to server at "10.1.2.3", port 5432 failed: FATAL: password '
                'authentication failed for user "svc_admin"'
            )

        def test_connection(self, **_kw):
            return False, "OperationalError: could not translate host name db.internal.corp"

        def list_tables(self, **_kw):
            raise RuntimeError("dsn=postgresql://svc_admin:pw@10.1.2.3/db failed")

    monkeypatch.setattr(conn_mod, "get_driver", lambda k: _Boom())
    base = f"/api/v1/workspaces/{ws_id}/connections/{cid}"
    for r in (
        client.post(f"{base}/preview", headers=headers, json={"table": "t"}),
        client.post(f"{base}/test", headers=headers),
        client.get(f"{base}/tables", headers=headers),
    ):
        for leak in ("10.1.2.3", "svc_admin", "db.internal.corp", "postgresql://", "pw@"):
            assert leak not in r.text
    r = client.post(f"{base}/test", headers=headers)
    assert r.json()["ok"] is False
    assert "Could not reach" in r.json()["error"]
    stored = client.get(f"/api/v1/workspaces/{ws_id}/connections", headers=headers).json()
    assert "db.internal.corp" not in str(stored)


@pytest.mark.parametrize(
    ("orig", "code", "phrase"),
    [
        (
            ("psycopg", 'FATAL: password authentication failed for user "svc"', "28P01"),
            "auth_failed",
            "Authentication failed",
        ),
        (
            ("psycopg", 'FATAL: database "network" does not exist', "3D000"),
            "database_not_found",
            "database was not found",
        ),
        (
            ("psycopg", 'could not translate host name "db.internal.corp"', None),
            "host_unreachable",
            "Could not reach",
        ),
        (("psycopg", "connection timeout expired", None), "timeout", "timed out"),
    ],
)
def test_connection_test_reports_a_clear_reason(
    client: TestClient, monkeypatch, orig, code, phrase
) -> None:
    """Each failure class gets its own safe message and code (Q1 item 2)."""
    from sqlalchemy.exc import OperationalError

    from pycaret_server.api import connections as conn_mod

    headers, ws_id, cid = _setup_conn(client, monkeypatch)
    module, text, sqlstate = orig
    driver_exc = type("OperationalError", (Exception,), {"__module__": module})(text)
    driver_exc.sqlstate = sqlstate

    class _Probe(_FakeDriver):
        def check_connection(self, *, config, secret_value):
            raise OperationalError("SELECT 1", {}, driver_exc)

    monkeypatch.setattr(conn_mod, "get_driver", lambda k: _Probe())
    r = client.post(f"/api/v1/workspaces/{ws_id}/connections/{cid}/test", headers=headers)
    body = r.json()
    assert body["ok"] is False
    assert body["error_code"] == code
    assert phrase in body["error"]
    for leak in ("svc", "network", "db.internal.corp", "FATAL", "SELECT 1"):
        assert leak not in body["error"]
    stored = client.get(f"/api/v1/workspaces/{ws_id}/connections", headers=headers).json()
    row = next(c for c in stored if c["id"] == cid)
    assert row["last_test_error"] == body["error"]
    assert row["last_test_error_code"] == code


def test_connection_test_success_and_invalid_name(client: TestClient, monkeypatch) -> None:
    from pycaret_server.api import connections as conn_mod
    from pycaret_server.datasources.sql_guard import InvalidNameError

    headers, ws_id, cid = _setup_conn(client, monkeypatch)
    url = f"/api/v1/workspaces/{ws_id}/connections/{cid}/test"

    class _Ok(_FakeDriver):
        def check_connection(self, *, config, secret_value):
            return None

    monkeypatch.setattr(conn_mod, "get_driver", lambda k: _Ok())
    assert client.post(url, headers=headers).json() == {
        "ok": True,
        "error": None,
        "error_code": None,
        "warnings": [],
    }

    class _BadPort(_FakeDriver):
        def check_connection(self, *, config, secret_value):
            raise InvalidNameError("The port must be between 1 and 65535.")

    monkeypatch.setattr(conn_mod, "get_driver", lambda k: _BadPort())
    body = client.post(url, headers=headers).json()
    assert body["error_code"] == "invalid_config"
    assert body["error"] == "The port must be between 1 and 65535."


def test_viewer_cannot_run_sql(client: TestClient, monkeypatch) -> None:
    from pycaret_server.auth import create_access_token, hash_password
    from pycaret_server.db import User, WorkspaceMember
    from pycaret_server.db import session as sess_mod

    _headers, ws_id, cid = _setup_conn(client, monkeypatch)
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
        db.add(WorkspaceMember(workspace_id=ws_id, user_id=u.id, role="viewer"))
        db.commit()
        token = create_access_token(user_id=u.id, email=u.email, is_superuser=False)
    vh = {"Authorization": f"Bearer {token}"}
    base = f"/api/v1/workspaces/{ws_id}/connections/{cid}"
    assert client.post(f"{base}/preview", headers=vh, json={"query": "SELECT 1"}).status_code == 403
    assert client.post(f"{base}/test", headers=vh).status_code == 403
    assert client.get(f"{base}/tables", headers=vh).status_code == 403
    assert (
        client.post(
            f"/api/v1/workspaces/{ws_id}/data-sources/from-connection",
            headers=vh,
            json={"connection_id": cid, "table": "t"},
        ).status_code
        == 403
    )


def _member_headers(ws_id: str | None, email: str, role: str = "viewer") -> dict:
    """Create a non-superuser (optionally a member of ``ws_id``) and return headers."""
    from pycaret_server.auth import create_access_token, hash_password
    from pycaret_server.db import User, WorkspaceMember
    from pycaret_server.db import session as sess_mod

    with sess_mod.session_factory() as db:
        u = User(
            email=email,
            display_name=email.split("@")[0],
            password_hash=hash_password("supersecret"),
            is_active=True,
            is_superuser=False,
        )
        db.add(u)
        db.flush()
        if ws_id:
            db.add(WorkspaceMember(workspace_id=ws_id, user_id=u.id, role=role))
        db.commit()
        token = create_access_token(user_id=u.id, email=u.email, is_superuser=False)
    return {"Authorization": f"Bearer {token}"}


def _query_source(client: TestClient, headers: dict, ws_id: str, cid: str) -> str:
    r = client.post(
        f"/api/v1/workspaces/{ws_id}/data-sources/from-connection",
        headers=headers,
        json={"connection_id": cid, "query": "SELECT 1 AS a", "name": "q"},
    )
    assert r.status_code == 201, r.text
    return r.json()["id"]


def test_refresh_of_a_sql_source_needs_the_sql_role(client: TestClient, monkeypatch) -> None:
    from pycaret_server import datasources as ds_pkg
    from pycaret_server.api import connections as conn_mod

    headers, ws_id, cid = _setup_conn(client, monkeypatch)
    ds_id = _query_source(client, headers, ws_id, cid)
    monkeypatch.setattr(ds_pkg, "get_driver", lambda k: _FakeDriver())
    monkeypatch.setattr(conn_mod, "get_driver", lambda k: _FakeDriver())
    vh = _member_headers(ws_id, "viewer2@example.com")
    assert client.post(f"/api/v1/data-sources/{ds_id}/refresh", headers=vh).status_code == 403
    r = client.post(f"/api/v1/data-sources/{ds_id}/refresh", headers=headers)
    assert r.status_code == 201, r.text


def test_profile_and_analyses_rerun_sql_only_for_the_sql_role(
    client: TestClient, monkeypatch
) -> None:
    """Profiling or analysing a database source re-runs its SQL: same gate as refresh."""
    import pandas as pd

    from pycaret_server import datasources as ds_pkg

    headers, ws_id, cid = _setup_conn(client, monkeypatch)
    ds_id = _query_source(client, headers, ws_id, cid)
    runs: list[str] = []

    class _Reader(_FakeDriver):
        def read_full(self, **_kw):
            runs.append("read")
            return pd.DataFrame({"a": [1.0, 2.0, 3.0, 4.0], "b": [2.0, 1.0, 4.0, 3.0]})

    class _Result:
        def to_dict(self) -> dict:
            return {"ok": True}

    from pycaret_server.api import analyses as analyses_mod

    monkeypatch.setattr(ds_pkg, "get_driver", lambda k: _Reader())
    # Only the access gate and the data load matter here, not the statistics.
    monkeypatch.setattr(analyses_mod, "run_analysis", lambda *_a: _Result())
    viewer = _member_headers(ws_id, "viewer3@example.com")
    member = _member_headers(ws_id, "member3@example.com", role="member")
    body = {"kind": "ttest", "params": {"a": "a", "b": "b"}, "data_source_id": ds_id}

    assert client.get(f"/api/v1/data-sources/{ds_id}/profile", headers=viewer).status_code == 403
    assert client.post("/api/v1/analyses/run-once", headers=viewer, json=body).status_code == 403
    assert runs == []  # the viewer never caused the SQL to run

    r = client.get(f"/api/v1/data-sources/{ds_id}/profile", headers=member)
    assert r.status_code == 200, r.text
    r = client.post("/api/v1/analyses/run-once", headers=member, json=body)
    assert r.status_code == 200, r.text
    assert runs  # the member's requests did read the source


def test_refresh_profile_and_analysis_errors_are_sanitised(client: TestClient, monkeypatch) -> None:
    from pycaret_server import datasources as ds_pkg
    from pycaret_server.api import connections as conn_mod
    from pycaret_server.datasources.sql_guard import QueryRejectedError

    headers, ws_id, cid = _setup_conn(client, monkeypatch)
    ds_id = _query_source(client, headers, ws_id, cid)
    secret = 'password authentication failed for user "svc_admin" at 10.1.2.3'

    class _Boom(_FakeDriver):
        def introspect(self, **_kw):
            raise RuntimeError(secret)

        def read_full(self, **_kw):
            raise RuntimeError(secret)

    monkeypatch.setattr(conn_mod, "get_driver", lambda k: _Boom())
    monkeypatch.setattr(ds_pkg, "get_driver", lambda k: _Boom())
    responses = [
        client.post(f"/api/v1/data-sources/{ds_id}/refresh", headers=headers),
        client.get(f"/api/v1/data-sources/{ds_id}/profile", headers=headers),
        client.post(
            "/api/v1/analyses/run-once",
            headers=headers,
            json={"kind": "ttest", "params": {}, "data_source_id": ds_id},
        ),
    ]
    for r in responses:
        assert r.status_code >= 400
        for leak in ("10.1.2.3", "svc_admin"):
            assert leak not in r.text, r.text
    assert "Authentication failed" in responses[0].text

    # Messages the server wrote itself (query rejected) are passed through as 422.
    class _Rejecting(_FakeDriver):
        def introspect(self, **_kw):
            raise QueryRejectedError("Only SELECT queries are allowed.")

        def read_full(self, **_kw):
            raise QueryRejectedError("Only SELECT queries are allowed.")

    monkeypatch.setattr(conn_mod, "get_driver", lambda k: _Rejecting())
    monkeypatch.setattr(ds_pkg, "get_driver", lambda k: _Rejecting())
    r = client.post(f"/api/v1/data-sources/{ds_id}/refresh", headers=headers)
    assert r.status_code == 422 and "Only SELECT" in r.text


def test_analysis_run_once_checks_the_data_source_workspace(
    client: TestClient, monkeypatch
) -> None:
    from pycaret_server import datasources as ds_pkg

    headers, ws_id, cid = _setup_conn(client, monkeypatch)
    ds_id = _query_source(client, headers, ws_id, cid)
    called: list[int] = []

    class _Spy(_FakeDriver):
        def read_full(self, **_kw):
            called.append(1)
            raise AssertionError("must not run for an outsider")

    monkeypatch.setattr(ds_pkg, "get_driver", lambda k: _Spy())
    outsider = _member_headers(None, "outsider@example.com")
    r = client.post(
        "/api/v1/analyses/run-once",
        headers=outsider,
        json={"kind": "ttest", "params": {}, "data_source_id": ds_id},
    )
    assert r.status_code == 403
    assert called == []


# ---------------------------------------------------------------- BigQuery (mocked client)


class _BqTable:
    def __init__(self, ref: str):
        self.ref = ref
        self.table_type = "TABLE"
        self.num_rows = 7
        self.num_bytes = 50 * 2**30  # far above sql_bigquery_max_bytes_billed


class _BqRows:
    def to_dataframe(self, **_kw):
        import pandas as pd

        return pd.DataFrame({"a": [1, 2]})


class _BqClient:
    """Fake BigQuery client: tables are read with list_rows; any SQL job fails."""

    def __init__(self) -> None:
        self.got_tables: list[str] = []

    def get_table(self, ref, timeout=None):  # noqa: ARG002
        self.got_tables.append(ref)
        return _BqTable(ref)

    def list_rows(self, table, max_results=None, timeout=None):  # noqa: ARG002
        return _BqRows()

    def query(self, *_a, **_kw):
        raise AssertionError("a table preview must not run SQL")


def _bigquery_conn(client: TestClient, monkeypatch, config: dict):
    from pycaret_server.datasources import bigquery_driver

    fake = _BqClient()
    monkeypatch.setattr(bigquery_driver, "_client", lambda config, secret: fake)
    monkeypatch.setattr(bigquery_driver, "_table_reference", lambda p, d, t: f"{p}.{d}.{t}")
    headers = _auth(_bootstrap(client))
    ws_id = _workspace_id(client, headers)
    r = client.post(
        f"/api/v1/workspaces/{ws_id}/connections",
        headers=headers,
        json={"name": "bq", "kind": "bigquery", "config": config},
    )
    assert r.status_code in (200, 201), r.text
    return headers, ws_id, r.json()["id"], fake


def test_bigquery_table_pick_works_without_a_default_dataset(
    client: TestClient, monkeypatch
) -> None:
    headers, ws_id, cid, fake = _bigquery_conn(client, monkeypatch, {"project_id": "proj"})

    r = client.post(
        f"/api/v1/workspaces/{ws_id}/connections/{cid}/preview",
        headers=headers,
        json={"table": "ds2.events", "limit": 5},
    )
    assert r.status_code == 200, r.text
    assert r.json()["row_count"] == 7
    assert fake.got_tables == ["proj.ds2.events"]

    r = client.post(
        f"/api/v1/workspaces/{ws_id}/data-sources/from-connection",
        headers=headers,
        json={"connection_id": cid, "table": "ds2.events"},
    )
    assert r.status_code == 201, r.text
    cfg = r.json()["config"]
    assert cfg["dataset"] == "ds2" and cfg["table"] == "events" and "schema" not in cfg

    seen: dict = {}

    def fake_read_full(self, *, config, secret_value):  # noqa: ARG001
        import pandas as pd

        seen.update(config)
        return pd.DataFrame({"a": [1, 2]})

    from pycaret_server.datasources import bigquery_driver

    monkeypatch.setattr(bigquery_driver.BigQueryDriver, "read_full", fake_read_full)
    r = client.post(f"/api/v1/data-sources/{r.json()['id']}/refresh", headers=headers)
    assert r.status_code == 201, r.text
    assert (seen["project_id"], seen["dataset"], seen["table"]) == ("proj", "ds2", "events")


@pytest.mark.parametrize(
    ("table", "expected"),
    [
        ("ds.t`; DROP TABLE x", "BigQuery table name"),
        ("bad-ds.events", "BigQuery dataset name"),
        ("events", "needs a dataset"),
    ],
)
def test_bigquery_invalid_names_get_a_clear_422(
    client: TestClient, monkeypatch, table: str, expected: str
) -> None:
    headers, ws_id, cid, fake = _bigquery_conn(client, monkeypatch, {"project_id": "proj"})
    r = client.post(
        f"/api/v1/workspaces/{ws_id}/connections/{cid}/preview",
        headers=headers,
        json={"table": table},
    )
    assert r.status_code == 422, r.text
    assert expected in r.json()["detail"]
    assert "server log" not in r.text
    assert fake.got_tables == []  # rejected before any BigQuery call


def test_registering_the_same_table_twice_is_a_409_not_a_500(
    client: TestClient, monkeypatch
) -> None:
    headers, ws_id, cid = _setup_conn(client, monkeypatch)
    url = f"/api/v1/workspaces/{ws_id}/data-sources/from-connection"
    body = {"connection_id": cid, "table": "public.orders"}
    assert client.post(url, headers=headers, json=body).status_code == 201
    again = client.post(url, headers=headers, json=body)
    assert again.status_code == 409, again.text
    assert again.json()["code"] == "data_source_name_already_exists"
    # a blank name falls back to the default, an over-long one is refused
    assert client.post(url, headers=headers, json={**body, "name": "  "}).status_code == 409
    long = client.post(url, headers=headers, json={**body, "name": "n" * 130})
    assert long.status_code == 422
    assert long.json()["code"] == "data_source_name_too_long"


@pytest.mark.parametrize(
    ("query", "code"),
    [
        ("SELECT 1;", "sql_single_statement"),
        ("SELECT 1 -- note", "sql_comments_not_allowed"),
        ("DELETE FROM orders", "sql_only_select"),
        ("SELECT * FROM orders; DROP TABLE orders", "sql_single_statement"),
        ("WITH x AS (SELECT 1) UPDATE t SET a = 1", "sql_forbidden_keyword"),
    ],
)
def test_common_sql_slips_get_coded_errors_with_the_fix(
    client: TestClient, monkeypatch, query: str, code: str
) -> None:
    headers, ws_id, cid = _setup_conn(client, monkeypatch)
    r = client.post(
        f"/api/v1/workspaces/{ws_id}/connections/{cid}/preview",
        headers=headers,
        json={"query": query},
    )
    assert r.status_code == 422, r.text
    assert r.json()["code"] == code


def test_blank_or_overlong_connection_and_secret_names_are_coded_4xx(
    client: TestClient, monkeypatch
) -> None:
    headers, ws_id, _cid = _setup_conn(client, monkeypatch)
    base = f"/api/v1/workspaces/{ws_id}"
    for url, body in (
        (f"{base}/secrets", {"name": "   ", "value": "pw"}),
        (f"{base}/connections", {"name": "   ", "kind": "postgres", "config": {}}),
    ):
        r = client.post(url, headers=headers, json=body)
        assert r.status_code == 400, r.text
    for url, body in (
        (f"{base}/secrets", {"name": "s" * 129, "value": "pw"}),
        (f"{base}/connections", {"name": "c" * 129, "kind": "postgres", "config": {}}),
    ):
        r = client.post(url, headers=headers, json=body)
        assert r.status_code == 422, r.text
        assert r.json()["code"] == "data_source_name_too_long"
