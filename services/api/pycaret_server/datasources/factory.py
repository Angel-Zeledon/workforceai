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
    {"csv_upload", "excel_upload", "parquet_upload", "derived", "postgres", "mysql"}
)


# Built against the vendor's documented API but with parts of the answer shape assumed (the
# reference pages could not be read): shown as "Beta", asking users to compare the numbers.
_BETA_KINDS = frozenset({"holded"})


def maturity(kind: str) -> str:
    """Return ``"stable"``, ``"beta"`` or ``"experimental"`` for a driver kind."""
    if kind in _BETA_KINDS:
        return "beta"
    if kind in _STABLE_KINDS:
        return "stable"
    from pycaret_server.connectors.spec import spec_for

    spec = spec_for(kind)
    return spec.maturity if spec is not None and not spec.legacy_form else "experimental"


# The Python module a kind needs at connection time (``None``: nothing optional).
# Checked with ``find_spec`` so asking never imports a heavy client library.
_REQUIRES: dict[str, tuple[str, str] | None] = {
    "postgres": ("psycopg", "psycopg"),
    "redshift": ("psycopg", "psycopg"),
    "mysql": ("pymysql", "pymysql"),
    "sqlserver": ("pyodbc", "pyodbc"),
    "oracle": ("oracledb", "oracledb"),
    "bigquery": ("google.cloud.bigquery", "google-cloud-bigquery"),
    "snowflake": ("snowflake.connector", "snowflake-connector-python"),
    "spark": ("pyspark", "pyspark"),
    "s3": ("boto3", "boto3"),
    "gcs": ("google.cloud.storage", "google-cloud-storage"),
    "azure_blob": ("azure.storage.blob", "azure-storage-blob"),
    "databricks": ("databricks.sql", "databricks-sql-connector"),
    "huggingface": ("huggingface_hub", "huggingface_hub"),
    "wandb": ("wandb", "wandb"),
    "comet": ("comet_ml", "comet-ml"),
}

# What a kind is for. ``sql`` / ``object_store`` / ``file`` / ``store`` / ``http`` kinds are
# data sources; ``hub`` (Hugging Face) and ``tracker`` (W&B, Comet) are connections that
# hold a token and are used by the import / export tools, never by "Add data".
_CATEGORIES: dict[str, str] = {
    "postgres": "sql",
    "mysql": "sql",
    "sqlserver": "sql",
    "oracle": "sql",
    "redshift": "sql",
    "snowflake": "sql",
    "bigquery": "sql",
    "databricks": "sql",
    "s3": "object_store",
    "gcs": "object_store",
    "azure_blob": "object_store",
    "csv_upload": "file",
    "excel_upload": "file",
    "parquet_upload": "file",
    "derived": "file",
    "images": "file",
    "shopify": "store",
    "woocommerce": "store",
    "hubspot": "store",
    "http": "http",
    "google_sheets": "http",
    "huggingface": "hub",
    "wandb": "tracker",
    "comet": "tracker",
}
#: Kinds that hold a token only: they have no table to read.
NON_TABLE_KINDS = frozenset({"huggingface", "wandb", "comet"})
#: Kinds that read files from a bucket (path / format config, browse, export).
OBJECT_KINDS = frozenset({"s3", "gcs", "azure_blob", "adls_gen2"})


def category(kind: str) -> str:
    if kind in _CATEGORIES:
        return _CATEGORIES[kind]
    # w1-connectors: kinds added by ``pycaret_server.connectors`` take their category from the spec.
    from pycaret_server.connectors.spec import spec_for

    spec = spec_for(kind)
    if spec is None:
        return "other"
    if spec.upload_format:
        return "file"
    if spec.sql:
        return "sql"
    return "nosql" if spec.group == "nosql" else ("http" if spec.group == "apis" else "sql")


def availability(kind: str) -> tuple[bool, str | None]:
    """``(True, None)`` when the kind's client library can be imported here, else
    ``(False, <package>)``. The Add data dialog disables kinds that are not installed
    instead of letting a person fill in a form that can never connect."""
    import importlib.util

    need = _REQUIRES.get(kind)
    if need is None:
        from pycaret_server.connectors.spec import spec_for

        spec = spec_for(kind)
        if spec is not None and spec.module:
            need = (spec.module, spec.package or spec.module)
    if need is None:
        return True, None
    module, package = need
    try:
        found = importlib.util.find_spec(module) is not None
    except (ImportError, ValueError):
        found = False
    return (True, None) if found else (False, package)


def catalogue() -> list[dict[str, object]]:
    """Registered kinds with their maturity label and whether they are installed."""
    from pycaret_server.connectors.spec import spec_for

    out: list[dict[str, object]] = []
    for k in list_kinds():
        ok, package = availability(k)
        row: dict[str, object] = {
            "kind": k,
            "maturity": maturity(k),
            "available": ok,
            "missing_package": package,
            "category": category(k),
        }
        spec = spec_for(k)
        if spec is not None:
            # The gallery (grouped, searchable) and the generic forms read these.
            row["spec"] = spec.as_dict()
        out.append(row)
    return out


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
    from pycaret_server.datasources.gsheets_driver import GoogleSheetsDriver
    from pycaret_server.datasources.holded_driver import HoldedDriver
    from pycaret_server.datasources.hubspot_driver import HubSpotDriver
    from pycaret_server.datasources.klaviyo_driver import KlaviyoDriver
    from pycaret_server.datasources.shopify_driver import ShopifyDriver
    from pycaret_server.datasources.snowflake_driver import SnowflakeDriver
    from pycaret_server.datasources.woocommerce_driver import WooCommerceDriver

    register("csv_upload", CsvUploadDriver())
    register("derived", CsvUploadDriver())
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
    register("shopify", ShopifyDriver())
    register("woocommerce", WooCommerceDriver())
    register("hubspot", HubSpotDriver())
    register("klaviyo", KlaviyoDriver())
    register("holded", HoldedDriver())
    register("google_sheets", GoogleSheetsDriver())
    # Data at scale: partitioned Parquet datasets and Spark Connect (``scale/``).
    from pycaret_server.scale.driver import ParquetDatasetDriver
    from pycaret_server.scale.spark import SparkDriver

    register("parquet_dataset", ParquetDatasetDriver())
    register("spark", SparkDriver())

    from pycaret_server.datasources.databricks_driver import DatabricksDriver
    from pycaret_server.datasources.hub_drivers import CometDriver, HuggingFaceDriver, WandbDriver
    from pycaret_server.datasources.object_driver import AzureBlobDriver, GcsDriver, S3Driver

    register("s3", S3Driver())
    register("gcs", GcsDriver())
    register("azure_blob", AzureBlobDriver())
    register("databricks", DatabricksDriver())
    register("huggingface", HuggingFaceDriver())
    register("wandb", WandbDriver())
    register("comet", CometDriver())

    # w1-connectors: the drivers of every other source (files, SQL engines, cloud variants, NoSQL).
    from pycaret_server.connectors import register_all

    register_all()


_bootstrap()
