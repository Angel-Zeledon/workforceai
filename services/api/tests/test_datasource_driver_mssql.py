"""SQL Server driver tests.

When ``pyodbc`` is installed (the `sqlserver` extra), URL-building is
also tested against the real dialect; that one test skips when the extra
is absent. ``list_tables``/``introspect``/
``read_full`` are tested by monkeypatching ``sqlalchemy.create_engine``
— same technique as the MySQL tests — so no live SQL Server instance or
system ODBC driver manager is needed.
"""

from __future__ import annotations

import pytest
import sqlalchemy
from sqlalchemy import create_engine as real_create_engine

from pycaret_server.datasources import mssql_driver, sql_guard
from pycaret_server.datasources._sql_common import render_url
from pycaret_server.datasources.mssql_driver import (
    SqlServerDriver,
    _build_url,
    _inject_top,
)


def test_build_url_encodes_driver_name_and_tls_flags():
    url = _build_url(
        {"host": "sql.internal", "port": 1433, "database": "orders", "user": "app"},
        "s3cret",
    )
    assert render_url(url).startswith("mssql+pyodbc://app:s3cret@sql.internal:1433/orders?")
    assert "driver=ODBC+Driver+18+for+SQL+Server" in render_url(url)
    assert "Encrypt=yes" in render_url(url)
    assert "TrustServerCertificate=no" in render_url(url)


def test_build_url_custom_driver_and_tls_overrides():
    url = _build_url(
        {
            "database": "orders",
            "driver": "FreeTDS",
            "encrypt": False,
            "trust_server_certificate": True,
        },
        None,
    )
    assert "driver=FreeTDS" in render_url(url)
    assert "Encrypt=no" in render_url(url)
    assert "TrustServerCertificate=yes" in render_url(url)


def test_build_url_encodes_reserved_characters_in_password():
    """A password containing URL-reserved characters (``@``, ``:``,
    ``/``, ``%``) must not corrupt the connection URL -- it needs to be
    percent-encoded before interpolation, otherwise ``make_url`` misparses
    the host/port (or worse, silently connects with the wrong password)."""
    from sqlalchemy.engine import make_url

    url = _build_url(
        {"host": "sql.internal", "port": 1433, "database": "orders", "user": "app"},
        "p@ss:word/x%y",
    )
    parsed = make_url(url)
    assert parsed.password == "p@ss:word/x%y"
    assert parsed.username == "app"
    assert parsed.host == "sql.internal"
    assert parsed.port == 1433
    assert parsed.database == "orders"


def test_build_url_encodes_reserved_characters_in_username():
    from sqlalchemy.engine import make_url

    url = _build_url(
        {"host": "sql.internal", "database": "orders", "user": "a@b:c/d"},
        "pw",
    )
    parsed = make_url(url)
    assert parsed.username == "a@b:c/d"


def test_build_url_missing_database_raises():
    from pycaret_server.datasources.base import DatasourceDriverError

    try:
        _build_url({}, None)
        raise AssertionError("expected DatasourceDriverError")
    except DatasourceDriverError:
        pass


def test_real_dialect_parses_the_url():
    """Needs the `sqlserver` extra: SQLAlchemy imports the DBAPI module
    while resolving the dialect."""
    pytest.importorskip("pyodbc")

    eng = real_create_engine(_build_url({"database": "orders"}, "pw"))
    assert eng.dialect.name == "mssql"
    eng.dispose()


def test_inject_top_rewrites_leading_select():
    assert _inject_top("SELECT * FROM t", 5) == "SELECT TOP 5 * FROM t"
    assert _inject_top("select id from t", 5) == "SELECT TOP 5 id from t"


def test_inject_top_leaves_non_select_alone():
    q = "WITH cte AS (SELECT 1) SELECT * FROM cte"
    assert _inject_top(q, 5) == q


class _FakeCursorResult:
    def __init__(self, rows):
        self._rows = rows

    def all(self):
        return self._rows


class _FakeConnection:
    def __init__(self, rows):
        self._rows = rows
        self.calls: list[tuple[str, dict]] = []

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def execute(self, stmt, params=None):
        self.calls.append((str(stmt), params or {}))
        return _FakeCursorResult(self._rows)


class _FakeEngine:
    def __init__(self, rows):
        self._conn = _FakeConnection(rows)

    def connect(self):
        return self._conn


def test_list_tables_defaults_schema_to_dbo(monkeypatch):
    fake_engine = _FakeEngine([("dbo", "orders"), ("dbo", "customers")])
    monkeypatch.setattr(sqlalchemy, "create_engine", lambda *_a, **_kw: fake_engine)

    driver = SqlServerDriver()
    tables = driver.list_tables(config={"database": "orders"}, secret_value="pw")

    assert tables == ["dbo.orders", "dbo.customers"]
    sql_text, params = fake_engine._conn.calls[0]
    assert "information_schema.tables" in sql_text
    assert params == {"schema": "dbo"}


def test_introspect_and_read_full_shape_the_dataframe(monkeypatch):
    sqlite_engine = real_create_engine("sqlite:///:memory:")
    with sqlite_engine.begin() as conn:
        conn.exec_driver_sql("CREATE TABLE t (id INTEGER, name TEXT)")
        conn.exec_driver_sql("INSERT INTO t VALUES (1, 'a'), (2, 'b')")
    monkeypatch.setattr(sqlalchemy, "create_engine", lambda *_a, **_kw: sqlite_engine)
    # SQLite has no ``TOP`` (that's T-SQL-specific — already covered by
    # test_inject_top_rewrites_leading_select above); swap in a LIMIT
    # equivalent so this test can focus on DataFrame-shaping instead.
    monkeypatch.setattr(mssql_driver, "_inject_top", lambda q, n: f"{q} LIMIT {n}")

    # SQLite has no read-only transactions / session timeouts / extended protocol;
    # those guards are asserted in test_sql_guard.py. Only DataFrame shaping matters here.
    monkeypatch.setattr(sql_guard, "session_guard_statements", lambda _d: [])
    monkeypatch.setattr(sql_guard, "prepare_raw_connection", lambda *_a: None)
    monkeypatch.setattr(
        sql_guard, "execute_single_statement", lambda cur, _d, sql: cur.execute(sql)
    )
    monkeypatch.setattr(
        sql_guard, "limited_select", lambda _d, q, n: f"SELECT * FROM ({q}) AS _pc_src LIMIT {n}"
    )
    monkeypatch.setattr(
        sql_guard, "counted_select", lambda _d, q: f"SELECT COUNT(*) AS c FROM ({q}) AS _pc_src"
    )

    driver = SqlServerDriver()
    config = {"database": "orders", "query": "SELECT * FROM t"}

    df = driver.read_full(config=config, secret_value=None)
    assert list(df.columns) == ["id", "name"]
    assert len(df) == 2

    schema = driver.introspect(config=config, secret_value=None, sample_rows=1)
    # The query runs as a derived table (SELECT TOP (n) * FROM (...)), so it has a count.
    assert schema.row_count == 2
    assert len(schema.sample_rows) == 1
