"""Oracle driver tests.

When ``oracledb`` is installed (the `oracle` extra), URL-building is also
tested against the real dialect; that one test skips when the extra is
absent. ``list_tables``/``introspect``/
``read_full`` use the same monkeypatched-``create_engine`` technique as
the other SQL drivers — no live Oracle instance needed.
"""

from __future__ import annotations

import pytest
import sqlalchemy
from sqlalchemy import create_engine as real_create_engine

from pycaret_server.datasources import sql_guard
from pycaret_server.datasources._sql_common import render_url
from pycaret_server.datasources.oracle_driver import (
    OracleDriver,
    _build_url,
    _owner,
)


def test_build_url_service_name_form():
    url = _build_url(
        {"host": "ora.internal", "port": 1521, "user": "app", "service_name": "ORCLPDB1"},
        "s3cret",
    )
    assert render_url(url) == "oracle+oracledb://app:s3cret@ora.internal:1521?service_name=ORCLPDB1"


def test_build_url_sid_form():
    url = _build_url({"host": "ora.internal", "user": "app", "sid": "ORCL"}, None)
    assert render_url(url) == "oracle+oracledb://app@ora.internal:1521/ORCL"


def test_build_url_service_name_wins_over_sid():
    url = _build_url({"user": "app", "service_name": "SVC", "sid": "SID"}, None)
    assert "service_name=SVC" in render_url(url)


def test_build_url_encodes_reserved_characters_in_password():
    """A password containing URL-reserved characters (``@``, ``:``,
    ``/``, ``%``) must not corrupt the connection URL -- it needs to be
    percent-encoded before interpolation, otherwise ``make_url`` misparses
    the host/port (or worse, silently connects with the wrong password)."""
    from sqlalchemy.engine import make_url

    url = _build_url(
        {"host": "ora.internal", "port": 1521, "user": "app", "service_name": "ORCLPDB1"},
        "p@ss:word/x%y",
    )
    parsed = make_url(url)
    assert parsed.password == "p@ss:word/x%y"
    assert parsed.username == "app"
    assert parsed.host == "ora.internal"
    assert parsed.port == 1521


def test_build_url_encodes_reserved_characters_in_username():
    from sqlalchemy.engine import make_url

    url = _build_url(
        {"host": "ora.internal", "user": "a@b:c/d", "service_name": "ORCLPDB1"},
        "pw",
    )
    parsed = make_url(url)
    assert parsed.username == "a@b:c/d"


def test_build_url_missing_both_raises():
    from pycaret_server.datasources.base import DatasourceDriverError

    try:
        _build_url({"user": "app"}, None)
        raise AssertionError("expected DatasourceDriverError")
    except DatasourceDriverError:
        pass


def test_build_url_missing_user_raises():
    from pycaret_server.datasources.base import DatasourceDriverError

    try:
        _build_url({"service_name": "SVC"}, None)
        raise AssertionError("expected DatasourceDriverError")
    except DatasourceDriverError:
        pass


def test_owner_defaults_to_upper_user():
    assert _owner({"user": "app"}) == "APP"
    assert _owner({"user": "app", "schema": "reporting"}) == "reporting"


def test_real_dialect_parses_the_url():
    """Needs the `oracle` extra: SQLAlchemy imports the DBAPI module while
    resolving the dialect."""
    pytest.importorskip("oracledb")

    eng = real_create_engine(_build_url({"user": "app", "service_name": "ORCLPDB1"}, "pw"))
    assert eng.dialect.name == "oracle"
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


def test_list_tables_filters_by_owner(monkeypatch):
    fake_engine = _FakeEngine([("APP", "ORDERS"), ("APP", "CUSTOMERS")])
    monkeypatch.setattr(sqlalchemy, "create_engine", lambda *_a, **_kw: fake_engine)

    driver = OracleDriver()
    tables = driver.list_tables(
        config={"user": "app", "service_name": "ORCLPDB1"}, secret_value="pw"
    )

    assert tables == ["APP.ORDERS", "APP.CUSTOMERS"]
    sql_text, params = fake_engine._conn.calls[0]
    assert "all_tables" in sql_text
    assert params == {"owner": "APP"}


def test_paginate_appends_fetch_first():
    from pycaret_server.datasources.oracle_driver import _paginate

    assert _paginate("SELECT * FROM t", 5) == "SELECT * FROM t FETCH FIRST 5 ROWS ONLY"


def test_introspect_and_read_full_shape_the_dataframe(monkeypatch):
    from pycaret_server.datasources import oracle_driver

    sqlite_engine = real_create_engine("sqlite:///:memory:")
    with sqlite_engine.begin() as conn:
        conn.exec_driver_sql("CREATE TABLE t (id INTEGER, name TEXT)")
        conn.exec_driver_sql("INSERT INTO t VALUES (1, 'a'), (2, 'b')")
    monkeypatch.setattr(sqlalchemy, "create_engine", lambda *_a, **_kw: sqlite_engine)
    # SQLite doesn't understand "FETCH FIRST n ROWS ONLY" (Oracle-specific
    # — already covered by test_paginate_appends_fetch_first above); swap
    # in a LIMIT equivalent so this test can focus on DataFrame-shaping.
    monkeypatch.setattr(oracle_driver, "_paginate", lambda q, n: f"{q} LIMIT {n}")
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

    driver = OracleDriver()
    config = {"user": "app", "service_name": "ORCLPDB1", "query": "SELECT * FROM t"}

    df = driver.read_full(config=config, secret_value=None)
    assert list(df.columns) == ["id", "name"]
    assert len(df) == 2

    schema = driver.introspect(config=config, secret_value=None, sample_rows=1)
    assert schema.row_count == 2
    assert len(schema.sample_rows) == 1
