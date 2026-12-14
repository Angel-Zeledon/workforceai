"""Databricks SQL warehouse data source (with Unity Catalog browsing).

Uses the official ``databricks-sql-connector`` (Apache-2.0, optional extra ``databricks``).
Config: ``server_hostname`` (workspace host), ``http_path`` (``/sql/1.0/warehouses/<id>``),
``catalog`` / ``schema`` (defaults), and per source ``table`` or ``query``.

Credentials come from the linked secret: a personal access token (plain text) or a service
principal for OAuth machine-to-machine (JSON ``{"client_id": ..., "client_secret": ...}``, needs the
optional ``databricks-sdk``). The workspace host must be a Databricks domain (or allow-listed).

Databricks SQL has no read-only session the server can force, so the identity must hold read
privileges only; queries additionally go through :mod:`sql_guard` (one SELECT, no calls out).
Results are fetched in Arrow batches and stop at the row cap, so a huge table never lands in
memory. ``_connect()`` is factored out so tests can replace it with a fake connection.
"""

from __future__ import annotations

import json
import re
from typing import Any

from pycaret_server.datasources import connect_errors as ce
from pycaret_server.datasources import sql_guard
from pycaret_server.datasources.base import (
    DatasourceDriver,
    DatasourceDriverError,
    ProbedConnection,
    SchemaDescription,
)
from pycaret_server.datasources.object_errors import IntegrationError
from pycaret_server.datasources.sql_guard import resolve_user_query
from pycaret_server.datasources.type_mapping import normalise_frame

_HTTP_PATH = re.compile(r"/sql/1\.0/(?:warehouses|endpoints)/[A-Za-z0-9]{8,64}(?:\?[A-Za-z0-9=&_-]*)?")
_BATCH_ROWS = 50_000


def checked_http_path(value: Any) -> str:
    path = str(value or "").strip()
    if not _HTTP_PATH.fullmatch(path):
        raise IntegrationError(
            ce.INVALID_CONFIG,
            "The HTTP path must look like /sql/1.0/warehouses/<warehouse id> (copy it from the "
            "warehouse's Connection details).",
            detail=True,
        )
    return path


def _quote_ident(name: Any) -> str:
    text = str(name)
    if "`" in text or not text.strip() or any(ord(c) < 32 or ord(c) == 127 for c in text):
        raise sql_guard.InvalidNameError(
            f"The name {text[:80]!r} cannot be used: it is empty or has a backtick or control character."
        )
    return "`" + text + "`"


def _parts(config: dict[str, Any]) -> list[str]:
    """Checked, quoted ``catalog`` / ``schema`` / ``table`` parts of a table-mode source."""
    table = config.get("table")
    if not table:
        raise DatasourceDriverError("databricks config needs 'table' or 'query'")
    names = [str(table)]
    # "schema.table" and "catalog.schema.table" as listed by the browser.
    if "." in names[0]:
        names = names[0].split(".")
    if len(names) > 3:
        raise DatasourceDriverError("databricks table must be table, schema.table or catalog.schema.table")
    schema = config.get("schema")
    catalog = config.get("catalog")
    if len(names) == 3:
        return [_quote_ident(n) for n in names]
    if len(names) == 2:
        return ([_quote_ident(catalog)] if catalog else []) + [_quote_ident(n) for n in names]
    out = []
    if catalog:
        out.append(_quote_ident(catalog))
    if schema:
        out.append(_quote_ident(schema))
    out.append(_quote_ident(names[0]))
    return out


def _resolve_query_base(config: dict[str, Any]) -> str:
    q = resolve_user_query(config, "databricks")
    if q:
        return q
    return "SELECT * FROM " + ".".join(_parts(config))


def _resolve_query(config: dict[str, Any]) -> str:
    """The query to run; an incremental key (see ``connectors.incremental``) narrows it to new rows."""
    from pycaret_server.connectors import incremental

    return incremental.wrap_query(_resolve_query_base(config), config, "databricks", _quote_ident)


def _connect(config: dict[str, Any], secret_value: str | None) -> Any:
    """A connector connection (replaced by tests)."""
    from pycaret_server.security.egress import databricks_host

    host = databricks_host(config.get("server_hostname"))
    http_path = checked_http_path(config.get("http_path"))
    if not secret_value or not secret_value.strip():
        raise IntegrationError(ce.CREDENTIALS_MISSING)
    from databricks import sql

    kwargs: dict[str, Any] = {
        "server_hostname": host,
        "http_path": http_path,
        "_socket_timeout": sql_guard.connect_timeout_s() + sql_guard.query_timeout_s(),
    }
    for key in ("catalog", "schema"):
        if config.get(key):
            kwargs[key] = str(config[key])
    text = secret_value.strip()
    if text.startswith("{"):
        try:
            cred = json.loads(text)
            client_id, client_secret = str(cred["client_id"]), str(cred["client_secret"])
        except (ValueError, KeyError, TypeError) as exc:
            raise IntegrationError(
                ce.INVALID_CONFIG,
                "The Databricks secret must be a token, or JSON with client_id and client_secret.",
                detail=True,
            ) from exc
        from databricks.sdk.core import Config, oauth_service_principal

        sdk = Config(host=f"https://{host}", client_id=client_id, client_secret=client_secret)
        kwargs["credentials_provider"] = lambda: oauth_service_principal(sdk)
    else:
        kwargs["access_token"] = text
    return sql.connect(**kwargs)


