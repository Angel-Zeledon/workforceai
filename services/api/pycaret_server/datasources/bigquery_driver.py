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
key is never written to ``config``). The key's ``token_uri`` and
``universe_domain`` must point at Google. Without a linked Secret the
connection is refused, unless the operator enables Application Default
Credentials (``PYCARET_BIGQUERY_ALLOW_ADC``, optionally limited to
``PYCARET_BIGQUERY_ADC_PROJECTS``): ADC is the server's own identity, so
it must never be reachable by any member by default.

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
from pycaret_server.datasources.write_frame import WriteFrameMixin
from pycaret_server.datasources.base import (
    DatasourceDriver,
    DatasourceDriverError,
    ProbedConnection,
    SchemaDescription,
)
from pycaret_server.datasources.sql_guard import resolve_user_query
from pycaret_server.datasources.type_mapping import normalise_frame


class BigQueryCredentialError(DatasourceDriverError):
    """The BigQuery credentials are refused; the message is client-safe."""


# Google's OAuth token endpoint. Keys from before 2019 carry the older
# addresses; they point at the same service and are rewritten to this one.
_GOOGLE_TOKEN_URI = "https://oauth2.googleapis.com/token"
_LEGACY_GOOGLE_TOKEN_URIS = frozenset(
    {
        _GOOGLE_TOKEN_URI,
        "https://accounts.google.com/o/oauth2/token",
        "https://www.googleapis.com/oauth2/v4/token",
    }
)


def _checked_key_info(info: Any) -> dict[str, Any]:
    """The service-account key with every endpoint google-auth dials pinned to Google.

    ``token_uri`` is where the signed JWT is posted, and ``universe_domain``
    picks the API host (``bigquery.<universe>``). Both come from the
    uploaded key, so a crafted key would make the server call any address,
    including internal ones (SSRF, DC-3).
    """
    if not isinstance(info, dict):
        raise BigQueryCredentialError(
            "The BigQuery secret must be a service-account key (a JSON object)."
        )
    token_uri = str(info.get("token_uri") or "").strip()
    if token_uri not in _LEGACY_GOOGLE_TOKEN_URIS:
        raise BigQueryCredentialError(
            f"The service-account key's token_uri must be {_GOOGLE_TOKEN_URI}."
        )
    universe = info.get("universe_domain")
    if universe not in (None, "", "googleapis.com"):
        raise BigQueryCredentialError(
            "The service-account key's universe_domain must be googleapis.com."
        )
    return {**info, "token_uri": _GOOGLE_TOKEN_URI}


def _adc_projects() -> tuple[bool, set[str]]:
    from pycaret_server.config import get_settings

    s = get_settings()
    projects = {p.strip() for p in (s.bigquery_adc_projects or "").split(",") if p.strip()}
    return bool(s.bigquery_allow_adc), projects


_LOCATION_OK = re.compile(r"[A-Za-z0-9-]{2,40}")


def _location(config: dict[str, Any]) -> str | None:
    """Optional dataset location (``EU``, ``europe-west1``): jobs must run where the data is."""
    loc = str(config.get("location") or "").strip()
    if not loc:
        return None
    if not _LOCATION_OK.fullmatch(loc):
        raise sql_guard.InvalidNameError("The BigQuery location may only hold letters, digits and '-'.")
    return loc


