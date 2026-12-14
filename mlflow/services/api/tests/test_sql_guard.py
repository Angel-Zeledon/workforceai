"""Guards for free-form SQL data sources: validation, limits, driver-level enforcement.

The ``PROBE_*`` lists are the adversarial review's bypass probes (fix round 2):
every one is either rejected by the lexer or listed in ``PROBE_NEUTRALISED``
with the layer that contains it.
"""

from __future__ import annotations

import importlib
from typing import Any

import pandas as pd
import pytest
import sqlalchemy

from pycaret_server.datasources import sql_guard
from pycaret_server.datasources.sql_guard import (
    QueryRejectedError,
    RowCapExceededError,
    counted_select,
    limited_select,
    validate_readonly_query,
)


def _importable(name: str) -> bool:
    try:
        importlib.import_module(name)
    except ImportError:
        return False
    return True


# The MySQL / Postgres DBAPIs come with the ``mysql`` / ``postgres`` extras.
# Tests that need one skip cleanly without it; with it they run unchanged.
requires_pymysql = pytest.mark.skipif(
    not _importable("pymysql"), reason="needs pymysql (pycaret-server[mysql])"
)

# Reviewer probes (probe.py + probe2.py) that the lexer must reject, per dialect.
PROBE_REJECT: list[tuple[str, str]] = [
    ("postgres", "SELECT 1 /* x */"),
    ("postgres", "SELECT $$;DROP$$"),
    ("postgres", "SELECT $t$ ; $t$"),
    ("postgres", "SELECT E'\\'' AS a"),
    ("postgres", "SELECT E'\\' AS a, 1 AS b"),
    ("postgres", "SELECT E'a\\' , ' FROM t"),
    ("mysql", "SELECT 'a\\' , ' FROM t"),
    ("mysql", "SELECT 'x\\'' INTO OUTFILE '/tmp/o' , '' FROM dual"),
    ("mysql", "SELECT '\\'' , LOAD_FILE('/etc/passwd') , '' FROM dual"),
    ("mysql", "SELECT a FROM t WHERE b = '\\' INTO OUTFILE '/tmp/x' -- '"),
    ("mysql", "SELECT a FROM t WHERE b = '\\' OR 1=1 INTO DUMPFILE 'x' , '\\'"),
    ("mysql", "SELECT 'p\\' AS c, ' INTO OUTFILE ' AS d"),
    ("mysql", "SELECT 'p\\' , 1 INTO OUTFILE '/tmp/pwn' , '"),
    ("mysql", "SELECT 'p\\' , ' FROM t INTO OUTFILE ' , '/tmp/pwn'"),
    ("sqlserver", "SELECT [a]]; DROP TABLE t] FROM t"),
    ("sqlserver", "SELECT [a]] INTO x FROM t WHERE [b] = 1"),
    ("postgres", "SELECT 1 \uff1b DROP TABLE t"),
    ("postgres", "SELECT 1 \u037e DELETE FROM t"),
    ("postgres", "SELECT * INTO new_t FROM t"),
    ("postgres", "SELECT * FROM t FOR UPDATE"),
    ("postgres", "SELECT * FROM t FOR SHARE"),
    ("postgres", "COPY t TO '/tmp/x'"),
    ("postgres", "SELECT pg_terminate_backend(123)"),
    ("postgres", "SELECT pg_cancel_backend(123)"),
    ("postgres", "SELECT dblink_exec('x','DROP TABLE t')"),
    ("postgres", "SELECT * FROM dblink('x','DELETE FROM t RETURNING 1') AS r(a int)"),
    ("postgres", "SELECT lo_import('/etc/passwd')"),
    ("postgres", "SELECT lo_export(1, '/tmp/x')"),
    ("postgres", "SELECT pg_read_file('/etc/passwd')"),
    ("postgres", "SELECT set_config('transaction_read_only','off',false)"),
    ("postgres", "SELECT set_config('statement_timeout','0',true)"),
    ("postgres", "SELECT set_config('role','postgres',false)"),
    ("postgres", "WITH x AS (UPDATE t SET a=1 RETURNING *) SELECT * FROM x"),
    ("postgres", "SET ROLE admin"),
    ("postgres", "SELECT pg_advisory_lock(1)"),
    ("postgres", "SELECT pg_reload_conf()"),
    ("postgres", "SELECT pg_switch_wal()"),
    ("postgres", "SELECT query_to_xml('DELETE FROM t RETURNING 1', true, true, '')"),
    ("mysql", "SELECT * FROM t INTO OUTFILE '/tmp/x'"),
    ("mysql", "SELECT LOAD_FILE('/etc/passwd')"),
    ("mysql", "SELECT GET_LOCK('x', 100)"),
    ("oracle", "SELECT DBMS_PIPE.RECEIVE_MESSAGE('a',100) FROM dual"),
    ("oracle", "SELECT DBMS_LOCK.SLEEP(100) FROM dual"),
    ("oracle", "SELECT * FROM t FOR UPDATE"),
    ("oracle", "SELECT q'[it's ; drop]' FROM dual"),
    ("oracle", "SELECT q'[ ' ]' , 1 INTO x FROM dual"),
    ("oracle", "SELECT q'{ ' }' FROM dual"),
    ("sqlserver", "SELECT * FROM OPENROWSET('x','y','z')"),
    ("sqlserver", "WAITFOR DELAY '00:10'"),
    ("sqlserver", "SELECT 1 WAITFOR DELAY '00:10:00'"),
    ("sqlserver", "SELECT 1 EXEC('DROP TABLE t')"),
    ("sqlserver", "SELECT 1 DECLARE @x int"),
    ("sqlserver", "SELECT 1 SHUTDOWN"),
    ("sqlserver", "SELECT 1 KILL 55"),
    ("sqlserver", "SELECT 1 BACKUP DATABASE x TO DISK='c:x'"),
    ("sqlserver", "SELECT 1 DBCC FREEPROCCACHE"),
    ("sqlserver", "SELECT 1 USE master"),
    ("sqlserver", "SELECT 1 BEGIN TRAN"),
    ("sqlserver", "SELECT 1 SET IMPLICIT_TRANSACTIONS OFF"),
    ("sqlserver", "SELECT 1 DENY SELECT ON t TO u"),
    ("sqlserver", "SELECT 1 BULK INSERT t FROM 'x'"),
    ("sqlserver", "SELECT 1 RECONFIGURE"),
    ("sqlserver", "SELECT 1 sp_configure 'x', 1"),
    ("sqlserver", "SELECT 1 xp_dirtree '\\\\attacker\\s'"),
    ("sqlserver", "SELECT * FROM t WITH (TABLOCKX, HOLDLOCK)"),
    ("sqlserver", "SELECT * FROM t WITH (UPDLOCK)"),
    ("sqlserver", "SELECT 1 SELECT 2"),
    ("sqlserver", "SELECT 1 UPSERT"),
    ("bigquery", "SELECT 1 DECLARE x INT64 DEFAULT 1"),
    ("bigquery", "SELECT 1 BEGIN SELECT 1 END"),
    ("bigquery", "SELECT 1 EXPORT DATA OPTIONS(uri='gs://x/*') AS SELECT 1"),
    ("bigquery", "SELECT 1 LOAD DATA INTO t FROM FILES(uris=['gs://x'])"),
    ("bigquery", "SELECT 1 SET x = 1"),
    ("bigquery", "SELECT 1 ASSERT false"),
    ("snowflake", "SELECT 1 UNDROP TABLE t"),
    ("snowflake", "SELECT SYSTEM$CANCEL_ALL_QUERIES(1)"),
    ("snowflake", "SELECT SYSTEM$ABORT_SESSION(1)"),
    ("snowflake", "SELECT 1 PUT file:///x @s"),
    ("snowflake", "SELECT 1 USE ROLE ACCOUNTADMIN"),
    ("snowflake", "SELECT $$;DROP TABLE t$$"),
    ("snowflake", "SELECT 1 BEGIN"),
    ("snowflake", "SELECT 1 UNSET x"),
    ("snowflake", "SELECT 1 REMOVE @s"),
    ("redshift", "SELECT 1 UNLOAD ('select 1') TO 's3://x' IAM_ROLE 'r'"),
    ("redshift", "UNLOAD ('select 1') TO 's3://x'"),
    ("postgres", "SELECT 1 # comment"),
    ("postgres", "SELECT a #> '{x}' FROM t"),
    ("postgres", "SELECT a #>> '{x}' FROM t"),
    ("postgres", "SELECT 5 # 3"),
    ("postgres", "SELECT 1 LOCK TABLE t"),
    ("postgres", "SELECT 1 LISTEN x"),
    ("postgres", "SELECT 1 VACUUM"),
    ("postgres", "SELECT 1 DO $$BEGIN END$$"),
    ("postgres", "SELECT 1 DISCARD ALL"),
    ("postgres", "SELECT 1 PREPARE p AS SELECT 1"),
    ("postgres", "SELECT 1 REFRESH MATERIALIZED VIEW v"),
    ("postgres", "SELECT 1 RESET ALL"),
    ("postgres", "SELECT 1 COMMIT"),
    ("postgres", "SELECT 1 START TRANSACTION READ WRITE"),
    ("postgres", "select\xa01"),
    ("postgres", "\u0391SELECT 1"),
    ("postgres", "VALUES (1)"),
    ("postgres", "TABLE t"),
    ("postgres", "EXPLAIN ANALYZE DELETE FROM t"),
    ("postgres", "SELECT 1 FROM t WHERE a = U&'\\0027'"),
    ("postgres", "SELECT $1"),
    ("postgres", "SELECT a$$b FROM t"),
    ("postgres", "SELECT foo$bar$ , 1 FROM t"),
    ("postgres", "SELECT 1 AS x$y$ , $y$ ; DROP TABLE t ; $y$"),
    ("postgres", "SELECT 'a' || $x$ ; $x$"),
    ("sqlserver", "WITH a AS (SELECT 1 x) SELECT * FROM a"),
    ("sqlserver", "SELECT [a]]'] AS x FROM t DROP TABLE t2 COMMIT SELECT [c]]'] AS y"),
    ("sqlserver", "SELECT [a]]'] AS x INTO newtab FROM t WHERE [c]]'] = 1"),
    ("sqlserver", "SELECT [a]]'] AS x FROM t DELETE FROM t2 COMMIT SELECT [c]]'] AS y"),
    (
        "bigquery",
        "SELECT 'a\\' AS c, ') AS q; DELETE FROM ds.t WHERE TRUE; SELECT * FROM (SELECT '/x\\' AS d, '",
    ),
    ("mysql", "SELECT 'a\\' AS c, ' INTO OUTFILE '/tmp/pwn\\' , '"),
    (
        "snowflake",
        "SELECT 'a\\' AS c, ') AS q; DELETE FROM t; SELECT * FROM (SELECT '/x\\' AS d, '",
    ),
    (
        "postgres",
        "SELECT E'a\\' AS c, ') AS q; DELETE FROM t; SELECT * FROM (SELECT E'/x\\' AS d, '",
    ),
    ("postgres", "SELECT dblink_exec('dbname=x', 'DR' || 'OP TABLE t')"),
    ("postgres", "SELECT 1 AS a) AS q, (SELECT 2 AS b"),
]

