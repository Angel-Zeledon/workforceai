"""SQL editor for analysts: run read-only queries, design them visually, save them.

  POST   /workspaces/{ws}/queries/run                 one SELECT / WITH on a connection or an uploaded file
  POST   /workspaces/{ws}/queries/compile             a visual design as SQL for the source's dialect
  GET    /workspaces/{ws}/queries/schema              tables (and columns of an uploaded file) to browse
  GET    /workspaces/{ws}/queries/schema/columns      the columns of one table of a connection
  GET    /workspaces/{ws}/queries/saved               saved queries (search, paged)
  POST   /workspaces/{ws}/queries/saved               save a query (text or visual design, parameters)
  GET    /workspaces/{ws}/queries/saved/{id}          one saved query
  PATCH  /workspaces/{ws}/queries/saved/{id}          edit it (a change of content makes a new version)
  DELETE /workspaces/{ws}/queries/saved/{id}
  GET    /workspaces/{ws}/queries/saved/{id}/versions[/{n}]
  POST   /workspaces/{ws}/queries/saved/{id}/run      run it with parameter values

Connections run through the same guarded driver path as previews and snapshots
(``sql_guard``: one read-only statement, session read-only, statement timeout, row
limit, egress rules). Uploaded files are loaded under the Ask-your-data row and memory
caps into a locked-down in-memory SQLite (``queries.upload_engine``). Parameters are typed
and never concatenated as text: see ``queries.params``.
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from pycaret_server.api import ask_data as ask
from pycaret_server.api.connections import (
    _get_connection,
    _require_sql_role,
    _resolve_secret,
    safe_driver_error,
)
from pycaret_server.api.workspaces import ADMIN_ROLES, _require_access
from pycaret_server.auth import CurrentUser
from pycaret_server.config import get_settings
from pycaret_server.datasources import get_driver
from pycaret_server.datasources.sql_guard import (
    MAX_QUERY_CHARS,
    SQL_DIALECTS,
    QueryRejectedError,
    RowCapExceededError,
    validate_readonly_query,
)
from pycaret_server.datasources.uploads import strip_server_only_keys
from pycaret_server.db import Connection, DataSource, SavedQuery, SavedQueryVersion, get_db
from pycaret_server.errors import ApiError, from_exception
from pycaret_server.queries import builder, limits, upload_engine
from pycaret_server.queries import params as qp
from pycaret_server.ratelimit import enforce_limit

router = APIRouter(tags=["queries"])

MAX_VERSIONS = 50
_TABLE_NAME = re.compile(r"[A-Za-z0-9_ \-]{1,128}(?:\.[A-Za-z0-9_ \-]{1,128}){0,2}")
_UPLOAD_DIALECT = "sqlite"


# ------------------------------------------------------------------- bodies


class _SourceBody(BaseModel):
    connection_id: str | None = Field(default=None, max_length=64)
    data_source_id: str | None = Field(default=None, max_length=64)


class RunBody(_SourceBody):
    sql: str | None = Field(default=None, max_length=MAX_QUERY_CHARS)
    spec: dict[str, Any] | None = None
    parameters: list[dict[str, Any]] = Field(default_factory=list, max_length=qp.MAX_PARAMS)
    params: dict[str, Any] = Field(default_factory=dict)
    limit: int | None = Field(default=None, ge=1, le=1_000_000)


class CompileBody(_SourceBody):
    spec: dict[str, Any]
    parameters: list[dict[str, Any]] = Field(default_factory=list, max_length=qp.MAX_PARAMS)


class SavedCreate(_SourceBody):
    name: str = Field(min_length=1, max_length=128)
    description: str | None = Field(default=None, max_length=2000)
    sql: str | None = Field(default=None, max_length=MAX_QUERY_CHARS)
    spec: dict[str, Any] | None = None
    parameters: list[dict[str, Any]] = Field(default_factory=list, max_length=qp.MAX_PARAMS)
    note: str | None = Field(default=None, max_length=300)


class SavedPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=128)
    description: str | None = Field(default=None, max_length=2000)
    connection_id: str | None = Field(default=None, max_length=64)
    data_source_id: str | None = Field(default=None, max_length=64)
    sql: str | None = Field(default=None, max_length=MAX_QUERY_CHARS)
    spec: dict[str, Any] | None = None
    parameters: list[dict[str, Any]] | None = Field(default=None, max_length=qp.MAX_PARAMS)
    note: str | None = Field(default=None, max_length=300)


class SavedRunBody(BaseModel):
    params: dict[str, Any] = Field(default_factory=dict)
    limit: int | None = Field(default=None, ge=1, le=1_000_000)


# ------------------------------------------------------------------ sources


@dataclass
class Source:
    kind: str  # connection | upload
    dialect: str  # the SQL dialect the text is written in
    guard_dialect: str  # the dialect sql_guard lexes it with
    connection: Any = None
    data_source: DataSource | None = None


def _resolve_source(
    db: Session, user: Any, workspace_id: str, connection_id: str | None, data_source_id: str | None
) -> Source:
    if bool(connection_id) == bool(data_source_id):
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "query_source_invalid",
            "choose exactly one source: a connection or an uploaded data source",
        )
    if connection_id:
        _require_sql_role(user, db, workspace_id)
        c = _get_connection(db, workspace_id, connection_id)
        if c.kind not in SQL_DIALECTS:
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "query_not_supported_for_this_kind",
                "this kind of connection reads files, not SQL queries; pick a file or a folder",
            )
        return Source("connection", c.kind, c.kind, connection=c)
    _require_access(user, db, workspace_id)
    found = db.get(DataSource, str(data_source_id))
    if found is None or found.workspace_id != workspace_id:
        raise ApiError(status.HTTP_404_NOT_FOUND, "data_source_not_found", "data source not found")
    ds = ask._data_source(db, user, found.id)  # noqa: SLF001
    return Source("upload", _UPLOAD_DIALECT, "postgres", data_source=ds)


def _guard(rendered: str, dialect: str) -> None:
    """Run the SQL guard's checks; a refusal becomes a coded 422."""
    try:
        validate_readonly_query(rendered, dialect=dialect)
    except QueryRejectedError as exc:
        if getattr(exc, "code", None):
            raise from_exception(status.HTTP_422_UNPROCESSABLE_CONTENT, exc) from exc
        reason = str(exc)[:300]
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "query_rejected",
            f"this query is not allowed: {reason}",
            reason=reason,
        ) from exc


