"""Guards for user-written SQL registered as a data source.

A data source can be defined by a free-form query instead of a table.
That text is untrusted: it is run against the customer's database with
the connection's credentials, once for a preview and again every time
the dataset is snapshotted. This module is the single place that

* validates the text with a small, strict, per-dialect lexer (one
  read-only ``SELECT``; no comments, ``;``, backslashes, dollar / q-quotes,
  unbalanced parentheses or data-modifying / side-effecting keywords);
* wraps it in a dialect-correct row limit (a derived table) so the
  database, not the client, bounds the work;
* runs it so the *database driver* also refuses a second statement
  (Postgres extended protocol, Snowflake ``num_statements=1``, MySQL
  without ``CLIENT.MULTI_STATEMENTS``, BigQuery dry-run statement type,
  T-SQL derived table) inside a read-only, time-bounded transaction
  that is always rolled back.

The layers are independent on purpose: the lexer is fail-closed (it
rejects anything it cannot read exactly the way the database will), and
the driver-level single-statement enforcement still holds if the lexer
were ever wrong. Neither replaces a least-privilege, read-only database
login, which SQL Server, Snowflake and BigQuery connections in particular
must use (those engines have no read-only session the server can force).

Known, documented restrictions of the lexer:

* ``#`` is always rejected (MySQL comment), so Postgres ``#>`` / ``#>>``
  JSON operators must be written as ``->`` chains or ``jsonb_extract_path``.
* ``$`` is rejected on Postgres / Redshift / Snowflake (dollar quoting,
  ``SYSTEM$`` functions), ``\\`` everywhere (backslash escapes differ per
  engine), and non-ASCII characters outside quotes.
* The derived-table wrapper needs unique, named output columns
  (``SELECT a.id, b.id`` must alias one of them).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from pycaret_server.datasources.base import DatasourceDriverError

MAX_QUERY_CHARS = 20_000

SQL_DIALECTS = frozenset(
    {"postgres", "redshift", "mysql", "sqlserver", "oracle", "snowflake", "bigquery"}
)


class QueryRejectedError(DatasourceDriverError):
    """The query text is not an acceptable read-only SELECT."""


class RowCapExceededError(DatasourceDriverError):
    """A snapshot read produced more rows than the configured cap."""


# Statement keywords and side-effecting names that must not appear as an
# unquoted word anywhere in the query (even nested in a CTE or subquery).
_FORBIDDEN = frozenset(
    {
        # DML / DDL / DCL
        "INSERT",
        "UPDATE",
        "DELETE",
        "MERGE",
        "UPSERT",
        "TRUNCATE",
        "DROP",
        "ALTER",
        "CREATE",
        "GRANT",
        "REVOKE",
        "DENY",
        "RENAME",
        "COMMENT",
        "INTO",  # SELECT ... INTO creates a table / writes a file
        # procedures, dynamic SQL, remote / file access
        "CALL",
        "EXEC",
        "EXECUTE",
        "PREPARE",
        "DEALLOCATE",
        "DO",
        "COPY",
        "EXPORT",
        "IMPORT",
        "LOAD",
        "UNLOAD",
        "PUT",
        "REMOVE",
        "UNDROP",
        "OPENROWSET",
        "OPENQUERY",
        "OPENDATASOURCE",
        "LOAD_FILE",
        "GET_LOCK",
        "RELEASE_LOCK",
        "RELEASE_ALL_LOCKS",
        "UESCAPE",
        "SET_CONFIG",
        # transaction / session control (would end the read-only transaction)
        "BEGIN",
        "START",
        "COMMIT",
        "ROLLBACK",
        "SAVEPOINT",
        "RELEASE",
        "ABORT",
        "SET",
        "RESET",
        "UNSET",
        "DECLARE",
        "USE",
        "LOCK",
        "UNLOCK",
        "DISCARD",
        "LISTEN",
        "UNLISTEN",
        "NOTIFY",
        # server administration
        "RESTORE",
        "BACKUP",
        "KILL",
        "SHUTDOWN",
        "DBCC",
        "RECONFIGURE",
        "WAITFOR",
        "RECEIVE",
        "SEND",
        "VACUUM",
        "ANALYZE",
        "CLUSTER",
        "REINDEX",
        "CHECKPOINT",
        "REFRESH",
        "FLUSH",
        "PURGE",
        "HANDLER",
        "INSTALL",
        "UNINSTALL",
        "OPTIMIZE",
        "REPAIR",
        # scripting (BigQuery / Snowflake scripts)
        "ASSERT",
        "RAISE",
    }
)

# Function-name prefixes with side effects (remote sessions, files, server
# signals, extended stored procedures, packages that sleep / lock / talk to
# the network). Checked on unquoted words and on quoted names used as calls.
_FORBIDDEN_PREFIXES = (
    "DBLINK",
    "POSTGRES_FDW",
    "XP_",
    "SP_",
    "LO_",
    "PG_TERMINATE",
    "PG_CANCEL",
    "PG_RELOAD",
    "PG_READ",
    "PG_ROTATE",
    "PG_SWITCH",
    "PG_LS_",
    "PG_FILE",
    "PG_STAT_FILE",
    "PG_ADVISORY",
    "PG_LOGICAL",
    "PG_REPLICATION",
    "PG_CREATE",
    "PG_DROP",
    "PG_PROMOTE",
    "PG_BACKUP",
    "PG_START_BACKUP",
    "PG_STOP_BACKUP",
    "PG_IMPORT",
    "PG_WAL_REPLAY",
    "PG_LOG_",
    "QUERY_TO_XML",
    "DBMS_",
    "UTL_",
    "SYSTEM$",
)

# T-SQL table / locking hints (``WITH (...)`` is rejected separately).
_SQLSERVER_HINTS = frozenset(
    {
        "TABLOCK",
        "TABLOCKX",
        "UPDLOCK",
        "HOLDLOCK",
        "PAGLOCK",
        "ROWLOCK",
        "XLOCK",
        "NOLOCK",
        "READCOMMITTEDLOCK",
        "SERIALIZABLE",
        "REPEATABLEREAD",
        "READPAST",
    }
)

_DOLLAR_DIALECTS = frozenset({"postgres", "redshift", "snowflake"})
_BACKTICK_DIALECTS = frozenset({"mysql", "bigquery"})
_WS = frozenset(" \t\r\n")


@dataclass(frozen=True)
class _Tok:
    kind: str  # "word" | "qident" | "punct"
    text: str  # upper-cased word / quoted content, or the punctuation char
    depth: int  # paren depth at the token


def _reject(msg: str) -> QueryRejectedError:
    return QueryRejectedError(msg)


def _scan_quoted(sql: str, i: int, quote: str, dialect: str) -> tuple[int, str]:
    """Return ``(index past the closing quote, content)`` for a quoted run.

    A doubled quote is an escaped quote (standard SQL), except on
    BigQuery where ``''`` is not an escape and ``'''`` opens a
    triple-quoted string: there any quote directly after a closing quote
    is rejected so both readings agree. Backslashes were rejected
    before lexing, so no engine can read an escape we do not see.
    """
    n = len(sql)
    j = i + 1
    while j < n:
        if sql[j] == quote:
            if j + 1 < n and sql[j + 1] == quote:
                if dialect == "bigquery":
                    raise _reject(
                        "Doubled or triple quotes are not allowed in BigQuery queries. "
                        "Use the other quote character to include a quote."
                    )
                j += 2
                continue
            return j + 1, sql[i + 1 : j]
        j += 1
    raise _reject("The query has an unterminated quote.")


def _lex(sql: str, dialect: str) -> list[_Tok]:
    """Tokenise ``sql`` for ``dialect``; raise on anything ambiguous."""
    toks: list[_Tok] = []
    n = len(sql)
    depth = 0
    i = 0
    word_re = re.compile(
        r"[A-Za-z_][A-Za-z0-9_]*" if dialect in _DOLLAR_DIALECTS else r"[A-Za-z_][A-Za-z0-9_$]*"
    )
    while i < n:
        c = sql[i]
        if c in _WS:
            i += 1
            continue
        if ord(c) > 127:
            raise _reject(
                "Characters outside plain ASCII are only allowed inside quotes. "
                "Quote identifiers that contain them."
            )
        if sql.startswith("--", i) or sql.startswith("/*", i) or sql.startswith("//", i):
            raise _reject(
                "SQL comments are not allowed in a data-source query. Remove them and try again."
            )
        if c == "#":
            raise _reject(
                "The # character is not allowed (it starts a comment on MySQL). "
                "For Postgres JSON paths use -> / ->> or jsonb_extract_path."
            )
        if c == ";":
            raise _reject(
                "Only a single statement is allowed. Remove every semicolon, including a trailing one."
            )
        if c == "$" and dialect in _DOLLAR_DIALECTS:
            raise _reject(
                "The $ character is not allowed here (dollar-quoted strings, "
                "SYSTEM$ functions and variables are not supported)."
            )
        if c in "{}" and dialect in ("sqlserver", "mysql"):
            raise _reject("Curly braces (ODBC escape sequences) are not allowed.")
        if c == "`" and dialect not in _BACKTICK_DIALECTS:
            raise _reject("Backticks are not valid quotes for this database.")
        if c in ("'", '"', "`"):
            # Oracle alternative quoting q'[...]' / nq'[...]' changes the delimiter.
            if (
                c == "'"
                and dialect == "oracle"
                and toks
                and toks[-1].kind == "word"
                and toks[-1].text in ("Q", "NQ")
                and i > 0
                and sql[i - 1] in "qQ"
            ):
                raise _reject(
                    "Oracle q'...' quoting is not allowed. Use '...' with doubled quotes."
                )
            end, content = _scan_quoted(sql, i, c, dialect)
            if c != "'":
                toks.append(_Tok("qident", content.upper(), depth))
            i = end
            continue
        if c == "[" and dialect == "sqlserver":
            end = sql.find("]", i + 1)
            if end < 0:
                raise _reject("The query has an unterminated [identifier].")
            content = sql[i + 1 : end]
            if end + 1 < n and sql[end + 1] == "]":
                raise _reject("']]' inside a [bracketed identifier] is not allowed.")
            if any(q in content for q in ("'", '"', "[", "`")):
                raise _reject("Quotes inside a [bracketed identifier] are not allowed.")
            toks.append(_Tok("qident", content.upper(), depth))
            i = end + 1
            continue
        if c == "(":
            toks.append(_Tok("punct", "(", depth))
            depth += 1
            i += 1
            continue
        if c == ")":
            depth -= 1
            if depth < 0:
                raise _reject("The query has an unmatched closing parenthesis.")
            toks.append(_Tok("punct", ")", depth))
            i += 1
            continue
        m = word_re.match(sql, i)
        if m:
            toks.append(_Tok("word", m.group(0).upper(), depth))
            i = m.end()
            continue
        if ord(c) < 32 or ord(c) == 127:
            raise _reject("The query contains a control character.")
        i += 1
    if depth != 0:
        raise _reject("The query has an unclosed parenthesis.")
    return toks


def _forbidden_name(name: str) -> bool:
    return name in _FORBIDDEN or name.startswith(_FORBIDDEN_PREFIXES)


def _forbidden_call(name: str) -> bool:
    """A quoted name used as a function: check every dotted segment."""
    parts = [p.strip() for p in name.split(".")] + [name]
    return any(p and (p.startswith(_FORBIDDEN_PREFIXES) or p in _FORBIDDEN) for p in parts)


def validate_readonly_query(query: str, *, dialect: str) -> str:
    """Return ``query`` stripped, or raise :class:`QueryRejectedError`.

    ``dialect`` is the connector kind and must be a SQL kind: lexing is
    exact per dialect (quotes, identifiers, comments) and fail-closed.
    """
    if dialect not in SQL_DIALECTS:
        raise _reject("SQL queries are not supported for this kind of connection.")
    if not isinstance(query, str) or not query.strip():
        raise _reject("The query is empty.")
    if len(query) > MAX_QUERY_CHARS:
        raise _reject(f"The query is longer than {MAX_QUERY_CHARS:,} characters.")
    sql = query.strip()
    if "\\" in sql:
        raise _reject(
            "Backslashes are not allowed in a data-source query (databases disagree on "
            "what they escape). Write quotes by doubling them: 'it''s'."
        )
    for ch in sql:
        if (ord(ch) < 32 and ch not in _WS) or ord(ch) == 127:
            raise _reject("The query contains a control character.")

    toks = _lex(sql, dialect)
    words = [t for t in toks if t.kind == "word"]
    if not toks or toks[0].kind != "word" or toks[0].text not in ("SELECT", "WITH"):
        raise _reject("Only SELECT queries (optionally starting with WITH) are allowed.")

    bad = sorted({t.text for t in words if _forbidden_name(t.text)})
    for k, t in enumerate(toks):
        nxt = toks[k + 1] if k + 1 < len(toks) else None
        if (
            t.kind == "qident"
            and nxt is not None
            and nxt.kind == "punct"
            and nxt.text == "("
            and _forbidden_call(t.text)
        ):
            bad.append(t.text.lower())
        # Row-locking clauses: FOR UPDATE (UPDATE is already forbidden),
        # FOR SHARE / FOR KEY SHARE / FOR NO KEY UPDATE.
        if (
            t.kind == "word"
            and t.text == "FOR"
            and nxt is not None
            and nxt.kind == "word"
            and nxt.text in ("SHARE", "KEY", "NO")
        ):
            bad.append(f"FOR {nxt.text}")
    if bad:
        raise _reject(
            f"The query uses {', '.join(sorted(set(bad)))}, which is not allowed in a "
            "data-source query. Only read-only SELECT queries are allowed."
        )

    if dialect == "sqlserver":
        _check_sqlserver(toks)
    return sql


def _check_sqlserver(toks: list[_Tok]) -> None:
    """T-SQL extras: the query runs as a derived table under ``SELECT TOP``."""
    if toks[0].text == "WITH":
        raise _reject(
            "SQL Server queries cannot start with WITH here (the query runs as a derived "
            "table). Rewrite the CTE as a subquery in FROM."
        )
    for k, t in enumerate(toks):
        nxt = toks[k + 1] if k + 1 < len(toks) else None
        if t.kind == "word" and t.text in _SQLSERVER_HINTS:
            raise _reject(f"Table and locking hints ({t.text}) are not allowed.")
        if t.kind == "word" and t.text == "WITH" and nxt is not None and nxt.kind == "punct":
            raise _reject("Table hints, WITH (...), are not allowed.")
    # T-SQL needs no ';' between statements, so a SELECT that does not
    # start the query, a subquery or a set operation starts a new statement.
    for k, t in enumerate(toks):
        if k == 0 or t.kind != "word" or t.text != "SELECT":
            continue
        prev = toks[k - 1]
        if not (
            (prev.kind == "punct" and prev.text == "(")
            or (prev.kind == "word" and prev.text in ("UNION", "ALL", "EXCEPT", "INTERSECT"))
        ):
            raise _reject(
                "Only one statement is allowed: a SELECT must start the query, a "
                "subquery or follow UNION / EXCEPT / INTERSECT."
            )
    top_words = {t.text for t in toks if t.kind == "word" and t.depth == 0}
    has_order = any(
        t.kind == "word"
        and t.depth == 0
        and t.text == "ORDER"
        and k + 1 < len(toks)
        and toks[k + 1].kind == "word"
        and toks[k + 1].text == "BY"
        for k, t in enumerate(toks)
    )
    if has_order and not ({"TOP", "OFFSET"} & top_words):
        raise _reject(
            "SQL Server does not allow ORDER BY in a derived table without TOP or OFFSET. "
            "Remove the ORDER BY (row order of a dataset is not kept) or add TOP."
        )


def resolve_user_query(config: dict[str, Any], dialect: str) -> str | None:
    """Validated ``config['query']`` or ``None`` when the source is a table."""
    q = config.get("query")
    if not q:
        return None
    return validate_readonly_query(str(q), dialect=dialect)


# ---------------------------------------------------------------- limits

_LIMIT_KINDS = frozenset({"postgres", "redshift", "mysql", "snowflake", "bigquery"})


def limited_select(dialect: str, query: str, n: int) -> str:
    """``query`` wrapped in a derived table so the database returns at most ``n`` rows."""
    n = int(n)
    if dialect in _LIMIT_KINDS:
        return f"SELECT * FROM ({query}) AS _pc_src LIMIT {n}"
    if dialect == "oracle":
        return f"SELECT * FROM ({query}) _pc_src FETCH FIRST {n} ROWS ONLY"
    if dialect == "sqlserver":
        return f"SELECT TOP ({n}) * FROM ({query}) AS _pc_src"
    raise QueryRejectedError("SQL queries are not supported for this kind of connection.")


def counted_select(dialect: str, query: str) -> str:
    """``SELECT COUNT(*)`` over ``query`` (as a derived table)."""
    if dialect in _LIMIT_KINDS:
        return f"SELECT COUNT(*) AS c FROM ({query}) AS _pc_src"
    if dialect == "oracle":
        return f"SELECT COUNT(*) AS c FROM ({query}) _pc_src"
    if dialect == "sqlserver":
        return f"SELECT COUNT_BIG(*) AS c FROM ({query}) AS _pc_src"
    raise QueryRejectedError("SQL queries are not supported for this kind of connection.")


# ----------------------------------------------------- session / timeouts


def _settings() -> Any:
    from pycaret_server.config import get_settings

    return get_settings()


def max_rows() -> int:
    return int(_settings().sql_query_max_rows)


def query_timeout_s() -> int:
    return int(_settings().sql_query_timeout_seconds)


def connect_timeout_s() -> int:
    return int(_settings().sql_connect_timeout_seconds)


def bigquery_max_bytes_billed() -> int:
    return int(_settings().sql_bigquery_max_bytes_billed)


def connect_args(dialect: str) -> dict[str, Any]:
    """DBAPI ``connect_args`` that bound connection setup (and, where the
    driver has the option, individual network reads)."""
    ct = connect_timeout_s()
    qt = query_timeout_s()
    if dialect in ("postgres", "redshift"):
        return {"connect_timeout": ct}
    if dialect == "mysql":
        return {"connect_timeout": ct, "read_timeout": qt, "write_timeout": qt}
    if dialect == "sqlserver":
        # pyodbc ``timeout`` is the LOGIN timeout; the per-statement query
        # timeout is set on the connection in :func:`prepare_raw_connection`.
        return {"timeout": ct}
    if dialect == "oracle":
        return {"tcp_connect_timeout": float(ct)}
    return {}


def guarded_engine(url: str, dialect: str) -> Any:
    """A SQLAlchemy engine for user queries: bounded connect, no pooling.

    ``NullPool`` closes the DBAPI connection when it is released, so the
    per-call engine never keeps a session (or its state) alive.
    """
    from sqlalchemy import create_engine
    from sqlalchemy.pool import NullPool

    return create_engine(url, connect_args=connect_args(dialect), poolclass=NullPool)


def session_guard_statements(dialect: str) -> list[str]:
    """Statements run at the start of every transaction, before the user's query.

    The transaction is always rolled back, so a read-only transaction
    leaves nothing behind even if validation were bypassed. They are
    re-run for each user-SQL execution (preview and count each get their
    own transaction), so nothing the first statement changed carries over.
    """
    qt = query_timeout_s()
    if dialect == "postgres":
        return ["SET TRANSACTION READ ONLY", f"SET LOCAL statement_timeout = {qt * 1000}"]
    if dialect == "redshift":
        return ["SET TRANSACTION READ ONLY", f"SET statement_timeout TO {qt * 1000}"]
    if dialect == "mysql":
        return [
            "SET SESSION TRANSACTION READ ONLY",
            f"SET SESSION max_execution_time = {qt * 1000}",
        ]
    if dialect == "oracle":
        return ["SET TRANSACTION READ ONLY"]
    if dialect == "sqlserver":
        return [f"SET LOCK_TIMEOUT {qt * 1000}"]
    if dialect == "snowflake":
        return [f"ALTER SESSION SET STATEMENT_TIMEOUT_IN_SECONDS = {qt}"]
    return []


def prepare_raw_connection(driver_conn: Any, dialect: str) -> None:
    """Driver-level guards on the raw DBAPI connection (fail-closed).

    * MySQL: refuse a connection negotiated with ``CLIENT.MULTI_STATEMENTS``.
    * SQL Server: pyodbc per-statement query timeout (``conn.timeout``).
    * Oracle: python-oracledb ``call_timeout`` (milliseconds).
    """
    qt = query_timeout_s()
    if dialect == "mysql":
        from pymysql.constants import CLIENT

        flag = getattr(driver_conn, "client_flag", None)
        if not isinstance(flag, int) or flag & CLIENT.MULTI_STATEMENTS:
            raise DatasourceDriverError(
                "refusing to run a user query on a MySQL connection with multi-statements enabled"
            )
    elif dialect == "sqlserver":
        driver_conn.timeout = qt
        if getattr(driver_conn, "timeout", None) != qt:
            raise DatasourceDriverError("could not set the SQL Server query timeout")
    elif dialect == "oracle":
        driver_conn.call_timeout = qt * 1000


def execute_single_statement(cursor: Any, dialect: str, sql: str) -> None:
    """Execute ``sql`` so the driver itself refuses more than one statement.

    Postgres / Redshift: ``prepare=True`` sends Parse/Bind/Execute (the
    extended protocol), which the server rejects with "cannot insert
    multiple commands into a prepared statement". Without it psycopg uses
    the simple protocol, which runs every ``;``-separated statement (an
    empty params tuple does not change that). No params are sent, so a
    ``%`` in the query is not treated as a placeholder.
    """
    if dialect in ("postgres", "redshift"):
        cursor.execute(sql, prepare=True)
    else:
        cursor.execute(sql)


def _run_in_txn(raw: Any, dialect: str, sql: str, fetch: int) -> tuple[list[str], list[tuple]]:
    cur = raw.cursor()
    try:
        for stmt in session_guard_statements(dialect):
            cur.execute(stmt)
        execute_single_statement(cur, dialect, sql)
        columns = [str(d[0]) for d in (cur.description or [])]
        rows = [tuple(r) for r in cur.fetchmany(fetch)]
    finally:
        cur.close()
    return columns, rows


def fetch_query_rows(
    eng: Any, dialect: str, query: str, *, limit: int, with_count: bool
) -> tuple[list[str], list[tuple], int | None]:
    """Run a validated user query on a SQLAlchemy engine under the guards.

    Returns ``(column_names, rows, total_rows_or_None)`` with at most
    ``limit`` rows. Works on the raw DBAPI connection so the guards in
    :func:`prepare_raw_connection` / :func:`execute_single_statement`
    apply. The sample and the count each run in their own read-only,
    time-bounded transaction; both are rolled back, never committed.
    """
    with eng.connect() as conn:
        raw = conn.connection
        prepare_raw_connection(getattr(raw, "driver_connection", raw), dialect)
        try:
            columns, rows = _run_in_txn(raw, dialect, limited_select(dialect, query, limit), limit)
            total: int | None = None
            if with_count:
                raw.rollback()
                _, crow = _run_in_txn(raw, dialect, counted_select(dialect, query), 1)
                total = int(crow[0][0] or 0) if crow else 0
        finally:
            raw.rollback()
    return columns, rows, total


def frame_from_rows(columns: list[str], rows: list[tuple]) -> Any:
    import pandas as pd

    return pd.DataFrame(rows, columns=columns)


def check_row_cap(n_rows: int, cap: int) -> None:
    if n_rows > cap:
        raise RowCapExceededError(
            f"The query returns more than {cap:,} rows. Add a filter or aggregate it, "
            "or raise the server's sql_query_max_rows setting."
        )


def read_capped_frame(eng: Any, dialect: str, query: str) -> Any:
    """Snapshot read of a user query, bounded by the row cap."""
    cap = max_rows()
    columns, rows, _ = fetch_query_rows(eng, dialect, query, limit=cap + 1, with_count=False)
    check_row_cap(len(rows), cap)
    return frame_from_rows(columns, rows)


def run_guarded_query(
    url: str, dialect: str, query: str, *, limit: int | None, with_count: bool
) -> tuple[list[str], list[tuple], int | None]:
    """Run ``query`` on a guarded (``NullPool``) engine: a preview when
    ``limit`` is set, a row-capped snapshot otherwise."""
    eng = guarded_engine(url, dialect)
    if limit is None:
        cap = max_rows()
        cols, rows, total = fetch_query_rows(eng, dialect, query, limit=cap + 1, with_count=False)
        check_row_cap(len(rows), cap)
        return cols, rows, total
    return fetch_query_rows(eng, dialect, query, limit=limit, with_count=with_count)
