"""Point-in-time joins pushed down to the warehouse.

When the label table and the feature views' sources are tables (or queries) of the same
warehouse connection, the join runs there: one SQL statement per training set, built here
for each dialect, instead of reading every table into the server. The statement is a nest of
derived tables only (no CTE, so SQL Server accepts it under the data-source guard):

    layer 0   labels + a row id      ROW_NUMBER() OVER (ORDER BY <label keys>)
    layer i   LEFT JOIN view i on the keys and ``feature time <= label time`` (and ``>= label time
              - lookback`` when the view has one), then keep the newest feature row per label row
              (ROW_NUMBER() OVER (PARTITION BY row id ORDER BY feature time DESC) = 1)

It is run through the same read-only, time-bounded, row-capped path as every data-source
query (``sql_guard``: the text is validated as one SELECT and refused otherwise), with the
label source's connection. A view without a timestamp column is a static table: a plain
left join on the keys with one row kept.

The result equals the local join (:mod:`.offline`) when key and time columns have the same
types on both sides; a key the database would not compare equal (text vs number) matches
nothing here, where the local join canonicalises ``7``, ``7.0`` and ``"7"``.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any

from pycaret_server.featstore.offline import ViewInput, output_names

_log = logging.getLogger(__name__)

#: ``DataSource.kind`` -> SQL dialect of the data-source guard.
DIALECT_OF = {
    "postgres": "postgres",
    "redshift": "redshift",
    "mysql": "mysql",
    "sqlserver": "sqlserver",
    "oracle": "oracle",
    "snowflake": "snowflake",
    "bigquery": "bigquery",
}
#: Config keys that say which server / account a source reads from.
_ENDPOINT_KEYS = (
    "connection_id",
    "host",
    "port",
    "database",
    "account",
    "warehouse",
    "role",
    "project_id",
    "server",
    "service_name",
    "dsn",
    "user",
    "username",
)
MAX_VIEWS = 8


class NotPushable(Exception):
    """The join cannot run in the warehouse; ``code`` says why (stable, for the UI)."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass
class SourceSpec:
    """A data source as the planner sees it."""

    kind: str
    config: dict[str, Any]
    select: str = ""  # the SELECT that reads it (filled by :func:`source_select`)


@dataclass
class PitSql:
    sql: str
    dialect: str
    #: ``{view_id: {feature: output column}}``
    names: dict[str, dict[str, str]] = field(default_factory=dict)
    #: ``{view_id: match flag column}``
    match_columns: dict[str, str] = field(default_factory=dict)
    row_id: str = "_pit_rid"
    #: Result columns to drop (the planner's own).
    helper_columns: list[str] = field(default_factory=list)


# ------------------------------------------------------------------ quoting


def quote(dialect: str, name: str) -> str:
    """``name`` as a quoted identifier of ``dialect`` (refuses characters that cannot be quoted)."""
    name = str(name)
    if not name or len(name) > 200 or any(ord(c) < 32 or ord(c) == 127 for c in name):
        raise NotPushable("warehouse_name_invalid", f"{name[:40]!r} cannot be used as a column name in SQL")
    if dialect in ("mysql", "bigquery"):
        if "`" in name:
            raise NotPushable("warehouse_name_invalid", f"{name[:40]!r} cannot be used as a column name in SQL")
        return f"`{name}`"
    if dialect == "sqlserver":
        if "]" in name or "[" in name:
            raise NotPushable("warehouse_name_invalid", f"{name[:40]!r} cannot be used as a column name in SQL")
        return f"[{name}]"
    if '"' in name:
        raise NotPushable("warehouse_name_invalid", f"{name[:40]!r} cannot be used as a column name in SQL")
    return f'"{name}"'


def now_sql(dialect: str) -> str:
    return {
        "bigquery": "CURRENT_TIMESTAMP()",
        "snowflake": "CURRENT_TIMESTAMP()",
        "sqlserver": "SYSUTCDATETIME()",
        "oracle": "SYSTIMESTAMP",
    }.get(dialect, "CURRENT_TIMESTAMP")


