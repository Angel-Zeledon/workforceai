"""Stream a data source into Arrow tables, and push filters / aggregations down.

Database sources run the *same* validated, read-only, time-bounded query the
snapshot path runs (``sql_guard``), but read it ``chunk_rows`` rows at a time
through a server-side cursor (Postgres / Redshift named cursor, MySQL
unbuffered cursor; Oracle and SQL Server cursors stream natively), Snowflake
Arrow batches or BigQuery result pages. Nothing above one chunk is held.

Push-down: :func:`build_pushdown_sql` wraps the source's own query as a derived
table and adds the projection, ``WHERE`` and ``GROUP BY`` the request asked
for, so the database does the filtering and aggregation. Column names are
checked against the source's columns and quoted per dialect, values become
literals that the read-only lexer accepts, and the result is validated again.
"""

from __future__ import annotations

import importlib
import logging
import math
import uuid
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Any

from pycaret_server.scale.errors import ScaleError

_log = logging.getLogger("pycaret.scale")

#: Driver kinds read through the generic DBAPI streaming path.
DBAPI_KINDS = {
    "postgres": ("postgres_driver", "postgres"),
    "redshift": ("postgres_driver", "redshift"),
    "mysql": ("mysql_driver", "mysql"),
    "sqlserver": ("mssql_driver", "sqlserver"),
    "oracle": ("oracle_driver", "oracle"),
}
#: Kinds whose database can run a pushed-down query.
PUSHDOWN_KINDS = frozenset({*DBAPI_KINDS, "snowflake", "bigquery", "spark"})
FILTER_OPS = ("eq", "ne", "gt", "gte", "lt", "lte", "in", "not_in", "is_null", "not_null")
AGG_FNS = ("count", "sum", "avg", "min", "max")
MAX_FILTERS = 20
MAX_IN_VALUES = 200
MAX_COLUMNS = 500


def _settings() -> Any:
    from pycaret_server.config import get_settings

    return get_settings()


# ------------------------------------------------------------------ push-down


@dataclass
class Pushdown:
    """A validated projection / filter / aggregation request."""

    columns: list[str] = field(default_factory=list)
    filters: list[dict[str, Any]] = field(default_factory=list)
    group_by: list[str] = field(default_factory=list)
    aggregations: list[dict[str, Any]] = field(default_factory=list)

    @property
    def empty(self) -> bool:
        return not (self.columns or self.filters or self.group_by or self.aggregations)

    def as_dict(self) -> dict[str, Any]:
        return {
            "columns": self.columns,
            "filters": self.filters,
            "group_by": self.group_by,
            "aggregations": self.aggregations,
        }


def _bad(reason: str) -> ScaleError:
    return ScaleError(
        "scale_pushdown_invalid",
        f"The filter or aggregation is not valid: {reason}.",
        reason=reason,
    )


def _name(v: Any, known: set[str] | None) -> str:
    if not isinstance(v, str) or not v or len(v) > 128:
        raise _bad("a column name must be text of 1 to 128 characters")
    if any(ord(c) < 32 or ord(c) == 127 for c in v):
        raise _bad("a column name has a control character")
    if known is not None and v not in known:
        raise ScaleError(
            "scale_column_not_found",
            f"The column {v!r} (filter) is not in this dataset.",
            column=v,
            what="filter",
        )
    return v


def _scalar(v: Any) -> Any:
    if v is None or isinstance(v, bool):
        return v
    if isinstance(v, (int, float)):
        if isinstance(v, float) and not math.isfinite(v):
            raise _bad("a number must be finite")
        return v
    if isinstance(v, str):
        if len(v) > 500:
            raise _bad("a value is longer than 500 characters")
        return v
    raise _bad("a value must be text, a number or true/false")


