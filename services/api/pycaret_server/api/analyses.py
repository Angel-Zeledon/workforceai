"""Phase 11: Analysis (statistical procedures) routes.

Endpoints:

- ``GET    /analysis-kinds``                              registered procedures
- ``GET    /projects/{project_id}/analyses``              list
- ``POST   /projects/{project_id}/analyses``              create (without running)
- ``GET    /analyses/{id}``
- ``PATCH  /analyses/{id}``
- ``DELETE /analyses/{id}``
- ``POST   /analyses/{id}/run``                           execute → result
- ``POST   /analyses/run-once``                           transient: run + return without persist
- ``GET    /analyses/{id}/results``                       past Run rows for this analysis

An Analysis Run reuses the Phase 0 ``runs`` table (kind-agnostic Run
already supports a generic ``metrics`` JSON + ``params`` JSON). The
result envelope (see :class:`AnalysisResult`) lands in ``Run.metrics``;
``Run.params`` carries the analysis input params. No new tables for
the result; everything reuses the existing Run history surface.
"""

from __future__ import annotations

import io
from datetime import UTC, datetime
from typing import Annotated, Any

import pandas as pd
from fastapi import APIRouter, Depends, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server.analyses import AnalysisProcedureError, list_kinds, run_analysis
from pycaret_server.api.project_access import ProjectRole, require_project_role
from pycaret_server.api.workspaces import _require_access
from pycaret_server.auth import CurrentUser
from pycaret_server.db import Analysis, DataSource, Project, Run, get_db
from pycaret_server.errors import ApiError

router = APIRouter(tags=["analyses"])


def _serialise(a: Analysis) -> dict:
    return {
        "id": a.id,
        "workspace_id": a.workspace_id,
        "project_id": a.project_id,
        "name": a.name,
        "description": a.description,
        "kind": a.kind,
        "params": dict(a.params or {}),
        "data_source_id": a.data_source_id,
        "created_at": a.created_at.isoformat() if a.created_at else None,
        "created_by": a.created_by,
    }


def _project_access(project_id: str, user, db: Session, min_role: ProjectRole) -> Project:
    return require_project_role(db, user, project_id, min_role)


def _analysis_access(analysis_id: str, user, db: Session, min_role: ProjectRole) -> Analysis:
    """Analysis by id, checked against its project's role."""
    a = db.get(Analysis, analysis_id)
    if a is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "analysis_not_found", "analysis not found")
    require_project_role(db, user, a.project_id, min_role, not_found="analysis not found")
    return a


def _procedure_error(exc: AnalysisProcedureError) -> ApiError:
    """A procedure's refusal as a 400 carrying its own code + params."""
    code = exc.code
    return ApiError(status.HTTP_400_BAD_REQUEST, code, str(exc), **exc.params)