def minus_seconds(dialect: str, expr: str, seconds: int) -> str:
    """``expr`` minus ``seconds`` as a timestamp expression."""
    s = int(seconds)
    if dialect == "mysql":
        return f"DATE_SUB({expr}, INTERVAL {s} SECOND)"
    if dialect == "bigquery":
        return f"TIMESTAMP_SUB({expr}, INTERVAL {s} SECOND)"
    if dialect in ("snowflake", "redshift", "sqlserver"):
        return f"DATEADD(second, -{s}, {expr})"
    if dialect == "oracle":
        return f"({expr} - NUMTODSINTERVAL({s}, 'SECOND'))"
    return f"({expr} - INTERVAL '{s} seconds')"


# ----------------------------------------------------------------- the sources


def source_select(kind: str, config: dict[str, Any]) -> str:
    """The validated SELECT that reads a data source of ``kind`` (its query, or its table)."""
    try:
        if kind in ("postgres", "redshift"):
            from pycaret_server.datasources.postgres_driver import _resolve_query
        elif kind == "mysql":
            from pycaret_server.datasources.mysql_driver import _resolve_query
        elif kind == "sqlserver":
            from pycaret_server.datasources.mssql_driver import _resolve_query
        elif kind == "oracle":
            from pycaret_server.datasources.oracle_driver import _resolve_query
        elif kind == "snowflake":
            from pycaret_server.datasources.snowflake_driver import _resolve_query
        elif kind == "bigquery":
            from pycaret_server.datasources.bigquery_driver import _resolve_query
        else:
            raise NotPushable("warehouse_kind_unsupported", f"{kind} is not a SQL warehouse")
    except ImportError as exc:
        raise NotPushable("warehouse_kind_unsupported", f"the {kind} driver is not installed") from exc
    from pycaret_server.datasources.base import DatasourceDriverError

    try:
        return _resolve_query(config)
    except DatasourceDriverError as exc:
        raise NotPushable("warehouse_source_invalid", str(exc)[:200]) from exc


def same_endpoint(a: SourceSpec, b: SourceSpec) -> bool:
    """Both sources read from the same server / account (the same stored connection, or the
    same address)."""
    if a.kind != b.kind:
        return False
    ca, cb = a.config.get("connection_id"), b.config.get("connection_id")
    if ca or cb:
        return ca == cb
    anchors = ("host", "account", "project_id", "server", "dsn")
    if not any(a.config.get(k) or b.config.get(k) for k in anchors):
        return False
    return all(a.config.get(k) == b.config.get(k) for k in _ENDPOINT_KEYS)


# ------------------------------------------------------------------- the plan


def build_sql(
    *,
    dialect: str,
    label: SourceSpec,
    label_columns: list[str],
    key_map: dict[str, str],
    label_time_column: str | None,
    views: list[tuple[ViewInput, SourceSpec]],
) -> PitSql:
    """The statement joining ``label`` with every view as of each label row's time."""
    if not views or len(views) > MAX_VIEWS:
        raise NotPushable("warehouse_too_many_views", f"at most {MAX_VIEWS} feature views are joined in the warehouse")
    q = lambda n: quote(dialect, n)  # noqa: E731
    rid, helpers = "_pit_rid", ["_pit_rid"]
    first_keys = [key_map.get(k, k) for k in views[0][0].entity_keys]
    order = ", ".join(f"l.{q(k)}" for k in first_keys)
    sql = f"SELECT l.*, ROW_NUMBER() OVER (ORDER BY {order}) AS {q(rid)} FROM ({label.select}) l"
    names = output_names(label_columns, [v for v, _s in views])
    match_cols: dict[str, str] = {}
    t_expr_base = f"p.{q(label_time_column)}" if label_time_column else now_sql(dialect)
    for i, (view, src) in enumerate(views, start=1):
        out = names[view.view_id]
        match = f"_pit_m{i}"
        rn = f"_pit_rn{i}"
        helpers += [match, rn]
        match_cols[view.view_id] = match
        on = [f"p.{q(key_map.get(k, k))} = f.{q(k)}" for k in view.entity_keys]
        if view.timestamp_column:
            ts = f"f.{q(view.timestamp_column)}"
            on.append(f"{ts} <= {t_expr_base}")
            if view.ttl_seconds:
                on.append(f"{ts} >= {minus_seconds(dialect, t_expr_base, view.ttl_seconds)}")
            order_f = f"{ts} DESC"
        else:
            order_f = f"f.{q(view.entity_keys[0])}"
        cols = ", ".join(f"f.{q(f)} AS {q(out[f])}" for f in view.features)
        first_key = f"f.{q(view.entity_keys[0])}"
        sql = (
            f"SELECT * FROM (SELECT p.*, {cols}, "
            f"CASE WHEN {first_key} IS NULL THEN 0 ELSE 1 END AS {q(match)}, "
            f"ROW_NUMBER() OVER (PARTITION BY p.{q(rid)} ORDER BY {order_f}) AS {q(rn)} "
            f"FROM ({sql}) p LEFT JOIN ({src.select}) f ON {' AND '.join(on)}) x{i} "
            f"WHERE x{i}.{q(rn)} = 1"
        )
    return PitSql(sql=sql, dialect=dialect, names=names, match_columns=match_cols, row_id=rid, helper_columns=helpers)


