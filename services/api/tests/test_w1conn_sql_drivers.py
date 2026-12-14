"""Drivers of mariadb / sqlite / duckdb / clickhouse / trino / presto / odbc (w1-connectors).

Unit tests use fakes. SQLite is real (stdlib); DuckDB is real when installed. Two opt-in tests
need a container:

* ``TEST_MARIADB_URL=mariadb://user:password@host:3306/database``
* ``TEST_CLICKHOUSE_URL=clickhouse://user:password@host:8123/database``
"""

from __future__ import annotations

import os
import shutil
import sqlite3
import tempfile
from typing import Any
from urllib.parse import urlsplit

import pytest

from pycaret_server.connectors import errors, netutil
from pycaret_server.connectors.sql import _util, odbc
from pycaret_server.connectors.sql.clickhouse import ClickHouseDriver
from pycaret_server.connectors.sql.mariadb import MariaDBDriver
from pycaret_server.connectors.sql.odbc import OdbcDriver
from pycaret_server.connectors.sql.sqlite import SqliteDriver
from pycaret_server.connectors.sql.trino import PrestoDriver, TrinoDriver
from pycaret_server.datasources.base import DatasourceDriverError
from pycaret_server.datasources.object_errors import IntegrationError
from pycaret_server.datasources.sql_guard import QueryRejectedError


def _spec_kinds() -> set[str]:
    from pycaret_server.connectors.catalog_sql import SPECS

    return {s.kind for s in SPECS}


def test_catalog_and_drivers_match() -> None:
    from pycaret_server.connectors import drivers_sql

    assert set(drivers_sql.build()) == _spec_kinds() == {
        "mariadb", "sqlite", "duckdb", "clickhouse", "trino", "presto", "odbc"
    }


def test_registered_in_the_one_registry() -> None:
    from pycaret_server.datasources import list_kinds

    assert {"mariadb", "sqlite", "duckdb", "clickhouse", "trino", "presto", "odbc"} <= set(list_kinds())


# ---------------------------------------------------------------- SQLite (real)


@pytest.fixture
def sqlite_file(tmp_path, monkeypatch):
    master = tmp_path / "master.sqlite"
    con = sqlite3.connect(master)
    con.executescript(
        "CREATE TABLE orders (id INTEGER PRIMARY KEY, total REAL NOT NULL, note TEXT);"
        "INSERT INTO orders VALUES (1, 10.5, 'a'), (2, 20.0, NULL), (3, 30.25, 'c');"
        "CREATE VIEW big AS SELECT * FROM orders WHERE total > 15;"
    )
    con.commit()
    con.close()

    def fake(config: dict[str, Any], suffix: str) -> str:
        fd, path = tempfile.mkstemp(suffix=suffix)
        os.close(fd)
        shutil.copy(master, path)
        return path

    monkeypatch.setattr(_util, "materialize_upload", fake)
    return master


def test_sqlite_lists_describes_previews(sqlite_file) -> None:
    d = SqliteDriver()
    cfg: dict[str, Any] = {"database_file": "x"}
    d.check_connection(config=cfg, secret_value=None)
    assert d.list_tables(config=cfg, secret_value=None) == ["big", "orders"]
    cols = d.describe_table(config=cfg, secret_value=None, table="orders")
    assert [(c["name"], c["nullable"]) for c in cols] == [("id", True), ("total", False), ("note", True)]
    desc = d.introspect(config={**cfg, "table": "orders"}, secret_value=None, sample_rows=2)
    assert desc.row_count == 3 and len(desc.sample_rows or []) == 2


def test_sqlite_query_and_row_cap(sqlite_file) -> None:
    pd = pytest.importorskip("pandas")
    d = SqliteDriver()
    cfg = {"database_file": "x", "query": "SELECT id, total FROM orders WHERE total > 15"}
    df = d.read_full(config=cfg, secret_value=None)
    assert list(df["id"]) == [2, 3]
    with pytest.raises(Exception, match="more than 2 rows"):
        d.read_full(config={"database_file": "x", "table": "orders", "_row_cap": 2}, secret_value=None)
    assert len(d.read_full(config={"database_file": "x", "table": "orders", "limit": 2}, secret_value=None)) == 2
    assert isinstance(df, pd.DataFrame)


def test_sqlite_incremental_pushdown(sqlite_file) -> None:
    pytest.importorskip("pandas")
    d = SqliteDriver()
    cfg = {"database_file": "x", "table": "orders", "_increment": {"key": "id", "after": 1}}
    assert list(d.read_full(config=cfg, secret_value=None)["id"]) == [2, 3]


