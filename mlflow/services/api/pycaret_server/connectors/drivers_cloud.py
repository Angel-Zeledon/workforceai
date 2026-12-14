"""Drivers of the AWS, Azure and Google connectors."""

from __future__ import annotations

from typing import Any


def build() -> dict[str, Any]:
    from pycaret_server.connectors.cloud.aws import (
        AthenaDriver,
        DynamoDBDriver,
        RdsMySQLDriver,
        RdsPostgresDriver,
    )
    from pycaret_server.connectors.cloud.azure import (
        AdlsGen2Driver,
        AzureMySQLDriver,
        AzurePostgresDriver,
        AzureSqlDriver,
        CosmosDriver,
        SynapseDriver,
    )
    from pycaret_server.connectors.cloud.google import (
        BigtableDriver,
        CloudSqlMySQLDriver,
        CloudSqlPostgresDriver,
        CloudSqlSqlServerDriver,
        FirestoreDriver,
        SpannerDriver,
    )

    return {
        "rds_postgres": RdsPostgresDriver(),
        "rds_mysql": RdsMySQLDriver(),
        "athena": AthenaDriver(),
        "dynamodb": DynamoDBDriver(),
        "azure_sql": AzureSqlDriver(),
        "synapse": SynapseDriver(),
        "azure_postgres": AzurePostgresDriver(),
        "azure_mysql": AzureMySQLDriver(),
        "cosmos_db": CosmosDriver(),
        "adls_gen2": AdlsGen2Driver(),
        "cloudsql_postgres": CloudSqlPostgresDriver(),
        "cloudsql_mysql": CloudSqlMySQLDriver(),
        "cloudsql_sqlserver": CloudSqlSqlServerDriver(),
        "spanner": SpannerDriver(),
        "firestore": FirestoreDriver(),
        "bigtable": BigtableDriver(),
        # google_sheets: the datasources driver (w2-bi-depth: link / API key / service account) is canonical.
    }
