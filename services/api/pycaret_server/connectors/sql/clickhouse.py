"""ClickHouse over HTTP(S) with ``clickhouse-connect``.

Safety, in layers: the query text is validated (``clickhouse`` dialect: no ``FILE`` / ``URL`` /
``S3`` / ``REMOTE`` ... table functions, no ``SETTINGS`` / ``FORMAT`` / ``INTO OUTFILE``), wrapped
in a ``LIMIT`` derived table, and sent with ``readonly=2`` (writes and DDL refused by the server,
while the limits below can still be set), ``max_execution_time`` and ``max_result_rows``.
``readonly=1`` is not used because it forbids sending the other settings with the request.
The host is checked by the egress policy before connecting.
"""

from __future__ import annotations

from typing import Any

from pycaret_server.connectors import common, netutil
from pycaret_server.connectors.dbapi import DbApiSqlDriver
from pycaret_server.connectors.sql import _util
from pycaret_server.datasources import sql_guard

_SYSTEM_DBS = ("system", "INFORMATION_SCHEMA", "information_schema")


class ClickHouseDriver(DbApiSqlDriver):
    kind = "clickhouse"
    dialect = "clickhouse"

    def _quote(self, name: str) -> str:
        if "`" in name or "\\" in name or "\x00" in name:
            raise sql_guard.InvalidNameError(
                f"The name {name!r} cannot be used: it contains a backtick, a backslash or a NUL byte."
            )
        return "`" + name + "`"

    def _qualified(self, config: dict[str, Any]) -> str:
        table = config.get("table")
        if not table:
            raise sql_guard.DatasourceDriverError("clickhouse config needs 'table' or 'query'")
        parts = str(table).split(".", 1)
        if len(parts) == 1 and config.get("database"):
            parts = [str(config["database"]), parts[0]]
        return ".".join(self._quote(p) for p in parts)

    def _client(self, config: dict[str, Any], secret: str | None, *, rows: int | None = None) -> Any:
        import clickhouse_connect

        secure = _util.truthy(config.get("secure"))
        port = int(config.get("port") or (8443 if secure else 8123))
        host = netutil.check_host_port(config.get("host"), port)
        settings: dict[str, Any] = {
            "readonly": 2,
            "allow_ddl": 0,
            "max_execution_time": common.query_timeout_s(),
        }
        if rows:
            settings["max_result_rows"] = int(rows)
            settings["result_overflow_mode"] = "break"
        return clickhouse_connect.get_client(
            host=host,
            port=port,
            username=str(config.get("user") or "default"),
            password=secret or "",
            database=str(config.get("database") or "default"),
            secure=secure,
            connect_timeout=common.connect_timeout_s(),
            send_receive_timeout=common.query_timeout_s(),
            settings=settings,
            autogenerate_session_id=False,
        )

    def _connect(self, config: dict[str, Any], secret: str | None) -> Any:  # pragma: no cover
        return self._client(config, secret)

    # -- protocol overrides (clickhouse-connect is not DBAPI) ----------------
    def check_connection(self, *, config: dict[str, Any], secret_value: str | None) -> None:
        client = self._client(config, secret_value)
        try:
            client.command("SELECT 1")
        finally:
            client.close()

    def _fetch(
        self, config: dict[str, Any], secret: str | None, query: str, *, limit: int, with_count: bool
    ) -> tuple[list[str], list[tuple], int | None]:
        client = self._client(config, secret, rows=limit)
        try:
            res = client.query(sql_guard.limited_select(self.dialect, query, limit))
            cols = [str(c) for c in res.column_names]
            rows = [tuple(r) for r in res.result_rows][:limit]
            total: int | None = None
            if with_count:
                try:
                    got = client.query(sql_guard.counted_select(self.dialect, query)).result_rows
                    total = int(got[0][0]) if got else 0
                except Exception:  # noqa: BLE001 - a count is a nicety
                    total = None
            return cols, rows, total
        finally:
            client.close()

    def list_tables(self, *, config: dict[str, Any], secret_value: str | None) -> list[str]:
        client = self._client(config, secret_value)
        try:
            if config.get("database"):
                res = client.query(
                    "SELECT database, name FROM system.tables WHERE database = {db:String} "
                    "ORDER BY name",
                    parameters={"db": str(config["database"])},
                )
            else:
                res = client.query(
                    "SELECT database, name FROM system.tables WHERE database NOT IN "
                    f"({', '.join(repr(d) for d in _SYSTEM_DBS)}) ORDER BY database, name"
                )
            return [f"{d}.{n}" for d, n in res.result_rows]
        finally:
            client.close()

    def describe_table(
        self, *, config: dict[str, Any], secret_value: str | None, table: str
    ) -> list[dict[str, Any]]:
        schema, name = _util.split_table(table)
        db = schema or str(config.get("database") or "default")
        client = self._client(config, secret_value)
        try:
            res = client.query(
                "SELECT name, type FROM system.columns WHERE database = {db:String} "
                "AND table = {t:String} ORDER BY position",
                parameters={"db": db, "t": name},
            )
            return [
                {"name": str(n), "dtype": str(t), "nullable": str(t).startswith("Nullable("),
                 "sample": None}
                for n, t in res.result_rows
            ]
        finally:
            client.close()
