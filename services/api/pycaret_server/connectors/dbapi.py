"""Guarded read-only SQL over any DBAPI 2.0 connection (SQLite, DuckDB, Trino, ODBC ...).

The SQLAlchemy-backed drivers run user SQL through ``sql_guard`` on the engine's raw
connection. The engines here have no SQLAlchemy dialect in the dependency set (or none that is
needed), so :class:`DbApiSqlDriver` applies the same three layers on a plain DBAPI connection:

1. the text is validated by ``sql_guard.validate_readonly_query`` (one read-only SELECT, no
   comments, no ``;``, no writes, no file / network functions of that engine);
2. it runs wrapped in a derived table with a row limit, so the database bounds the work, and the
   client reads at most that many rows;
3. the session is read-only (opened that way by ``_connect``), time-bounded, and always rolled
   back.

A subclass implements ``_connect`` (egress-checked), ``_quote``, ``_tables`` and optionally
``_columns`` and ``_guard_statements``; everything else is shared.
"""

from __future__ import annotations

import logging
from typing import Any

from pycaret_server.connectors import common, incremental
from pycaret_server.datasources import sql_guard
from pycaret_server.datasources._sql_common import (
    columns_from_dataframe,
    sample_rows_from_dataframe,
)
from pycaret_server.datasources.base import (
    DatasourceDriverError,
    ProbedConnection,
    SchemaDescription,
)

_log = logging.getLogger(__name__)


class DbApiSqlDriver(ProbedConnection):
    kind = "dbapi"
    #: Key of ``sql_guard.SQL_DIALECTS`` the engine speaks.
    dialect = "odbc"

    # ------------------------------------------------------------ to implement

    def _connect(self, config: dict[str, Any], secret: str | None) -> Any:
        """A read-only DBAPI connection (host checked by the egress policy first)."""
        raise NotImplementedError

    def _quote(self, name: str) -> str:
        """Quote one identifier; refuse names the engine cannot take safely."""
        if '"' in name or "\x00" in name:
            raise sql_guard.InvalidNameError(
                f"The name {name!r} cannot be used: it contains a double quote or a NUL byte."
            )
        return '"' + name + '"'

    def _tables(self, conn: Any, config: dict[str, Any]) -> list[str]:
        raise NotImplementedError

    def _columns(self, conn: Any, config: dict[str, Any], table: str) -> list[dict[str, Any]] | None:
        """Catalogue columns of ``table`` (``None``: describe from a preview instead)."""
        return None

    def _guard_statements(self) -> list[str]:
        """Statements run before the query in every session (read-only, timeout)."""
        return []

    def _qualified(self, config: dict[str, Any]) -> str:
        table = config.get("table")
        if not table:
            raise DatasourceDriverError(f"{self.kind} config needs 'table' or 'query'")
        parts = str(table).split(".")
        schema = config.get("schema")
        if schema and len(parts) == 1:
            parts = [str(schema), parts[0]]
        return ".".join(self._quote(p) for p in parts)

    # ----------------------------------------------------------------- helpers

    def _resolve_query(self, config: dict[str, Any]) -> str:
        q = sql_guard.resolve_user_query(config, self.dialect)
        if not q:
            q = f"SELECT * FROM {self._qualified(config)}"
        return incremental.wrap_query(q, config, self.dialect, self._quote)

    def _close(self, conn: Any) -> None:
        try:
            conn.rollback()
        except Exception:  # noqa: BLE001
            pass
        try:
            conn.close()
        except Exception:  # noqa: BLE001
            pass

    def _fetch(
        self, config: dict[str, Any], secret: str | None, query: str, *, limit: int, with_count: bool
    ) -> tuple[list[str], list[tuple], int | None]:
        conn = self._connect(config, secret)
        try:
            cur = conn.cursor()
            try:
                for stmt in self._guard_statements():
                    cur.execute(stmt)
                cur.execute(sql_guard.limited_select(self.dialect, query, limit))
                cols = [str(d[0]) for d in (cur.description or [])]
                rows = [tuple(r) for r in cur.fetchmany(limit)]
            finally:
                cur.close()
            total: int | None = None
            if with_count and self.dialect != "odbc":
                cur = conn.cursor()
                try:
                    cur.execute(sql_guard.counted_select(self.dialect, query))
                    got = cur.fetchone()
                    total = int(got[0] or 0) if got else 0
                except Exception:  # noqa: BLE001 - a count is a nicety, never a failure
                    total = None
                finally:
                    cur.close()
            return cols, rows, total
        finally:
            self._close(conn)

    # --------------------------------------------------------------- protocol

    def check_connection(self, *, config: dict[str, Any], secret_value: str | None) -> None:
        conn = self._connect(config, secret_value)
        try:
            cur = conn.cursor()
            try:
                cur.execute("SELECT 1")
                cur.fetchall()
            finally:
                cur.close()
        finally:
            self._close(conn)

    def list_tables(self, *, config: dict[str, Any], secret_value: str | None) -> list[str]:
        conn = self._connect(config, secret_value)
        try:
            return self._tables(conn, config)
        finally:
            self._close(conn)

    def describe_table(
        self, *, config: dict[str, Any], secret_value: str | None, table: str
    ) -> list[dict[str, Any]]:
        conn = self._connect(config, secret_value)
        try:
            cols = self._columns(conn, config, table)
        finally:
            self._close(conn)
        if cols:
            return cols
        return self.introspect(
            config={**config, "table": table}, secret_value=secret_value, sample_rows=3
        ).columns

    def introspect(
        self, *, config: dict[str, Any], secret_value: str | None, sample_rows: int = 20
    ) -> SchemaDescription:
        query = self._resolve_query(config)
        cols, rows, total = self._fetch(
            config, secret_value, query, limit=int(sample_rows), with_count=True
        )
        df = sql_guard.frame_from_rows(cols, rows)
        return SchemaDescription(
            columns=columns_from_dataframe(df),
            row_count=total,
            byte_count=None,
            sample_rows=sample_rows_from_dataframe(df),
        )

    def read_full(self, *, config: dict[str, Any], secret_value: str | None) -> Any:
        query = self._resolve_query(config)
        cap = common.row_cap(config)
        user = common.user_limit(config)
        want = min(user, cap) if user else cap
        cols, rows, _ = self._fetch(config, secret_value, query, limit=want + 1, with_count=False)
        if user is None:
            common.check_cap(len(rows), cap)
        else:
            rows = rows[:want]
        return sql_guard.frame_from_rows(cols, rows)
