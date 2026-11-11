"""Guards for user-written SQL registered as a data source.

A data source can be defined by a free-form query instead of a table.
That text is untrusted: it is run against the customer's database with
the connection's credentials, once for a preview and again every time
the dataset is snapshotted. This module is the single place that

* validates the text (one read-only ``SELECT`` / ``WITH`` statement, no
  comments, no ``;``, no data-modifying keywords) with a small lexer
  that understands string literals and quoted identifiers, so a
  keyword or ``;`` *inside* a literal is fine and one outside is not;
* wraps it in a dialect-correct row limit so the database, not the
  client, bounds the work;
* names the per-dialect connection / session options (read-only
  transaction, statement timeout, connect timeout).

Validation is defence in depth, not a sandbox: the database role should
also be read-only, and the session guards below make the database
enforce that wherever the dialect supports it.
"""

from __future__ import annotations

import re
from typing import Any

from pycaret_server.datasources.base import DatasourceDriverError

MAX_QUERY_CHARS = 20_000


class QueryRejectedError(DatasourceDriverError):
    """The query text is not an acceptable read-only SELECT."""


class RowCapExceededError(DatasourceDriverError):
    """A snapshot read produced more rows than the configured cap."""


# Data-modifying / side-effecting keywords that must not appear outside a
# string literal or quoted identifier, even nested in a CTE or subquery.
_FORBIDDEN = frozenset(
    {
        "INSERT",
        "UPDATE",
        "DELETE",
        "MERGE",
        "TRUNCATE",
        "DROP",
        "ALTER",
        "CREATE",
        "GRANT",
        "REVOKE",
        "COPY",
        "CALL",
        "EXEC",
        "EXECUTE",
        "INTO",  # SELECT ... INTO creates a table (Postgres, SQL Server)
        "OPENROWSET",
        "OPENQUERY",
        "OPENDATASOURCE",
        "XP_CMDSHELL",
        "DBLINK",
    }
)

_DOLLAR_TAG = re.compile(r"\$[A-Za-z_][A-Za-z_0-9]*\$|\$\$")
_WORD = re.compile(r"[A-Za-z_][A-Za-z0-9_$#]*")


def _skip_quoted(sql: str, i: int, quote: str) -> int:
    """Return the index just past a quoted run starting at ``sql[i]``.

    A doubled quote character is an escaped quote. Backslash is
    deliberately *not* an escape: treating it as one would let a literal
    that the database considers closed look open to us.
    """
    n = len(sql)
    j = i + 1
    while j < n:
        if sql[j] == quote:
            if j + 1 < n and sql[j + 1] == quote:
                j += 2
                continue
            return j + 1
        j += 1
    raise QueryRejectedError("The query has an unterminated quote.")


def validate_readonly_query(query: str, *, dialect: str = "") -> str:
    """Return ``query`` stripped, or raise :class:`QueryRejectedError`.

    Parameters
    ----------
    query
        The user's SQL.
    dialect
        Connector kind (``postgres``, ``sqlserver``, ...). Only used for
        the few lexical differences: ``[ident]`` quoting is T-SQL only and
        ``$tag$`` dollar quoting is Postgres/Redshift only.
    """
    if not isinstance(query, str) or not query.strip():
        raise QueryRejectedError("The query is empty.")
    if len(query) > MAX_QUERY_CHARS:
        raise QueryRejectedError(f"The query is longer than {MAX_QUERY_CHARS:,} characters.")

    sql = query.strip()
    if not sql[0].isalpha():
        raise QueryRejectedError("Only SELECT queries (optionally starting with WITH) are allowed.")
    n = len(sql)
    i = 0
    words: list[str] = []
    while i < n:
        c = sql[i]
        if c.isspace():
            i += 1
        elif sql.startswith("--", i) or sql.startswith("/*", i) or c == "#":
            raise QueryRejectedError(
                "SQL comments are not allowed in a data-source query. Remove them and try again."
            )
        elif c == ";":
            raise QueryRejectedError(
                "Only a single statement is allowed. Remove every semicolon, including a trailing one."
            )
        elif c in ("'", '"', "`"):
            i = _skip_quoted(sql, i, c)
        elif c == "[" and dialect == "sqlserver":
            end = sql.find("]", i + 1)
            if end < 0:
                raise QueryRejectedError("The query has an unterminated [identifier].")
            i = end + 1
        elif c == "$" and dialect in ("postgres", "redshift"):
            m = _DOLLAR_TAG.match(sql, i)
            if not m:
                i += 1
                continue
            end = sql.find(m.group(0), m.end())
            if end < 0:
                raise QueryRejectedError("The query has an unterminated $$ string.")
            i = end + len(m.group(0))
        else:
            m = _WORD.match(sql, i)
            if m:
                words.append(m.group(0).upper())
                i = m.end()
            else:
                i += 1

    if not words or words[0] not in ("SELECT", "WITH"):
        raise QueryRejectedError("Only SELECT queries (optionally starting with WITH) are allowed.")
    bad = sorted({w for w in words if w in _FORBIDDEN})
    if bad:
        raise QueryRejectedError(
            f"The query uses {', '.join(bad)}, which can change data. "
            "Only read-only SELECT queries are allowed."
        )
    return sql


