"""AWS connectors: RDS / Aurora (PostgreSQL, MySQL), Athena and DynamoDB.

RDS and Aurora speak the engine's own protocol, so the drivers subclass the PostgreSQL / MySQL
drivers and only change how the URL is built: with ``iam_auth`` the password is a short-lived
token made by ``rds.generate_db_auth_token`` (a local signature, no call to AWS) and the
connection requires TLS. Everything else (read-only session, guards, caps) is inherited.
"""

from __future__ import annotations

import re
from collections.abc import Iterator, Mapping
from typing import Any

from pycaret_server.connectors import common, errors as cerr
from pycaret_server.connectors.cloud import creds
from pycaret_server.connectors.dbapi import DbApiSqlDriver
from pycaret_server.connectors.document import DocumentDriver, Increment
from pycaret_server.datasources import mysql_driver, postgres_driver
from pycaret_server.datasources._sql_common import checked_host, checked_port
from pycaret_server.datasources.mysql_driver import MySQLDriver
from pycaret_server.datasources.postgres_driver import PostgresDriver
from pycaret_server.datasources.sql_guard import InvalidNameError

_NAME = re.compile(r"[A-Za-z0-9_.-]{1,255}")
_STAGING = re.compile(r"s3://[a-z0-9][a-z0-9.-]{1,61}[a-z0-9](/[A-Za-z0-9!_.*'()/=-]*)?")


def rds_token(config: dict[str, Any], secret: str | None, *, default_port: int) -> str:
    """An IAM database token for ``user`` on ``host`` (valid 15 minutes)."""
    host = checked_host(config.get("host"))
    port = checked_port(config.get("port", default_port))
    user = str(config.get("user") or "")
    if not user:
        raise InvalidNameError("IAM sign-in needs the database user.")
    session = creds.aws_session(config, secret, scope=host)
    client = session.client("rds")
    return str(
        client.generate_db_auth_token(
            DBHostname=host, Port=port, DBUsername=user, Region=creds.checked_region(config)
        )
    )


def _iam(config: dict[str, Any]) -> bool:
    return config.get("iam_auth") in (True, "true", "1", 1)


class RdsPostgresDriver(PostgresDriver):
    kind = "rds_postgres"

    def _url(self, config: dict[str, Any], secret_value: str | None) -> Any:
        if not _iam(config):
            return super()._url(config, secret_value)
        cfg = {**config, "ssl_mode": config.get("ssl_mode") or "require"}
        return postgres_driver._build_url(
            cfg, rds_token(config, secret_value, default_port=5432), default_port=5432
        )


class RdsMySQLDriver(MySQLDriver):
    kind = "rds_mysql"

    def _url(self, config: dict[str, Any], secret_value: str | None) -> Any:
        if not _iam(config):
            return super()._url(config, secret_value)
        cfg = {**config, "ssl_mode": config.get("ssl_mode") or "require"}
        return mysql_driver._build_url(cfg, rds_token(config, secret_value, default_port=3306))


# --------------------------------------------------------------------- Athena


class AthenaDriver(DbApiSqlDriver):
    """Amazon Athena (Trino SQL over S3). Read-only by validation plus the workgroup's rules."""

    kind = "athena"
    dialect = "athena"

    def _connect(self, config: dict[str, Any], secret: str | None) -> Any:
        import pyathena

        region = creds.checked_region(config)
        staging = str(config.get("s3_staging_dir") or "").strip()
        workgroup = str(config.get("workgroup") or "").strip()
        if staging and not _STAGING.fullmatch(staging):
            raise InvalidNameError("The query results location must look like s3://bucket/folder/.")
        if not staging and not workgroup:
            raise InvalidNameError("Give the query results location or a workgroup that has one.")
        for key in ("catalog", "schema", "workgroup"):
            v = config.get(key)
            if v and not _NAME.fullmatch(str(v)):
                raise InvalidNameError(f"The {key} contains characters that are not allowed.")
        kw: dict[str, Any] = {
            "region_name": region,
            "schema_name": str(config.get("schema") or "default"),
            "catalog_name": str(config.get("catalog") or "AwsDataCatalog"),
            "work_group": workgroup or None,
            "connect_timeout": common.connect_timeout_s(),
            "request_timeout": common.query_timeout_s(),
            "result_reuse_enable": True,
            **creds.aws_credentials_kwargs(config, secret, scope=staging or workgroup or region),
        }
        if staging:
            kw["s3_staging_dir"] = staging
        return pyathena.connect(**kw)

    def _tables(self, conn: Any, config: dict[str, Any]) -> list[str]:
        schema = str(config.get("schema") or "default")
        if not _NAME.fullmatch(schema):
            raise InvalidNameError("The schema contains characters that are not allowed.")
        cur = conn.cursor()
        try:
            cur.execute(
                "SELECT table_schema, table_name FROM information_schema.tables "
                f"WHERE table_schema = '{schema}' ORDER BY table_name"
            )
            return [f"{s}.{t}" for s, t in cur.fetchall()]
        finally:
            cur.close()

    def _columns(self, conn: Any, config: dict[str, Any], table: str) -> list[dict[str, Any]] | None:
        schema, _, name = table.rpartition(".")
        schema = schema or str(config.get("schema") or "default")
        if not (_NAME.fullmatch(schema) and _NAME.fullmatch(name)):
            return None
        cur = conn.cursor()
        try:
            cur.execute(
                "SELECT column_name, data_type, is_nullable FROM information_schema.columns "
                f"WHERE table_schema = '{schema}' AND table_name = '{name}' ORDER BY ordinal_position"
            )
            return [
                {"name": str(c), "dtype": str(t), "nullable": str(n).upper() != "NO", "sample": None}
                for c, t, n in cur.fetchall()
            ]
        finally:
            cur.close()