def _to_pandas(cur: Any, cap: int) -> Any:
    """Fetch the current result in Arrow batches, stopping one row past ``cap``."""
    import pandas as pd

    fetch = getattr(cur, "fetchmany_arrow", None)
    if fetch is None:
        return pd.DataFrame(cur.fetchall(), columns=[d[0] for d in cur.description or []])
    tables = []
    total = 0
    while total <= cap:
        batch = fetch(min(_BATCH_ROWS, cap + 1 - total))
        if batch.num_rows == 0:
            break
        tables.append(batch)
        total += batch.num_rows
    if not tables:
        return pd.DataFrame(columns=[d[0] for d in cur.description or []])
    import pyarrow as pa

    return pa.concat_tables(tables).to_pandas()


def _run(conn: Any, sql: str, cap: int) -> Any:
    cur = conn.cursor()
    try:
        cur.execute(sql)
        return normalise_frame(_to_pandas(cur, cap))
    finally:
        cur.close()


def _show(conn: Any, sql: str, column: str | None = None) -> list[str]:
    cur = conn.cursor()
    try:
        cur.execute(sql)
        rows = cur.fetchall()
        names = [str(d[0]).lower() for d in (cur.description or [])]
        idx = names.index(column) if column and column in names else 0
        return [str(r[idx]) for r in rows]
    finally:
        cur.close()


class DatabricksDriver(ProbedConnection, DatasourceDriver):
    kind = "databricks"

    def check_connection(self, *, config: dict[str, Any], secret_value: str | None) -> None:
        conn = _connect(config, secret_value)
        try:
            cur = conn.cursor()
            try:
                cur.execute("SELECT 1")
                cur.fetchall()
            finally:
                cur.close()
        finally:
            conn.close()

    def list_tables(self, *, config: dict[str, Any], secret_value: str | None) -> list[str]:
        """``schema.table`` of the default catalog (all schemas, or the configured one)."""
        catalog = config.get("catalog")
        if not catalog:
            raise DatasourceDriverError("databricks config missing 'catalog'")
        cat = _quote_ident(catalog)
        conn = _connect(config, secret_value)
        try:
            schemas = (
                [str(config["schema"])]
                if config.get("schema")
                else [s for s in _show(conn, f"SHOW SCHEMAS IN {cat}", "databasename") if s != "information_schema"]
            )
            out: list[str] = []
            for sch in schemas:
                for name in _show(conn, f"SHOW TABLES IN {cat}.{_quote_ident(sch)}", "tablename"):
                    out.append(f"{sch}.{name}")
            return out
        finally:
            conn.close()

    def browse(
        self,
        *,
        config: dict[str, Any],
        secret_value: str | None,
        path: str = "",
        cursor: str | None = None,  # noqa: ARG002 - SHOW statements are not paged
        limit: int | None = None,  # noqa: ARG002
    ) -> dict[str, Any]:
        """Unity Catalog levels: ``""`` -> catalogs, ``cat`` -> schemas, ``cat.schema`` -> tables."""
        parts = [p for p in str(path or "").strip(".").split(".") if p]
        if len(parts) > 2:
            raise IntegrationError(ce.INVALID_CONFIG, "Browse a catalog or a schema.", detail=True)
        conn = _connect(config, secret_value)
        try:
            if not parts:
                names = _show(conn, "SHOW CATALOGS", "catalog")
                return _level("", names, [], None)
            if len(parts) == 1:
                names = _show(conn, f"SHOW SCHEMAS IN {_quote_ident(parts[0])}", "databasename")
                return _level(parts[0], [n for n in names if n != "information_schema"], [], "")
            names = _show(
                conn,
                f"SHOW TABLES IN {_quote_ident(parts[0])}.{_quote_ident(parts[1])}",
                "tablename",
            )
            return _level(path, [], names, parts[0])
        finally:
            conn.close()

    def introspect(
        self, *, config: dict[str, Any], secret_value: str | None, sample_rows: int = 20
    ) -> SchemaDescription:
        from pycaret_server.datasources._sql_common import (
            columns_from_dataframe,
            sample_rows_from_dataframe,
        )

        query = _resolve_query(config)
        conn = _connect(config, secret_value)
        try:
            sample = _run(conn, sql_guard.limited_select("databricks", query, int(sample_rows)), int(sample_rows))
            count = (
                None
                if config.get("_no_count")
                else _run(conn, sql_guard.counted_select("databricks", query), 1)
            )
        finally:
            conn.close()
        return SchemaDescription(
            columns=columns_from_dataframe(sample),
            row_count=int(count.iloc[0, 0]) if count is not None and len(count) else None,
            byte_count=None,
            sample_rows=sample_rows_from_dataframe(sample),
        )

    def read_full(self, *, config: dict[str, Any], secret_value: str | None) -> Any:
        cap = sql_guard.max_rows()
        query = _resolve_query(config)
        conn = _connect(config, secret_value)
        try:
            df = _run(conn, sql_guard.limited_select("databricks", query, cap + 1), cap)
        finally:
            conn.close()
        sql_guard.check_row_cap(len(df), cap)
        return df


def _level(path: str, prefixes: list[str], tables: list[str], parent: str | None) -> dict[str, Any]:
    base = f"{path}." if path and prefixes else ""
    return {
        "path": path,
        "parent": parent,
        "prefixes": [{"name": n, "path": f"{base}{n}"} for n in prefixes],
        "objects": [
            {"name": n, "path": f"{path}.{n}", "size": None, "modified": None, "format": "table"}
            for n in tables
        ],
        "next_cursor": None,
        "delta": False,
    }
