"""Trino and Presto over their DBAPI clients (HTTP, read through one catalog).

Neither engine lets the server force a read-only session, so the login should only hold read
rights (the form says so). The server still validates the query (``trino`` / ``presto``
dialects reject ``TABLE(...)`` pass-through functions, ``EXPLAIN``, ``ANALYZE`` ...), wraps it in
a ``LIMIT`` derived table, and sets ``query_max_run_time``. A password is sent only over HTTPS.
The host is checked by the egress policy before the first request.
"""

from __future__ import annotations

from typing import Any

from pycaret_server.connectors import common, netutil
from pycaret_server.connectors.dbapi import DbApiSqlDriver
from pycaret_server.connectors.sql import _util


class TrinoDriver(DbApiSqlDriver):
    kind = "trino"
    dialect = "trino"
    default_port = 8080
    default_scheme = "https"

    # -- client hooks (Presto overrides) ------------------------------------
    def _dbapi(self) -> Any:
        import trino.dbapi

        return trino.dbapi

    def _auth(self, user: str, password: str) -> Any:
        import trino.auth

        return trino.auth.BasicAuthentication(user, password)

    # ------------------------------------------------------------------------
    def _settings(self, config: dict[str, Any], secret: str | None) -> dict[str, Any]:
        host = netutil.check_host_port(config.get("host"), config.get("port") or self.default_port)
        scheme = str(config.get("http_scheme") or self.default_scheme).lower()
        if scheme not in ("http", "https"):
            raise _util.bad_config("The HTTP scheme must be http or https.")
        if secret and scheme != "https":
            raise _util.bad_config("A password is only sent over HTTPS: choose the https scheme.")
        catalog = str(config.get("catalog") or "").strip()
        if not catalog:
            raise _util.bad_config("The catalog is required.")
        out: dict[str, Any] = {
            "host": host,
            "port": int(config.get("port") or (443 if scheme == "https" else self.default_port)),
            "user": str(config.get("user") or "pycaret"),
            "catalog": catalog,
            "http_scheme": scheme,
            "session_properties": {"query_max_run_time": f"{common.query_timeout_s()}s"},
            "request_timeout": float(common.connect_timeout_s() + common.query_timeout_s()),
        }
        if config.get("schema"):
            out["schema"] = str(config["schema"])
        if secret:
            out["auth"] = self._auth(out["user"], secret)
        return out

    def _connect(self, config: dict[str, Any], secret: str | None) -> Any:
        return self._dbapi().connect(**self._settings(config, secret))

    def _tables(self, conn: Any, config: dict[str, Any]) -> list[str]:
        sql = (
            "SELECT table_schema, table_name FROM information_schema.tables "
            "WHERE table_schema <> 'information_schema'"
        )
        if config.get("schema"):
            sql += f" AND table_schema = {_util.literal(config['schema'])}"
        cur = conn.cursor()
        try:
            cur.execute(sql + " ORDER BY table_schema, table_name")
            return [f"{s}.{t}" for s, t in cur.fetchall()]
        finally:
            cur.close()

    def _columns(self, conn: Any, config: dict[str, Any], table: str) -> list[dict[str, Any]] | None:
        schema, name = _util.split_table(table)
        schema = schema or config.get("schema")
        where = f"table_name = {_util.literal(name)}"
        if schema:
            where += f" AND table_schema = {_util.literal(schema)}"
        cur = conn.cursor()
        try:
            cur.execute(
                "SELECT column_name, data_type, is_nullable FROM information_schema.columns "
                f"WHERE {where} ORDER BY ordinal_position"
            )
            rows = cur.fetchall()
        finally:
            cur.close()
        return [
            {"name": str(n), "dtype": str(t), "nullable": str(nl).upper() == "YES", "sample": None}
            for n, t, nl in rows
        ] or None


class PrestoDriver(TrinoDriver):
    kind = "presto"
    dialect = "presto"

    def _dbapi(self) -> Any:
        import prestodb.dbapi

        return prestodb.dbapi

    def _auth(self, user: str, password: str) -> Any:
        import prestodb.auth

        return prestodb.auth.BasicAuthentication(user, password)
