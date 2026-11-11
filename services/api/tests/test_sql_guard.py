"""Guards for free-form SQL data sources: validation, limits, read-only sessions."""

from __future__ import annotations

import pytest
import sqlalchemy

from pycaret_server.datasources import sql_guard
from pycaret_server.datasources.sql_guard import (
    QueryRejectedError,
    RowCapExceededError,
    limited_select,
    validate_readonly_query,
)


@pytest.mark.parametrize(
    "query",
    [
        "SELECT 1 -- comment",
        "SELECT 1 /* c */ FROM t",
        "SELECT /*! 1 */ 1",
        "SELECT 1 # mysql comment",
        "SELECT 1;",
        "SELECT 1; SELECT 2",
        "SELECT 1;DROP TABLE t",
        "select 1 ; delete from t",
        "DELETE FROM t",
        "UPDATE t SET a = 1",
        "INSERT INTO t VALUES (1)",
        "DROP TABLE t",
        "CREATE TABLE x AS SELECT 1",
        "EXEC sp_who",
        "CALL proc()",
        "COPY t TO '/tmp/x'",
        "TRUNCATE t",
        "GRANT ALL ON t TO u",
        "WITH d AS (DELETE FROM t RETURNING *) SELECT * FROM d",
        "WITH u AS (UPDATE t SET a = 1 RETURNING *) SELECT * FROM u",
        "WITH i AS (INSERT INTO t VALUES (1) RETURNING *) SELECT * FROM i",
        "SELECT * INTO copy_t FROM t",
        "SELECT * FROM t FOR UPDATE",
        "VALUES (1)",
        "(SELECT 1)",
        "   ",
        "SELECT 'unterminated",
    ],
)
def test_rejects_unsafe_queries(query: str) -> None:
    with pytest.raises(QueryRejectedError):
        validate_readonly_query(query, dialect="postgres")


@pytest.mark.parametrize(
    "query",
    [
        "SELECT 1",
        "  select a, b from t where x > 3  ",
        "WITH c AS (SELECT 1 AS a) SELECT * FROM c",
        # Keywords, comment markers and semicolons inside literals / identifiers are data.
        "SELECT 'a; DROP TABLE t -- x' AS s",
        "SELECT 'it''s; fine' AS s",
        'SELECT "delete" FROM t',
        "SELECT `update` FROM t",
        "SELECT col FROM t WHERE note = 'DELETE /* nothing */'",
    ],
)
def test_accepts_plain_selects(query: str) -> None:
    assert validate_readonly_query(query, dialect="mysql") == query.strip()


def test_dialect_specific_lexing() -> None:
    # T-SQL bracket identifiers may hold a semicolon; Postgres $$ strings may hold SQL.
    assert validate_readonly_query("SELECT [a;b] FROM t", dialect="sqlserver")
    assert validate_readonly_query("SELECT $$x; DROP$$ AS s", dialect="postgres")
    with pytest.raises(QueryRejectedError):
        validate_readonly_query("SELECT $$ unterminated", dialect="postgres")
    # Outside T-SQL, '[' is not a quote, so the semicolon is seen.
    with pytest.raises(QueryRejectedError):
        validate_readonly_query("SELECT a[1 ; DROP TABLE t; --]", dialect="postgres")


def test_backslash_does_not_hide_a_statement() -> None:
    # MySQL would treat \' as an escaped quote; we must not trust that reading.
    with pytest.raises(QueryRejectedError):
        validate_readonly_query("SELECT '\\'; DROP TABLE t; --'", dialect="mysql")


def test_length_cap() -> None:
    with pytest.raises(QueryRejectedError, match="longer than"):
        validate_readonly_query("SELECT " + "1," * 20_000 + "1")


def test_limited_select_per_dialect() -> None:
    q = "SELECT * FROM t"
    assert limited_select("postgres", q, 5) == "SELECT * FROM (SELECT * FROM t) AS _pc_src LIMIT 5"
    assert limited_select("mysql", q, 5).endswith("LIMIT 5")
    assert limited_select("snowflake", q, 5).endswith("LIMIT 5")
    assert limited_select("bigquery", q, 5).endswith("LIMIT 5")
    assert limited_select("oracle", q, 5).endswith("FETCH FIRST 5 ROWS ONLY")
    # T-SQL cannot wrap WITH/ORDER BY in a derived table; bounded by fetchmany instead.
    assert limited_select("sqlserver", q, 5) == q


# ------------------------------------------------------------ fake engines


class _FakeResult:
    def __init__(self, rows: list[tuple], columns: list[str]) -> None:
        self._rows = rows
        self._cols = columns

    def keys(self) -> list[str]:
        return self._cols

    def fetchmany(self, n: int) -> list[tuple]:
        return self._rows[:n]

    def scalar(self) -> int:
        return self._rows[0][0]

    def close(self) -> None:
        pass


class _FakeConn:
    def __init__(self, log: list[str], n_rows: int) -> None:
        self.log = log
        self.n_rows = n_rows
        self.connection = object()

    def __enter__(self) -> _FakeConn:
        return self

    def __exit__(self, *_a: object) -> None:
        self.log.append("<close>")

    def exec_driver_sql(self, stmt: str) -> _FakeResult:
        self.log.append(stmt)
        if stmt.startswith("SELECT COUNT"):
            return _FakeResult([(self.n_rows,)], ["c"])
        return _FakeResult([(i,) for i in range(self.n_rows)], ["a"])

    def rollback(self) -> None:
        self.log.append("<rollback>")

    def commit(self) -> None:  # pragma: no cover - must never be called
        self.log.append("<COMMIT>")