def resolve_user_query(config: dict[str, Any], dialect: str) -> str | None:
    """Validated ``config['query']`` or ``None`` when the source is a table."""
    q = config.get("query")
    if not q:
        return None
    return validate_readonly_query(str(q), dialect=dialect)


# ---------------------------------------------------------------- limits

_LIMIT_KINDS = frozenset({"postgres", "redshift", "mysql", "snowflake", "bigquery"})


def limited_select(dialect: str, query: str, n: int) -> str:
    """``query`` wrapped so the database returns at most ``n`` rows.

    SQL Server cannot take ``WITH`` / ``ORDER BY`` inside a derived table,
    so it is returned unwrapped; the caller bounds it with ``fetchmany``.
    """
    n = int(n)
    if dialect in _LIMIT_KINDS:
        return f"SELECT * FROM ({query}) AS _pc_src LIMIT {n}"
    if dialect == "oracle":
        return f"SELECT * FROM ({query}) _pc_src FETCH FIRST {n} ROWS ONLY"
    return query


def counted_select(dialect: str, query: str) -> str | None:
    """``SELECT COUNT(*)`` over ``query``, or ``None`` where it cannot be wrapped."""
    if dialect in _LIMIT_KINDS:
        return f"SELECT COUNT(*) AS c FROM ({query}) AS _pc_src"
    if dialect == "oracle":
        return f"SELECT COUNT(*) AS c FROM ({query}) _pc_src"
    return None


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


def connect_args(dialect: str) -> dict[str, Any]:
    """DBAPI ``connect_args`` that bound connection setup (and, where the
    driver has the option, individual calls)."""
    ct = connect_timeout_s()
    qt = query_timeout_s()
    if dialect in ("postgres", "redshift"):
        return {"connect_timeout": ct}
    if dialect == "mysql":
        return {"connect_timeout": ct, "read_timeout": qt, "write_timeout": qt}
    if dialect == "sqlserver":
        return {"timeout": ct}
    if dialect == "oracle":
        return {"tcp_connect_timeout": float(ct)}
    return {}


def session_guard_statements(dialect: str) -> list[str]:
    """Statements run first on a fresh connection, before the user's query.

    The connection is never committed, so a read-only transaction plus the
    implicit rollback on close leaves nothing behind even if validation
    were bypassed.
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
    if dialect == "snowflake":
        return [f"ALTER SESSION SET STATEMENT_TIMEOUT_IN_SECONDS = {qt}"]
    return []


def fetch_query_rows(
    eng: Any, dialect: str, query: str, *, limit: int, with_count: bool
) -> tuple[list[str], list[tuple], int | None]:
    """Run a validated user query on a SQLAlchemy engine under the guards.

    Returns ``(column_names, rows, total_rows_or_None)`` with at most
    ``limit`` rows. The connection is opened, put in read-only mode with a
    statement timeout where the dialect supports it, and closed without
    committing.
    """
    with eng.connect() as conn:
        for stmt in session_guard_statements(dialect):
            conn.exec_driver_sql(stmt)
        if dialect == "oracle":
            raw = getattr(conn.connection, "driver_connection", None)
            if raw is not None and hasattr(raw, "call_timeout"):
                raw.call_timeout = query_timeout_s() * 1000
        result = conn.exec_driver_sql(limited_select(dialect, query, limit))
        columns = [str(c) for c in result.keys()]
        rows = [tuple(r) for r in result.fetchmany(limit)]
        total: int | None = None
        counted = counted_select(dialect, query) if with_count else None
        if counted:
            result.close()
            total = int(conn.exec_driver_sql(counted).scalar() or 0)
        conn.rollback()
    return columns, rows, total


def frame_from_rows(columns: list[str], rows: list[tuple]) -> Any:
    import pandas as pd

    return pd.DataFrame(rows, columns=columns)


def read_capped_frame(eng: Any, dialect: str, query: str) -> Any:
    """Snapshot read of a user query, bounded by the row cap."""
    cap = max_rows()
    columns, rows, _ = fetch_query_rows(eng, dialect, query, limit=cap + 1, with_count=False)
    if len(rows) > cap:
        raise RowCapExceededError(
            f"The query returns more than {cap:,} rows. Add a filter or aggregate it, "
            "or raise the server's sql_query_max_rows setting."
        )
    return frame_from_rows(columns, rows)
