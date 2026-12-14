"""sql_guard dialects added by w1-connectors, and the incremental literal / wrap helpers."""

from __future__ import annotations

import pytest

from pycaret_server.connectors import incremental
from pycaret_server.datasources import sql_guard
from pycaret_server.datasources.sql_guard import QueryRejectedError, validate_readonly_query

ENGINES = ["sqlite", "duckdb", "clickhouse", "trino", "presto", "athena", "mariadb", "odbc", "spanner"]


@pytest.mark.parametrize("dialect", ENGINES)
def test_plain_select_passes(dialect: str) -> None:
    q = 'SELECT a, b FROM "t" WHERE a > 1' if dialect not in ("clickhouse", "mariadb", "spanner") else "SELECT a, b FROM t WHERE a > 1"
    assert validate_readonly_query(q, dialect=dialect) == q


@pytest.mark.parametrize("dialect", ENGINES)
@pytest.mark.parametrize(
    "bad",
    [
        "SELECT 1; SELECT 2",
        "SELECT 1 -- x",
        "SELECT 1 /* x */",
        "DELETE FROM t",
        "SELECT * FROM t WHERE a = 'x\\'",
    ],
)
def test_common_rejections(dialect: str, bad: str) -> None:
    with pytest.raises(QueryRejectedError):
        validate_readonly_query(bad, dialect=dialect)


@pytest.mark.parametrize(
    ("dialect", "bad"),
    [
        ("sqlite", "SELECT * FROM t WHERE x IN (SELECT 1) UNION SELECT load_extension('x')"),
        ("sqlite", "WITH x AS (SELECT 1) SELECT * FROM x, ATTACH"),
        ("sqlite", "SELECT [a] FROM t"),
        ("sqlite", "SELECT * FROM pragma_table_info('t') PRAGMA"),
        ("duckdb", "SELECT * FROM read_csv('/etc/passwd')"),
        ("duckdb", "SELECT * FROM read_parquet('s3://x')"),
        ("duckdb", "SELECT * FROM glob('*')"),
        ("duckdb", "SELECT $$x$$"),
        ("clickhouse", "SELECT * FROM file('/etc/passwd')"),
        ("clickhouse", "SELECT * FROM url('http://x', CSV)"),
        ("clickhouse", "SELECT * FROM s3('x')"),
        ("clickhouse", "SELECT * FROM remote('h', db.t)"),
        ("clickhouse", "SELECT 1 SETTINGS max_threads = 1"),
        ("clickhouse", "SELECT 1 FORMAT JSON"),
        ("clickhouse", "SELECT {x:Int32}"),
        ("trino", "SELECT * FROM TABLE(system.query(query => 'x'))"),
        ("athena", "UNLOAD (SELECT 1) TO 's3://x'"),
        ("mariadb", "SELECT 1 INTO OUTFILE '/tmp/x'"),
    ],
)
def test_engine_specific_rejections(dialect: str, bad: str) -> None:
    with pytest.raises(QueryRejectedError):
        validate_readonly_query(bad, dialect=dialect)


@pytest.mark.parametrize("dialect", ["sqlite", "duckdb", "clickhouse", "trino", "presto", "athena", "mariadb", "spanner"])
def test_limit_wrappers(dialect: str) -> None:
    assert sql_guard.limited_select(dialect, "SELECT 1", 5) == "SELECT * FROM (SELECT 1) AS _pc_src LIMIT 5"
    assert sql_guard.counted_select(dialect, "SELECT 1").startswith("SELECT COUNT(*) AS c FROM (SELECT 1)")


def test_odbc_runs_unwrapped() -> None:
    assert sql_guard.limited_select("odbc", "SELECT 1", 5) == "SELECT 1"
    with pytest.raises(QueryRejectedError):
        sql_guard.counted_select("odbc", "SELECT 1")


def test_kind_aliases_resolve() -> None:
    assert sql_guard.dialect_of("azure_sql") == "sqlserver"
    assert sql_guard.dialect_of("rds_mysql") == "mysql"
    assert sql_guard.dialect_of("sqlite") == "sqlite"


def test_mariadb_session_statements() -> None:
    stmts = sql_guard.session_guard_statements("mariadb", 30)
    assert "SET SESSION TRANSACTION READ ONLY" in stmts
    assert "SET SESSION max_statement_time = 30" in stmts


# ------------------------------------------------------------------ incremental


@pytest.mark.parametrize(
    ("value", "dialect", "want"),
    [
        (5, "sqlite", "5"),
        (2.5, "duckdb", "2.5"),
        ("2026-01-02 03:04:05", "clickhouse", "'2026-01-02 03:04:05'"),
        ("2026-01-02 03:04:05", "trino", "TIMESTAMP '2026-01-02 03:04:05'"),
        ("2026-01-02", "athena", "DATE '2026-01-02'"),
        ("2026-01-02", "oracle", "DATE '2026-01-02'"),
        ("o'neil", "mariadb", "'o''neil'"),
    ],
)
def test_incremental_literal(value, dialect, want) -> None:
    assert incremental.literal(value, dialect) == want


@pytest.mark.parametrize("bad", ["a\\b", "x\x00y", "a" * 300])
def test_incremental_literal_refuses_unsafe_text(bad: str) -> None:
    with pytest.raises(sql_guard.InvalidNameError):
        incremental.literal(bad, "sqlite")


@pytest.mark.parametrize("dialect", ["sqlite", "duckdb", "clickhouse", "trino", "mariadb"])
def test_wrap_query_adds_where(dialect: str) -> None:
    q = incremental.wrap_query(
        "SELECT * FROM t", {"_increment": {"key": "id", "after": 7}}, dialect, lambda n: f'"{n}"'
    )
    assert q == 'SELECT * FROM (SELECT * FROM t) AS _pc_inc WHERE "id" > 7'


def test_wrap_query_without_watermark_is_identity() -> None:
    assert incremental.wrap_query("SELECT 1", {}, "sqlite", str) == "SELECT 1"