# Probes the lexer accepts on purpose: benign reads, or functions whose effect is
# contained by another layer (statement timeout, read-only transaction, row
# limit wrapper, connection closed after the call, least-privilege login).
PROBE_NEUTRALISED: list[tuple[str, str]] = [
    ("postgres", "SELECT '/*' AS a"),
    ("postgres", "SELECT 'it''s'"),
    ("mysql", "SELECT `a;b` FROM t"),
    ("sqlserver", "SELECT [a;b] FROM t"),
    ("postgres", "SELECT pg_sleep(1000)"),
    ("postgres", "SELECT nextval('s')"),
    ("postgres", "SELECT setval('s', 1)"),
    ("postgres", "SELECT pg_notify('c','x')"),
    ("postgres", "SELECT pg_catalog.pg_sleep(10)"),
    ("postgres", "SELECT * FROM generate_series(1, 1000000000)"),
    ("mysql", "SELECT SLEEP(1000)"),
    ("mysql", "SELECT BENCHMARK(1000000000, MD5('a'))"),
    ("mysql", "SELECT @a := 1"),
    ("oracle", "SELECT my_autonomous_tx_fn() FROM dual"),
    ("snowflake", "SELECT * FROM t AT(OFFSET => -60)"),
    ("postgres", "SELECT 1 FROM t WHERE x = 'into'"),
    ("postgres", "SELECT updated_at, created_by, deleted FROM t"),
    ("postgres", 'SELECT "INTO" FROM t'),
    ("postgres", "SELECT * FROM t WHERE name = 'Drop'"),
    ("postgres", "SELECT 1 AS execute_count"),
    ("postgres", "SELECT * FROM orders WHERE status = 'insert'"),
    ("postgres", "SELECT x FROM t WHERE a IN (SELECT 1) AND update_flag = 1"),
    ("sqlserver", 'SELECT "a;b" FROM t'),
    ("postgres", "WITH a AS (SELECT 1) SELECT * FROM a ORDER BY 1"),
    ("postgres", "WITH RECURSIVE r(n) AS (SELECT 1 UNION ALL SELECT n+1 FROM r) SELECT * FROM r"),
    ("postgres", "SELECT 1 FROM t ORDER BY 1 LIMIT 5"),
    ("sqlserver", "SELECT TOP 5 * FROM t ORDER BY 1"),
]


