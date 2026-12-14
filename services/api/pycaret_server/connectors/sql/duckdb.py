"""DuckDB: read an uploaded ``.duckdb`` file, read-only, with no file or network access.

Same location rule as SQLite (``database_file`` is an upload of this workspace, never a raw
path). The database opens ``read_only`` with ``enable_external_access=false`` (so ``read_csv``,
``httpfs``, ``ATTACH`` and extension loading fail even if the lexer were bypassed), a memory and
thread cap for the small server, and a watchdog that interrupts a query at the SQL time limit.
"""

from __future__ import annotations

import threading
from typing import Any

from pycaret_server.connectors import common
from pycaret_server.connectors.dbapi import DbApiSqlDriver
from pycaret_server.connectors.sql import _util


class DuckDbDriver(DbApiSqlDriver):
    kind = "duckdb"
    dialect = "duckdb"

    def _connect(self, config: dict[str, Any], secret: str | None) -> Any:
        import duckdb

        path = _util.materialize_upload(config, ".duckdb")
        try:
            conn = duckdb.connect(
                path,
                read_only=True,
                config={
                    "enable_external_access": False,
                    "autoinstall_known_extensions": False,
                    "autoload_known_extensions": False,
                    "memory_limit": "1GB",
                    "threads": 2,
                },
            )
        except Exception:
            import os

            os.unlink(path)
            raise
        timer = threading.Timer(common.query_timeout_s(), conn.interrupt)
        timer.daemon = True
        timer.start()
        return _util.TempFileConn(conn, path, timer)

    def _tables(self, conn: Any, config: dict[str, Any]) -> list[str]:
        cur = conn.cursor()
        try:
            cur.execute(
                "SELECT table_schema, table_name FROM information_schema.tables "
                "WHERE table_schema NOT IN ('information_schema', 'pg_catalog') "
                "ORDER BY table_schema, table_name"
            )
            return [f"{s}.{t}" if s != "main" else str(t) for s, t in cur.fetchall()]
        finally:
            cur.close()

    def _columns(self, conn: Any, config: dict[str, Any], table: str) -> list[dict[str, Any]] | None:
        schema, name = _util.split_table(table)
        cur = conn.cursor()
        try:
            cur.execute(
                "SELECT column_name, data_type, is_nullable FROM information_schema.columns "
                f"WHERE table_schema = {_util.literal(schema or 'main')} "
                f"AND table_name = {_util.literal(name)} ORDER BY ordinal_position"
            )
            rows = cur.fetchall()
        finally:
            cur.close()
        return [
            {"name": str(n), "dtype": str(t), "nullable": str(nl).upper() == "YES", "sample": None}
            for n, t, nl in rows
        ] or None
