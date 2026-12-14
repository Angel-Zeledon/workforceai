"""Turn a model's SQL into something an engine can run.

Two targets:

* **local** (DuckDB, or SQLite without it): every dataset and stored model output the SQL reads
  is loaded as a DataFrame and registered under a generated name; a ``view`` model is inlined as a
  subquery.
* **source** (pushed down): the whole query runs on one connection. ``[[table:...]]``, datasets of
  that connection and models that live there become tables or subqueries; nothing is copied.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server import data_refresh as dr
from pycaret_server.db import Connection, DataSource
from pycaret_server.datasources.sql_guard import SQL_DIALECTS
from pycaret_server.transforms import refs
from pycaret_server.transforms.errors import TransformError
from pycaret_server.transforms.models import TransformModel

_QUOTES = {
    "mysql": ("`", "`"),
    "bigquery": ("`", "`"),
    "databricks": ("`", "`"),
    "spark": ("`", "`"),
    "sqlserver": ("[", "]"),
}


def quote_ident(dialect: str, name: str) -> str:
    left, right = _QUOTES.get(dialect, ('"', '"'))
    if left in name or right in name or "\x00" in name:
        raise TransformError("transform_ref_invalid", "a name has a quote in it", ref=name[:60])
    return f"{left}{name}{right}"


def quote_table(dialect: str, dotted: str) -> str:
    return ".".join(quote_ident(dialect, p) for p in dotted.split("."))


@dataclass
class Compiled:
    sql: str
    engine: str  # "local" | "source"
    frames: dict[str, pd.DataFrame] = field(default_factory=dict)
    inputs: list[DataSource] = field(default_factory=list)
    connection: Connection | None = None
    dialect: str | None = None


class Context:
    """What a compilation needs: the workspace's models and a way to find datasets / connections."""

    def __init__(
        self,
        db: Session,
        workspace_id: str,
        models: dict[str, TransformModel],
        variables: dict[str, Any] | None = None,
        *,
        max_input_rows: int,
    ) -> None:
        self.db = db
        self.workspace_id = workspace_id
        self.models = models
        self.vars = variables or {}
        self.max_input_rows = max_input_rows
        self._sources: dict[str, DataSource] = {}

    def data(self, target: str) -> DataSource:
        if target in self._sources:
            return self._sources[target]
        rows = list(self.db.scalars(select(DataSource).where(DataSource.workspace_id == self.workspace_id)))
        hit = next((d for d in rows if d.id == target), None) or next((d for d in rows if d.name == target), None)
        if hit is None:
            hit = next((d for d in rows if d.name.lower() == target.lower()), None)
        if hit is None:
            raise TransformError("transform_data_not_found", "a dataset named in the SQL does not exist", name=target[:80])
        self._sources[target] = hit
        return hit

    def connection(self, name: str) -> Connection:
        rows = list(self.db.scalars(select(Connection).where(Connection.workspace_id == self.workspace_id)))
        hit = next((c for c in rows if c.id == name or c.name == name), None) or next(
            (c for c in rows if c.name.lower() == name.lower()), None
        )
        if hit is None:
            raise TransformError("transform_connection_not_found", "a connection named in the SQL does not exist", name=name[:80])
        return hit


def pick_engine(ctx: Context, model: TransformModel) -> str:
    """``local`` or ``source`` for a model (an upstream view follows the model that reads it)."""
    deps = refs.dependencies(model.sql)
    if model.engine == "source":
        return "source"
    if model.engine == "duckdb":
        if deps["tables"]:
            raise TransformError(
                "transform_table_needs_source", "[[table:...]] reads a connection: use the source engine", model=model.name
            )
        return "local"
    if deps["tables"]:
        return "source"
    # auto: push down when every dataset it reads lives on one SQL connection and no model output is local
    if deps["data"] and not deps["models"]:
        conns = set()
        for d in deps["data"]:
            ds = ctx.data(d)
            cid = (ds.config or {}).get("connection_id")
            if ds.kind not in SQL_DIALECTS or not cid:
                return "local"
            conns.add(cid)
        if len(conns) == 1:
            return "source"
    return "local"


# ------------------------------------------------------------------ local


def compile_local(ctx: Context, model: TransformModel) -> Compiled:
    out = Compiled(sql="", engine="local")
    names: dict[tuple[str, str], str] = {}
    out.sql = _local(ctx, model, out, names, [])
    return out


def _frame_of(ctx: Context, ds: DataSource) -> pd.DataFrame:
    from pycaret_server.api.data_sources import read_source_frame

    try:
        frame = read_source_frame(ctx.db, ds)
    except TransformError:
        raise
    except Exception as exc:  # noqa: BLE001 - coded ApiError or a driver failure
        raise TransformError(
            "transform_input_unreadable",
            "a dataset the SQL reads could not be loaded",
            retryable=True,
            name=ds.name[:80],
            reason=str(getattr(exc, "code", "") or type(exc).__name__)[:60],
        ) from exc
    if len(frame) > ctx.max_input_rows:
        raise TransformError(
            "transform_input_too_large",
            "a dataset the SQL reads has more rows than allowed here",
            name=ds.name[:80],
            limit=ctx.max_input_rows,
        )
    return frame