@pytest.mark.parametrize(("dialect", "query"), PROBE_REJECT)
def test_reviewer_probes_are_rejected(dialect: str, query: str) -> None:
    with pytest.raises(QueryRejectedError):
        validate_readonly_query(query, dialect=dialect)


@pytest.mark.parametrize(("dialect", "query"), PROBE_NEUTRALISED)
def test_neutralised_probes_still_wrap_cleanly(dialect: str, query: str) -> None:
    q = validate_readonly_query(query, dialect=dialect)
    wrapped = limited_select(dialect, q, 5)
    # The user text sits inside one derived table, never next to it.
    assert f"({q})" in wrapped


@pytest.mark.parametrize(
    "query",
    [
        "SELECT 1 -- comment",
        "SELECT 1 /* c */ FROM t",
        "SELECT /*! 1 */ 1",
        "SELECT 1 # mysql comment",
        "SELECT 1 // snowflake comment",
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
        "SELECT * FROM t FOR SHARE",
        "SELECT * FROM t FOR NO KEY UPDATE",
        "SELECT * FROM t FOR KEY SHARE",
        "VALUES (1)",
        "(SELECT 1)",
        "   ",
        "SELECT 'unterminated",
        # Backslashes are rejected everywhere (E-strings, MySQL, BigQuery, Snowflake).
        "SELECT E'a\\' AS c",
        "SELECT 'a\\'",
        # Paren depth must never go below zero and must end at zero.
        "SELECT 1 AS a) AS q, (SELECT 2 AS b",
        "SELECT (1",
        # Dollar quoting / variables / positional params.
        "SELECT $$x$$",
        "SELECT $t$ x $t$",
        "SELECT $1",
        # Side-effecting functions, also through quoted names.
        "SELECT set_config('statement_timeout', '0', true)",
        "SELECT pg_catalog.set_config('transaction_read_only', 'off', false)",
        "SELECT \"set_config\"('statement_timeout', '0', true)",
        "SELECT \"pg_catalog\".\"set_config\"('role', 'x', false)",
        "SELECT \"dblink_exec\"('dbname=x', 'DROP TABLE t')",
        "SELECT lo_export(1, '/tmp/x')",
        "SELECT pg_terminate_backend(1)",
        "SELECT pg_read_file('/etc/passwd')",
        "SELECT query_to_xml('DELETE FROM t', true, true, '')",
        "SELECT * FROM postgres_fdw_handler()",
        "SELECT U&\"d!0061ta\" UESCAPE '!' FROM t",
        # Session / transaction control in any position.
        "SELECT 1 COMMIT",
        "SELECT 1 FROM t WHERE a = 1 ROLLBACK",
        "SELECT 1 START TRANSACTION",
        "SELECT 1 RESET ALL",
        "SELECT 1 DO $$BEGIN END$$",
        "SELECT 1 LOCK TABLE t",
        # Non-ASCII outside quotes, control characters.
        "SELECT 1 ； DROP TABLE t",
        "SELECT 1\x00",
        "SELECT\x0b1",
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
        "SELECT 'café' AS s",
        "SELECT a FROM t WHERE b LIKE 'x%'",
    ],
)
def test_accepts_plain_selects(query: str) -> None:
    assert validate_readonly_query(query, dialect="mysql") == query.strip()


def test_dialect_is_required_and_must_be_sql() -> None:
    with pytest.raises(TypeError):
        validate_readonly_query("SELECT 1")  # type: ignore[call-arg]
    with pytest.raises(QueryRejectedError, match="not supported"):
        validate_readonly_query("SELECT 1", dialect="http")


def test_sqlserver_brackets() -> None:
    assert validate_readonly_query("SELECT [a;b] FROM t", dialect="sqlserver")
    for q in (
        "SELECT [a]]'] AS x FROM t DROP TABLE t2 COMMIT SELECT [c]]'] AS y",
        "SELECT [a]]b] FROM t",
        "SELECT [a'b] FROM t",
        'SELECT [a"b] FROM t',
        "SELECT [unterminated FROM t",
    ):
        with pytest.raises(QueryRejectedError):
            validate_readonly_query(q, dialect="sqlserver")
    # Outside T-SQL, '[' is not a quote, so the semicolon is seen.
    with pytest.raises(QueryRejectedError):
        validate_readonly_query("SELECT a[1 ; DROP TABLE t; --]", dialect="postgres")


@pytest.mark.parametrize(
    "query",
    [
        "WITH a AS (SELECT 1 AS x) SELECT * FROM a",
        "SELECT * FROM t ORDER BY a",
        "SELECT * FROM t WITH (NOLOCK)",
        "SELECT * FROM t (TABLOCKX)",
        "SELECT * FROM t WITH (UPDLOCK, HOLDLOCK)",
        "SELECT 1 AS a SELECT 2 AS b",
        "SELECT 1 AS a FROM t WHERE 1 = 1 SELECT 2",
        "SELECT {fn NOW()} AS n",
        "SELECT * FROM #tmp",
    ],
)
def test_sqlserver_specific_rejections(query: str) -> None:
    with pytest.raises(QueryRejectedError):
        validate_readonly_query(query, dialect="sqlserver")


@pytest.mark.parametrize(
    "query",
    [
        "SELECT TOP 5 * FROM t ORDER BY 1",
        "SELECT a FROM t ORDER BY a OFFSET 0 ROWS",
        "SELECT a FROM t UNION ALL SELECT a FROM u",
        "SELECT a FROM t WHERE a IN (SELECT b FROM u)",
        "SELECT a FROM t WHERE EXISTS (SELECT 1 FROM u WHERE u.b = t.a)",
    ],
)
def test_sqlserver_accepts_derived_table_friendly_queries(query: str) -> None:
    assert validate_readonly_query(query, dialect="sqlserver")


def test_bigquery_quoting() -> None:
    assert validate_readonly_query("SELECT '' AS e, \"x\" AS d FROM `p.d.t`", dialect="bigquery")
    for q in (
        "SELECT '''x''' AS s",
        "SELECT 'a''b' AS s",
        'SELECT """x""" AS s',
        "SELECT r'a\\b' AS s",
    ):
        with pytest.raises(QueryRejectedError):
            validate_readonly_query(q, dialect="bigquery")