def _client(config: dict[str, Any], secret_value: str | None) -> Any:
    project_id = config.get("project_id")
    if secret_value:
        try:
            info = json.loads(secret_value)
        except json.JSONDecodeError as exc:
            raise DatasourceDriverError(
                "bigquery secret is not valid JSON — expected the full "
                "service-account key file contents"
            ) from exc
        info = _checked_key_info(info)
        from google.cloud import bigquery
        from google.oauth2 import service_account

        credentials = service_account.Credentials.from_service_account_info(info)
        extra = {"location": _location(config)} if _location(config) else {}
        return bigquery.Client(
            project=project_id or info.get("project_id"),
            credentials=credentials,
            **extra,
        )
    # No linked secret. Application Default Credentials would be this
    # server's own Google identity: any member could read (and bill) what
    # that identity can reach (DC-4). Only an operator can turn it on, and
    # optionally limit it to named projects.
    allow, projects = _adc_projects()
    if not allow:
        raise BigQueryCredentialError(
            "BigQuery connections need a service-account key: link a secret holding the "
            "key file. (The operator can allow the server's own Google credentials with "
            "PYCARET_BIGQUERY_ALLOW_ADC.)"
        )
    if not project_id or (projects and str(project_id) not in projects):
        raise BigQueryCredentialError(
            "This BigQuery project cannot use the server's own Google credentials. "
            "Link a service-account key, or ask the operator to add the project to "
            "PYCARET_BIGQUERY_ADC_PROJECTS."
        )
    from google.cloud import bigquery

    extra = {"location": _location(config)} if _location(config) else {}
    return bigquery.Client(project=project_id, **extra)


def _job_config(**kwargs: Any) -> Any:
    """A ``QueryJobConfig`` (factored out so tests can run without the package)."""
    from google.cloud import bigquery

    return bigquery.QueryJobConfig(**kwargs)


def _table_reference(project: str, dataset: str, table: str) -> Any:
    """A ``TableReference`` built from parts (no string parsing of the path).

    Factored out so tests can run without the package.
    """
    from google.cloud import bigquery

    return bigquery.TableReference(bigquery.DatasetReference(project, dataset), table)


def _frame_from_result(result: Any, cap: int | None) -> Any:
    """The finished job's rows as a normalised DataFrame.

    With a ``cap`` the rows are read page by page and reading stops one row past it, so a
    result far over the row cap is never fully downloaded.
    """
    import pandas as pd

    pages = getattr(result, "to_dataframe_iterable", None)
    if cap is None or pages is None:
        return normalise_frame(result.to_dataframe())
    frames: list[Any] = []
    total = 0
    for part in pages():
        frames.append(part)
        total += len(part)
        if total > cap:
            break
    if not frames:
        return normalise_frame(result.to_dataframe())
    return normalise_frame(frames[0] if len(frames) == 1 else pd.concat(frames, ignore_index=True))


def _run_user_select(client: Any, sql: str, cap: int | None = None) -> Any:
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
    return _frame_from_result(job.result(timeout=timeout), cap)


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
        raise sql_guard.InvalidNameError(
            f"The BigQuery project id {name[:200]!r} is not valid: use lowercase letters, "
            "digits and '-' (optionally behind a 'domain.com:' prefix)."
        )
    return name


def _checked_dataset(value: Any) -> str:
    name = str(value)
    if not _DATASET_OK.fullmatch(name):
        raise sql_guard.InvalidNameError(
            f"The BigQuery dataset name {name[:200]!r} is not valid: use letters, digits and '_'."
        )
    return name


def _checked_table(value: Any) -> str:
    name = str(value)
    # Category check first: a lone surrogate (Cs) fails it before ``encode``
    # could raise UnicodeEncodeError.
    ok = (
        name.strip() != ""
        and all(
            unicodedata.category(ch).startswith(_TABLE_CATEGORIES[:3])
            or unicodedata.category(ch) in _TABLE_CATEGORIES[3:]
            for ch in name
        )
        and len(name.encode("utf-8")) <= 1024
    )
    if not ok:
        raise sql_guard.InvalidNameError(
            f"The BigQuery table name {name[:200]!r} is not valid: use letters, digits, "
            "'_', '-' and spaces (at most 1024 bytes)."
        )
    return name