def parse_pushdown(raw: dict[str, Any] | None, known_columns: list[str] | None) -> Pushdown:
    """Validate a push-down request against the source's columns."""
    raw = raw or {}
    known = set(known_columns) if known_columns else None
    cols = raw.get("columns") or []
    if not isinstance(cols, list) or len(cols) > MAX_COLUMNS:
        raise _bad(f"columns must be a list of at most {MAX_COLUMNS}")
    filters_raw = raw.get("filters") or []
    if not isinstance(filters_raw, list) or len(filters_raw) > MAX_FILTERS:
        raise _bad(f"filters must be a list of at most {MAX_FILTERS}")
    filters = []
    for f in filters_raw:
        if not isinstance(f, dict):
            raise _bad("each filter is an object")
        op = f.get("op")
        if op not in FILTER_OPS:
            raise _bad(f"op must be one of {', '.join(FILTER_OPS)}")
        item: dict[str, Any] = {"column": _name(f.get("column"), known), "op": op}
        if op in ("in", "not_in"):
            vals = f.get("value")
            if not isinstance(vals, list) or not 1 <= len(vals) <= MAX_IN_VALUES:
                raise _bad(f"'in' needs a list of 1 to {MAX_IN_VALUES} values")
            item["value"] = [_scalar(v) for v in vals]
        elif op not in ("is_null", "not_null"):
            if f.get("value") is None:
                raise _bad("a filter needs a value")
            item["value"] = _scalar(f.get("value"))
        filters.append(item)
    group_by = [_name(c, known) for c in (raw.get("group_by") or [])][:20]
    aggs = []
    for a in raw.get("aggregations") or []:
        if not isinstance(a, dict):
            raise _bad("each aggregation is an object")
        fn = a.get("fn")
        if fn not in AGG_FNS:
            raise _bad(f"fn must be one of {', '.join(AGG_FNS)}")
        col = a.get("column") or "*"
        if col != "*":
            col = _name(col, known)
        elif fn != "count":
            raise _bad("only count can count rows without a column")
        alias = a.get("as") or (f"{fn}_{col}" if col != "*" else "count")
        aggs.append({"fn": fn, "column": col, "as": _name(alias, None)})
    if len(aggs) > 50:
        raise _bad("at most 50 aggregations")
    if group_by and not aggs:
        raise _bad("a group by needs at least one aggregation")
    return Pushdown(
        columns=[_name(c, known) for c in cols],
        filters=filters,
        group_by=group_by,
        aggregations=aggs,
    )


def quote_ident(dialect: str, name: str) -> str:
    """``name`` quoted for ``dialect``; refuses a name holding that dialect's quote."""
    if dialect in ("mysql", "bigquery", "spark"):
        if "`" in name:
            raise _bad("a column name with a backtick cannot be used here")
        return f"`{name}`"
    if dialect == "sqlserver":
        if any(c in name for c in "[]'\"`"):
            raise _bad("a column name with brackets or quotes cannot be used here")
        return f"[{name}]"
    if '"' in name:
        raise _bad("a column name with a double quote cannot be used here")
    return f'"{name}"'


def literal(dialect: str, v: Any) -> str:
    """A SQL literal the read-only lexer accepts for ``dialect``."""
    if isinstance(v, bool):
        if dialect in ("sqlserver", "oracle"):
            return "1" if v else "0"
        return "TRUE" if v else "FALSE"
    if isinstance(v, int):
        return str(int(v))
    if isinstance(v, float):
        return repr(float(v))
    text = str(v)
    if "\\" in text or any(ord(c) < 32 or ord(c) == 127 for c in text):
        raise ScaleError(
            "scale_pushdown_value_unsupported",
            "A filter value with a backslash or a control character cannot be sent to the "
            "database.",
        )
    if "'" in text and dialect in ("bigquery", "spark"):
        raise ScaleError(
            "scale_pushdown_quote_unsupported",
            "A filter value with a single quote cannot be sent to this database.",
        )
    return "'" + text.replace("'", "''") + "'"


_OPS = {"eq": "=", "ne": "<>", "gt": ">", "gte": ">=", "lt": "<", "lte": "<="}


def build_pushdown_sql(dialect: str, base_query: str, spec: Pushdown) -> str:
    """``base_query`` as a derived table with the projection / filters / group by of ``spec``."""
    q = lambda n: quote_ident(dialect, n)  # noqa: E731
    alias = "_pc_src" if dialect == "oracle" else "AS _pc_src"
    if spec.aggregations:
        parts = [q(c) for c in spec.group_by]
        for a in spec.aggregations:
            inner = "*" if a["column"] == "*" else q(a["column"])
            parts.append(f"{a['fn'].upper()}({inner}) AS {q(a['as'])}")
        select = ", ".join(parts)
    elif spec.columns:
        select = ", ".join(q(c) for c in spec.columns)
    else:
        select = "*"
    where = []
    for f in spec.filters:
        col, op = q(f["column"]), f["op"]
        if op == "is_null":
            where.append(f"{col} IS NULL")
        elif op == "not_null":
            where.append(f"{col} IS NOT NULL")
        elif op in ("in", "not_in"):
            vals = ", ".join(literal(dialect, v) for v in f["value"])
            where.append(f"{col} {'NOT IN' if op == 'not_in' else 'IN'} ({vals})")
        else:
            where.append(f"{col} {_OPS[op]} {literal(dialect, f['value'])}")
    sql = f"SELECT {select} FROM ({base_query}) {alias}"
    if where:
        sql += " WHERE " + " AND ".join(where)
    if spec.group_by:
        sql += " GROUP BY " + ", ".join(q(c) for c in spec.group_by)
    if dialect == "duckdb":
        return sql
    from pycaret_server.datasources.sql_guard import validate_readonly_query

    return validate_readonly_query(sql, dialect=dialect)


