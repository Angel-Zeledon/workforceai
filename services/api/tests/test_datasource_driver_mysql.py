"""MySQL driver tests.

When ``pymysql`` is installed (the `mysql` extra), URL-building is also
tested against the real dialect (``create_engine`` parses the URL without
opening a network connection); that one test skips when the extra is
absent, since it's the only thing here that needs it.
``list_tables``/``introspect``/
``read_full`` are tested by monkeypatching ``sqlalchemy.create_engine``
— the driver's lazy ``from sqlalchemy import create_engine`` re-resolves
the patched attribute at call time, so no live MySQL server is needed:

- a "spy" fake engine/connection asserts the *exact* SQL text + params
  ``list_tables`` sends.
- a real in-memory SQLite engine (portable ``config['query']`` only)
  verifies ``introspect``/``read_full`` shape the DataFrame correctly.

This is a connection-string + query-shape test, not a live-database
test — verifying against a real MySQL instance needs real credentials,
which this repo's test suite deliberately never uses.
"""

from __future__ import annotations

import pytest
import sqlalchemy
from sqlalchemy import create_engine as real_create_engine

from pycaret_server.datasources import sql_guard
from pycaret_server.datasources._sql_common import render_url
from pycaret_server.datasources.mysql_driver import MySQLDriver, _build_url


def test_build_url_with_password():
    url = _build_url(
        {"host": "db.internal", "port": 3306, "database": "orders", "user": "app"},
        "s3cret",
    )
    assert render_url(url) == "mysql+pymysql://app:s3cret@db.internal:3306/orders"


def test_build_url_defaults_port_and_user():
    url = _build_url({"database": "orders"}, None)
    assert render_url(url) == "mysql+pymysql://root@localhost:3306/orders"


def test_build_url_encodes_reserved_characters_in_password():
    """A password containing URL-reserved characters (``@``, ``:``,
    ``/``, ``%``) must not corrupt the connection URL -- it needs to be
    percent-encoded before interpolation, otherwise ``make_url`` misparses
    the host/port (or worse, silently connects with the wrong password)."""
    from sqlalchemy.engine import make_url

    url = _build_url(
        {"host": "db.internal", "port": 3306, "database": "orders", "user": "app"},
        "p@ss:word/x%y",
    )
    parsed = make_url(url)
    assert parsed.password == "p@ss:word/x%y"
    assert parsed.username == "app"
    assert parsed.host == "db.internal"
    assert parsed.port == 3306
    assert parsed.database == "orders"


def test_build_url_encodes_reserved_characters_in_username():
    from sqlalchemy.engine import make_url

    url = _build_url(
        {"host": "db.internal", "database": "orders", "user": "a@b:c/d"},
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
    """Sanity check: the real pymysql dialect accepts the URL we build
    (no network I/O — create_engine is lazy). Needs the `mysql` extra:
    SQLAlchemy imports the DBAPI module while resolving the dialect."""
    pytest.importorskip("pymysql")

    eng = real_create_engine(_build_url({"database": "orders"}, "pw"))
    assert eng.dialect.name == "mysql"
    eng.dispose()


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


def test_list_tables_queries_information_schema(monkeypatch):
    fake_engine = _FakeEngine([("orders", "line_items"), ("orders", "customers")])
    monkeypatch.setattr(sqlalchemy, "create_engine", lambda *_a, **_kw: fake_engine)

    driver = MySQLDriver()
    tables = driver.list_tables(config={"database": "orders", "host": "h"}, secret_value="pw")

    assert tables == ["orders.line_items", "orders.customers"]
    sql_text, params = fake_engine._conn.calls[0]
    assert "information_schema.tables" in sql_text
    assert "table_schema = :schema" in sql_text
    assert params == {"schema": "orders"}


def test_list_tables_requires_database():
    from pycaret_server.datasources.base import DatasourceDriverError

    driver = MySQLDriver()
    try:
        driver.list_tables(config={}, secret_value=None)
        raise AssertionError("expected DatasourceDriverError")
    except DatasourceDriverError:
        pass


def test_introspect_and_read_full_shape_the_dataframe(monkeypatch):
    """Route the driver at a real in-memory SQLite engine (portable SQL
    via config['query']) to verify DataFrame shaping without a live
    MySQL server."""
    sqlite_engine = real_create_engine("sqlite:///:memory:")
    with sqlite_engine.begin() as conn:
        conn.exec_driver_sql("CREATE TABLE t (id INTEGER, name TEXT)")
        conn.exec_driver_sql("INSERT INTO t VALUES (1, 'a'), (2, 'b'), (3, NULL)")
    monkeypatch.setattr(sqlalchemy, "create_engine", lambda *_a, **_kw: sqlite_engine)

    # SQLite has no read-only transactions / session timeouts / extended protocol;
    # those guards are asserted in test_sql_guard.py. Only DataFrame shaping matters here.
    monkeypatch.setattr(sql_guard, "session_guard_statements", lambda _d: [])
    monkeypatch.setattr(sql_guard, "prepare_raw_connection", lambda *_a: None)
    monkeypatch.setattr(
        sql_guard, "execute_single_statement", lambda cur, _d, sql: cur.execute(sql)
    )

    driver = MySQLDriver()
    config = {"database": "orders", "query": "SELECT * FROM t"}

    df = driver.read_full(config=config, secret_value=None)
    assert list(df.columns) == ["id", "name"]
    assert len(df) == 3

    schema = driver.introspect(config=config, secret_value=None, sample_rows=2)
    assert schema.row_count == 3
    assert len(schema.sample_rows) == 2
    assert {c["name"] for c in schema.columns} == {"id", "name"}


def test_test_connection_ok_and_error(monkeypatch):
    sqlite_engine = real_create_engine("sqlite:///:memory:")
    monkeypatch.setattr(sqlalchemy, "create_engine", lambda *_a, **_kw: sqlite_engine)

    driver = MySQLDriver()
    ok, err = driver.test_connection(config={"database": "orders"}, secret_value=None)
    assert ok
    assert err is None

    def _boom(*_a, **_kw):
        raise RuntimeError("connection refused")

    monkeypatch.setattr(sqlalchemy, "create_engine", _boom)
    ok, err = driver.test_connection(config={"database": "orders"}, secret_value=None)
    assert not ok
    assert "connection refused" in err