def _text(
    src: Source, sql: str | None, spec: dict | None, defs: list[dict[str, Any]]
) -> tuple[str, str]:
    """``(mode, template text)`` of the request, checked as one read-only statement."""
    if bool(sql and sql.strip()) == bool(spec):
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "query_text_required",
            "send either the SQL text or a visual design (not both, not neither)",
        )
    mode = "sql" if sql and sql.strip() else "visual"
    raw = sql if mode == "sql" else builder.compile_spec(spec, src.dialect, defs)
    text = qp.single_select(str(raw))
    qp.check_declared(text, defs)
    _guard(qp.render_literals(text, qp.sample_values(defs), src.dialect), src.guard_dialect)
    return mode, text


# ------------------------------------------------------------------ running


def _col_type(dtype: str, values: list[Any]) -> str:
    d = dtype.lower()
    if d.startswith(("int", "uint")):
        return "integer"
    if d.startswith("float"):
        return "number"
    if d.startswith("bool"):
        return "boolean"
    if d.startswith("datetime"):
        return "datetime"
    for v in values:
        if v is None:
            continue
        if isinstance(v, bool):
            return "boolean"
        if isinstance(v, int):
            return "integer"
        if isinstance(v, float):
            return "number"
        return "text"
    return "unknown"


def _run_connection(db: Session, src: Source, rendered: str, limit: int) -> tuple[list, list, bool]:
    c = src.connection
    config = strip_server_only_keys(c.config)
    config.pop("table", None)
    config["query"] = rendered
    config["_no_count"] = True  # a row count would scan the whole result again
    driver = get_driver(c.kind)
    try:
        desc = driver.introspect(config=config, secret_value=_resolve_secret(db, c), sample_rows=limit + 1)
    except (QueryRejectedError, RowCapExceededError) as exc:
        if getattr(exc, "code", None):
            raise from_exception(status.HTTP_422_UNPROCESSABLE_CONTENT, exc) from exc
        reason = str(exc)[:300]
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "query_rejected",
            f"this query is not allowed: {reason}",
            reason=reason,
        ) from exc
    except Exception as exc:  # noqa: BLE001
        raise ApiError(
            status.HTTP_400_BAD_REQUEST, "bad_request", safe_driver_error(exc, "run the query")
        ) from exc
    names = [str(col["name"]) for col in desc.columns]
    raw = desc.sample_rows or []
    rows = [[upload_engine.plain(r.get(n)) for n in names] for r in raw[:limit]]
    columns = [
        {"name": n, "type": _col_type(str(col.get("dtype", "")), [r[i] for r in rows])}
        for i, (n, col) in enumerate(zip(names, desc.columns, strict=True))
    ]
    return columns, rows, len(raw) > limit