def supports_pushdown(kind: str) -> bool:
    return kind in PUSHDOWN_KINDS


def base_query(kind: str, config: dict[str, Any]) -> str:
    """The SELECT the source's driver runs (validated user query or ``SELECT * FROM table``)."""
    if kind in DBAPI_KINDS:
        module = importlib.import_module(f"pycaret_server.datasources.{DBAPI_KINDS[kind][0]}")
        return module._resolve_query(config)  # noqa: SLF001
    if kind == "snowflake":
        from pycaret_server.datasources import snowflake_driver

        return snowflake_driver._resolve_query(config)  # noqa: SLF001
    if kind == "bigquery":
        from pycaret_server.datasources import bigquery_driver

        return bigquery_driver._resolve_query(config)  # noqa: SLF001
    if kind == "spark":
        from pycaret_server.scale import spark

        return spark.resolve_query(config)
    raise ScaleError(
        "scale_pushdown_unsupported",
        "This kind of data source cannot run filters or aggregations in the database.",
        kind=kind,
    )


def dialect_of(kind: str) -> str:
    if kind in DBAPI_KINDS:
        return DBAPI_KINDS[kind][1]
    return kind


# ------------------------------------------------------------------ streaming


def _dbapi_url(kind: str, driver: Any, config: dict[str, Any], secret: str | None) -> Any:
    url_of = getattr(driver, "_url", None)
    if callable(url_of):
        return url_of(config, secret)
    module = importlib.import_module(f"pycaret_server.datasources.{DBAPI_KINDS[kind][0]}")
    return module._build_url(config, secret)  # noqa: SLF001


def _streaming_cursor(raw: Any, dialect: str) -> Any:
    """A cursor that fetches rows on demand instead of buffering the result."""
    if dialect in ("postgres", "redshift"):
        return raw.cursor(name=f"pc_scale_{uuid.uuid4().hex[:12]}")
    if dialect == "mysql":
        import pymysql.cursors

        return raw.cursor(pymysql.cursors.SSCursor)
    cur = raw.cursor()
    if dialect == "oracle":
        cur.arraysize = 5000
    return cur


def stream_dbapi(
    url: Any, dialect: str, query: str, *, chunk_rows: int, timeout_s: int
) -> Iterator[tuple[list[str], list[tuple]]]:
    """``(columns, rows)`` chunks of a validated query, under the read-only guards."""
    from pycaret_server.datasources import sql_guard

    eng = sql_guard.guarded_engine(url, dialect)
    with eng.connect() as conn:
        raw = conn.connection
        sql_guard.prepare_raw_connection(getattr(raw, "driver_connection", raw), dialect)
        guard = raw.cursor()
        try:
            for stmt in sql_guard.session_guard_statements(dialect, timeout_s):
                guard.execute(stmt)
        finally:
            guard.close()
        cur = _streaming_cursor(raw, dialect)
        try:
            if dialect in ("postgres", "redshift"):
                cur.execute(query)  # a named cursor: DECLARE ... CURSOR FOR <one SELECT>
            else:
                sql_guard.execute_single_statement(cur, dialect, query)
            columns = [str(d[0]) for d in (cur.description or [])]
            while True:
                rows = cur.fetchmany(int(chunk_rows))
                if not rows:
                    break
                yield columns, [tuple(r) for r in rows]
        finally:
            try:
                cur.close()
            finally:
                raw.rollback()


def _limited(dialect: str, query: str, max_rows: int | None) -> str:
    if max_rows is None:
        return query
    from pycaret_server.datasources import sql_guard

    return sql_guard.limited_select(dialect, query, int(max_rows))


