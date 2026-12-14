"""SQL models, their DAG, runs, tests, docs and backfills (``/transforms``).

A model is a SELECT that other models read with ``[[model:name]]``; datasets and connection
tables are read with ``[[data:name]]`` and ``[[table:Connection/schema.table]]``. Each run
keeps a table or incremental model as a dataset version. Every route is workspace scoped.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query, Request, status
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from pycaret_server.api.project_access import require_workspace_writer
from pycaret_server.api.workspaces import _require_access
from pycaret_server.auth import CurrentUser
from pycaret_server.db import get_db
from pycaret_server.errors import ApiError
from pycaret_server.ratelimit import enforce_limit
from pycaret_server.transforms import backfill as bf_mod
from pycaret_server.transforms import limits, refs, service
from pycaret_server.transforms.errors import TransformError, to_api
from pycaret_server.transforms.models import TransformBackfill, TransformModel, TransformModelVersion, TransformRun

router = APIRouter(tags=["transforms"])
DbDep = Annotated[Session, Depends(get_db)]


@contextmanager
def coded(http_status: int = status.HTTP_422_UNPROCESSABLE_ENTITY) -> Iterator[None]:
    """Turn a transform failure into the API's coded error."""
    try:
        yield
    except (TransformError, refs.RefError) as exc:
        raise to_api(exc, http_status) from exc


def _model(db: Session, model_id: str) -> TransformModel:
    m = db.get(TransformModel, model_id)
    if m is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "transform_model_not_found", "model not found")
    return m


def _run(db: Session, run_id: str) -> TransformRun:
    r = db.get(TransformRun, run_id)
    if r is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "transform_run_not_found", "run not found")
    return r


class ModelBody(BaseModel):
    name: str | None = Field(default=None, description="Lowercase letters, digits and `_`; other models read it as `[[model:name]]`.")
    description: str | None = None
    sql: str | None = Field(default=None, description="One read-only SELECT. References: `[[model:x]]`, `[[data:Dataset]]`, `[[table:Connection/schema.table]]`, `[[var:start]]`.")
    materialize: Literal["view", "table", "incremental"] | None = Field(default=None, description="`view` is never stored; `table` is rebuilt each run; `incremental` merges new rows into the stored table.")
    unique_key: list[str] | None = Field(default=None, description="Columns identifying a row (incremental merge).")
    incremental_column: str | None = Field(default=None, description="Only rows above the stored maximum of this column are read again.")
    engine: Literal["auto", "duckdb", "source"] | None = Field(default=None, description="Where it runs: auto picks the source when everything it reads lives on one connection.")
    connection_id: str | None = None
    write_to: dict[str, Any] | None = Field(default=None, description="`{connection_id, table, mode: append|merge, keys}`: also write the result to a table.")
    tests: list[dict[str, Any]] | None = Field(default=None, description="Data-validation rules, plus `relationships`.")
    tags: list[str] | None = None
    column_docs: dict[str, str] | None = None
    freshness_sla_hours: float | None = None
    enabled: bool | None = None
    note: str | None = Field(default=None, max_length=300, description="Version note.")


class PreviewBody(BaseModel):
    sql: str
    variables: dict[str, Any] | None = None


class RunBody(BaseModel):
    models: list[str] | None = Field(default=None, description="Names to run; empty = every enabled model.")
    tags: list[str] | None = None
    upstream: bool = False
    downstream: bool = False
    full_refresh: bool = False
    tests: bool = True
    variables: dict[str, Any] | None = None


class BackfillBody(BaseModel):
    start: str = Field(description="First day (or hour), `2025-01-31`.")
    end: str = Field(description="Last day (included).")
    granularity: Literal["hour", "day", "week", "month"] = "day"
    selection: dict[str, Any] | None = Field(default=None, description="Models to run per partition (same fields as a run).")
    pipeline_id: str | None = Field(default=None, description="Backfill a DAG pipeline instead of models.")
    params: dict[str, Any] | None = None
    param_names: dict[str, str] | None = Field(default=None, description="Names receiving `start`, `end` and `key` (default `partition_*`).")
    concurrency: int = Field(default=2, ge=1, le=16)
    max_retries: int = Field(default=1, ge=0, le=5)


def _page(total: int, items: list[Any]) -> dict[str, Any]:
    return {"total": total, "items": items}


# ------------------------------------------------------------------ models


