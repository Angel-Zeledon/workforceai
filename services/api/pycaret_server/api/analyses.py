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
- ``GET    /analyses/{id}/results``                       past results of this analysis

Results live in finished ``jobs`` rows of kind ``analysis``: the payload
carries the input params and the result envelope (:class:`AnalysisResult`).
"""

from __future__ import annotations

import io
from datetime import UTC, datetime
from typing import Annotated, Any

import pandas as pd
from fastapi import APIRouter, Depends, status
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from pycaret_server import body_fields
from pycaret_server.analyses import (
    AnalysisProcedureError,
    AnalysisResult,
    list_kinds,
    run_analysis,
)
from pycaret_server.api.project_access import (
    ProjectRole,
    own_data_source_id,
    require_project_role,
)
from pycaret_server.api.workspaces import _require_access
from pycaret_server.auth import CurrentUser
from pycaret_server.db import Analysis, DataSource, Job, Project, get_db
from pycaret_server.errors import ApiError
from pycaret_server.safe_json import finite

router = APIRouter(tags=["analyses"])

#: ``Job.kind`` of a stored analysis result (never dispatched to a worker).
ANALYSIS_JOB_KIND = "analysis"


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


def _run(kind: str, df: pd.DataFrame, params: dict[str, Any]) -> AnalysisResult:
    """Run the procedure; every refusal is coded (the data or settings decide it)."""
    try:
        return run_analysis(kind, df, params)
    except AnalysisProcedureError as exc:
        raise _procedure_error(exc) from exc
    except Exception as exc:  # noqa: BLE001
        setting = exc.args[0] if isinstance(exc, KeyError) and exc.args else None
        if isinstance(setting, str) and setting not in params and setting not in df.columns:
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "field_required",
                f"{setting!r} is required",
                field=setting,
            ) from exc
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "analysis_failed_name_exc",
            f"analysis failed: {type(exc).__name__}: {exc}",
            name__=type(exc).__name__,
            exc=exc,
        ) from exc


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
        try:
            return pd.read_csv(io.StringIO(inline_csv))
        except (ValueError, pd.errors.ParserError) as exc:
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "analysis_data_is_not_a_readable_csv",
                "the pasted data could not be read as CSV: use a header row and "
                "comma-separated values",
            ) from exc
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
    name = body_fields.text(payload, "name", max_length=128)
    kind = body_fields.text(payload, "kind")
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
        description=body_fields.text(payload, "description"),
        kind=str(kind),
        params=body_fields.mapping(payload, "params"),
        data_source_id=own_data_source_id(
            db, p.workspace_id, body_fields.text(payload, "data_source_id")
        ),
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
        name = body_fields.text(payload, "name", max_length=128)
        if not name:
            raise ApiError(status.HTTP_400_BAD_REQUEST, "name_is_required", "name is required")
        a.name = name
    if "description" in payload:
        a.description = body_fields.text(payload, "description")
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
    db.execute(
        delete(Job).where(Job.kind == ANALYSIS_JOB_KIND, Job.correlation_id == analysis_id)
    )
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
    """Execute the analysis and keep the result.

    Body: ``{params_override?, inline_csv?, data_source_id?}``.
    Overrides merge over the persisted ``Analysis.params``.

    The result is stored as a finished ``Job`` of kind ``analysis`` whose
    ``correlation_id`` is the analysis (a ``Run`` must belong to an
    Experiment); ``run_id`` in the response is that Job's id.
    """
    body = payload or {}
    a = _analysis_access(analysis_id, user, db, "editor")
    params = {**dict(a.params or {}), **body_fields.mapping(body, "params_override")}
    data_source_id = body_fields.text(body, "data_source_id") or a.data_source_id
    df = _resolve_df(db, data_source_id, body_fields.text(body, "inline_csv"), user)
    started = datetime.now(UTC)
    result = _run(a.kind, df, params)
    finished = datetime.now(UTC)

    duration_ms = (finished - started).total_seconds() * 1000
    envelope = finite(result.to_dict())
    job = Job(
        kind=ANALYSIS_JOB_KIND,
        status="succeeded",
        correlation_id=analysis_id,
        started_at=started,
        finished_at=finished,
        payload={
            "kind": a.kind,
            "params": params,
            "data_source_id": data_source_id,
            "duration_ms": duration_ms,
            "result": envelope,
            "created_by": user.id,
        },
    )
    db.add(job)
    db.commit()
    db.refresh(job)
    return {
        "analysis_id": analysis_id,
        "run_id": job.id,
        "duration_ms": duration_ms,
        "result": envelope,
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
    kind = body_fields.text(payload, "kind")
    if kind not in list_kinds():
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "unknown_analysis_kind_kind_available_list_kinds",
            f"unknown analysis kind {kind!r}; available: {list_kinds()}",
            kind=kind,
            list_kinds=list_kinds(),
        )
    params = body_fields.mapping(payload, "params")
    df = _resolve_df(
        db,
        body_fields.text(payload, "data_source_id"),
        body_fields.text(payload, "inline_csv"),
        user,
    )
    result = _run(kind, df, params)
    return {"kind": kind, "result": finite(result.to_dict())}


@router.get("/analyses/{analysis_id}/results")
def list_results(
    analysis_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    limit: int = 50,
) -> list[dict]:
    """Past results of this analysis (most recent first)."""
    _analysis_access(analysis_id, user, db, "viewer")
    rows = db.scalars(
        select(Job)
        .where(Job.kind == ANALYSIS_JOB_KIND, Job.correlation_id == analysis_id)
        .order_by(Job.created_at.desc())
        .limit(max(1, min(int(limit), 500)))
    ).all()
    return [
        {
            "run_id": j.id,
            "status": j.status,
            "started_at": j.started_at.isoformat() if j.started_at else None,
            "duration_ms": (j.payload or {}).get("duration_ms"),
            "metrics": (j.payload or {}).get("result") or {},
            "params": dict((j.payload or {}).get("params") or {}),
        }
        for j in rows
    ]