def _local(ctx: Context, model: TransformModel, out: Compiled, names: dict[tuple[str, str], str], stack: list[str]) -> str:
    if model.name in stack:
        raise refs.RefError("transform_cycle", "the models read each other in a circle", models=", ".join([*stack, model.name]))
    stack = [*stack, model.name]
    refs.check_syntax(model.sql)
    mapping: dict[tuple[str, str], str] = {}
    for r in refs.parse_refs(model.sql):
        key = (r.kind, r.target)
        if r.kind == "var" or key in mapping:
            continue
        if r.kind == "table":
            raise TransformError(
                "transform_table_needs_source", "[[table:...]] reads a connection: use the source engine", model=model.name
            )
        if r.kind == "data":
            ds = ctx.data(r.target)
            mapping[key] = _register(ctx, out, names, ("data", ds.id), ds, ds.id)
        elif r.kind == "model":
            up = ctx.models.get(r.target)
            if up is None:
                raise TransformError("transform_model_not_found", "a model named in the SQL does not exist", name=r.target)
            if up.materialize == "view":
                mapping[key] = "(" + _local(ctx, up, out, names, stack) + ")"
            else:
                ds = ctx.db.get(DataSource, up.data_source_id) if up.data_source_id else None
                if ds is None or dr.active_snapshot(ctx.db, ds) is None:
                    raise TransformError(
                        "transform_upstream_not_built", "a model this one reads has not been built yet", name=up.name
                    )
                mapping[key] = _register(ctx, out, names, ("data", ds.id), ds, ds.id)
    return refs.substitute(model.sql, mapping, ctx.vars)


def _register(ctx: Context, out: Compiled, names: dict[tuple[str, str], str], key: tuple[str, str], ds: DataSource, _id: str) -> str:
    if key in names:
        return names[key]
    ident = f"i_{len(out.frames)}"
    out.frames[ident] = _frame_of(ctx, ds)
    if ds not in out.inputs:
        out.inputs.append(ds)
    names[key] = f'"{ident}"'
    return names[key]


# ------------------------------------------------------------------ pushed down


def compile_source(ctx: Context, model: TransformModel) -> Compiled:
    conn = _connection_of(ctx, model)
    if conn.kind not in SQL_DIALECTS:
        raise TransformError("transform_not_pushdown", "this connection cannot run SQL", kind=conn.kind)
    out = Compiled(sql="", engine="source", connection=conn, dialect=conn.kind)
    out.sql = _source(ctx, model, out, [])
    return out


def _connection_of(ctx: Context, model: TransformModel) -> Connection:
    if model.connection_id:
        return ctx.connection(model.connection_id)
    deps = refs.dependencies(model.sql)
    for t in deps["tables"]:
        return ctx.connection(refs.split_table(t)[0])
    for d in deps["data"]:
        cid = (ctx.data(d).config or {}).get("connection_id")
        if cid:
            return ctx.connection(cid)
    for m in deps["models"]:
        up = ctx.models.get(m)
        if up is not None and (up.connection_id or up.engine == "source"):
            return _connection_of(ctx, up)
    raise TransformError("transform_connection_missing", "the model does not say which connection to run on", model=model.name)


def _source(ctx: Context, model: TransformModel, out: Compiled, stack: list[str]) -> str:
    conn, dialect = out.connection, out.dialect
    assert conn is not None and dialect is not None  # noqa: S101
    if model.name in stack:
        raise refs.RefError("transform_cycle", "the models read each other in a circle", models=", ".join([*stack, model.name]))
    stack = [*stack, model.name]
    refs.check_syntax(model.sql)
    mapping: dict[tuple[str, str], str] = {}
    for r in refs.parse_refs(model.sql):
        key = (r.kind, r.target)
        if r.kind == "var" or key in mapping:
            continue
        if r.kind == "table":
            cname, table = refs.split_table(r.target)
            if ctx.connection(cname).id != conn.id:
                raise TransformError("transform_not_pushdown", "a pushed-down model reads one connection only", name=cname[:60])
            mapping[key] = quote_table(dialect, table)
        elif r.kind == "data":
            ds = ctx.data(r.target)
            cfg = ds.config or {}
            if cfg.get("connection_id") != conn.id or ds.kind != conn.kind:
                raise TransformError("transform_not_pushdown", "a pushed-down model reads one connection only", name=ds.name[:60])
            if cfg.get("query"):
                mapping[key] = "(" + str(cfg["query"]).strip() + ")"
            elif cfg.get("table"):
                dotted = f"{cfg['schema']}.{cfg['table']}" if cfg.get("schema") else str(cfg["table"])
                mapping[key] = quote_table(dialect, dotted)
            else:
                raise TransformError("transform_not_pushdown", "the dataset has no table or query", name=ds.name[:60])
            if ds not in out.inputs:
                out.inputs.append(ds)
        else:
            up = ctx.models.get(r.target)
            if up is None:
                raise TransformError("transform_model_not_found", "a model named in the SQL does not exist", name=r.target)
            wt = up.write_to or {}
            if wt.get("connection_id") == conn.id and wt.get("table") and up.data_source_id:
                mapping[key] = quote_table(dialect, str(wt["table"]))
            elif up.engine == "source" or up.connection_id or up.materialize == "view":
                if _connection_of(ctx, up).id != conn.id:
                    raise TransformError("transform_not_pushdown", "a pushed-down model reads one connection only", name=up.name)
                mapping[key] = "(" + _source(ctx, up, out, stack) + ")"
            else:
                raise TransformError(
                    "transform_not_pushdown", "a model that runs locally cannot be read from the source", name=up.name
                )
    quote = _QUOTES.get(dialect, ('"', '"'))[0]
    as_kw = " " if dialect == "oracle" else " AS "
    return refs.substitute(model.sql, mapping, ctx.vars, quote=quote, as_kw=as_kw)


def incremental_filter(sql: str, column: str, value: Any, dialect: str) -> str:
    """Keep only rows above the stored maximum (``value``) of ``column``."""
    import re

    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,63}", column or ""):
        raise TransformError("transform_incremental_invalid", "the incremental column is not a plain name", column=str(column)[:60])
    return f"SELECT * FROM ({sql}) AS _inc WHERE {quote_ident(dialect, column)} > {refs.sql_literal(value)}"