def _table_parts(config: dict[str, Any]) -> tuple[str, str, str]:
    """Checked ``(project, dataset, table)`` of a table-mode source.

    The dataset falls back to ``schema``: sources registered from a connection
    without a default dataset stored the picked ``dataset.table`` that way.
    """
    project_id = config.get("project_id")
    dataset = config.get("dataset") or config.get("schema")
    table = config.get("table")
    if not project_id:
        raise sql_guard.InvalidNameError("The BigQuery connection needs a project id.")
    if not table:
        raise sql_guard.InvalidNameError("Pick a BigQuery table or write a query.")
    if not dataset:
        raise sql_guard.InvalidNameError(
            f"The BigQuery table {str(table)[:200]!r} needs a dataset: pick it as "
            "dataset.table, or set a default dataset on the connection."
        )
    return _checked_project(project_id), _checked_dataset(dataset), _checked_table(table)


def _table_ref(config: dict[str, Any]) -> str:
    project, ds, tbl = _table_parts(config)
    return f"`{project}.{ds}.{tbl}`"


def _resolve_query_base(config: dict[str, Any]) -> str:
    q = resolve_user_query(config, "bigquery")
    if q:
        return q
    return f"SELECT * FROM {_table_ref(config)}"


def _bq_quote(name: str) -> str:
    if "`" in name or "\x00" in name:
        raise sql_guard.InvalidNameError(
            f"The name {name!r} cannot be used: it contains a backtick or a NUL byte."
        )
    return "`" + name + "`"


def _resolve_query(config: dict[str, Any]) -> str:
    """The query to run; an incremental key (see ``connectors.incremental``) narrows it to new rows."""
    from pycaret_server.connectors import incremental

    return incremental.wrap_query(_resolve_query_base(config), config, "bigquery", _bq_quote)


class BigQueryDriver(WriteFrameMixin, ProbedConnection, DatasourceDriver):
    kind = "bigquery"

    def check_connection(self, *, config: dict[str, Any], secret_value: str | None) -> None:
        client = _client(config, secret_value)
        list(client.query("SELECT 1").result())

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

        # Names are checked before the client is built.
        parts = None if config.get("query") else _table_parts(config)
        client = _client(config, secret_value)
        if parts is not None:
            table = client.get_table(_table_reference(*parts), timeout=sql_guard.query_timeout_s())
            if getattr(table, "table_type", None) == "TABLE":
                # A stored table: read the sample with the free tabledata.list
                # API and take the row count from its metadata. No SQL runs, so
                # nothing is billed and a table larger than
                # sql_bigquery_max_bytes_billed still previews.
                rows = client.list_rows(
                    table, max_results=int(sample_rows), timeout=sql_guard.query_timeout_s()
                )
                qdf = normalise_frame(rows.to_dataframe(create_bqstorage_client=False))
                num_rows = getattr(table, "num_rows", None)
                num_bytes = getattr(table, "num_bytes", None)
                return SchemaDescription(
                    columns=columns_from_dataframe(qdf),
                    row_count=int(num_rows) if num_rows is not None else None,
                    byte_count=int(num_bytes) if num_bytes is not None else None,
                    sample_rows=sample_rows_from_dataframe(qdf),
                )
            # Views and external tables cannot be listed: fall through to SQL.
        # Query mode (and views): dry run must report one SELECT, and every job
        # carries maximum_bytes_billed.
        query = _resolve_query(config)
        qdf = _run_user_select(
            client, sql_guard.limited_select("bigquery", query, int(sample_rows))
        )
        cdf = (
            None
            if config.get("_no_count")
            else _run_user_select(client, sql_guard.counted_select("bigquery", query))
        )
        return SchemaDescription(
            columns=columns_from_dataframe(qdf),
            row_count=int(cdf.iloc[0, 0]) if cdf is not None and len(cdf) else None,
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
        # Query and table mode alike: dry-run SELECT check, bytes-billed cap
        # and the ``sql_query_max_rows`` row cap (DC-8).
        cap = sql_guard.max_rows()
        plan_cap = config.get("_row_cap")  # the plan's import cap (connectors.limits)
        if isinstance(plan_cap, int) and plan_cap > 0:
            cap = min(cap, plan_cap)
        wrapped = sql_guard.limited_select("bigquery", _resolve_query(config), cap + 1)
        df = _run_user_select(client, wrapped, cap)
        sql_guard.check_row_cap(len(df), cap)
        return df
