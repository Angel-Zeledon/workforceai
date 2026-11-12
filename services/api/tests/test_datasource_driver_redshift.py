"""Redshift driver tests.

``RedshiftDriver`` is a thin subclass of ``PostgresDriver`` (see
``redshift_driver.py`` — Redshift is wire-compatible with Postgres for
ordinary SQL). These tests confirm the subclass actually overrides what
it's supposed to (kind, default port) and that every inherited method
still works — using the exact same monkeypatched-``create_engine``
technique as the Postgres/MySQL/SQL-Server driver tests.
"""

from __future__ import annotations

import pytest
import sqlalchemy
from sqlalchemy import create_engine as real_create_engine

from pycaret_server.datasources import sql_guard
from pycaret_server.datasources._sql_common import render_url
from pycaret_server.datasources.postgres_driver import PostgresDriver
from pycaret_server.datasources.redshift_driver import RedshiftDriver


def test_kind_and_default_port():
    driver = RedshiftDriver()
    assert driver.kind == "redshift"
    assert driver.DEFAULT_PORT == 5439
    # Doesn't clobber the base class' default for actual Postgres.
    assert PostgresDriver.DEFAULT_PORT == 5432


def test_url_uses_redshift_default_port():
    driver = RedshiftDriver()
    url = driver._url({"database": "analytics", "user": "app"}, "pw")
    assert render_url(url) == "postgresql+psycopg://app:pw@localhost:5439/analytics"


def test_url_explicit_port_overrides_default():
    driver = RedshiftDriver()
    url = driver._url({"database": "analytics", "user": "app", "port": 5555}, "pw")
    assert ":5555/" in render_url(url)


def test_real_dialect_parses_the_url():
    """Needs the `postgres` extra (Redshift reuses psycopg): SQLAlchemy
    imports the DBAPI module while resolving the dialect."""
    pytest.importorskip("psycopg")

    driver = RedshiftDriver()
    eng = real_create_engine(driver._url({"database": "analytics"}, "pw"))
    assert eng.dialect.name == "postgresql"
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


def test_list_tables_inherited_from_postgres_driver(monkeypatch):
    fake_engine = _FakeEngine([("public", "events")])
    monkeypatch.setattr(sqlalchemy, "create_engine", lambda *_a, **_kw: fake_engine)

    driver = RedshiftDriver()
    tables = driver.list_tables(config={"database": "analytics"}, secret_value="pw")
    assert tables == ["public.events"]


def test_introspect_and_read_full_shape_the_dataframe(monkeypatch):
    sqlite_engine = real_create_engine("sqlite:///:memory:")
    with sqlite_engine.begin() as conn:
        conn.exec_driver_sql("CREATE TABLE t (id INTEGER, name TEXT)")
        conn.exec_driver_sql("INSERT INTO t VALUES (1, 'a'), (2, 'b'), (3, 'c')")
    monkeypatch.setattr(sqlalchemy, "create_engine", lambda *_a, **_kw: sqlite_engine)
    # SQLite has no read-only transactions / session timeouts / extended protocol;
    # those guards are asserted in test_sql_guard.py. Only DataFrame shaping matters here.
    monkeypatch.setattr(sql_guard, "session_guard_statements", lambda _d: [])
    monkeypatch.setattr(sql_guard, "prepare_raw_connection", lambda *_a: None)
    monkeypatch.setattr(
        sql_guard, "execute_single_statement", lambda cur, _d, sql: cur.execute(sql)
    )

    driver = RedshiftDriver()
    config = {"database": "analytics", "query": "SELECT * FROM t"}

    df = driver.read_full(config=config, secret_value=None)
    assert len(df) == 3

    schema = driver.introspect(config=config, secret_value=None, sample_rows=2)
    assert schema.row_count == 3
    assert len(schema.sample_rows) == 2
