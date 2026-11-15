"""Snowflake driver tests.

Like BigQuery, this doesn't go through SQLAlchemy — the connector owns
the whole query -> DataFrame path. ``_connect()`` is factored out so
tests can monkeypatch it with a fake connection/cursor, independent of
whether ``snowflake-connector-python`` is installed. Verifies query/
config wiring and DataFrame shaping; does NOT verify against a real
Snowflake warehouse (needs real credentials, which this repo's tests
never use).
"""

from __future__ import annotations

import pandas as pd
import pytest

from pycaret_server.datasources import snowflake_driver, sql_guard
from pycaret_server.datasources.base import DatasourceDriverError
from pycaret_server.datasources.snowflake_driver import (
    SnowflakeDriver,
    _resolve_query,
)


def test_resolve_query_prefers_explicit_query():
    assert _resolve_query({"query": "SELECT 1"}) == "SELECT 1"


def test_resolve_query_quotes_schema_and_table():
    q = _resolve_query({"table": "orders", "schema": "public"})
    assert q == 'SELECT * FROM "public"."orders"'


def test_resolve_query_table_only():
    q = _resolve_query({"table": "orders"})
    assert q == 'SELECT * FROM "orders"'


def test_resolve_query_requires_table_or_query():
    try:
        _resolve_query({})
        raise AssertionError("expected DatasourceDriverError")
    except DatasourceDriverError:
        pass


class _FakeCursor:
    def __init__(self, conn: _FakeConnection):
        self._conn = conn
        self._last_sql: str | None = None
        self.description: list[tuple] = []
        self._fetchall_result: list = []
        self._fetchone_result: tuple | None = None

    def execute(self, sql: str, **_kw):
        self._conn.executed.append(sql)
        self._last_sql = sql
        if sql.strip().upper().startswith("SHOW TABLES"):
            self.description = [
                ("created_on",),
                ("name",),
                ("kind",),
                ("database_name",),
                ("schema_name",),
            ]
            self._fetchall_result = [
                ("2024-01-01", "ORDERS", "TABLE", "DB", "PUBLIC"),
                ("2024-01-01", "CUSTOMERS", "TABLE", "DB", "PUBLIC"),
            ]
        elif "COUNT(*)" in sql:
            self._fetchone_result = (3,)
        return self

    def fetchall(self):
        return self._fetchall_result

    def fetchone(self):
        return self._fetchone_result

    def fetch_pandas_all(self):
        return self._conn.df

    def close(self):
        pass


class _FakeConnection:
    def __init__(self, df: pd.DataFrame):
        self.df = df
        self.executed: list[str] = []
        self.closed = False

    def cursor(self):
        return _FakeCursor(self)

    def close(self):
        self.closed = True


@pytest.fixture
def fake_conn(monkeypatch):
    df = pd.DataFrame({"id": [1, 2, 3], "name": ["a", "b", "c"]})
    conn = _FakeConnection(df)
    monkeypatch.setattr(snowflake_driver, "_connect", lambda config, secret: conn)
    return conn


def test_read_full_executes_resolved_query(fake_conn):
    driver = SnowflakeDriver()
    df = driver.read_full(config={"table": "orders", "schema": "public"}, secret_value="pw")
    assert list(df.columns) == ["id", "name"]
    # Table mode runs under the session guards and the row cap (audit DC-8).
    guards = list(sql_guard.session_guard_statements("snowflake"))
    cap = sql_guard.max_rows()
    assert fake_conn.executed == [
        *guards,
        sql_guard.limited_select("snowflake", 'SELECT * FROM "public"."orders"', cap + 1),
    ]
    assert fake_conn.closed


def test_introspect_shapes_schema_description(fake_conn):
    driver = SnowflakeDriver()
    schema = driver.introspect(config={"table": "orders"}, secret_value="pw", sample_rows=5)
    assert schema.row_count == 3
    assert {c["name"] for c in schema.columns} == {"id", "name"}
    assert len(schema.sample_rows) == 3


def test_list_tables_parses_show_tables(fake_conn):
    driver = SnowflakeDriver()
    tables = driver.list_tables(config={"database": "DB"}, secret_value="pw")
    assert tables == ["PUBLIC.ORDERS", "PUBLIC.CUSTOMERS"]
    assert fake_conn.executed == ['SHOW TABLES IN "DB"']


def test_list_tables_scoped_to_schema(fake_conn):
    driver = SnowflakeDriver()
    driver.list_tables(config={"database": "DB", "schema": "PUBLIC"}, secret_value="pw")
    assert fake_conn.executed == ['SHOW TABLES IN "DB"."PUBLIC"']


@pytest.mark.parametrize(
    "config",
    [
        {"database": 'DB"; DROP DATABASE X; --'},
        {"database": 'DB"'},
        {"database": "DB", "schema": 'PUBLIC" ; SELECT 1 --'},
        {"database": "DB\x00"},
        {"database": "DB", "schema": "P\nX"},
    ],
)
def test_list_tables_rejects_quotes_in_database_and_schema(fake_conn, config):
    with pytest.raises(DatasourceDriverError):
        SnowflakeDriver().list_tables(config=config, secret_value="pw")
    assert fake_conn.executed == []


def test_list_tables_requires_database():
    driver = SnowflakeDriver()
    try:
        driver.list_tables(config={}, secret_value="pw")
        raise AssertionError("expected DatasourceDriverError")
    except DatasourceDriverError:
        pass


def test_test_connection_ok_and_error(monkeypatch):
    df = pd.DataFrame({"x": [1]})
    conn = _FakeConnection(df)
    monkeypatch.setattr(snowflake_driver, "_connect", lambda config, secret: conn)

    driver = SnowflakeDriver()
    ok, err = driver.test_connection(config={}, secret_value="pw")
    assert ok
    assert err is None
    assert conn.closed

    def _boom(*_a, **_kw):
        raise RuntimeError("bad account")

    monkeypatch.setattr(snowflake_driver, "_connect", _boom)
    ok, err = driver.test_connection(config={}, secret_value="pw")
    assert not ok
    assert "bad account" in err


def test_connect_requires_account_and_user():
    # `_connect()` imports `snowflake.connector` before it validates the
    # config, so this needs the `snowflake` extra to reach the assertion.
    pytest.importorskip("snowflake.connector")

    try:
        snowflake_driver._connect({}, "pw")
        raise AssertionError("expected DatasourceDriverError")
    except DatasourceDriverError:
        pass