class _FakeEngine:
    def __init__(self, n_rows: int = 50) -> None:
        self.log: list[str] = []
        self.n_rows = n_rows
        self.kwargs: dict = {}

    def connect(self) -> _FakeConn:
        return _FakeConn(self.log, self.n_rows)


@pytest.mark.parametrize(
    ("dialect", "ro", "timeout"),
    [
        ("postgres", "SET TRANSACTION READ ONLY", "statement_timeout"),
        ("redshift", "SET TRANSACTION READ ONLY", "statement_timeout"),
        ("mysql", "SET SESSION TRANSACTION READ ONLY", "max_execution_time"),
        ("oracle", "SET TRANSACTION READ ONLY", None),
    ],
)
def test_session_is_read_only_and_never_committed(
    dialect: str, ro: str, timeout: str | None
) -> None:
    eng = _FakeEngine(n_rows=50)
    cols, rows, total = sql_guard.fetch_query_rows(
        eng, dialect, "SELECT a FROM t", limit=10, with_count=True
    )
    assert eng.log[0] == ro  # first statement, before the user's SQL
    if timeout:
        assert timeout in eng.log[1]
    user_sql = [s for s in eng.log if "SELECT a FROM t" in s and "COUNT" not in s]
    assert len(user_sql) == 1 and "_pc_src" in user_sql[0]  # wrapped in the row limit
    assert "<COMMIT>" not in eng.log
    assert eng.log[-1] == "<close>" and "<rollback>" in eng.log
    assert cols == ["a"] and len(rows) == 10 and total == 50


def test_preview_returns_at_most_limit_rows_even_if_engine_overreturns() -> None:
    eng = _FakeEngine(n_rows=500)
    _cols, rows, _total = sql_guard.fetch_query_rows(
        eng, "sqlserver", "SELECT a FROM t", limit=7, with_count=True
    )
    assert len(rows) == 7
    # T-SQL: no wrapper and no count query (cannot wrap WITH / ORDER BY).
    assert eng.log[0] == "SELECT a FROM t"
    assert not any("COUNT" in s for s in eng.log)


def test_snapshot_row_cap_is_enforced(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sql_guard, "max_rows", lambda: 100)
    ok = sql_guard.read_capped_frame(_FakeEngine(n_rows=100), "postgres", "SELECT a FROM t")
    assert len(ok) == 100
    eng = _FakeEngine(n_rows=101)
    with pytest.raises(RowCapExceededError, match="more than 100 rows"):
        sql_guard.read_capped_frame(eng, "postgres", "SELECT a FROM t")
    # The database is asked for cap + 1 rows, never the whole result set.
    assert "LIMIT 101" in eng.log[2]


def test_connect_args_bound_connection_setup() -> None:
    assert "connect_timeout" in sql_guard.connect_args("postgres")
    assert sql_guard.connect_args("mysql")["connect_timeout"] > 0
    assert sql_guard.connect_args("sqlserver")["timeout"] > 0
    assert sql_guard.connect_args("oracle")["tcp_connect_timeout"] > 0


# ------------------------------------------------- drivers use the guards


def test_postgres_driver_query_path_is_guarded(monkeypatch: pytest.MonkeyPatch) -> None:
    from pycaret_server.datasources.postgres_driver import PostgresDriver

    eng = _FakeEngine(n_rows=30)
    seen: dict = {}

    def _create(url: str, **kw: object) -> _FakeEngine:
        seen.update(kw)
        return eng

    monkeypatch.setattr(sqlalchemy, "create_engine", _create)
    driver = PostgresDriver()
    cfg = {"host": "h", "database": "d", "query": "SELECT a FROM t"}
    desc = driver.introspect(config=cfg, secret_value="pw", sample_rows=5)
    assert seen["connect_args"]["connect_timeout"] > 0
    assert eng.log[0] == "SET TRANSACTION READ ONLY"
    assert len(desc.sample_rows) == 5 and desc.row_count == 30

    # An unsafe query never reaches the database, on either entry point.
    eng.log.clear()
    bad = {**cfg, "query": "SELECT 1; DROP TABLE t"}
    with pytest.raises(QueryRejectedError):
        driver.introspect(config=bad, secret_value="pw")
    with pytest.raises(QueryRejectedError):
        driver.read_full(config=bad, secret_value="pw")
    assert eng.log == []


def test_mysql_driver_query_path_is_read_only(monkeypatch: pytest.MonkeyPatch) -> None:
    from pycaret_server.datasources.mysql_driver import MySQLDriver

    eng = _FakeEngine(n_rows=3)
    monkeypatch.setattr(sqlalchemy, "create_engine", lambda *_a, **_kw: eng)
    df = MySQLDriver().read_full(
        config={"host": "h", "database": "d", "query": "SELECT a FROM t"}, secret_value="pw"
    )
    assert len(df) == 3
    assert eng.log[0] == "SET SESSION TRANSACTION READ ONLY"
    assert "<COMMIT>" not in eng.log