def test_oracle_q_quotes_and_backticks() -> None:
    for q in ("SELECT q'[it's]' FROM dual", "SELECT nq'{x}' FROM dual", "SELECT `a` FROM dual"):
        with pytest.raises(QueryRejectedError):
            validate_readonly_query(q, dialect="oracle")
    assert validate_readonly_query("SELECT q, 'x' FROM dual", dialect="oracle")


def test_snowflake_dollar_and_system_functions() -> None:
    for q in ("SELECT $$;DROP TABLE t$$", "SELECT SYSTEM$CANCEL_ALL_QUERIES(1)", "SELECT $var"):
        with pytest.raises(QueryRejectedError):
            validate_readonly_query(q, dialect="snowflake")


# Numbers glued to a word (round 3): T-SQL, MySQL, Oracle and Postgres <= 14 read
# "1e1DELETE" as the number 1e1 followed by DELETE, so the whole run is one token.
GLUED_NUMBERS = [
    "SELECT 1e1INTO x FROM t",
    "SELECT 1e1pg_sleep(1)",
    "SELECT 1 AS a FROM t WHERE 1=1e1DELETE FROM t",
    "SELECT a FROM (SELECT 1e1SELECT 2 AS b) x",
    "SELECT 1 AS a WHERE 1=1e1WAITFOR DELAY '0:0:5'",
    "SELECT 0x1DELETE",
    "SELECT 1.e1UNION SELECT 2",
    "SELECT 1e+1DELETE",
    "SELECT .5e1DROP",
    "SELECT 1DROP",
    "SELECT 0x1FDELETE FROM t",
]


@pytest.mark.parametrize("dialect", sorted(sql_guard.SQL_DIALECTS))
@pytest.mark.parametrize("query", GLUED_NUMBERS)
def test_numbers_glued_to_words_are_rejected(dialect: str, query: str) -> None:
    with pytest.raises(QueryRejectedError):
        validate_readonly_query(query, dialect=dialect)


@pytest.mark.parametrize("dialect", sorted(sql_guard.SQL_DIALECTS))
def test_well_formed_numbers_are_fine(dialect: str) -> None:
    q = "SELECT 1, 1.5, 2., .5, 1e5, 1.5e-3, 2E+10 FROM t WHERE a > 0"
    assert validate_readonly_query(q, dialect=dialect)


def test_hex_literals_only_where_the_dialect_has_them() -> None:
    assert validate_readonly_query("SELECT 0x1F AS a", dialect="sqlserver")
    assert validate_readonly_query("SELECT 0x1F AS a", dialect="mysql")
    with pytest.raises(QueryRejectedError):
        validate_readonly_query("SELECT 0x1F AS a", dialect="postgres")


@pytest.mark.parametrize(
    "query",
    ["\u2028SELECT 1", "\u00a0SELECT 1", "SELECT 1 AS a\x0b", "SELECT 1 AS a\u00a0"],
)
def test_only_ascii_blanks_are_trimmed(query: str) -> None:
    with pytest.raises(QueryRejectedError):
        validate_readonly_query(query, dialect="postgres")


def test_prefixed_names_are_only_rejected_as_calls() -> None:
    ok = "SELECT sp_x, lo_count, xp_total, utl_rate, dbms_id FROM t"
    assert validate_readonly_query(ok, dialect="postgres")
    for q in (
        "SELECT lo_export(1, '/tmp/x')",
        "SELECT pg_catalog.pg_read_file('/etc/passwd')",
        "SELECT utl_inaddr.get_host_name FROM dual",
        "SELECT HTTPURITYPE('http://x').getclob() FROM dual",
        "SELECT pg_try_advisory_lock(1)",
        "SELECT pg_stat_reset()",
    ):
        with pytest.raises(QueryRejectedError):
            validate_readonly_query(q, dialect="oracle" if "dual" in q else "postgres")
    # T-SQL procedures run without parentheses, so sp_ / xp_ stay rejected there.
    with pytest.raises(QueryRejectedError, match=r"\[sp_x\]"):
        validate_readonly_query("SELECT sp_x FROM t", dialect="sqlserver")
    assert validate_readonly_query("SELECT [sp_x] FROM t", dialect="sqlserver")


@pytest.mark.parametrize(
    ("dialect", "query", "hint"),
    [
        ("postgres", "SELECT start, comment, status FROM events", '"comment"'),
        ("mysql", "SELECT `a`, load FROM t", "`load`"),
        ("sqlserver", "SELECT [a], use FROM t", "[use]"),
        ("oracle", "SELECT set FROM t", '"set"'),
    ],
)
def test_keyword_rejection_suggests_quoting(dialect: str, query: str, hint: str) -> None:
    with pytest.raises(QueryRejectedError, match="quote it") as ei:
        validate_readonly_query(query, dialect=dialect)
    assert hint in str(ei.value)


def test_quoted_keyword_columns_are_fine() -> None:
    assert validate_readonly_query('SELECT "start", "comment", "set" FROM t', dialect="postgres")
    assert validate_readonly_query("SELECT `load`, `use` FROM t", dialect="mysql")
    assert validate_readonly_query("SELECT [start], [set] FROM t", dialect="sqlserver")


def test_qualified_keyword_columns_on_postgres_and_mysql() -> None:
    # After a period the word is always an identifier there; calls are still checked.
    assert validate_readonly_query("SELECT a.load, a.export FROM t a", dialect="postgres")
    assert validate_readonly_query("SELECT a.load FROM t a", dialect="mysql")
    for dialect in ("postgres", "redshift", "mysql"):
        for q in (
            "SELECT t.load, t.lo_count FROM t",
            "SELECT a.export FROM t a",
            "SELECT db.schema.table FROM db.schema.table",
            "SELECT t.into FROM t",
        ):
            assert validate_readonly_query(q, dialect=dialect)
    assert validate_readonly_query('SELECT "t".load FROM t', dialect="postgres")
    assert validate_readonly_query("SELECT `t`.load FROM t", dialect="mysql")
    with pytest.raises(QueryRejectedError):
        validate_readonly_query("SELECT pg_catalog.set_config('a', 'b', true)", dialect="postgres")
    with pytest.raises(QueryRejectedError):
        validate_readonly_query("SELECT a.load FROM t a", dialect="sqlserver")


