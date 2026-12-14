"""Gallery entries of the kinds that existed before ``w1-connectors``.

Their forms stay hand-written in the web app (``legacy_form=True``); they join the gallery,
the capability table and the docs through these specs.
"""

from __future__ import annotations

from pycaret_server.connectors.spec import ConnectorSpec

_SQL = frozenset({"sql", "browse", "describe", "incremental"})
_BROWSE = frozenset({"browse"})
_OBJ = frozenset({"browse", "write"})

SPECS: tuple[ConnectorSpec, ...] = (
    ConnectorSpec("postgres", "PostgreSQL", "databases", "PG", module="psycopg",
                  package="psycopg[binary]", extra="postgres", license="LGPL-3.0 (pre-existing)",
                  dialect="postgres", capabilities=_SQL, docs="databases", legacy_form=True),
    ConnectorSpec("mysql", "MySQL", "databases", "MY", module="pymysql", package="pymysql",
                  extra="mysql", license="MIT", dialect="mysql", capabilities=_SQL,
                  docs="databases", legacy_form=True),
    ConnectorSpec("sqlserver", "SQL Server", "databases", "MS", module="pyodbc", package="pyodbc",
                  extra="sqlserver", license="MIT", dialect="sqlserver", capabilities=_SQL,
                  docs="databases", legacy_form=True,
                  note="Needs the ODBC Driver 18 for SQL Server on the server."),
    ConnectorSpec("oracle", "Oracle Database", "databases", "ORA", module="oracledb",
                  package="oracledb", extra="oracle", license="Apache-2.0 / UPL-1.0",
                  dialect="oracle", capabilities=_SQL, docs="databases", legacy_form=True),
    ConnectorSpec("redshift", "Amazon Redshift", "aws", "RS", module="psycopg",
                  package="psycopg[binary]", extra="postgres", license="LGPL-3.0 (pre-existing)",
                  dialect="redshift", capabilities=_SQL, docs="aws", legacy_form=True),
    ConnectorSpec("s3", "Amazon S3 / S3-compatible", "aws", "S3", module="boto3", package="boto3",
                  extra="s3", license="Apache-2.0", capabilities=_OBJ, docs="aws",
                  legacy_form=True),
    ConnectorSpec("azure_blob", "Azure Blob Storage", "azure", "AZB",
                  module="azure.storage.blob", package="azure-storage-blob", extra="azure",
                  license="MIT", capabilities=_OBJ, docs="azure", legacy_form=True),
    ConnectorSpec("bigquery", "Google BigQuery", "google", "BQ", module="google.cloud.bigquery",
                  package="google-cloud-bigquery", extra="bigquery", license="Apache-2.0",
                  dialect="bigquery", capabilities=_SQL, docs="google", legacy_form=True),
    ConnectorSpec("gcs", "Google Cloud Storage", "google", "GCS", module="google.cloud.storage",
                  package="google-cloud-storage", extra="gcs", license="Apache-2.0",
                  capabilities=_OBJ, docs="google", legacy_form=True),
    ConnectorSpec("snowflake", "Snowflake", "warehouses", "SF", module="snowflake.connector",
                  package="snowflake-connector-python", extra="snowflake", license="Apache-2.0",
                  dialect="snowflake", capabilities=_SQL, docs="warehouses", legacy_form=True),
    ConnectorSpec("databricks", "Databricks SQL", "warehouses", "DBX", module="databricks.sql",
                  package="databricks-sql-connector", extra="databricks", license="Apache-2.0",
                  dialect="databricks", capabilities=_SQL, docs="warehouses", legacy_form=True),
    ConnectorSpec("spark", "Spark Connect", "warehouses", "SPK", module="pyspark",
                  package="pyspark[connect]", extra="spark", license="Apache-2.0",
                  dialect="spark", capabilities=_SQL, docs="warehouses", legacy_form=True),
    ConnectorSpec("http", "REST / JSON API", "apis", "API", capabilities=_BROWSE, secret="token",
                  secret_optional=True, docs="apis", legacy_form=True,
                  note="Paginated GET with an auth header and a JSON path to the rows."),
    ConnectorSpec("shopify", "Shopify", "apis", "SHP", secret="token", docs="apis",
                  legacy_form=True),
    ConnectorSpec("woocommerce", "WooCommerce", "apis", "WOO", secret="token", docs="apis",
                  legacy_form=True),
    ConnectorSpec("hubspot", "HubSpot", "apis", "HUB", secret="token", docs="apis",
                  legacy_form=True),
    ConnectorSpec("klaviyo", "Klaviyo", "apis", "KLV", secret="token", docs="apis",
                  legacy_form=True),
    ConnectorSpec("holded", "Holded", "apis", "HLD", secret="token", docs="apis",
                  legacy_form=True),
    # INT22c: one Google Sheets kind. The driver is ``datasources.gsheets_driver`` (w2-bi-depth: shared
    # link, API key or service account, no client library); the form is the hand-written one.
    ConnectorSpec("google_sheets", "Google Sheets", "google", "GSH", capabilities=_BROWSE,
                  secret="token", secret_optional=True, docs="google", legacy_form=True,
                  note="A sheet shared by link needs no key; otherwise an API key or a service account."),
)