def _load_upload(db: Session, user: Any, ds: DataSource, nrows: int | None = None) -> tuple[Any, bool]:
    """The upload's frame (row / memory capped like Ask your data) and whether it was cut."""
    import io

    import pandas as pd

    from pycaret_server.ask_data import executor
    from pycaret_server.datasources.base import DatasourceDriverError

    from pycaret_server import bi_security

    lim = ask._limits(user)  # noqa: SLF001
    blob = ask._source_blob(ds, db)  # noqa: SLF001
    viewer = ask._viewer(db, user, ds)  # noqa: SLF001
    try:
        # Row security (bi_security): the editor only ever sees the rows the viewer may see.
        if nrows is not None:
            head = pd.read_csv(io.BytesIO(blob), nrows=nrows)
            return bi_security.secure_frame(db, viewer, "data_source", ds.id, head), False
        cap = executor.rows_allowed(blob, lim)
        frame, cut = executor.read_frame(blob, max_rows=cap)
        return bi_security.secure_frame(db, viewer, "data_source", ds.id, frame), cut
    except executor.ExecutionError as exc:
        raise ask._too_large(int(exc.params.get("max_mb", lim.max_memory_mb))) from exc  # noqa: SLF001
    except MemoryError as exc:
        raise ask._too_large(lim.max_memory_mb) from exc  # noqa: SLF001
    except (DatasourceDriverError, ValueError, OSError, ImportError) as exc:
        raise ApiError(
            status.HTTP_410_GONE, "ask_data_unreadable", "the data could not be read"
        ) from exc


def _run_upload(
    db: Session, user: Any, src: Source, text: str, values: dict[str, Any], limit: int, viewer: Any
) -> tuple[list, list, bool, bool]:
    from pycaret_server import bi_security

    sql, bindings = qp.bind_named(text, values)
    with ask._slot():  # noqa: SLF001
        df, source_cut = _load_upload(db, user, src.data_source)  # type: ignore[arg-type]
        # Row security before any SQL sees the frame (filters, counts and joins only see allowed rows).
        df = bi_security.secure_frame(db, viewer, "data_source", src.data_source.id, df)  # type: ignore[union-attr]
        try:
            cols, rows, truncated = upload_engine.run(
                df, sql, bindings, limit=limit, time_limit_s=float(get_settings().ask_time_limit_seconds)
            )
        except upload_engine.UploadQueryError as exc:
            if exc.kind == "time":
                seconds = int(get_settings().ask_time_limit_seconds)
                raise ApiError(
                    status.HTTP_422_UNPROCESSABLE_CONTENT,
                    "query_time_exceeded",
                    f"the query took longer than {seconds} seconds",
                    seconds=seconds,
                ) from exc
            if exc.kind == "denied":
                raise ApiError(
                    status.HTTP_422_UNPROCESSABLE_CONTENT,
                    "query_rejected",
                    "this query is not allowed: it uses something this editor does not run",
                    reason="not_allowed",
                ) from exc
            reason = str(exc)[:300]
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "query_failed",
                f"the query could not run: {reason}",
                reason=reason,
            ) from exc
        except MemoryError as exc:
            raise ask._too_large(get_settings().ask_max_memory_mb) from exc  # noqa: SLF001
    return cols, rows, truncated, source_cut