def _resolve_df(
    db: Session, data_source_id: str | None, inline_csv: str | None, user: Any
) -> pd.DataFrame:
    """Load the DataFrame for an analysis run.

    Prefers ``inline_csv`` (raw CSV text in the request) for quick
    ad-hoc analyses; falls back to the DataSource's driver. Future
    cuts will pull through the Dataset version snapshot URI for
    reproducibility.
    """
    if inline_csv:
        return pd.read_csv(io.StringIO(inline_csv))
    if not data_source_id:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "either_inline_csv_or_data_source_id",
            "either inline_csv or data_source_id is required",
        )
    from pycaret_server.datasources import get_driver

    ds = db.get(DataSource, data_source_id)
    if ds is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "data_source_not_found", "data source not found")
    # The id comes from the request body: the caller must belong to its workspace,
    # and re-running a database source's SQL needs the SQL-running role.
    from pycaret_server.api.connections import SQL_SOURCE_KINDS, _require_sql_role

    if ds.kind in SQL_SOURCE_KINDS:
        _require_sql_role(user, db, ds.workspace_id)
    else:
        _require_access(user, db, ds.workspace_id)
    driver = get_driver(ds.kind)
    from pycaret_server.api.connections import resolve_datasource_read, safe_driver_error
    from pycaret_server.datasources.sql_guard import QueryRejectedError, RowCapExceededError

    config, secret_value = resolve_datasource_read(db, ds)
    try:
        return driver.read_full(config=config, secret_value=secret_value)
    except (QueryRejectedError, RowCapExceededError) as exc:
        raise ApiError(status.HTTP_422_UNPROCESSABLE_ENTITY, "invalid_request", str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        raise ApiError(
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            "internal_error",
            safe_driver_error(exc, "read the data source"),
        ) from exc


# ─────────────────────────────────────────────── kinds


@router.get("/analysis-kinds")
def analysis_kinds() -> dict:
    """List the registered analysis procedure kinds. The UI's
    New-Analysis wizard renders one card per kind."""
    return {"kinds": list_kinds()}


# ─────────────────────────────────────────────── analysis CRUD


@router.get("/projects/{project_id}/analyses")
def list_analyses(
    project_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> list[dict]:
    _project_access(project_id, user, db, "viewer")
    rows = db.scalars(
        select(Analysis)
        .where(Analysis.project_id == project_id)
        .order_by(Analysis.created_at.desc())
    ).all()
    return [_serialise(a) for a in rows]


@router.post(
    "/projects/{project_id}/analyses",
    status_code=status.HTTP_201_CREATED,
)
def create_analysis(
    project_id: str,
    payload: dict[str, Any],
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    """Body: ``{name, kind, params, description?, data_source_id?}``."""
    p = _project_access(project_id, user, db, "editor")
    name = payload.get("name")
    kind = payload.get("kind")
    if not name or not kind:
        raise ApiError(status.HTTP_400_BAD_REQUEST, "name_kind_required", "name + kind required")
    if kind not in list_kinds():
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "unknown_analysis_kind_kind_available_list_kinds",
            f"unknown analysis kind {kind!r}; available: {list_kinds()}",
            kind=kind,
            list_kinds=list_kinds(),
        )
    a = Analysis(
        workspace_id=p.workspace_id,
        project_id=project_id,
        name=str(name),
        description=payload.get("description"),
        kind=str(kind),
        params=dict(payload.get("params") or {}),
        data_source_id=payload.get("data_source_id"),
        created_by=user.id,
    )
    db.add(a)
    db.commit()
    db.refresh(a)
    return _serialise(a)


@router.get("/analyses/{analysis_id}")
def get_analysis(
    analysis_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    return _serialise(_analysis_access(analysis_id, user, db, "viewer"))


@router.patch("/analyses/{analysis_id}")
def patch_analysis(
    analysis_id: str,
    payload: dict[str, Any],
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    a = _analysis_access(analysis_id, user, db, "editor")
    if "name" in payload:
        a.name = str(payload["name"])
    if "description" in payload:
        a.description = payload["description"]
    if "params" in payload and isinstance(payload["params"], dict):
        a.params = dict(payload["params"])
    db.commit()
    db.refresh(a)
    return _serialise(a)


@router.delete("/analyses/{analysis_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_analysis(
    analysis_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> None:
    a = _analysis_access(analysis_id, user, db, "editor")
    db.delete(a)
    db.commit()
    return None


# ─────────────────────────────────────────────── run


@router.post("/analyses/{analysis_id}/run")
def run_persisted_analysis(
    analysis_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    payload: dict[str, Any] | None = None,
) -> dict:
    """Execute the analysis and persist the result as a Run row.

    Body: ``{params_override?, inline_csv?, data_source_id?}``.
    Overrides merge over the persisted ``Analysis.params``.

    The Run gets ``experiment_id`` set to ``analysis:<analysis_id>`` so
    the existing Run history endpoints can still page it; the
    ``triggered_by`` is ``analysis``. ``metrics`` carries the full
    :class:`AnalysisResult.to_dict()` envelope.
    """
    body = payload or {}
    a = _analysis_access(analysis_id, user, db, "editor")
    params = {**dict(a.params or {}), **dict(body.get("params_override") or {})}
    df = _resolve_df(
        db,
        body.get("data_source_id") or a.data_source_id,
        body.get("inline_csv"),
        user,
    )
    started = datetime.now(UTC)
    try:
        result = run_analysis(a.kind, df, params)
    except AnalysisProcedureError as exc:
        raise _procedure_error(exc) from exc
    except Exception as exc:  # noqa: BLE001
        raise ApiError(
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            "analysis_failed_name_exc",
            f"analysis failed: {type(exc).__name__}: {exc}",
            name__=type(exc).__name__,
            exc=exc,
        ) from exc
    finished = datetime.now(UTC)

    # Persist as a Run row keyed by a synthetic experiment id so the
    # existing per-experiment Run listing works for analyses too.
    run = Run(
        experiment_id=f"analysis:{analysis_id}",
        trial_id=None,
        sequence=None,
        status="succeeded",
        started_at=started,
        finished_at=finished,
        duration_ms=(finished - started).total_seconds() * 1000,
        metrics=result.to_dict(),
        params=params,
        triggered_by="analysis",
        triggered_by_id=analysis_id,
        created_by=user.id,
        snapshot={
            "kind": a.kind,
            "data_source_id": body.get("data_source_id") or a.data_source_id,
        },
    )
    db.add(run)
    db.commit()
    db.refresh(run)
    return {
        "analysis_id": analysis_id,
        "run_id": run.id,
        "duration_ms": run.duration_ms,
        "result": result.to_dict(),
    }


@router.post("/analyses/run-once")
def run_transient_analysis(
    payload: dict[str, Any],
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    """Execute an analysis without persisting it.

    Body: ``{kind, params, inline_csv? | data_source_id?}``. Useful
    for the UI's "preview" button before saving.
    """
    kind = payload.get("kind")
    if kind not in list_kinds():
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "unknown_analysis_kind_kind_available_list_kinds",
            f"unknown analysis kind {kind!r}; available: {list_kinds()}",
            kind=kind,
            list_kinds=list_kinds(),
        )
    df = _resolve_df(db, payload.get("data_source_id"), payload.get("inline_csv"), user)
    try:
        result = run_analysis(kind, df, dict(payload.get("params") or {}))
    except AnalysisProcedureError as exc:
        raise _procedure_error(exc) from exc
    except Exception as exc:  # noqa: BLE001
        raise ApiError(
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            "analysis_failed_name_exc",
            f"analysis failed: {type(exc).__name__}: {exc}",
            name__=type(exc).__name__,
            exc=exc,
        ) from exc
    return {"kind": kind, "result": result.to_dict()}


@router.get("/analyses/{analysis_id}/results")
def list_results(
    analysis_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    limit: int = 50,
) -> list[dict]:
    """Past Run rows for this analysis (most recent first)."""
    _analysis_access(analysis_id, user, db, "viewer")
    rows = db.scalars(
        select(Run)
        .where(Run.experiment_id == f"analysis:{analysis_id}")
        .order_by(Run.created_at.desc())
        .limit(max(1, min(int(limit), 500)))
    ).all()
    return [
        {
            "run_id": r.id,
            "status": r.status,
            "started_at": r.started_at.isoformat() if r.started_at else None,
            "duration_ms": r.duration_ms,
            "metrics": r.metrics or {},
            "params": dict(r.params or {}),
        }
        for r in rows
    ]