def test_sqlite_is_read_only(sqlite_file) -> None:
    d = SqliteDriver()
    conn = d._connect({"database_file": "x"}, None)
    try:
        cur = conn.cursor()
        with pytest.raises(sqlite3.OperationalError):
            cur.execute("DELETE FROM orders")
    finally:
        conn.close()


def test_sqlite_refuses_hostile_queries(sqlite_file) -> None:
    d = SqliteDriver()
    for q in ("SELECT 1; DROP TABLE orders", "ATTACH 'x' AS y", "SELECT load_extension('x')"):
        with pytest.raises(QueryRejectedError):
            d.introspect(config={"database_file": "x", "query": q}, secret_value=None)


def test_database_file_is_never_a_raw_path() -> None:
    from pycaret_server.datasources.uploads import UPLOAD_WORKSPACE_KEY

    with pytest.raises(IntegrationError):
        _util.materialize_upload({UPLOAD_WORKSPACE_KEY: "ws1", "database_file": "/etc/passwd"}, ".sqlite")
    with pytest.raises(IntegrationError):
        _util.materialize_upload({UPLOAD_WORKSPACE_KEY: "ws1"}, ".sqlite")
    # no server-stamped workspace: refused before any file is looked at
    with pytest.raises(DatasourceDriverError):
        _util.materialize_upload({"database_file": "data-sources/ws1/x.sqlite"}, ".sqlite")


def test_duckdb_real(sqlite_file, tmp_path, monkeypatch) -> None:
    duckdb = pytest.importorskip("duckdb")
    pytest.importorskip("pandas")
    from pycaret_server.connectors.sql.duckdb import DuckDbDriver

    master = tmp_path / "m.duckdb"
    con = duckdb.connect(str(master))
    con.execute("CREATE TABLE t AS SELECT range AS id FROM range(5)")
    con.close()

    def fake(config: dict[str, Any], suffix: str) -> str:
        fd, path = tempfile.mkstemp(suffix=suffix)
        os.close(fd)
        shutil.copy(master, path)
        return path

    monkeypatch.setattr(_util, "materialize_upload", fake)
    d = DuckDbDriver()
    cfg = {"database_file": "x"}
    assert d.list_tables(config=cfg, secret_value=None) == ["t"]
    assert len(d.read_full(config={**cfg, "table": "t"}, secret_value=None)) == 5
    with pytest.raises(QueryRejectedError):
        d.introspect(config={**cfg, "query": "SELECT * FROM read_csv('/etc/passwd')"}, secret_value=None)
    conn = d._connect(cfg, None)
    try:
        with pytest.raises(Exception):
            conn.cursor().execute("SELECT * FROM read_csv('/etc/passwd')")
    finally:
        conn.close()


# ---------------------------------------------------------------- fakes


class _Cur:
    def __init__(self, conn: _Conn) -> None:
        self.conn = conn
        self.description: list[tuple[str]] | None = None
        self._rows: list[tuple] = []

    def execute(self, sql: str, *a: Any) -> None:
        self.conn.executed.append(sql)
        if "COUNT(*)" in sql:
            self.description, self._rows = [("c",)], [(42,)]
        elif "information_schema.tables" in sql:
            self.description, self._rows = [("s",), ("t",)], [("public", "a"), ("public", "b")]
        elif "information_schema.columns" in sql:
            self.description, self._rows = [("n",), ("t",), ("x",)], [("id", "bigint", "NO"), ("v", "varchar", "YES")]
        else:
            self.description, self._rows = [("id",), ("v",)], [(1, "a"), (2, "b"), (3, "c")]

    def fetchmany(self, n: int) -> list[tuple]:
        return self._rows[:n]

    def fetchall(self) -> list[tuple]:
        return self._rows

    def fetchone(self) -> tuple | None:
        return self._rows[0] if self._rows else None

    def close(self) -> None:
        pass


class _Conn:
    def __init__(self) -> None:
        self.executed: list[str] = []
        self.closed = False

    def cursor(self) -> _Cur:
        return _Cur(self)

    def rollback(self) -> None:
        pass

    def close(self) -> None:
        self.closed = True