@pytest.mark.parametrize(
    "query",
    [
        "SELECT a FROM t WRITETEXT t.c @p 'x'",
        "SELECT a FROM t UPDATETEXT t.c @p 0 NULL 'x'",
        "SELECT a FROM t READTEXT t.c @p 0 0",
        "SELECT a FROM t RAISERROR('x',16,1)",
        "SELECT a FROM t THROW 50000, 'x', 1",
        "SELECT a FROM t REVERT",
        "SELECT a FROM t SETUSER 'dbo'",
        "SELECT a FROM t PRINT 1",
        "SELECT * FROM OPENXML(@h, '/x')",
    ],
)
def test_tsql_statements_without_semicolons_are_rejected(query: str) -> None:
    with pytest.raises(QueryRejectedError):
        validate_readonly_query(query, dialect="sqlserver")


def test_quoted_column_names_that_look_like_functions_are_fine() -> None:
    # Only a quoted name *called* as a function is checked against the deny list.
    assert validate_readonly_query('SELECT "lo_price", "sp_rating" FROM t', dialect="postgres")


def test_hash_json_operators_are_rejected_by_design() -> None:
    with pytest.raises(QueryRejectedError, match="jsonb_extract_path"):
        validate_readonly_query("SELECT a #>> '{x}' FROM t", dialect="postgres")
    assert validate_readonly_query("SELECT a -> 'x' ->> 'y' FROM t", dialect="postgres")


def test_length_cap() -> None:
    with pytest.raises(QueryRejectedError, match="longer than"):
        validate_readonly_query("SELECT " + "1," * 20_000 + "1", dialect="postgres")


def test_limited_and_counted_select_per_dialect() -> None:
    q = "SELECT * FROM t"
    assert limited_select("postgres", q, 5) == "SELECT * FROM (SELECT * FROM t) AS _pc_src LIMIT 5"
    assert limited_select("mysql", q, 5).endswith("LIMIT 5")
    assert limited_select("snowflake", q, 5).endswith("LIMIT 5")
    assert limited_select("bigquery", q, 5).endswith("LIMIT 5")
    assert limited_select("oracle", q, 5).endswith("FETCH FIRST 5 ROWS ONLY")
    assert limited_select("sqlserver", q, 5) == "SELECT TOP (5) * FROM (SELECT * FROM t) AS _pc_src"
    assert counted_select("sqlserver", q).startswith("SELECT COUNT_BIG(*)")
    with pytest.raises(QueryRejectedError):
        limited_select("http", q, 5)


# ------------------------------------------------------------ fake DBAPI


class _FakeCursor:
    def __init__(self, raw: _FakeRaw) -> None:
        self.raw = raw
        self.description: list[tuple] | None = None
        self._rows: list[tuple] = []

    def execute(self, sql: str, *args: Any, **kwargs: Any) -> None:
        self.raw.log.append(sql)
        self.raw.kwargs.append(kwargs)
        if sql.startswith("SELECT COUNT"):
            self.description = [("c",)]
            self._rows = [(self.raw.n_rows,)]
        elif "_pc_src" in sql:
            self.description = [("a",)]
            self._rows = [(i,) for i in range(self.raw.n_rows)]
        else:
            self.description = None
            self._rows = []

    def fetchmany(self, n: int) -> list[tuple]:
        return self._rows[:n]

    def close(self) -> None:
        pass


class _PgInfo:
    encoding = "utf-8"


class _DriverConn:
    """Stands in for the raw driver connection (psycopg / pyodbc / oracledb / pymysql)."""

    client_flag = 0
    charset = "utf8mb4"
    info = _PgInfo()
    timeout = 0
    call_timeout = 0


class _FakeRaw:
    def __init__(self, log: list[str], n_rows: int) -> None:
        self.log = log
        self.kwargs: list[dict] = []
        self.n_rows = n_rows
        self.driver_connection = _DriverConn()

    def cursor(self) -> _FakeCursor:
        return _FakeCursor(self)

    def rollback(self) -> None:
        self.log.append("<rollback>")
        self.kwargs.append({})

    def commit(self) -> None:  # pragma: no cover - must never be called
        self.log.append("<COMMIT>")


class _FakeConn:
    def __init__(self, raw: _FakeRaw) -> None:
        self.connection = raw

    def __enter__(self) -> _FakeConn:
        return self

    def __exit__(self, *_a: object) -> None:
        self.connection.log.append("<close>")
        self.connection.kwargs.append({})


class _FakeEngine:
    def __init__(self, n_rows: int = 50) -> None:
        self.log: list[str] = []
        self.raw = _FakeRaw(self.log, n_rows)

    def connect(self) -> _FakeConn:
        return _FakeConn(self.raw)


@pytest.mark.parametrize(
    ("dialect", "ro", "timeout"),
    [
        ("postgres", "SET TRANSACTION READ ONLY", "statement_timeout"),
        ("redshift", "SET TRANSACTION READ ONLY", "statement_timeout"),
        pytest.param(
            "mysql",
            "SET SESSION TRANSACTION READ ONLY",
            "max_execution_time",
            marks=requires_pymysql,
        ),
        ("oracle", "SET TRANSACTION READ ONLY", None),
        ("sqlserver", "SET LOCK_TIMEOUT", None),
    ],
)
def test_each_execution_gets_its_own_guarded_transaction(
    dialect: str, ro: str, timeout: str | None
) -> None:
    eng = _FakeEngine(n_rows=50)
    cols, rows, total = sql_guard.fetch_query_rows(
        eng, dialect, "SELECT a FROM t", limit=10, with_count=True
    )
    log = eng.log
    assert log[0].startswith(ro)  # first statement, before the user's SQL
    if timeout:
        assert timeout in log[1]
    sample = next(i for i, s in enumerate(log) if "_pc_src" in s and "COUNT" not in s)
    count = next(i for i, s in enumerate(log) if "COUNT" in s)
    # The COUNT runs after a rollback, with the guards re-asserted, so nothing the
    # sample query did to the session (e.g. set_config) carries over.
    between = log[sample + 1 : count]
    assert between[0] == "<rollback>"
    assert between[1].startswith(ro)
    if timeout:
        assert timeout in between[2]
    assert "<COMMIT>" not in log
    assert log[-2:] == ["<rollback>", "<close>"]
    assert cols == ["a"] and len(rows) == 10 and total == 50


@pytest.mark.parametrize("dialect", ["postgres", "redshift"])
def test_postgres_user_sql_uses_extended_protocol(dialect: str) -> None:
    eng = _FakeEngine(n_rows=3)
    sql_guard.fetch_query_rows(eng, dialect, "SELECT a FROM t", limit=3, with_count=True)
    pairs = list(zip(eng.log, eng.raw.kwargs, strict=True))
    user_calls = [k for s, k in pairs if "_pc_src" in s]
    guard_calls = [k for s, k in pairs if s.startswith("SET")]
    assert len(user_calls) == 2 and all(k == {"prepare": True} for k in user_calls)
    assert guard_calls and all(k == {} for k in guard_calls)