@router.get("/workspaces/{workspace_id}/transforms/models", summary="List the SQL models of a workspace")
def list_models(workspace_id: str, user: CurrentUser, db: DbDep) -> dict[str, Any]:
    _require_access(user, db, workspace_id)
    rows = db.scalars(select(TransformModel).where(TransformModel.workspace_id == workspace_id).order_by(TransformModel.name)).all()
    return _page(len(rows), [service.model_json(db, m) for m in rows])


@router.post("/workspaces/{workspace_id}/transforms/models", status_code=status.HTTP_201_CREATED, summary="Create a SQL model")
def create_model(workspace_id: str, body: ModelBody, user: CurrentUser, db: DbDep) -> dict[str, Any]:
    require_workspace_writer(user, db, workspace_id)
    with coded():
        m = service.create_model(db, workspace_id, user.id, body.model_dump(exclude_unset=True))
    return service.model_json(db, m, full=True)


@router.get("/transforms/models/{model_id}", summary="Read a SQL model with its SQL, tests and column docs")
def read_model(model_id: str, user: CurrentUser, db: DbDep) -> dict[str, Any]:
    m = _model(db, model_id)
    _require_access(user, db, m.workspace_id)
    return service.model_json(db, m, full=True)


@router.put("/transforms/models/{model_id}", summary="Change a SQL model (a new version when the SQL or how it runs changes)")
def update_model(model_id: str, body: ModelBody, user: CurrentUser, db: DbDep) -> dict[str, Any]:
    m = _model(db, model_id)
    require_workspace_writer(user, db, m.workspace_id)
    with coded():
        m = service.update_model(db, m, user.id, body.model_dump(exclude_unset=True))
    return service.model_json(db, m, full=True)


@router.delete("/transforms/models/{model_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Delete a SQL model (its output dataset stays)")
def delete_model(model_id: str, user: CurrentUser, db: DbDep) -> None:
    m = _model(db, model_id)
    require_workspace_writer(user, db, m.workspace_id)
    with coded(status.HTTP_409_CONFLICT):
        service.delete_model(db, m)


@router.get("/transforms/models/{model_id}/versions", summary="Saved versions of a model's SQL")
def model_versions(model_id: str, user: CurrentUser, db: DbDep) -> dict[str, Any]:
    m = _model(db, model_id)
    _require_access(user, db, m.workspace_id)
    rows = db.scalars(select(TransformModelVersion).where(TransformModelVersion.model_id == m.id).order_by(TransformModelVersion.version.desc())).all()
    return _page(len(rows), [service.version_json(v, full=True) for v in rows])


@router.post("/transforms/models/{model_id}/test", summary="Run the tests of a model on its stored output")
def test_model(model_id: str, user: CurrentUser, db: DbDep) -> dict[str, Any]:
    m = _model(db, model_id)
    require_workspace_writer(user, db, m.workspace_id)
    with coded():
        return service.test_model(db, m)


@router.post("/workspaces/{workspace_id}/transforms/preview", summary="Compile an unsaved SQL and run it on a few rows")
def preview(workspace_id: str, body: PreviewBody, request: Request, user: CurrentUser, db: DbDep) -> dict[str, Any]:
    require_workspace_writer(user, db, workspace_id)
    enforce_limit(request, "transform-preview", str(user.id), 30, 60)
    with coded():
        return service.preview(db, workspace_id, body.sql, variables=body.variables)


# ------------------------------------------------------------------ graph, docs, usage


@router.get("/workspaces/{workspace_id}/transforms/dag", summary="The DAG of models: nodes, edges and run order")
def get_dag(workspace_id: str, user: CurrentUser, db: DbDep) -> dict[str, Any]:
    _require_access(user, db, workspace_id)
    return service.dag(db, workspace_id)


@router.get("/workspaces/{workspace_id}/transforms/docs", summary="Generated reference of every model (columns, tests, neighbours)", response_model=None)
def get_docs(workspace_id: str, user: CurrentUser, db: DbDep, format: Annotated[Literal["json", "markdown"], Query()] = "json") -> Any:
    _require_access(user, db, workspace_id)
    items = service.docs(db, workspace_id)
    if format == "markdown":
        return PlainTextResponse(service.docs_markdown(items), media_type="text/markdown")
    return _page(len(items), items)


@router.get("/workspaces/{workspace_id}/transforms/usage", summary="Models, runs today and the caps of this workspace")
def usage(workspace_id: str, user: CurrentUser, db: DbDep) -> dict[str, Any]:
    _require_access(user, db, workspace_id)
    return limits.usage(db, workspace_id)


