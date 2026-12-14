"""Drivers of the SQL engines added by ``w1-connectors`` (client libraries load on first use)."""

from __future__ import annotations

from typing import Any


def build() -> dict[str, Any]:
    from pycaret_server.connectors.sql.clickhouse import ClickHouseDriver
    from pycaret_server.connectors.sql.duckdb import DuckDbDriver
    from pycaret_server.connectors.sql.mariadb import MariaDBDriver
    from pycaret_server.connectors.sql.odbc import OdbcDriver
    from pycaret_server.connectors.sql.sqlite import SqliteDriver
    from pycaret_server.connectors.sql.trino import PrestoDriver, TrinoDriver

    return {
        "mariadb": MariaDBDriver(),
        "sqlite": SqliteDriver(),
        "duckdb": DuckDbDriver(),
        "clickhouse": ClickHouseDriver(),
        "trino": TrinoDriver(),
        "presto": PrestoDriver(),
        "odbc": OdbcDriver(),
    }