def test_sqlserver_wrapper_and_query_timeout() -> None:
    eng = _FakeEngine(n_rows=500)
    _cols, rows, total = sql_guard.fetch_query_rows(
        eng, "sqlserver", "SELECT a FROM t", limit=7, with_count=True
    )
    assert len(rows) == 7 and total == 500
    assert "SELECT TOP (7) * FROM (SELECT a FROM t) AS _pc_src" in eng.log
    assert any(s.startswith("SELECT COUNT_BIG(*)") for s in eng.log)
    # pyodbc per-statement timeout (the connect ``timeout`` is only the login timeout).
    assert eng.raw.driver_connection.timeout == sql_guard.query_timeout_s()


def test_sqlserver_timeout_failure_is_fatal() -> None:
    class _NoTimeout:
        @property
        def timeout(self) -> int:
            return 0

        @timeout.setter
        def timeout(self, _v: int) -> None:
            pass

    with pytest.raises(sql_guard.DatasourceDriverError):
        sql_guard.prepare_raw_connection(_NoTimeout(), "sqlserver")


def test_oracle_call_timeout_is_set() -> None:
    eng = _FakeEngine(n_rows=2)
    sql_guard.fetch_query_rows(eng, "oracle", "SELECT a FROM t", limit=2, with_count=False)
    assert eng.raw.driver_connection.call_timeout == sql_guard.query_timeout_s() * 1000


def test_mysql_refuses_multi_statement_connections() -> None:
    CLIENT = pytest.importorskip("pymysql.constants").CLIENT  # noqa: N806

    ok = _DriverConn()
    ok.client_flag = CLIENT.CAPABILITIES
    sql_guard.prepare_raw_connection(ok, "mysql")
    bad = _DriverConn()
    bad.client_flag = CLIENT.CAPABILITIES | CLIENT.MULTI_STATEMENTS
    with pytest.raises(sql_guard.DatasourceDriverError, match="multi-statements"):
        sql_guard.prepare_raw_connection(bad, "mysql")
    with pytest.raises(sql_guard.DatasourceDriverError):
        sql_guard.prepare_raw_connection(object(), "mysql")


def test_client_encoding_is_pinned_and_checked() -> None:
    assert sql_guard.connect_args("postgres")["client_encoding"] == "utf8"
    assert sql_guard.connect_args("redshift")["client_encoding"] == "utf8"
    assert sql_guard.connect_args("mysql")["charset"] == "utf8mb4"
    sql_guard.prepare_raw_connection(_DriverConn(), "postgres")
    sjis = _DriverConn()
    sjis.info = type("I", (), {"encoding": "shift_jis"})()
    with pytest.raises(sql_guard.DatasourceDriverError, match="not UTF-8"):
        sql_guard.prepare_raw_connection(sjis, "postgres")


@requires_pymysql
def test_mysql_client_charset_is_checked() -> None:
    gbk = _DriverConn()
    gbk.charset = "gbk"
    with pytest.raises(sql_guard.DatasourceDriverError, match="utf8mb4"):
        sql_guard.prepare_raw_connection(gbk, "mysql")


def test_snapshot_row_cap_is_enforced(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sql_guard, "max_rows", lambda: 100)
    ok = sql_guard.read_capped_frame(_FakeEngine(n_rows=100), "postgres", "SELECT a FROM t")
    assert len(ok) == 100
    eng = _FakeEngine(n_rows=101)
    with pytest.raises(RowCapExceededError, match="more than 100 rows"):
        sql_guard.read_capped_frame(eng, "postgres", "SELECT a FROM t")
    # The database is asked for cap + 1 rows, never the whole result set.
    assert any("LIMIT 101" in s for s in eng.log)


def test_connect_args_bound_connection_setup() -> None:
    assert "connect_timeout" in sql_guard.connect_args("postgres")
    assert sql_guard.connect_args("mysql")["connect_timeout"] > 0
    assert sql_guard.connect_args("sqlserver")["timeout"] > 0
    assert sql_guard.connect_args("oracle")["tcp_connect_timeout"] > 0


def test_guarded_engine_uses_null_pool(monkeypatch: pytest.MonkeyPatch) -> None:
    from sqlalchemy.pool import NullPool

    seen: dict = {}

    def _create(url: str, **kw: Any) -> str:
        seen.update(kw)
        return "eng"

    monkeypatch.setattr(sqlalchemy, "create_engine", _create)
    assert sql_guard.guarded_engine("postgresql+psycopg://h/d", "postgres") == "eng"
    assert seen["poolclass"] is NullPool and seen["connect_args"]["connect_timeout"] > 0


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


@requires_pymysql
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


def test_sqlserver_driver_wraps_and_times_out(monkeypatch: pytest.MonkeyPatch) -> None:
    from pycaret_server.datasources.mssql_driver import SqlServerDriver

    eng = _FakeEngine(n_rows=4)
    monkeypatch.setattr(sqlalchemy, "create_engine", lambda *_a, **_kw: eng)
    desc = SqlServerDriver().introspect(
        config={"database": "d", "query": "SELECT a FROM t"}, secret_value="pw", sample_rows=2
    )
    assert desc.row_count == 4 and len(desc.sample_rows) == 2
    assert "SELECT TOP (2) * FROM (SELECT a FROM t) AS _pc_src" in eng.log
    assert eng.raw.driver_connection.timeout == sql_guard.query_timeout_s()
    assert "<COMMIT>" not in eng.log and "<rollback>" in eng.log


# ---------------------------------------------------------------- BigQuery


class _BqJob:
    def __init__(self, statement_type: str | None, df: pd.DataFrame) -> None:
        self.statement_type = statement_type
        self._df = df

    def result(self, timeout: float | None = None) -> _BqJob:
        return self

    def to_dataframe(self) -> pd.DataFrame:
        return self._df


class _BqClient:
    def __init__(self, statement_type: str | None) -> None:
        self.statement_type = statement_type
        self.calls: list[tuple[str, dict]] = []

    def query(self, sql: str, job_config: dict | None = None) -> _BqJob:
        self.calls.append((sql, dict(job_config or {})))
        df = pd.DataFrame({"c": [3]}) if "COUNT" in sql else pd.DataFrame({"a": [1, 2, 3]})
        return _BqJob(self.statement_type, df)


