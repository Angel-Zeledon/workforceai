"""Azure connectors: SQL Database / Managed Instance, Synapse, PostgreSQL, MySQL, Cosmos DB, ADLS.

The SQL variants subclass the existing drivers and change only the sign-in:

* SQL Server family (Azure SQL, Synapse): ODBC Driver 18 ``Authentication=`` keywords
  (``ActiveDirectoryPassword``, ``ActiveDirectoryServicePrincipal``, ``ActiveDirectoryMsi``).
* PostgreSQL / MySQL: an Entra access token (azure-identity) used as the password, TLS required.

Managed identity (``entra_msi``) uses the server's own identity, so it only works when the
operator allowed it (``PYCARET_OBJECT_ALLOW_AMBIENT_CREDENTIALS``).
"""

from __future__ import annotations

import re
from collections.abc import Iterator, Mapping
from typing import Any

from pycaret_server.connectors import common, errors as cerr
from pycaret_server.connectors.cloud import creds
from pycaret_server.connectors.document import DocumentDriver, Increment
from pycaret_server.datasources import mssql_driver, mysql_driver, postgres_driver
from pycaret_server.datasources.mssql_driver import SqlServerDriver
from pycaret_server.datasources.mysql_driver import MySQLDriver
from pycaret_server.datasources.object_backends import ambient_allowed, parse_azure_secret
from pycaret_server.datasources.object_driver import AzureBlobDriver
from pycaret_server.datasources.postgres_driver import PostgresDriver
from pycaret_server.datasources.sql_guard import InvalidNameError

SQL_SERVER_AUTH = ("password", "entra_password", "entra_service_principal", "entra_msi")
DB_TOKEN_AUTH = ("password", "entra_service_principal", "entra_msi", "entra_token")


def _auth(config: dict[str, Any], allowed: tuple[str, ...]) -> str:
    auth = str(config.get("auth") or "password")
    if auth not in allowed:
        raise InvalidNameError(f"The sign-in method must be one of: {', '.join(allowed)}.")
    return auth


class AzureSqlDriver(SqlServerDriver):
    """Azure SQL Database and Managed Instance (same protocol; MI uses its host name)."""

    kind = "azure_sql"

    def _url(self, config: dict[str, Any], secret_value: str | None) -> Any:
        auth = _auth(config, SQL_SERVER_AUTH)
        if auth == "password":
            return mssql_driver._build_url(config, secret_value)
        if auth == "entra_password":
            url = mssql_driver._build_url(config, secret_value)
            return url.update_query_dict({"Authentication": "ActiveDirectoryPassword"})
        if auth == "entra_service_principal":
            parsed = parse_azure_secret(secret_value) or {}
            if not {"tenant_id", "client_id", "client_secret"} <= set(parsed):
                raise cerr.coded(
                    cerr.IAM_AUTH_FAILED,
                    "Entra service principal sign-in needs a secret with tenant_id, client_id "
                    "and client_secret.",
                    detail=True,
                )
            url = mssql_driver._build_url({**config, "user": parsed["client_id"]}, parsed["client_secret"])
            return url.update_query_dict({"Authentication": "ActiveDirectoryServicePrincipal"})
        # entra_msi: the server's own managed identity (optionally a user-assigned client id).
        ambient_allowed(str(config.get("host") or "azure"))
        url = mssql_driver._build_url(config, None)
        client_id = str(config.get("client_id") or "").strip() or None
        # ``URL.set`` treats None as 'keep', so the fields are replaced on the tuple itself.
        return url._replace(username=client_id, password=None).update_query_dict(
            {"Authentication": "ActiveDirectoryMsi"}
        )


class SynapseDriver(AzureSqlDriver):
    """Azure Synapse (dedicated and serverless SQL pools): T-SQL, so the SQL Server rules apply."""

    kind = "synapse"


class AzurePostgresDriver(PostgresDriver):
    kind = "azure_postgres"

    def _url(self, config: dict[str, Any], secret_value: str | None) -> Any:
        if _auth(config, DB_TOKEN_AUTH) == "password":
            return super()._url(config, secret_value)
        token = creds.azure_db_token(config, secret_value, scope=str(config.get("host") or "azure"))
        cfg = {**config, "ssl_mode": config.get("ssl_mode") or "require"}
        return postgres_driver._build_url(cfg, token, default_port=5432)


