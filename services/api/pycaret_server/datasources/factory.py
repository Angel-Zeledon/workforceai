"""DatasourceDriver factory.

Resolves a driver by ``DataSource.kind``. Drivers register themselves
here so adding a new backend is a single new import + ``register()``
call.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pycaret_server.datasources.base import DatasourceDriver


_REGISTRY: dict[str, DatasourceDriver] = {}


def register(kind: str, driver: DatasourceDriver) -> None:
    """Register a driver under its kind discriminator."""
    _REGISTRY[kind] = driver


def get_driver(kind: str) -> DatasourceDriver:
    """Return the driver for a kind. Raises if no driver is registered."""
    if kind not in _REGISTRY:
        raise KeyError(
            f"no datasource driver registered for kind={kind!r}; available: {sorted(_REGISTRY)}"
        )
    return _REGISTRY[kind]


def list_kinds() -> list[str]:
    """Return the registered driver kinds (for ``GET /datasources/kinds``)."""
    return sorted(_REGISTRY)


# Honest maturity labels. "stable" means exercised against a real backend (or a
# real file) in CI; everything else is "experimental" — implemented against the
# vendor's documented API or a SQLite stand-in, never against the real service.
_STABLE_KINDS = frozenset(
    {"csv_upload", "excel_upload", "parquet_upload", "postgres", "mysql", "images"}
)


def maturity(kind: str) -> str:
    """Return ``"stable"`` or ``"experimental"`` for a driver kind."""
    return "stable" if kind in _STABLE_KINDS else "experimental"


def catalogue() -> list[dict[str, str]]:
    """Registered kinds with their maturity label, sorted by kind."""
    return [{"kind": k, "maturity": maturity(k)} for k in list_kinds()]


# Built-in drivers register on import.
def _bootstrap() -> None:
    from pycaret_server.datasources.bigquery_driver import BigQueryDriver
    from pycaret_server.datasources.csv_driver import CsvUploadDriver
    from pycaret_server.datasources.excel_driver import ExcelUploadDriver
    from pycaret_server.datasources.http_driver import HttpApiDriver
    from pycaret_server.datasources.images_driver import ImagesDriver
    from pycaret_server.datasources.mssql_driver import SqlServerDriver
    from pycaret_server.datasources.mysql_driver import MySQLDriver
    from pycaret_server.datasources.oracle_driver import OracleDriver
    from pycaret_server.datasources.parquet_driver import ParquetUploadDriver
    from pycaret_server.datasources.postgres_driver import PostgresDriver
    from pycaret_server.datasources.redshift_driver import RedshiftDriver
    from pycaret_server.datasources.snowflake_driver import SnowflakeDriver

    register("csv_upload", CsvUploadDriver())
    register("postgres", PostgresDriver())
    register("excel_upload", ExcelUploadDriver())
    register("parquet_upload", ParquetUploadDriver())
    register("mysql", MySQLDriver())
    register("sqlserver", SqlServerDriver())
    register("oracle", OracleDriver())
    register("redshift", RedshiftDriver())
    register("bigquery", BigQueryDriver())
    register("snowflake", SnowflakeDriver())
    register("http", HttpApiDriver())
    register("images", ImagesDriver())


_bootstrap()