def execute(
    db: Session,
    user: Any,
    request: Request | None,
    workspace_id: str,
    src: Source,
    *,
    sql: str | None,
    spec: dict | None,
    parameters: list[dict[str, Any]],
    params: dict[str, Any],
    limit: int | None,
    viewer: Any = None,
) -> dict[str, Any]:
    """Run one query and return the result payload (shared by ad hoc and saved runs).

    Row security (bi-rls): an uploaded file's frame is limited to the rows ``viewer`` may see
    (the caller's by default) before the SQL runs. Connection SQL cannot be scoped, so it is
    refused to an enforced viewer (viewer roles, embed tokens, "view as").
    ``request`` is ``None`` for server-side callers (dashboard panels) that rate-limit themselves.
    """
    from pycaret_server import bi_security

    s = get_settings()
    if request is not None:
        enforce_limit(request, "queries", user.id, s.rate_limit_queries_user, s.rate_limit_queries_window_seconds)
    if viewer is None:
        viewer = bi_security.viewer_for(db, user, workspace_id)
    defs = qp.normalise_definitions(parameters)
    mode, text = _text(src, sql, spec, defs)
    values = qp.bind_values(defs, params)
    n = limits.row_limit(db, workspace_id, limit)
    started = time.monotonic()
    source_cut = False
    if src.kind == "connection":
        if viewer.enforced:
            raise ApiError(
                status.HTTP_403_FORBIDDEN,
                "rls_raw_access_denied",
                "this data is row-protected: use a query, which shows only the rows you may see",
            )
        rendered = qp.render_literals(text, values, src.dialect)
        _guard(rendered, src.guard_dialect)
        cols, rows, truncated = _run_connection(db, src, rendered, n)
    else:
        cols, rows, truncated, source_cut = _run_upload(db, user, src, text, values, n, viewer)
    return {
        "columns": cols,
        "rows": rows,
        "row_count": len(rows),
        "truncated": truncated,
        "row_limit": n,
        "elapsed_ms": int((time.monotonic() - started) * 1000),
        "source": {"kind": src.kind, "dialect": src.dialect, "table": upload_engine.TABLE if src.kind == "upload" else None},
        "source_truncated": source_cut,
        "mode": mode,
        "sql": text,
    }


@router.post("/workspaces/{workspace_id}/queries/run")
def run_query(
    workspace_id: str,
    body: RunBody,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    """Run one read-only SELECT / WITH (text or visual design) with typed parameters.

    Returns the columns with their types, up to the row limit of rows, whether more
    existed (``truncated``) and the time it took. Anything but a single SELECT / WITH
    is refused with a coded 422; nothing is ever written.
    """
    src = _resolve_source(db, user, workspace_id, body.connection_id, body.data_source_id)
    return execute(
        db, user, request, workspace_id, src,
        sql=body.sql, spec=body.spec, parameters=body.parameters, params=body.params, limit=body.limit,
    )


@router.post("/workspaces/{workspace_id}/queries/compile")
def compile_query(
    workspace_id: str,
    body: CompileBody,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    """The SQL a visual design compiles to for the source's dialect (checked, not run)."""
    src = _resolve_source(db, user, workspace_id, body.connection_id, body.data_source_id)
    defs = qp.normalise_definitions(body.parameters)
    _mode, text = _text(src, None, body.spec, defs)
    return {"sql": text, "dialect": src.dialect}


# ------------------------------------------------------------------- schema


def _table_ref(table: str, dialect: str) -> str:
    if not _TABLE_NAME.fullmatch(table) or "--" in table:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "query_table_invalid",
            "the table name has characters this editor does not accept",
        )
    return ".".join(builder.quote(p, dialect) for p in table.split("."))


@router.get("/workspaces/{workspace_id}/queries/schema")
def query_schema(
    workspace_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    connection_id: str | None = None,
    data_source_id: str | None = None,
) -> dict:
    """Tables to browse. A connection lists names (columns come from ``/schema/columns``);
    an uploaded file is the single table ``data`` with its columns."""
    src = _resolve_source(db, user, workspace_id, connection_id, data_source_id)
    if src.kind == "upload":
        with ask._slot():  # noqa: SLF001
            df, _cut = _load_upload(db, user, src.data_source, nrows=1000)  # type: ignore[arg-type]
        df = upload_engine.clean_names(df)
        cols = [{"name": str(c), "type": _col_type(str(df[c].dtype), df[c].tolist())} for c in df.columns]
        return {"dialect": src.dialect, "tables": [{"name": upload_engine.TABLE, "columns": cols}], "truncated": False}
    c = src.connection
    try:
        names = get_driver(c.kind).list_tables(
            config=strip_server_only_keys(c.config), secret_value=_resolve_secret(db, c)
        )
    except Exception as exc:  # noqa: BLE001
        raise ApiError(
            status.HTTP_400_BAD_REQUEST, "bad_request", safe_driver_error(exc, "list tables")
        ) from exc
    cap = 500
    return {
        "dialect": src.dialect,
        "tables": [{"name": str(n), "columns": None} for n in names[:cap]],
        "truncated": len(names) > cap,
    }


@router.get("/workspaces/{workspace_id}/queries/schema/columns")
def query_schema_columns(
    workspace_id: str,
    table: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    request: Request,
    connection_id: str,
) -> dict:
    """Columns of one table of a connection (reads one row, under the same guards)."""
    src = _resolve_source(db, user, workspace_id, connection_id, None)
    ref = _table_ref(table, src.dialect)
    res = execute(
        db, user, request, workspace_id, src,
        sql=f"SELECT * FROM {ref}", spec=None, parameters=[], params={}, limit=1,
    )
    return {"table": table, "columns": res["columns"]}


# ------------------------------------------------------------- saved queries


def _can_edit(user: Any, db: Session, q: SavedQuery) -> bool:
    if user.is_superuser or q.owner_id == user.id:
        return True
    m = _require_access(user, db, q.workspace_id)
    if m is not None and m.role in ADMIN_ROLES:
        return True
    from pycaret_server.perms import service as perms

    return perms.can_edit(db, user, "query", q)  # an editor / owner grant on this query


def _serialise(q: SavedQuery, *, detail: bool = True) -> dict[str, Any]:
    out = {
        "id": q.id,
        "workspace_id": q.workspace_id,
        "name": q.name,
        "description": q.description,
        "owner_id": q.owner_id,
        "connection_id": q.connection_id,
        "data_source_id": q.data_source_id,
        "mode": q.mode,
        "parameters": q.parameters or [],
        "version": q.version,
        "created_at": q.created_at,
        "updated_at": q.updated_at,
    }
    if detail:
        out["sql"] = q.sql_text
        out["spec"] = q.spec
    return out


def _get(db: Session, workspace_id: str, query_id: str) -> SavedQuery:
    q = db.get(SavedQuery, query_id)
    if q is None or q.workspace_id != workspace_id:
        raise ApiError(status.HTTP_404_NOT_FOUND, "saved_query_not_found", "saved query not found")
    return q


def _name_free(db: Session, workspace_id: str, name: str, *, except_id: str | None = None) -> None:
    clash = db.scalar(
        select(SavedQuery.id).where(SavedQuery.workspace_id == workspace_id, SavedQuery.name == name)
    )
    if clash is not None and clash != except_id:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "saved_query_name_taken",
            f"a saved query named {name!r} already exists",
            name=name[:128],
        )