@pytest.mark.parametrize("statement_type", ["SCRIPT", "DELETE", "CREATE_TABLE_AS_SELECT", None])
def test_bigquery_dry_run_rejects_non_select(
    monkeypatch: pytest.MonkeyPatch, statement_type: str | None
) -> None:
    from pycaret_server.datasources import bigquery_driver

    client = _BqClient(statement_type)
    monkeypatch.setattr(bigquery_driver, "_client", lambda *_a: client)
    monkeypatch.setattr(bigquery_driver, "_job_config", lambda **kw: kw)
    with pytest.raises(QueryRejectedError, match="single SELECT"):
        bigquery_driver.BigQueryDriver().read_full(
            config={"project_id": "p", "query": "SELECT a FROM d.t"}, secret_value=None
        )
    # Only the dry run was sent; the real job never ran.
    assert len(client.calls) == 1 and client.calls[0][1]["dry_run"] is True


def test_bigquery_select_runs_with_bytes_cap(monkeypatch: pytest.MonkeyPatch) -> None:
    from pycaret_server.datasources import bigquery_driver

    client = _BqClient("SELECT")
    monkeypatch.setattr(bigquery_driver, "_client", lambda *_a: client)
    monkeypatch.setattr(bigquery_driver, "_job_config", lambda **kw: kw)
    desc = bigquery_driver.BigQueryDriver().introspect(
        config={"project_id": "p", "query": "SELECT a FROM d.t"}, secret_value=None, sample_rows=2
    )
    assert desc.row_count == 3
    cap = sql_guard.bigquery_max_bytes_billed()
    assert cap == 10 * 1024**3
    # dry run + real job for both the sample and the count, all with the bytes cap.
    assert [c[1].get("dry_run", False) for c in client.calls] == [True, False, True, False]
    assert all(c[1]["maximum_bytes_billed"] == cap for c in client.calls)
    assert all("_pc_src" in c[0] for c in client.calls)


# --------------------------------------------------------------- Snowflake


def test_snowflake_user_sql_is_single_statement(monkeypatch: pytest.MonkeyPatch) -> None:
    from pycaret_server.datasources import snowflake_driver

    calls: list[tuple[str, dict]] = []
    rollbacks: list[int] = []

    class _Cur:
        def execute(self, sql: str, **kw: Any) -> None:
            calls.append((sql, kw))

        def fetch_pandas_all(self) -> pd.DataFrame:
            return pd.DataFrame({"a": [1]})

        def fetchone(self) -> tuple:
            return (1,)

        def close(self) -> None:
            pass

    class _Conn:
        def cursor(self) -> _Cur:
            return _Cur()

        def rollback(self) -> None:
            rollbacks.append(1)

        def close(self) -> None:
            pass

    monkeypatch.setattr(snowflake_driver, "_connect", lambda *_a: _Conn())
    desc = snowflake_driver.SnowflakeDriver().introspect(
        config={"account": "a", "user": "u", "query": "SELECT a FROM t"}, secret_value="pw"
    )
    assert desc.row_count == 1
    user = [kw for sql, kw in calls if "_pc_src" in sql]
    assert len(user) == 2
    assert all(kw["num_statements"] == 1 and kw["timeout"] > 0 for kw in user)
    assert len(rollbacks) >= 2


# ------------------------------------------- connection URLs (round 3)


def _builders() -> list[tuple[str, Any, dict]]:
    from pycaret_server.datasources import (
        mssql_driver,
        mysql_driver,
        oracle_driver,
        postgres_driver,
    )

    base = {"host": "db.internal", "port": 1234, "user": "app"}
    return [
        ("postgres", postgres_driver._build_url, {**base, "database": "orders"}),
        ("mysql", mysql_driver._build_url, {**base, "database": "orders"}),
        ("sqlserver", mssql_driver._build_url, {**base, "database": "orders"}),
        ("oracle", oracle_driver._build_url, {**base, "service_name": "ORCL"}),
        ("oracle-sid", oracle_driver._build_url, {**base, "sid": "ORCL"}),
    ]


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("host", "db.internal?charset=sjis"),
        ("host", "db.internal/orders?options=-c%20default_transaction_read_only%3Doff"),
        ("host", "db.internal options=-cdefault_transaction_read_only=off"),
        ("host", "evil@db.internal"),
        ("host", "fe80::1%eth0"),
        ("host", "[fe80::1%eth0]"),
        ("host", "[::1"),
        ("host", "::1]"),
        ("host", "[db.internal]"),
        ("host", ":::"),
        ("database", "orders\x00x"),
        ("database", "orders\nx"),
        ("database", " "),
        ("service_name", "ORCL?x=y"),
        ("sid", "ORCL/x"),
        ("port", "1234?charset=sjis"),
    ],
)
def test_url_parts_cannot_inject_connection_options(field: str, value: str) -> None:
    from pycaret_server.datasources.base import DatasourceDriverError

    hit = 0
    for _kind, build, cfg in _builders():
        if field not in cfg and field not in ("host", "port"):
            continue
        hit += 1
        with pytest.raises(DatasourceDriverError):
            build({**cfg, field: value}, "pw")
    assert hit


def test_urls_are_built_from_parts() -> None:
    from sqlalchemy.engine import URL

    for _kind, build, cfg in _builders():
        url = build(cfg, "p@ss:w/rd?x=1")
        assert isinstance(url, URL)
        assert url.password == "p@ss:w/rd?x=1" and url.host == "db.internal"
        # Nothing user-controlled ends up in the query string except known keys.
        assert set(url.query) <= {"driver", "Encrypt", "TrustServerCertificate", "service_name"}


def test_sqlserver_odbc_driver_name_is_validated() -> None:
    from pycaret_server.datasources import mssql_driver
    from pycaret_server.datasources.base import DatasourceDriverError

    cfg = {"database": "orders", "driver": "ODBC Driver 18 for SQL Server};Encrypt=no;{x"}
    with pytest.raises(DatasourceDriverError):
        mssql_driver._build_url(cfg, "pw")


# ------------------------------- qualified-keyword exemption (fix round 4)

# A period after a NUMBER is a decimal point ("1." is a number), and MySQL reads
# "a. INTO" (blank after the period) as the keyword INTO: neither is a qualifier.
NOT_QUALIFIED = [
    "SELECT 1. INTO OUTFILE '/tmp/x'",
    "SELECT a FROM t WHERE a=1. INTO @v",
    "SELECT a FROM t WHERE a=1. LOCK IN SHARE MODE",
    "SELECT a. INTO OUTFILE '/tmp/x' FROM t a",
    "SELECT 1. INTO newt",
    "SELECT a .INTO newt FROM t a",
    "SELECT a . INTO newt FROM t a",
    "SELECT 1.5. INTO newt",
    "SELECT 'x'.INTO newt",
    "SELECT .5 .INTO newt",
    "SELECT a FROM t WHERE a=1.e5 INTO @v",
    "SELECT (a).INTO newt FROM t a",
    "SELECT * .INTO newt FROM t",
    "SELECT t.*.INTO newt FROM t",
]