def specs_of(db: Any, label_ds: Any, view_pairs: list[tuple[Any, Any]]) -> tuple[SourceSpec, list[SourceSpec]]:
    """Resolve the connections of the label source and each view's source (``NotPushable`` when any
    is not a SQL warehouse or they are not on one connection)."""
    from pycaret_server.api.connections import resolve_datasource_read

    def spec(ds: Any) -> SourceSpec:
        if ds is None or ds.kind not in DIALECT_OF:
            raise NotPushable("warehouse_kind_unsupported", "the data is not in a SQL warehouse")
        cfg, _secret = resolve_datasource_read(db, ds)
        s = SourceSpec(kind=ds.kind, config=cfg)
        s.select = source_select(ds.kind, cfg)
        return s

    label = spec(label_ds)
    out = []
    for _view, ds in view_pairs:
        s = spec(ds)
        if not same_endpoint(label, s):
            raise NotPushable("warehouse_different_connections", "the label table and the feature source use different connections")
        out.append(s)
    return label, out


def label_columns_of(db: Any, label_ds: Any) -> list[str]:
    """Column names of the label source, read from the warehouse's own schema (no rows pulled)."""
    from pycaret_server.api.connections import resolve_datasource_read
    from pycaret_server.datasources import get_driver

    cfg, secret = resolve_datasource_read(db, label_ds)
    try:
        desc = get_driver(label_ds.kind).introspect(config=cfg, secret_value=secret, sample_rows=1)
    except Exception as exc:  # noqa: BLE001
        _log.warning("could not read the schema of %s for a pushdown join", label_ds.id, exc_info=True)
        raise NotPushable("warehouse_schema_unreadable", "the label table's columns could not be read") from exc
    cols = [str(c["name"]) for c in desc.columns]
    if not cols:
        raise NotPushable("warehouse_schema_unreadable", "the label table's columns could not be read")
    return cols


def run(db: Any, label_ds: Any, plan: PitSql) -> Any:
    """Run ``plan`` with the label source's connection (guarded, read-only, row-capped) as a DataFrame."""
    from pycaret_server.api.data_sources import read_source_frame
    from pycaret_server.datasources.sql_guard import MAX_QUERY_CHARS
    from pycaret_server.db import DataSource

    if len(plan.sql) > MAX_QUERY_CHARS:
        raise NotPushable("warehouse_query_too_long", "the join would be too long for one warehouse query")
    cfg = {k: v for k, v in (label_ds.config or {}).items() if k not in ("table", "query")}
    cfg["query"] = plan.sql
    transient = DataSource(
        id=label_ds.id,
        workspace_id=label_ds.workspace_id,
        name=label_ds.name,
        kind=label_ds.kind,
        config=cfg,
        created_by=label_ds.created_by,
    )
    return read_source_frame(db, transient)