def iter_source_tables(
    kind: str,
    driver: Any,
    config: dict[str, Any],
    secret: str | None,
    *,
    chunk_rows: int | None = None,
    pushdown: Pushdown | None = None,
    max_rows: int | None = None,
) -> Iterator[Any]:
    """Arrow tables of a data source, ``chunk_rows`` at a time.

    ``max_rows`` bounds the read in the database (``LIMIT``) where it can, so a
    capped extraction never asks for more than it may keep.
    """
    from pycaret_server.scale.store import table_from_rows

    s = _settings()
    chunk = int(chunk_rows or s.scale_extract_chunk_rows)
    timeout = int(s.scale_extract_timeout_seconds)
    pd_spec = pushdown if pushdown is not None and not pushdown.empty else None
    if pd_spec is not None and not supports_pushdown(kind):
        raise ScaleError(
            "scale_pushdown_unsupported",
            "This kind of data source cannot run filters or aggregations in the database.",
            kind=kind,
        )
    if kind in DBAPI_KINDS:
        dialect = DBAPI_KINDS[kind][1]
        query = base_query(kind, config)
        if pd_spec is not None:
            query = build_pushdown_sql(dialect, query, pd_spec)
        url = _dbapi_url(kind, driver, config, secret)
        for cols, rows in stream_dbapi(
            url, dialect, _limited(dialect, query, max_rows), chunk_rows=chunk, timeout_s=timeout
        ):
            yield table_from_rows(cols, rows)
        return
    if kind == "snowflake":
        yield from _snowflake_tables(config, secret, pd_spec, max_rows, timeout)
        return
    if kind == "bigquery":
        yield from _bigquery_tables(config, secret, pd_spec, max_rows, chunk, timeout)
        return
    if kind == "spark":
        from pycaret_server.scale import spark

        query = spark.resolve_query(config)
        if pd_spec is not None:
            query = build_pushdown_sql("spark", query, pd_spec)
        yield from spark.iter_tables(
            config, secret, _limited("spark", query, max_rows), chunk_rows=chunk
        )
        return
    yield from _file_or_generic_tables(kind, driver, config, secret, chunk)


def _snowflake_tables(
    config: dict[str, Any], secret: str | None, spec: Pushdown | None, max_rows: int | None,
    timeout: int,
) -> Iterator[Any]:
    import pyarrow as pa

    from pycaret_server.datasources import snowflake_driver as sf
    from pycaret_server.datasources import sql_guard

    query = sf._resolve_query(config)  # noqa: SLF001
    if spec is not None:
        query = build_pushdown_sql("snowflake", query, spec)
    conn = sf._connect(config, secret)  # noqa: SLF001
    try:
        cur = conn.cursor()
        try:
            for stmt in sql_guard.session_guard_statements("snowflake", timeout):
                cur.execute(stmt)
            cur.execute(_limited("snowflake", query, max_rows), num_statements=1, timeout=timeout)
            for frame in cur.fetch_pandas_batches():
                yield pa.Table.from_pandas(frame, preserve_index=False)
        finally:
            sf._rollback(conn)  # noqa: SLF001
            cur.close()
    finally:
        conn.close()


def _bigquery_tables(
    config: dict[str, Any], secret: str | None, spec: Pushdown | None, max_rows: int | None,
    chunk: int, timeout: int,
) -> Iterator[Any]:
    from pycaret_server.datasources import bigquery_driver as bq
    from pycaret_server.datasources import sql_guard

    client = bq._client(config, secret)  # noqa: SLF001
    query = bq._resolve_query(config)  # noqa: SLF001
    if spec is not None:
        query = build_pushdown_sql("bigquery", query, spec)
    sql = _limited("bigquery", query, max_rows)
    max_bytes = sql_guard.bigquery_max_bytes_billed()
    dry = client.query(
        sql,
        job_config=bq._job_config(  # noqa: SLF001
            dry_run=True, use_query_cache=False, maximum_bytes_billed=max_bytes
        ),
    )
    if getattr(dry, "statement_type", None) != "SELECT":
        raise sql_guard.QueryRejectedError(
            "BigQuery reads this as a non-SELECT statement. Only a single SELECT query is allowed."
        )
    job = client.query(
        sql,
        job_config=bq._job_config(  # noqa: SLF001
            maximum_bytes_billed=max_bytes, job_timeout_ms=timeout * 1000
        ),
    )
    rows = job.result(timeout=timeout, page_size=chunk)
    yield from rows.to_arrow_iterable()


def _file_or_generic_tables(
    kind: str, driver: Any, config: dict[str, Any], secret: str | None, chunk: int
) -> Iterator[Any]:
    import io

    import pyarrow as pa

    from pycaret_server.datasources.uploads import driver_workspace, open_upload

    if kind in ("csv_upload", "derived"):
        import pyarrow.csv as pacsv

        fh = open_upload(config, workspace_id=driver_workspace(config))
        try:
            reader = pacsv.open_csv(fh, read_options=pacsv.ReadOptions(block_size=16 << 20))
            for batch in reader:
                yield pa.Table.from_batches([batch])
        finally:
            fh.close()
        return
    if kind == "parquet_upload":
        import pyarrow.parquet as pq

        fh = open_upload(config, workspace_id=driver_workspace(config))
        try:
            src = fh if hasattr(fh, "seek") and fh.seekable() else io.BytesIO(fh.read())
            pf = pq.ParquetFile(src)
            for batch in pf.iter_batches(batch_size=chunk):
                yield pa.Table.from_batches([batch])
        finally:
            fh.close()
        return
    # Everything else (Excel, HTTP, store connectors) is bounded by its own caps.
    df = driver.read_full(config=config, secret_value=secret)
    for start in range(0, len(df), chunk):
        yield df.iloc[start : start + chunk]