def test_trino_checks_egress_and_builds_connection(monkeypatch) -> None:
    seen: dict[str, Any] = {}
    monkeypatch.setattr(netutil, "check_host_port", lambda h, p=None: seen.update(host=h, port=p) or h)
    conn = _Conn()

    class FakeApi:
        @staticmethod
        def connect(**kw: Any) -> _Conn:
            seen["kw"] = kw
            return conn

    d = TrinoDriver()
    monkeypatch.setattr(d, "_dbapi", lambda: FakeApi)
    monkeypatch.setattr(d, "_auth", lambda u, p: ("auth", u, p))
    cfg = {"host": "trino.example.com", "catalog": "hive", "schema": "web", "user": "ann"}
    d.check_connection(config=cfg, secret_value="pw")
    assert seen["host"] == "trino.example.com"
    kw = seen["kw"]
    assert kw["http_scheme"] == "https" and kw["auth"] == ("auth", "ann", "pw")
    assert kw["session_properties"]["query_max_run_time"].endswith("s")
    assert d.list_tables(config=cfg, secret_value="pw") == ["public.a", "public.b"]
    assert conn.closed


def test_trino_refuses_password_over_http_and_missing_catalog(monkeypatch) -> None:
    monkeypatch.setattr(netutil, "check_host_port", lambda h, p=None: h)
    d = TrinoDriver()
    with pytest.raises(IntegrationError):
        d._settings({"host": "h", "catalog": "c", "http_scheme": "http"}, "pw")
    with pytest.raises(IntegrationError):
        d._settings({"host": "h"}, None)


def test_presto_shares_the_trino_settings(monkeypatch) -> None:
    monkeypatch.setattr(netutil, "check_host_port", lambda h, p=None: h)
    out = PrestoDriver()._settings({"host": "h", "catalog": "c"}, None)
    assert out["catalog"] == "c" and PrestoDriver.dialect == "presto"


def test_dbapi_preview_runs_limited_and_counted(monkeypatch) -> None:
    conn = _Conn()
    d = TrinoDriver()
    monkeypatch.setattr(d, "_connect", lambda c, s: conn)
    desc = d.introspect(config={"table": "web.events"}, secret_value=None, sample_rows=2)
    assert desc.row_count == 42 and len(desc.sample_rows or []) == 2
    assert conn.executed[0] == 'SELECT * FROM (SELECT * FROM "web"."events") AS _pc_src LIMIT 2'


def test_odbc_connection_string_and_egress(monkeypatch) -> None:
    seen: list[Any] = []
    monkeypatch.setattr(netutil, "check_host_port", lambda h, p=None: seen.append((h, p)) or h)
    d = OdbcDriver()
    s = d._conn_str(
        {"driver": "IBM DB2 ODBC DRIVER", "host": "db2.example.com", "port": 50000,
         "database": "SAMPLE", "user": "u"},
        "p;w}d",
    )
    assert s == (
        "DRIVER={IBM DB2 ODBC DRIVER};SERVER=db2.example.com,50000;DATABASE=SAMPLE;UID=u;PWD={p;w}}d}"
    )
    assert seen == [("db2.example.com", 50000)]
    with pytest.raises(IntegrationError):
        d._conn_str({}, None)
    with pytest.raises(Exception):
        d._conn_str({"driver": "x;DRIVER=evil"}, None)
    with pytest.raises(IntegrationError):
        odbc.odbc_value("a\nb")


def test_odbc_runs_unwrapped_and_bounds_on_the_client(monkeypatch) -> None:
    conn = _Conn()
    d = OdbcDriver()
    monkeypatch.setattr(d, "_connect", lambda c, s: conn)
    desc = d.introspect(config={"query": "SELECT id, v FROM t"}, secret_value=None, sample_rows=2)
    assert conn.executed == ["SELECT id, v FROM t"]
    assert len(desc.sample_rows or []) == 2 and desc.row_count is None


def test_missing_odbc_driver_is_coded() -> None:
    exc = type("Error", (Exception,), {"__module__": "pyodbc"})("('01000', \"Can't open lib 'X'\")")
    assert errors.extra_code(exc) == errors.ODBC_DRIVER_MISSING


class _CHResult:
    def __init__(self, cols, rows) -> None:
        self.column_names, self.result_rows = cols, rows


class _CHClient:
    def __init__(self) -> None:
        self.queries: list[tuple[str, Any]] = []
        self.closed = False

    def command(self, sql: str) -> int:
        self.queries.append((sql, None))
        return 1

    def query(self, sql: str, parameters: Any = None) -> _CHResult:
        self.queries.append((sql, parameters))
        if "COUNT(*)" in sql:
            return _CHResult(["c"], [(7,)])
        if "system.tables" in sql:
            return _CHResult(["database", "name"], [("db", "t1")])
        if "system.columns" in sql:
            return _CHResult(["name", "type"], [("id", "UInt64"), ("x", "Nullable(String)")])
        return _CHResult(["id"], [(1,), (2,), (3,)])

    def close(self) -> None:
        self.closed = True


