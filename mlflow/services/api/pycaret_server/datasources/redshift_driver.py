"""Redshift datasource driver.

Amazon Redshift speaks the Postgres wire protocol for ordinary SQL
(``SELECT``, ``information_schema`` introspection, etc.) — it forked
from Postgres 8 and kept client-protocol compatibility even though its
storage engine and some types (``SUPER``, distribution/sort keys, …)
diverge. For the read-only "pull a table or query result into a
DataFrame" use case this driver package exists for, that divergence
doesn't matter: this is a complete driver via inheritance, reusing
``PostgresDriver`` end-to-end and overriding only ``kind`` and the
default port (5439 vs Postgres' 5432).

No new dependency: this reuses the existing optional ``postgres`` extra
(``psycopg[binary]``), already declared in ``pyproject.toml``.
"""

from __future__ import annotations

from pycaret_server.datasources.postgres_driver import PostgresDriver


class RedshiftDriver(PostgresDriver):
    kind = "redshift"
    DEFAULT_PORT = 5439
    # w1-connectors: optional IAM sign-in. Config keys: ``iam_auth`` (bool), ``region``,
    # ``cluster_identifier`` + ``db_user`` (provisioned cluster, GetClusterCredentials) or
    # ``workgroup`` (Redshift Serverless, GetCredentials). The secret then holds the AWS keys
    # (or stays empty to use the server's identity when the operator allowed it).

    def _url(self, config, secret_value):  # type: ignore[no-untyped-def]
        if config.get("iam_auth") not in (True, "true", "1", 1):
            return super()._url(config, secret_value)
        from pycaret_server.connectors.cloud import creds
        from pycaret_server.datasources import postgres_driver
        from pycaret_server.datasources.sql_guard import InvalidNameError

        db = config.get("database")
        if not db:
            raise InvalidNameError("The database name is missing.")
        session = creds.aws_session(config, secret_value, scope=str(config.get("host") or "redshift"))
        workgroup = str(config.get("workgroup") or "").strip()
        if workgroup:
            got = session.client("redshift-serverless").get_credentials(
                dbName=str(db), workgroupName=workgroup, durationSeconds=900
            )
            user, password = got["dbUser"], got["dbPassword"]
        else:
            cluster = str(config.get("cluster_identifier") or "").strip()
            db_user = str(config.get("db_user") or config.get("user") or "").strip()
            if not cluster or not db_user:
                raise InvalidNameError("IAM sign-in needs the cluster identifier and the database user.")
            got = session.client("redshift").get_cluster_credentials(
                DbUser=db_user, DbName=str(db), ClusterIdentifier=cluster,
                DurationSeconds=900, AutoCreate=False,
            )
            user, password = got["DbUser"], got["DbPassword"]
        cfg = {**config, "user": user, "ssl_mode": config.get("ssl_mode") or "require"}
        return postgres_driver._build_url(cfg, password, default_port=self.DEFAULT_PORT)