# ------------------------------------------------------------------- DynamoDB


class DynamoDBDriver(DocumentDriver):
    """DynamoDB tables as flattened tables (Scan with a projection and a page size)."""

    kind = "dynamodb"
    target_key = "table"

    def _connect(self, config: dict[str, Any], secret: str | None) -> Any:
        endpoint = str(config.get("endpoint_url") or "").strip()
        scope = endpoint or creds.checked_region(config)
        if endpoint:
            from urllib.parse import urlsplit

            parts = urlsplit(endpoint)
            if parts.scheme not in ("http", "https") or not parts.hostname:
                raise InvalidNameError("The endpoint URL must start with http:// or https://.")
            common.checked_endpoint(parts.hostname, parts.port)
        session = creds.aws_session(config, secret, scope=scope)
        from botocore.config import Config

        return session.resource(
            "dynamodb",
            endpoint_url=endpoint or None,
            config=Config(
                connect_timeout=common.connect_timeout_s(),
                read_timeout=common.query_timeout_s(),
                retries={"max_attempts": 3, "mode": "standard"},
            ),
        )

    def _close(self, client: Any) -> None:
        return None

    def _ping(self, client: Any, config: dict[str, Any]) -> None:
        client.meta.client.list_tables(Limit=1)

    def _names(self, client: Any, config: dict[str, Any]) -> list[str]:
        out: list[str] = []
        for t in client.tables.all():
            out.append(str(t.name))
            if len(out) >= 1000:
                break
        return out

    def _estimate(self, client: Any, config: dict[str, Any], target: str) -> int | None:
        try:
            n = client.Table(target).item_count  # refreshed by DynamoDB about every 6 hours
            return int(n) if n else None
        except Exception:  # noqa: BLE001
            return None

    def describe_table(self, *, config: dict[str, Any], secret_value: str | None, table: str) -> list[dict[str, Any]]:
        client = self._open(config, secret_value)
        try:
            t = client.Table(table)
            keys = {k["AttributeName"]: k["KeyType"] for k in (t.key_schema or [])}
        finally:
            self._close(client)
        cols = super().describe_table(config=config, secret_value=secret_value, table=table)
        for c in cols:
            if c["name"] in keys:
                c["dtype"] = f"{c['dtype']} ({keys[c['name']].lower()} key)"
        return cols

    def _documents(
        self, client: Any, config: dict[str, Any], *, target: str, limit: int, increment: Increment | None
    ) -> Iterator[Mapping[str, Any]]:
        from decimal import Decimal

        table = client.Table(target)
        kw: dict[str, Any] = {"Limit": min(max(limit, 1), 1000)}
        proj = common.projection_list(config.get("projection"))
        if proj:
            names = {f"#p{i}": p for i, p in enumerate(proj)}
            kw["ProjectionExpression"] = ", ".join(names)
            kw["ExpressionAttributeNames"] = names
        if increment is not None:
            from boto3.dynamodb.conditions import Attr

            after = increment.after
            if isinstance(after, (int, float)) and not isinstance(after, bool):
                after = Decimal(str(after))
            kw["FilterExpression"] = Attr(increment.key).gt(after)
        n = 0
        while True:
            page = table.scan(**kw)
            for item in page.get("Items", []):
                yield item
                n += 1
                if n >= limit:
                    return
            last = page.get("LastEvaluatedKey")
            if not last:
                return
            kw["ExclusiveStartKey"] = last