def _write_version(db: Session, q: SavedQuery, user: Any, note: str | None) -> None:
    db.add(
        SavedQueryVersion(
            saved_query_id=q.id,
            workspace_id=q.workspace_id,
            version=q.version,
            mode=q.mode,
            sql_text=q.sql_text,
            spec=q.spec,
            parameters=q.parameters,
            connection_id=q.connection_id,
            data_source_id=q.data_source_id,
            note=note,
            created_by=user.id,
        )
    )
    db.flush()
    cutoff = q.version - MAX_VERSIONS
    if cutoff > 0:
        db.execute(
            delete(SavedQueryVersion).where(
                SavedQueryVersion.saved_query_id == q.id, SavedQueryVersion.version <= cutoff
            )
        )


@router.get("/workspaces/{workspace_id}/queries/saved")
def list_saved(
    workspace_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    q: str | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> dict:
    """Saved queries of the workspace, newest first (any member may read them)."""
    _require_access(user, db, workspace_id)
    stmt = select(SavedQuery).where(SavedQuery.workspace_id == workspace_id)
    from pycaret_server.perms import service as perms

    hidden = perms.hidden_ids(db, user, workspace_id, "query")
    if hidden:
        stmt = stmt.where(SavedQuery.id.notin_(sorted(hidden)))
    if q and q.strip():
        like = "%" + q.strip().lower().replace("%", "").replace("_", "") + "%"
        stmt = stmt.where(func.lower(SavedQuery.name).like(like))
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.scalars(stmt.order_by(SavedQuery.updated_at.desc()).limit(limit).offset(offset)).all()
    return {"items": [_serialise(r, detail=False) for r in rows], "total": int(total)}


@router.post("/workspaces/{workspace_id}/queries/saved", status_code=status.HTTP_201_CREATED)
def create_saved(
    workspace_id: str,
    body: SavedCreate,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    """Save a query. The text is checked like a run would (one read-only statement)."""
    src = _resolve_source(db, user, workspace_id, body.connection_id, body.data_source_id)
    name = body.name.strip()
    _name_free(db, workspace_id, name)
    limits.check_saved_query_quota(db, workspace_id)
    defs = qp.normalise_definitions(body.parameters)
    mode, text = _text(src, body.sql, body.spec, defs)
    q = SavedQuery(
        workspace_id=workspace_id,
        name=name,
        description=(body.description or None),
        owner_id=user.id,
        connection_id=body.connection_id,
        data_source_id=body.data_source_id,
        mode=mode,
        sql_text=text if mode == "sql" else None,
        spec=body.spec if mode == "visual" else None,
        parameters=defs,
        version=1,
    )
    db.add(q)
    db.flush()
    _write_version(db, q, user, body.note)
    db.commit()
    db.refresh(q)
    return _serialise(q)


@router.get("/workspaces/{workspace_id}/queries/saved/{query_id}")
def get_saved(
    workspace_id: str, query_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> dict:
    _require_access(user, db, workspace_id)
    return _serialise(_get(db, workspace_id, query_id))


@router.patch("/workspaces/{workspace_id}/queries/saved/{query_id}")
def update_saved(
    workspace_id: str,
    query_id: str,
    body: SavedPatch,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    """Edit a saved query (its owner or a workspace admin). New text, design, parameters or
    source make the next version; the name and description alone do not."""
    _require_sql_role(user, db, workspace_id)
    q = _get(db, workspace_id, query_id)
    if not _can_edit(user, db, q):
        raise ApiError(
            status.HTTP_403_FORBIDDEN,
            "saved_query_forbidden",
            "only the owner or a workspace admin can change this saved query",
        )
    fields = body.model_fields_set
    if body.sql is not None and body.spec is not None:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "query_text_required",
            "send either the SQL text or a visual design (not both, not neither)",
        )
    if "name" in fields and body.name is not None:
        _name_free(db, workspace_id, body.name.strip(), except_id=q.id)
        q.name = body.name.strip()
    if "description" in fields:
        q.description = body.description or None
    before = (q.mode, q.sql_text, q.spec, q.parameters, q.connection_id, q.data_source_id)
    connection_id = body.connection_id if "connection_id" in fields else q.connection_id
    data_source_id = body.data_source_id if "data_source_id" in fields else q.data_source_id
    if "connection_id" in fields and body.connection_id:
        data_source_id = None
    if "data_source_id" in fields and body.data_source_id:
        connection_id = None
    defs = qp.normalise_definitions(body.parameters) if body.parameters is not None else list(q.parameters or [])
    sql = body.sql if body.sql is not None else (q.sql_text if body.spec is None else None)
    spec = body.spec if body.spec is not None else (q.spec if body.sql is None else None)
    src = _resolve_source(db, user, workspace_id, connection_id, data_source_id)
    mode, text = _text(src, sql, spec, defs)
    q.mode, q.sql_text, q.spec = mode, (text if mode == "sql" else None), (spec if mode == "visual" else None)
    q.parameters, q.connection_id, q.data_source_id = defs, connection_id, data_source_id
    if (q.mode, q.sql_text, q.spec, q.parameters, q.connection_id, q.data_source_id) != before:
        q.version += 1
        _write_version(db, q, user, body.note)
    db.commit()
    db.refresh(q)
    return _serialise(q)


@router.delete("/workspaces/{workspace_id}/queries/saved/{query_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_saved(
    workspace_id: str, query_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> None:
    _require_sql_role(user, db, workspace_id)
    q = _get(db, workspace_id, query_id)
    if not _can_edit(user, db, q):
        raise ApiError(
            status.HTTP_403_FORBIDDEN,
            "saved_query_forbidden",
            "only the owner or a workspace admin can change this saved query",
        )
    db.delete(q)
    db.commit()


def _version_row(v: SavedQueryVersion) -> dict[str, Any]:
    return {
        "version": v.version,
        "mode": v.mode,
        "sql": v.sql_text,
        "spec": v.spec,
        "parameters": v.parameters or [],
        "connection_id": v.connection_id,
        "data_source_id": v.data_source_id,
        "note": v.note,
        "created_by": v.created_by,
        "created_at": v.created_at,
    }


@router.get("/workspaces/{workspace_id}/queries/saved/{query_id}/versions")
def list_versions(
    workspace_id: str, query_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> dict:
    _require_access(user, db, workspace_id)
    q = _get(db, workspace_id, query_id)
    rows = db.scalars(
        select(SavedQueryVersion)
        .where(SavedQueryVersion.saved_query_id == q.id)
        .order_by(SavedQueryVersion.version.desc())
    ).all()
    return {"items": [_version_row(v) for v in rows], "current": q.version}


def _get_version(db: Session, q: SavedQuery, n: int) -> SavedQueryVersion:
    v = db.scalar(
        select(SavedQueryVersion).where(
            SavedQueryVersion.saved_query_id == q.id, SavedQueryVersion.version == n
        )
    )
    if v is None:
        raise ApiError(
            status.HTTP_404_NOT_FOUND, "saved_query_version_not_found", "that version of the saved query does not exist"
        )
    return v


@router.get("/workspaces/{workspace_id}/queries/saved/{query_id}/versions/{version}")
def get_version(
    workspace_id: str, query_id: str, version: int, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> dict:
    _require_access(user, db, workspace_id)
    return _version_row(_get_version(db, _get(db, workspace_id, query_id), version))


def run_saved_query(
    db: Session,
    user: Any,
    request: Request | None,
    workspace_id: str,
    query_id: str,
    params: dict[str, Any] | None = None,
    *,
    limit: int | None = None,
    version: int | None = None,
    viewer: Any = None,
) -> dict[str, Any]:
    """Run a saved query by id and return the result payload.

    Stable entry point for other features (dashboard panels, scheduled reports).
    The caller must be a member of ``workspace_id``; the same guard, row cap,
    timeout and typed binding as an interactive run apply. Result keys:
    ``columns`` ([{name, type}]), ``rows``, ``row_count``, ``truncated``,
    ``row_limit``, ``elapsed_ms``, ``source``, ``mode``, ``sql``, ``saved_query``.
    Raises ``ApiError`` (coded) on any failure.
    """
    _require_access(user, db, workspace_id)
    q = _get(db, workspace_id, query_id)
    row: Any = q if version is None or version == q.version else _get_version(db, q, version)
    connection_id, data_source_id = row.connection_id, row.data_source_id
    # A source deleted since the save leaves nothing to run on (FKs null the live row; old versions keep ids).
    if connection_id and db.get(Connection, connection_id) is None:
        connection_id = None
    if data_source_id and db.get(DataSource, data_source_id) is None:
        data_source_id = None
    if not connection_id and not data_source_id:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "saved_query_source_missing",
            "the connection or data source of this saved query no longer exists; choose another and save it",
        )
    src = _resolve_source(db, user, workspace_id, connection_id, data_source_id)
    out = execute(
        db, user, request, workspace_id, src,
        sql=row.sql_text if row.mode == "sql" else None,
        spec=row.spec if row.mode == "visual" else None,
        parameters=row.parameters or [],
        params=params or {},
        limit=limit,
        viewer=viewer,
    )
    out["saved_query"] = {"id": q.id, "name": q.name, "version": row.version}
    return out


_KIND_OF_TYPE = {"integer": "numeric", "number": "numeric", "boolean": "bool", "datetime": "date"}


class _DashboardRunner:
    """Saved queries as dashboard panels (``dashboards.query_seam``); no request: the render is rate-limited."""

    def run(
        self, db: Any, user: Any, workspace_id: str, query_id: str, *, limit: int, viewer: Any = None
    ) -> dict[str, Any]:
        out = run_saved_query(db, user, None, workspace_id, query_id, limit=limit, viewer=viewer)  # type: ignore[arg-type]
        return {
            "columns": [c["name"] for c in out["columns"]],
            "kinds": {c["name"]: _KIND_OF_TYPE.get(c["type"], "text") for c in out["columns"]},
            "rows": out["rows"],
        }


def _register_dashboard_runner() -> None:
    from pycaret_server.dashboards import query_seam

    query_seam.register_runner(_DashboardRunner())


_register_dashboard_runner()


@router.post("/workspaces/{workspace_id}/queries/saved/{query_id}/run")
def run_saved(
    workspace_id: str,
    query_id: str,
    body: SavedRunBody,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    version: int | None = None,
) -> dict:
    """Run a saved query (the current or an older ``version``) with parameter values bound by type."""
    return run_saved_query(db, user, request, workspace_id, query_id, body.params, limit=body.limit, version=version)