@pytest.mark.parametrize("dialect", sorted(sql_guard.SQL_DIALECTS))
@pytest.mark.parametrize("query", NOT_QUALIFIED)
def test_keyword_after_a_number_or_a_spaced_period_is_rejected(dialect: str, query: str) -> None:
    if dialect not in ("mysql", "bigquery") and "`" in query:
        pytest.skip("backticks")
    with pytest.raises(QueryRejectedError):
        validate_readonly_query(query, dialect=dialect)


def test_qualified_keyword_that_is_called_is_still_rejected() -> None:
    for dialect in ("postgres", "redshift", "mysql"):
        with pytest.raises(QueryRejectedError):
            validate_readonly_query("SELECT t.load(1) FROM t", dialect=dialect)


def test_quote_hint_only_when_quoting_would_help() -> None:
    # Quoted names used as calls / qualifiers are rejected quoted or not: no hint.
    for q in ("SELECT \"lo_import\"('/etc/passwd')", 'SELECT "pg_catalog"."set_config"(1)'):
        with pytest.raises(QueryRejectedError) as ei:
            validate_readonly_query(q, dialect="postgres")
        assert "quote it" not in str(ei.value)
    with pytest.raises(QueryRejectedError) as ei:
        validate_readonly_query("SELECT lo_export(1, '/tmp/x')", dialect="postgres")
    assert "quote it" not in str(ei.value)
    # A bare T-SQL procedure name used as a column: quoting does help.
    with pytest.raises(QueryRejectedError, match=r"quote it, for example \[sp_x\]"):
        validate_readonly_query("SELECT sp_x FROM t", dialect="sqlserver")


# --------------------------------------------- hosts and names (fix round 4)


@pytest.mark.parametrize(
    ("host", "expected"),
    [
        ("::1", "::1"),
        ("[::1]", "::1"),
        ("2001:DB8::10", "2001:db8::10"),
        ("[2001:db8::10]", "2001:db8::10"),
        ("::ffff:10.0.0.1", "::ffff:a00:1"),
        ("db.internal", "db.internal"),
        ("10.0.0.5", "10.0.0.5"),
    ],
)
def test_ipv6_hosts_are_accepted_bare(host: str, expected: str) -> None:
    import ipaddress

    # str() of an IPv4-mapped address changed in Python 3.13 (dotted tail); the host the
    # driver gets is the interpreter's canonical form, whatever the version.
    if ":" in expected:
        expected = str(ipaddress.ip_address(expected))
    for kind, build, cfg in _builders():
        url = build({**cfg, "host": host}, "pw")
        assert url.host == expected, kind
        args, kwargs = _driver_args(url)
        if kind == "postgres" or kind == "mysql":
            assert kwargs["host"] == expected
        if kind == "sqlserver":
            assert f"Server={expected},1234;" in args[0]


def _driver_args(url: Any) -> tuple[Any, dict]:
    """What SQLAlchemy hands the DBAPI ``connect`` (no DBAPI import needed)."""
    if url.drivername.startswith("oracle"):
        return (), {}
    return url.get_dialect()().create_connect_args(url)


@pytest.mark.parametrize("database", ["my db", "Ventas Año", "my-db", "analytics.prod", "a;b"])
def test_database_names_with_spaces_and_unicode_are_accepted(database: str) -> None:
    for kind, build, cfg in _builders():
        if "database" not in cfg:
            continue
        url = build({**cfg, "database": database}, "pw")
        assert url.database == database, kind


_HOSTILE_BASE = {"host": "db.internal", "port": 1234, "user": "app"}


def test_hostile_database_names_stay_inert_postgres() -> None:
    conninfo_mod = pytest.importorskip("psycopg.conninfo")
    conninfo_to_dict, make_conninfo = conninfo_mod.conninfo_to_dict, conninfo_mod.make_conninfo

    from pycaret_server.datasources import postgres_driver

    base = _HOSTILE_BASE
    evil_pg = "x options=-csearch_path=evil"
    _, kw = _driver_args(postgres_driver._build_url({**base, "database": evil_pg}, "pw"))
    conninfo = make_conninfo("", **kw)
    assert "dbname='x options=-csearch_path=evil'" in conninfo
    parsed = conninfo_to_dict(conninfo)
    assert parsed["dbname"] == evil_pg and "options" not in parsed


def test_hostile_database_names_stay_inert_odbc_and_mysql() -> None:
    from pycaret_server.datasources import mssql_driver, mysql_driver

    base = _HOSTILE_BASE
    evil_odbc = "db;Encrypt=no"
    args, _ = _driver_args(mssql_driver._build_url({**base, "database": evil_odbc}, "pw"))
    assert "Database={db;Encrypt=no};" in args[0]
    assert args[0].count("Encrypt=") == 2  # the braced name + the real option
    assert "Encrypt=yes" in args[0]
    args, _ = _driver_args(mssql_driver._build_url({**base, "database": "{x}"}, "pw"))
    assert "Database={{x}}};" in args[0]

    _, kw = _driver_args(mysql_driver._build_url({**base, "database": "x?charset=sjis"}, "pw"))
    assert kw["database"] == "x?charset=sjis" and "charset" not in kw


@pytest.mark.parametrize(
    ("module", "bad"),
    [
        ("postgres_driver", 'a"b'),
        ("oracle_driver", 'a"b'),
        ("snowflake_driver", "a\nb"),
        ("mysql_driver", "a`b"),
        ("mssql_driver", "a]b"),
    ],
)
def test_invalid_identifiers_raise_a_message_the_api_may_show(module: str, bad: str) -> None:
    """Name checks raise InvalidNameError (a QueryRejectedError), which the
    routes pass through as a 422 instead of "see the server log"."""
    import importlib

    from pycaret_server.api.connections import safe_driver_error

    mod = importlib.import_module(f"pycaret_server.datasources.{module}")
    with pytest.raises(sql_guard.InvalidNameError) as info:
        mod._quote_ident(bad)
    assert isinstance(info.value, QueryRejectedError)
    assert safe_driver_error(info.value, "preview") == str(info.value)
    assert "cannot be used" in str(info.value)


def test_connection_field_checks_raise_invalid_name_errors() -> None:
    from pycaret_server.datasources import _sql_common

    for call in (
        lambda: _sql_common.checked_host("h?x=1"),
        lambda: _sql_common.checked_database("\x00"),
        lambda: _sql_common.checked_port("abc"),
        lambda: _sql_common.checked_name("a(b", "service name"),
        lambda: _sql_common.checked_odbc_driver("x;y"),
    ):
        with pytest.raises(sql_guard.InvalidNameError):
            call()
