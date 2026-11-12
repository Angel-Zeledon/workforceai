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
import re
import unicodedata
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


def _job_config(**kwargs: Any) -> Any:
    """A ``QueryJobConfig`` (factored out so tests can run without the package)."""
    from google.cloud import bigquery

    return bigquery.QueryJobConfig(**kwargs)


def _run_user_select(client: Any, sql: str) -> Any:
    """Run one user-derived SELECT on BigQuery and return its DataFrame.

    ``client.query`` happily runs multi-statement *scripts* and DML/DDL, so
    the text is first sent as a dry run (no data read, nothing billed or
    changed) and must come back with ``statement_type == "SELECT"``; a
    ``SCRIPT``, DML or DDL statement is rejected before anything executes.
    Both the dry run and the real job carry ``maximum_bytes_billed`` so an
    expensive scan fails instead of running up a bill, and the real job is
    bounded by the query timeout. BigQuery has no read-only session: the
    service account must only hold read roles (least privilege).
    """
    max_bytes = sql_guard.bigquery_max_bytes_billed()
    dry = client.query(
        sql,
        job_config=_job_config(dry_run=True, use_query_cache=False, maximum_bytes_billed=max_bytes),
    )
    statement_type = getattr(dry, "statement_type", None)
    if statement_type != "SELECT":
        raise sql_guard.QueryRejectedError(
            f"BigQuery reads this as a {statement_type or 'non-SELECT'} statement. "
            "Only a single SELECT query is allowed."
        )
    timeout = sql_guard.query_timeout_s()
    job = client.query(
        sql,
        job_config=_job_config(maximum_bytes_billed=max_bytes, job_timeout_ms=timeout * 1000),
    )
    return job.result(timeout=timeout).to_dataframe()


# BigQuery naming rules. Project ids: lowercase letters, digits and hyphens,
# optionally behind a legacy ``domain.com:`` prefix. Dataset ids: letters, digits
# and underscores. Table names: Unicode letters, marks, numbers, connectors
# (``_``), dashes and spaces, up to 1024 bytes. None of them can hold a
# backtick, backslash, quote, period or control character, so the backtick-quoted
# reference below cannot be broken out of.
_PROJECT_OK = re.compile(r"(?:[a-z0-9][a-z0-9.-]*:)?[a-z0-9][a-z0-9-]{0,62}")
_DATASET_OK = re.compile(r"[A-Za-z0-9_]{1,1024}")
_TABLE_CATEGORIES = ("L", "M", "N", "Pc", "Pd", "Zs")


def _checked_project(value: Any) -> str:
    name = str(value)
    if not _PROJECT_OK.fullmatch(name):
        raise DatasourceDriverError(
            "The BigQuery project id may only contain lowercase letters, digits and '-'."
        )
    return name


def _checked_dataset(value: Any) -> str:
    name = str(value)
    if not _DATASET_OK.fullmatch(name):
        raise DatasourceDriverError(
            "The BigQuery dataset name may only contain letters, digits and '_'."
        )
    return name


def _checked_table(value: Any) -> str:
    name = str(value)
    ok = (
        name.strip() != ""
        and len(name.encode("utf-8")) <= 1024
        and all(
            unicodedata.category(ch).startswith(_TABLE_CATEGORIES[:3])
            or unicodedata.category(ch) in _TABLE_CATEGORIES[3:]
            for ch in name
        )
    )
    if not ok:
        raise DatasourceDriverError(
            "The BigQuery table name may only contain letters, digits, '_', '-' and spaces."
        )
    return name


def _table_ref(config: dict[str, Any]) -> str:
    project_id = config.get("project_id")
    dataset = config.get("dataset")
    table = config.get("table")
    if not (project_id and dataset and table):
        raise DatasourceDriverError(
            "bigquery config needs 'project_id' + 'dataset' + 'table' (or 'query')"
        )
    project = _checked_project(project_id)
    ds = _checked_dataset(dataset)
    tbl = _checked_table(table)
    return f"`{project}.{ds}.{tbl}`"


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
        if project_id:
            _checked_project(project_id)
        if dataset:
            _checked_dataset(dataset)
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
        # Table mode and query mode take the same guarded path: dry run must
        # report one SELECT, and every job carries maximum_bytes_billed.
        query = _resolve_query(config)
        qdf = _run_user_select(
            client, sql_guard.limited_select("bigquery", query, int(sample_rows))
        )
        cdf = _run_user_select(client, sql_guard.counted_select("bigquery", query))
        return SchemaDescription(
            columns=columns_from_dataframe(qdf),
            row_count=int(cdf.iloc[0, 0]) if len(cdf) else None,
            byte_count=None,
            sample_rows=sample_rows_from_dataframe(qdf),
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
            df = _run_user_select(client, wrapped)
            sql_guard.check_row_cap(len(df), cap)
            return df
        # Table mode: same dry-run SELECT check and bytes cap (no row cap, as
        # for the other drivers' table reads).
        return _run_user_select(client, _resolve_query(config))
