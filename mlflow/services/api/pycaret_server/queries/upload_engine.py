"""Run one SELECT on an uploaded file with a locked-down in-memory SQLite.

The file's rows (already read under the row / memory caps) become the table ``data``.
The connection is private to the request and:

* has an *authorizer* that allows only ``SELECT``, reads of ``data``, a fixed list of
  scalar / aggregate / window functions and recursion: no ``PRAGMA``, ``ATTACH``, DDL,
  DML, ``sqlite_master``, extension loading or other tables;
* is ``query_only``, has size limits on strings / blobs / SQL / expression depth,
* aborts once the deadline passes (progress handler),
* takes parameters only as real bound values.

Nothing here is shared between requests.
"""

from __future__ import annotations

import math
import sqlite3
import time
from typing import Any

import pandas as pd

TABLE = "data"

#: Functions a query may call (lower case). Anything else is denied by the authorizer.
ALLOWED_FUNCTIONS = frozenset(
    """abs avg cast ceil ceiling coalesce count date datetime floor glob group_concat hex ifnull iif
    instr julianday length like lower ltrim max min nullif replace round rtrim sign strftime substr
    substring sum time total trim typeof upper unixepoch
    row_number rank dense_rank percent_rank cume_dist ntile lag lead first_value last_value nth_value
    sqrt pow power exp ln log log10 log2 mod sin cos tan""".split()
)

_SQLITE_SELECT = 21
_SQLITE_READ = 20
_SQLITE_FUNCTION = 31
_SQLITE_RECURSIVE = 33
_OK, _DENY = sqlite3.SQLITE_OK, sqlite3.SQLITE_DENY


class UploadQueryError(Exception):
    """The query failed inside SQLite. ``kind``: ``time`` | ``denied`` | ``sql``."""

    def __init__(self, kind: str, message: str = "") -> None:
        super().__init__(message)
        self.kind = kind


def _authorizer(action: int, arg1: Any, arg2: Any, db: Any, trigger: Any) -> int:  # noqa: ARG001
    if action == _SQLITE_SELECT or action == _SQLITE_RECURSIVE:
        return _OK
    if action == _SQLITE_READ:
        # The uploaded table, or a name the query itself defines (a recursive CTE reads
        # itself). The database holds nothing else; its catalog and pragmas stay closed.
        name = str(arg1).lower()
        if arg1 == TABLE:
            return _OK
        return _DENY if name.startswith(("sqlite_", "pragma_")) else _OK
    if action == _SQLITE_FUNCTION:
        return _OK if str(arg2).lower() in ALLOWED_FUNCTIONS else _DENY
    return _DENY


def clean_names(df: pd.DataFrame) -> pd.DataFrame:
    """Column names SQLite and the schema explorer both show (quotes -> apostrophes)."""
    out = df.copy()
    out.columns = [str(c).replace('"', "'") for c in out.columns]
    return out


def _connect(df: pd.DataFrame) -> sqlite3.Connection:
    con = sqlite3.connect(":memory:", check_same_thread=False)
    clean_names(df).to_sql(TABLE, con, index=False)
    con.execute("PRAGMA query_only = ON")
    # SQLite reads an unknown "column" as the text itself: every row would answer "column".
    con.setconfig(sqlite3.SQLITE_DBCONFIG_DQS_DML, False)
    for limit, value in (
        (sqlite3.SQLITE_LIMIT_LENGTH, 1_000_000),
        (sqlite3.SQLITE_LIMIT_SQL_LENGTH, 100_000),
        (sqlite3.SQLITE_LIMIT_EXPR_DEPTH, 100),
        (sqlite3.SQLITE_LIMIT_COMPOUND_SELECT, 20),
        (sqlite3.SQLITE_LIMIT_FUNCTION_ARG, 16),
        (sqlite3.SQLITE_LIMIT_VARIABLE_NUMBER, 500),
        (sqlite3.SQLITE_LIMIT_LIKE_PATTERN_LENGTH, 500),
    ):
        con.setlimit(limit, value)
    con.set_authorizer(_authorizer)
    return con


def plain(v: Any) -> Any:
    if v is None or isinstance(v, (str, bool, int)):
        return v
    if isinstance(v, float):
        return v if math.isfinite(v) else None
    if isinstance(v, (bytes, bytearray)):
        return f"<{len(v)} bytes>"
    return str(v)


def _type_of(values: list[Any]) -> str:
    for v in values:
        if v is None:
            continue
        if isinstance(v, bool):
            return "boolean"
        if isinstance(v, int):
            return "integer"
        if isinstance(v, float):
            return "number"
        return "text"
    return "unknown"


def run(
    df: pd.DataFrame, sql: str, bindings: dict[str, Any], *, limit: int, time_limit_s: float
) -> tuple[list[dict[str, str]], list[list[Any]], bool]:
    """``(columns, rows, truncated)``: at most ``limit`` rows of the query on ``df``."""
    con = _connect(df)
    deadline = time.monotonic() + time_limit_s

    def over_time() -> int:
        return 1 if time.monotonic() > deadline else 0

    con.set_progress_handler(over_time, 5000)
    try:
        cur = con.execute(sql, bindings)
        names = [str(d[0]) for d in (cur.description or [])]
        raw = cur.fetchmany(limit + 1)
    except sqlite3.DatabaseError as exc:
        text = str(exc)
        if "interrupted" in text:
            raise UploadQueryError("time", text) from exc
        if "not authorized" in text or "authoriz" in text or "prohibited" in text:
            raise UploadQueryError("denied", text) from exc
        raise UploadQueryError("sql", text[:300]) from exc
    finally:
        con.close()
    truncated = len(raw) > limit
    rows = [[plain(v) for v in r] for r in raw[:limit]]
    cols = [{"name": n, "type": _type_of([r[i] for r in rows])} for i, n in enumerate(names)]
    return cols, rows, truncated