# ------------------------------------------------------------------ runs


@router.post("/workspaces/{workspace_id}/transforms/runs", status_code=status.HTTP_202_ACCEPTED, summary="Run models (their order follows the references)")
def start_run(workspace_id: str, body: RunBody, request: Request, user: CurrentUser, db: DbDep) -> dict[str, Any]:
    require_workspace_writer(user, db, workspace_id)
    enforce_limit(request, "transform-run", str(user.id), 30, 60)
    with coded():
        run = service.create_run(
            db, workspace_id, user.id,
            body.model_dump(exclude={"variables"}, exclude_none=True),
            variables=body.variables, trigger="manual",
        )
    service.start(run.id)
    db.expire_all()
    return service.run_json(db, db.get(TransformRun, run.id), with_models=True)


@router.get("/workspaces/{workspace_id}/transforms/runs", summary="Run history")
def list_runs(
    workspace_id: str, user: CurrentUser, db: DbDep,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> dict[str, Any]:
    _require_access(user, db, workspace_id)
    q = select(TransformRun).where(TransformRun.workspace_id == workspace_id)
    total = int(db.scalar(select(func.count()).select_from(q.subquery())) or 0)
    rows = db.scalars(q.order_by(TransformRun.created_at.desc()).limit(limit).offset(offset)).all()
    return _page(total, [service.run_json(db, r) for r in rows])


@router.get("/transforms/runs/{run_id}", summary="A run with what each model did")
def read_run(run_id: str, user: CurrentUser, db: DbDep) -> dict[str, Any]:
    r = _run(db, run_id)
    _require_access(user, db, r.workspace_id)
    return service.run_json(db, r, with_models=True)


@router.post("/transforms/runs/{run_id}/cancel", summary="Stop a run after the model it is on")
def cancel_run(run_id: str, user: CurrentUser, db: DbDep) -> dict[str, Any]:
    r = _run(db, run_id)
    require_workspace_writer(user, db, r.workspace_id)
    if r.status not in ("queued", "running"):
        raise ApiError(status.HTTP_409_CONFLICT, "transform_run_finished", "this run has already finished", status=r.status)
    r.cancel_requested = True
    db.commit()
    return service.run_json(db, r)


# ------------------------------------------------------------------ backfills


@router.post("/workspaces/{workspace_id}/transforms/backfills", status_code=status.HTTP_202_ACCEPTED, summary="Backfill: run once per date partition, a few at a time, with retries")
def start_backfill(workspace_id: str, body: BackfillBody, request: Request, user: CurrentUser, db: DbDep) -> dict[str, Any]:
    require_workspace_writer(user, db, workspace_id)
    enforce_limit(request, "transform-backfill", str(user.id), 10, 60)
    with coded():
        b = service.create_backfill(db, workspace_id, user.id, body.model_dump())
    return service.backfill_json(b)


@router.get("/workspaces/{workspace_id}/transforms/backfills", summary="Backfills of a workspace")
def list_backfills(workspace_id: str, user: CurrentUser, db: DbDep) -> dict[str, Any]:
    _require_access(user, db, workspace_id)
    rows = db.scalars(select(TransformBackfill).where(TransformBackfill.workspace_id == workspace_id).order_by(TransformBackfill.created_at.desc()).limit(100)).all()
    return _page(len(rows), [service.backfill_json(b) for b in rows])


def _backfill(db: Session, backfill_id: str) -> TransformBackfill:
    b = db.get(TransformBackfill, backfill_id)
    if b is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "backfill_not_found", "backfill not found")
    return b


@router.get("/transforms/backfills/{backfill_id}", summary="One backfill with every partition")
def read_backfill(backfill_id: str, user: CurrentUser, db: DbDep) -> dict[str, Any]:
    b = _backfill(db, backfill_id)
    _require_access(user, db, b.workspace_id)
    if b.status == "running":
        bf_mod.advance(db, b.id)
        db.refresh(b)
    return service.backfill_json(b)


@router.post("/transforms/backfills/{backfill_id}/cancel", summary="Stop starting partitions (running ones finish)")
def cancel_backfill(backfill_id: str, user: CurrentUser, db: DbDep) -> dict[str, Any]:
    b = _backfill(db, backfill_id)
    require_workspace_writer(user, db, b.workspace_id)
    bf_mod.cancel(db, b)
    return service.backfill_json(b)
