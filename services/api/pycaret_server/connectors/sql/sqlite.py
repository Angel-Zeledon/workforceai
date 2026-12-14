"""SQLite: read an uploaded database file, read-only.

There is no server to dial: the connection names ``database_file``, the location of a file
uploaded to this workspace (``data-sources/<workspace>/<id>.<ext>``). A raw server path is never
accepted (see :func:`pycaret_server.connectors.sql._util.materialize_upload`). The file is
copied to a private temp file, opened with ``mode=ro`` and ``PRAGMA query_only``, a progress
handler stops queries at the SQL time limit, and the copy is deleted on close.
"""

from __future__ import annotations

import sqlite3
import time
from typing import Any

from pycaret_server.connectors import common
from pycaret_server.connectors.dbapi import DbApiSqlDriver
from pycaret_server.connectors.sql import _util
from pycaret_server.datasources import sql_guard


class SqliteDriver(DbApiSqlDriver):
    kind = "sqlite"
    dialect = "sqlite"

    def _connect(self, config: dict[str, Any], secret: str | None) -> Any:
        path = _util.materialize_upload(config, ".sqlite")
        try:
            conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=common.connect_timeout_s())
            conn.execute("PRAGMA query_only = ON")
            deadline = time.monotonic() + common.query_timeout_s()
            # Called every 10k VM steps; a non-zero result aborts the statement.
            conn.set_progress_handler(lambda: 1 if time.monotonic() > deadline else 0, 10_000)
        except Exception:
            import os

            os.unlink(path)
            raise
        return _util.TempFileConn(conn, path)

    def _tables(self, conn: Any, config: dict[str, Any]) -> list[str]:
        cur = conn.cursor()
        try:
            cur.execute(
                "SELECT name FROM sqlite_master WHERE type IN ('table','view') "
                "AND name NOT LIKE 'sqlite_%' ORDER BY name"
            )
            return [str(r[0]) for r in cur.fetchall()]
        finally:
            cur.close()

    def _columns(self, conn: Any, config: dict[str, Any], table: str) -> list[dict[str, Any]] | None:
        _schema, name = _util.split_table(table)
        cur = conn.cursor()
        try:
            cur.execute(f"PRAGMA table_info({self._quote(name)})")
            rows = cur.fetchall()
        finally:
            cur.close()
        return [
            {"name": str(r[1]), "dtype": str(r[2] or "TEXT"), "nullable": not r[3], "sample": None}
            for r in rows
        ] or None

    def _qualified(self, config: dict[str, Any]) -> str:
        table = config.get("table")
        if not table:
            raise sql_guard.DatasourceDriverError("sqlite config needs 'table' or 'query'")
        _schema, name = _util.split_table(str(table))
        return self._quote(name)