def test_clickhouse_protocol_and_guards(monkeypatch) -> None:
    client = _CHClient()
    d = ClickHouseDriver()
    monkeypatch.setattr(d, "_client", lambda c, s, rows=None: client)
    d.check_connection(config={"host": "h"}, secret_value=None)
    assert d.list_tables(config={"host": "h", "database": "db"}, secret_value=None) == ["db.t1"]
    cols = d.describe_table(config={"host": "h"}, secret_value=None, table="db.t1")
    assert [c["nullable"] for c in cols] == [False, True]
    desc = d.introspect(config={"host": "h", "table": "db.t1"}, secret_value=None, sample_rows=2)
    assert desc.row_count == 7 and len(desc.sample_rows or []) == 2
    sqls = [q for q, _ in client.queries]
    assert "SELECT * FROM (SELECT * FROM `db`.`t1`) AS _pc_src LIMIT 2" in sqls
    with pytest.raises(QueryRejectedError):
        d.introspect(config={"host": "h", "query": "SELECT * FROM url('http://x', CSV)"}, secret_value=None)


def test_clickhouse_client_settings_and_egress(monkeypatch) -> None:
    import sys
    import types

    seen: dict[str, Any] = {}
    fake = types.ModuleType("clickhouse_connect")
    fake.get_client = lambda **kw: seen.update(kw) or _CHClient()  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "clickhouse_connect", fake)
    hosts: list[Any] = []
    monkeypatch.setattr(netutil, "check_host_port", lambda h, p=None: hosts.append((h, p)) or h)
    ClickHouseDriver()._client({"host": "ch.example.com", "secure": "true"}, "pw", rows=11)
    assert hosts == [("ch.example.com", 8443)]
    assert seen["secure"] is True and seen["password"] == "pw"
    assert seen["settings"]["readonly"] == 2 and seen["settings"]["max_result_rows"] == 11


def test_clickhouse_quote_refuses_backticks() -> None:
    d = ClickHouseDriver()
    assert d._quote("a b") == "`a b`"
    for bad in ("a`b", "a\\b", "a\x00b"):
        with pytest.raises(Exception):
            d._quote(bad)


def test_mariadb_is_the_mysql_driver_with_its_own_dialect() -> None:
    from pycaret_server.datasources.mysql_driver import MySQLDriver

    assert issubclass(MariaDBDriver, MySQLDriver)
    assert (MariaDBDriver.kind, MariaDBDriver.dialect) == ("mariadb", "mariadb")
    assert MySQLDriver.dialect == "mysql"


def test_mariadb_runs_with_mariadb_guards(monkeypatch) -> None:
    from pycaret_server.datasources import mysql_driver, sql_guard

    pytest.importorskip("pandas")
    got: dict[str, Any] = {}

    def fake_run(url, dialect, query, *, limit, with_count):
        got.update(dialect=dialect, query=query)
        return ["a"], [(1,)], 1

    monkeypatch.setattr(sql_guard, "run_guarded_query", fake_run)
    monkeypatch.setattr(mysql_driver, "_build_url", lambda c, s: "url")
    MariaDBDriver().read_full(config={"database": "d", "table": "t"}, secret_value=None)
    assert got["dialect"] == "mariadb" and got["query"] == "SELECT * FROM `t`"


# ------------------------------------------------------------ opt-in containers


def _parts(var: str):
    url = os.environ.get(var)
    return urlsplit(url) if url else None


@pytest.mark.skipif(not os.environ.get("TEST_MARIADB_URL"), reason="TEST_MARIADB_URL not set")
def test_mariadb_real() -> None:
    u = _parts("TEST_MARIADB_URL")
    cfg = {"host": u.hostname, "port": u.port or 3306, "database": u.path.lstrip("/"), "user": u.username}
    d = MariaDBDriver()
    d.check_connection(config=cfg, secret_value=u.password)
    d.list_tables(config=cfg, secret_value=u.password)
    d.introspect(config={**cfg, "query": "SELECT 1 AS one"}, secret_value=u.password)


@pytest.mark.skipif(not os.environ.get("TEST_CLICKHOUSE_URL"), reason="TEST_CLICKHOUSE_URL not set")
def test_clickhouse_real() -> None:
    u = _parts("TEST_CLICKHOUSE_URL")
    cfg = {"host": u.hostname, "port": u.port or 8123, "database": u.path.lstrip("/") or "default",
           "user": u.username or "default"}
    d = ClickHouseDriver()
    d.check_connection(config=cfg, secret_value=u.password)
    desc = d.introspect(config={**cfg, "query": "SELECT number AS n FROM numbers(5)"},
                        secret_value=u.password, sample_rows=3)
    assert desc.row_count == 5 and len(desc.sample_rows or []) == 3