class AzureMySQLDriver(MySQLDriver):
    kind = "azure_mysql"

    def _url(self, config: dict[str, Any], secret_value: str | None) -> Any:
        if _auth(config, DB_TOKEN_AUTH) == "password":
            return super()._url(config, secret_value)
        token = creds.azure_db_token(config, secret_value, scope=str(config.get("host") or "azure"))
        cfg = {**config, "ssl_mode": config.get("ssl_mode") or "require"}
        return mysql_driver._build_url(cfg, token)


class AdlsGen2Driver(AzureBlobDriver):
    """Data Lake Storage Gen2: the Blob endpoint of a hierarchical-namespace account."""

    kind = "adls_gen2"


# ------------------------------------------------------------------ Cosmos DB

_COSMOS_SYSTEM = ("_rid", "_self", "_etag", "_attachments")
_FIELD = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,127}(?:\.[A-Za-z_][A-Za-z0-9_]{0,127}){0,4}")
_COSMOS_HOST = re.compile(r"[a-z0-9-]{3,44}")


class CosmosDriver(DocumentDriver):
    """Cosmos DB for NoSQL: one container becomes one flattened table. No user SQL."""

    kind = "cosmos_db"
    target_key = "container"

    def _endpoint(self, config: dict[str, Any]) -> str:
        url = str(config.get("endpoint_url") or "").strip()
        if url:
            from urllib.parse import urlsplit

            parts = urlsplit(url)
            if parts.scheme != "https" or not parts.hostname:
                raise InvalidNameError("The Cosmos DB endpoint must be an https:// address.")
            common.checked_endpoint(parts.hostname, parts.port or 443)
            return f"https://{parts.hostname}:{parts.port or 443}/"
        account = str(config.get("account") or "").strip().lower()
        if not _COSMOS_HOST.fullmatch(account):
            raise InvalidNameError("The Cosmos DB account name is missing or not valid.")
        host = f"{account}.documents.azure.com"
        common.checked_endpoint(host, 443)
        return f"https://{host}:443/"

    def _connect(self, config: dict[str, Any], secret: str | None) -> Any:
        from azure.cosmos import CosmosClient

        endpoint = self._endpoint(config)
        credential: Any
        parsed = None
        if secret and secret.lstrip().startswith("{"):
            parsed = parse_azure_secret(secret)
        if parsed:
            credential = creds.azure_credential(secret, scope=endpoint)
        elif secret and secret.strip():
            credential = secret.strip()  # the account (primary / read-only) key
        else:
            credential = creds.azure_credential(None, scope=endpoint)
        client = CosmosClient(
            endpoint, credential=credential, connection_timeout=common.connect_timeout_s()
        )
        db = str(config.get("database") or "").strip()
        if not db:
            raise InvalidNameError("Choose a database.")
        return client.get_database_client(db)

    def _close(self, client: Any) -> None:
        return None

    def _ping(self, client: Any, config: dict[str, Any]) -> None:
        client.read()

    def _names(self, client: Any, config: dict[str, Any]) -> list[str]:
        return [str(c["id"]) for c in client.list_containers()]

    def _documents(
        self, client: Any, config: dict[str, Any], *, target: str, limit: int, increment: Increment | None
    ) -> Iterator[Mapping[str, Any]]:
        container = client.get_container_client(target)
        n = max(int(limit), 1)
        query = f"SELECT TOP {n} * FROM c"
        params: list[dict[str, Any]] = []
        if increment is not None:
            if not _FIELD.fullmatch(increment.key):
                raise InvalidNameError("The incremental key is not a valid field name.")
            path = "".join(f'["{p}"]' for p in increment.key.split("."))
            query += f" WHERE c{path} > @after"
            params.append({"name": "@after", "value": increment.after})
        seen = 0
        for item in container.query_items(
            query=query,
            parameters=params or None,
            enable_cross_partition_query=True,
            max_item_count=min(n, 1000),
        ):
            yield {k: v for k, v in item.items() if k not in _COSMOS_SYSTEM}
            seen += 1
            if seen >= n:
                return
