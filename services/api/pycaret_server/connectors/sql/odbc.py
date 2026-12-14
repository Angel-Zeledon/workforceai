"""Generic ODBC (pyodbc): any database that has an ODBC driver installed on this server.

This is also the route to engines without a permissively licensed Python client: IBM Db2 is
reached with the operator-installed "IBM DB2 ODBC DRIVER" (``driver``). The connection names a
driver (or a DSN the operator defined), host, port, database and user; the password is the
secret. The connection string is built from validated parts (values holding ``;`` are wrapped in
braces), the connection opens read-only with a login timeout and a per-statement timeout.

ODBC has no portable ``LIMIT``: the query is validated (``odbc`` dialect) and run as written, and
the client reads at most the row limit with ``fetchmany`` (the engine may still do the work, so use
a read-only login). A driver that is not installed is reported as ``odbc_driver_missing``.
"""

from __future__ import annotations

import re
from typing import Any

from pycaret_server.connectors import common, netutil
from pycaret_server.connectors.dbapi import DbApiSqlDriver
from pycaret_server.connectors.sql import _util
from pycaret_server.datasources._sql_common import checked_odbc_driver

_DSN_OK = re.compile(r"[A-Za-z0-9 ._-]{1,128}")


def odbc_value(value: Any) -> str:
    """A connection-string value, braced when it holds ``;``, ``{``, ``}`` or edge blanks."""
    text = str(value)
    if any(ord(c) < 32 or ord(c) == 127 for c in text):
        raise _util.bad_config("A connection value contains a control character.")
    if any(c in text for c in ";{}=") or text != text.strip():
        return "{" + text.replace("}", "}}") + "}"
    return text


class OdbcDriver(DbApiSqlDriver):
    kind = "odbc"
    dialect = "odbc"

    def _conn_str(self, config: dict[str, Any], secret: str | None) -> str:
        parts: list[str] = []
        dsn = str(config.get("dsn") or "").strip()
        if dsn:
            if not _DSN_OK.fullmatch(dsn):
                raise _util.bad_config("The DSN name contains unsupported characters.")
            parts.append(f"DSN={dsn}")
        elif config.get("driver"):
            parts.append(f"DRIVER={{{checked_odbc_driver(config['driver'])}}}")
        else:
            raise _util.bad_config("Name an ODBC driver (or a DSN defined on this server).")
        if config.get("host"):
            host = netutil.check_host_port(config["host"], config.get("port"))
            server = f"{host},{int(config['port'])}" if config.get("port") else host
            parts.append(f"SERVER={odbc_value(server)}")
        if config.get("database"):
            parts.append(f"DATABASE={odbc_value(config['database'])}")
        if config.get("user"):
            parts.append(f"UID={odbc_value(config['user'])}")
        if secret:
            parts.append(f"PWD={odbc_value(secret)}")
        return ";".join(parts)

    def _connect(self, config: dict[str, Any], secret: str | None) -> Any:
        import pyodbc

        conn = pyodbc.connect(
            self._conn_str(config, secret),
            timeout=common.connect_timeout_s(),
            readonly=True,
            autocommit=False,
        )
        conn.timeout = common.query_timeout_s()
        return conn

    def _tables(self, conn: Any, config: dict[str, Any]) -> list[str]:
        cur = conn.cursor()
        try:
            out = []
            for r in cur.tables(tableType="TABLE").fetchall():
                schema, name = getattr(r, "table_schem", None), r.table_name
                out.append(f"{schema}.{name}" if schema else str(name))
            return sorted(out)
        finally:
            cur.close()

    def _columns(self, conn: Any, config: dict[str, Any], table: str) -> list[dict[str, Any]] | None:
        schema, name = _util.split_table(table)
        cur = conn.cursor()
        try:
            rows = cur.columns(table=name, schema=schema).fetchall()
        finally:
            cur.close()
        return [
            {
                "name": str(r.column_name),
                "dtype": str(r.type_name),
                "nullable": bool(getattr(r, "nullable", 1)),
                "sample": None,
            }
            for r in rows
        ] or None
