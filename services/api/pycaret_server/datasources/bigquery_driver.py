"""BigQuery datasource driver.

Uses the official ``google-cloud-bigquery`` client (needs the optional
``bigquery`` extra — ``pycaret-server[bigquery]``, which also pulls
``db-dtypes`` so ``.to_dataframe()`` can map BigQuery's ``DATE``/``TIME``
types into pandas). Unlike the SQL drivers in this package, BigQuery
doesn't go through SQLAlchemy — the client library owns the whole
query → DataFrame path via ``QueryJob.to_dataframe()``.

Auth: ``secret_value`` carries the **entire service-account JSON key**
as one string (the ``Secret`` row's ``value_encrypted`` holds it
Fernet-encrypted, same as every other secret in this platform — the raw
key is never written to ``config``). If no Secret is linked, falls back
to Application Default Credentials, which is the right behaviour when
the server itself is already running on GCP infrastructure with a
workload identity.

``_client()`` is factored out as its own function (rather than inlined
in each method) specifically so tests can monkeypatch it directly with a
fake client — the point being to test "does this driver build the right
table reference / DataFrame shape from what the client returns" without
requiring the real ``google-cloud-bigquery`` package to be installed.
"""

from __future__ import annotations

import json
from typing import Any

from pycaret_server.datasources import sql_guard
from pycaret_server.datasources.base import (
    DatasourceDriver,
    DatasourceDriverError,
    SchemaDescription,
)
from pycaret_server.datasources.sql_guard import resolve_user_query


def _client(config: dict[str, Any], secret_value: str | None) -> Any:
    from google.cloud import bigquery

    project_id = config.get("project_id")
    if secret_value:
        from google.oauth2 import service_account

        try:
            info = json.loads(secret_value)
        except json.JSONDecodeError as exc:
            raise DatasourceDriverError(
                "bigquery secret is not valid JSON — expected the full "
                "service-account key file contents"
            ) from exc
        credentials = service_account.Credentials.from_service_account_info(info)
        return bigquery.Client(
            project=project_id or info.get("project_id"), credentials=credentials
        )
    # No linked secret — fall back to Application Default Credentials
    # (useful when pycaret-server itself runs on GCP with a workload
    # identity already granted BigQuery access).
    return bigquery.Client(project=project_id)


def _table_ref(config: dict[str, Any]) -> str:
    project_id = config.get("project_id")
    dataset = config.get("dataset")
    table = config.get("table")
    if not (project_id and dataset and table):
        raise DatasourceDriverError(
            "bigquery config needs 'project_id' + 'dataset' + 'table' (or 'query')"
        )
    return f"`{project_id}.{dataset}.{table}`"


def _resolve_query(config: dict[str, Any]) -> str:
    q = resolve_user_query(config, "bigquery")
    if q:
        return q
    return f"SELECT * FROM {_table_ref(config)}"


class BigQueryDriver(DatasourceDriver):
    kind = "bigquery"

    def test_connection(
        self, *, config: dict[str, Any], secret_value: str | None
    ) -> tuple[bool, str | None]:
        try:
            client = _client(config, secret_value)
            list(client.query("SELECT 1").result())
            return True, None
        except Exception as exc:  # noqa: BLE001
            return False, f"{type(exc).__name__}: {exc}"

    def list_tables(self, *, config: dict[str, Any], secret_value: str | None) -> list[str]:
        client = _client(config, secret_value)
        project_id = config.get("project_id")
        dataset = config.get("dataset")
        datasets = (
            [dataset] if dataset else [d.dataset_id for d in client.list_datasets(project_id)]
        )
        tables: list[str] = []
        for ds in datasets:
            ref = f"{project_id}.{ds}" if project_id else ds
            for t in client.list_tables(ref):
                tables.append(f"{ds}.{t.table_id}")
        return tables

    def introspect(
        self,
        *,
        config: dict[str, Any],
        secret_value: str | None,
        sample_rows: int = 20,
    ) -> SchemaDescription:
        from pycaret_server.datasources._sql_common import (
            columns_from_dataframe,
            sample_rows_from_dataframe,
        )

        client = _client(config, secret_value)
        query = _resolve_query(config)
        if config.get("query"):
            # BigQuery SELECT jobs cannot modify data; bound them with a timeout.
            t = sql_guard.query_timeout_s()
            sampled = sql_guard.limited_select("bigquery", query, int(sample_rows))
            qdf = client.query(sampled).result(timeout=t).to_dataframe()
            cdf = (
                client.query(sql_guard.counted_select("bigquery", query))
                .result(timeout=t)
                .to_dataframe()
            )
            return SchemaDescription(
                columns=columns_from_dataframe(qdf),
                row_count=int(cdf.iloc[0, 0]) if len(cdf) else None,
                byte_count=None,
                sample_rows=sample_rows_from_dataframe(qdf),
            )
        df = client.query(f"{query} LIMIT {int(sample_rows)}").to_dataframe()
        count_df = client.query(f"SELECT COUNT(*) AS c FROM ({query})").to_dataframe()
        return SchemaDescription(
            columns=columns_from_dataframe(df),
            row_count=int(count_df.iloc[0, 0]) if len(count_df) else None,
            byte_count=None,
            sample_rows=sample_rows_from_dataframe(df),
        )

    def read_full(
        self,
        *,
        config: dict[str, Any],
        secret_value: str | None,
    ) -> Any:
        client = _client(config, secret_value)
        if config.get("query"):
            cap = sql_guard.max_rows()
            wrapped = sql_guard.limited_select("bigquery", _resolve_query(config), cap + 1)
            df = client.query(wrapped).result(timeout=sql_guard.query_timeout_s()).to_dataframe()
            if len(df) > cap:
                raise sql_guard.RowCapExceededError(
                    f"The query returns more than {cap:,} rows. Add a filter or "
                    "aggregate it, or raise the server's sql_query_max_rows setting."
                )
            return df
        return client.query(_resolve_query(config)).to_dataframe()
