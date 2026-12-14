"""Keep a saved query or pivot as a versioned dataset, once or on a schedule.

  POST   /workspaces/{ws}/queries/saved/{id}/materialize   make a recipe from a saved query (and run it)
  POST   /workspaces/{ws}/pivots/{id}/materialize          the same for a saved pivot
  GET    /workspaces/{ws}/materializations                 recipes (filter by source)
  GET    /workspaces/{ws}/materializations/{id}            one recipe
  PATCH  /workspaces/{ws}/materializations/{id}            rename, parameters, row limit
  DELETE /workspaces/{ws}/materializations/{id}            delete the recipe (the dataset and its versions stay)
  POST   /workspaces/{ws}/materializations/{id}/run        run it now (writes the next version when data changed)
  PUT    /workspaces/{ws}/materializations/{id}/schedule   off | hourly | daily | weekly (UTC)
  POST   /workspaces/{ws}/materializations/{id}/take-over  run it as me from now on
  GET    /workspaces/{ws}/materializations/{id}/versions   the dataset's versions

Every run executes as the recipe's owner. The dataset keeps the row-security policies of the
dataset the query or pivot reads, so reading through the copy shows no more than the source.
"""

from __future__ import annotations

from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from pycaret_server.api.project_access import require_workspace_writer
from pycaret_server.api.workspaces import ADMIN_ROLES, _require_access
from pycaret_server.audit import record_event
from pycaret_server.auth import CurrentUser
from pycaret_server.db import DataSource, SavedQuery, get_db
from pycaret_server.errors import ApiError
from pycaret_server.requests import jobs, limits, materialize
from pycaret_server.requests.models import Materialization

router = APIRouter(tags=["materialize"])

Frequency = Literal["off", "hourly", "daily", "weekly"]


class MaterializeBody(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    params: dict[str, Any] = Field(default_factory=dict)
    row_limit: int | None = Field(default=None, ge=1, le=10_000_000)
    run_now: bool = True
    frequency: Frequency = "off"
    hour: int | None = Field(default=None, ge=0, le=23)
    weekday: int | None = Field(default=None, ge=0, le=6)


class MaterializePatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    params: dict[str, Any] | None = None
    row_limit: int | None = Field(default=None, ge=1, le=10_000_000)
    enabled: bool | None = None


class ScheduleBody(BaseModel):
    frequency: Frequency
    hour: int | None = Field(default=None, ge=0, le=23)
    weekday: int | None = Field(default=None, ge=0, le=6)


# ------------------------------------------------------------------ helpers


def _get(db: Session, workspace_id: str, mat_id: str) -> Materialization:
    m = db.get(Materialization, mat_id)
    if m is None or m.workspace_id != workspace_id:
        raise ApiError(
            status.HTTP_404_NOT_FOUND,
            "materialization_not_found",
            "that dataset recipe does not exist",
        )
    return m


def _may_change(user: Any, db: Session, m: Materialization) -> None:
    mem = require_workspace_writer(user, db, m.workspace_id)
    if user.is_superuser or m.owner_id == user.id or (mem is not None and mem.role in ADMIN_ROLES):
        return
    raise ApiError(
        status.HTTP_403_FORBIDDEN,
        "materialization_owner_only",
        "only the owner of this recipe or a workspace admin can change it",
    )


def _source_name(db: Session, m: Materialization) -> str | None:
    if m.source_kind == "query":
        q = db.get(SavedQuery, m.source_id)
        return q.name if q else None
    from pycaret_server.pivot.models import SavedPivot

    p = db.get(SavedPivot, m.source_id)
    return p.name if p else None


def serialise(db: Session, m: Materialization) -> dict[str, Any]:
    from pycaret_server.api.data_refresh import next_run_at
    from pycaret_server.db import User

    ds = db.get(DataSource, m.data_source_id) if m.data_source_id else None
    job = jobs.job_of(db, m)
    owner = db.get(User, m.owner_id) if m.owner_id else None
    return {
        "id": m.id,
        "workspace_id": m.workspace_id,
        "name": m.name,
        "source": {"kind": m.source_kind, "id": m.source_id, "name": _source_name(db, m)},
        "params": m.params or {},
        "row_limit": m.row_limit,
        "data_source": {"id": ds.id, "name": ds.name} if ds else None,
        "owner": {"id": owner.id, "name": owner.display_name or owner.email} if owner else None,
        "request_id": m.request_id,
        "schedule": {
            "frequency": m.frequency,
            "enabled": bool(job and job.enabled),
            "cron": (job.schedule or {}).get("cron") if job else None,
            "next_run_at": next_run_at(job.schedule, job.enabled) if job else None,
        },
        "last": {
            "at": m.last_run_at,
            "status": m.last_status,
            "error": m.last_error,
            "error_code": m.last_error_code,
            "version": m.last_version,
            "rows": m.last_rows,
        },
        "run_count": m.run_count,
        "enabled": m.enabled,
        "created_at": m.created_at,
    }


def _name_taken() -> ApiError:
    return ApiError(
        status.HTTP_409_CONFLICT,
        "materialization_name_taken",
        "a dataset recipe with this name already exists",
    )


def _audit(
    db: Session, request: Request, user: Any, m: Materialization, action: str, **payload: Any
) -> None:
    record_event(
        db,
        f"materialization.{action}",
        request=request,
        user_id=user.id,
        workspace_id=m.workspace_id,
        target_type="materialization",
        target_id=m.id,
        payload={"source_kind": m.source_kind, "source_id": m.source_id, **payload},
    )


def _create(
    db: Session,
    request: Request,
    user: Any,
    workspace_id: str,
    kind: str,
    source_id: str,
    default_name: str,
    body: MaterializeBody,
) -> dict[str, Any]:
    require_workspace_writer(user, db, workspace_id)
    limits.check_materialization_quota(db, workspace_id)
    name = (body.name or default_name).strip()[:120]
    if db.scalar(
        select(Materialization.id).where(
            Materialization.workspace_id == workspace_id, Materialization.name == name
        )
    ):
        raise _name_taken()
    m = Materialization(
        workspace_id=workspace_id,
        name=name,
        source_kind=kind,
        source_id=source_id,
        params=body.params or None,
        row_limit=body.row_limit,
        frequency="off",
        owner_id=user.id,
    )
    db.add(m)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise _name_taken() from exc
    _audit(db, request, user, m, "create", frequency=body.frequency)
    db.commit()
    outcome = None
    if body.run_now:
        mat_id = m.id
        try:
            outcome = materialize.run(db, m, user, request=request, trigger="manual")
        except Exception:
            # A recipe that cannot even run once is not kept: fix the source and try again.
            db.rollback()
            gone = db.get(Materialization, mat_id)
            if gone is not None:
                db.delete(gone)
                db.commit()
            raise
    if body.frequency != "off":
        jobs.set_schedule(db, m, user, body.frequency, body.hour, body.weekday)
    db.refresh(m)
    return {**serialise(db, m), "outcome": outcome.as_dict() if outcome else None}


# ------------------------------------------------------------------ routes


@router.post(
    "/workspaces/{workspace_id}/queries/saved/{query_id}/materialize",
    status_code=status.HTTP_201_CREATED,
)
def materialize_query(
    workspace_id: str,
    query_id: str,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    body: MaterializeBody | None = None,
) -> dict[str, Any]:
    """Keep this saved query's result as a dataset: versioned, once or on a schedule (runs as you)."""
    body = body or MaterializeBody()
    _require_access(user, db, workspace_id)
    q = db.get(SavedQuery, query_id)
    if q is None or q.workspace_id != workspace_id:
        raise ApiError(
            status.HTTP_404_NOT_FOUND, "saved_query_not_found", "that saved query does not exist"
        )
    return _create(db, request, user, workspace_id, "query", q.id, q.name, body)


@router.post(
    "/workspaces/{workspace_id}/pivots/{pivot_id}/materialize", status_code=status.HTTP_201_CREATED
)
def materialize_pivot(
    workspace_id: str,
    pivot_id: str,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    body: MaterializeBody | None = None,
) -> dict[str, Any]:
    """Keep this saved pivot's table as a dataset: versioned, once or on a schedule (runs as you)."""
    from pycaret_server.pivot.models import SavedPivot

    body = body or MaterializeBody()
    _require_access(user, db, workspace_id)
    p = db.get(SavedPivot, pivot_id)
    if p is None or p.workspace_id != workspace_id:
        raise ApiError(status.HTTP_404_NOT_FOUND, "pivot_not_found", "pivot not found")
    return _create(db, request, user, workspace_id, "pivot", p.id, p.name, body)


@router.get("/workspaces/{workspace_id}/materializations")
def list_materializations(
    workspace_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    source_kind: Annotated[Literal["query", "pivot"] | None, Query()] = None,
    source_id: Annotated[str | None, Query(max_length=64)] = None,
) -> dict[str, Any]:
    _require_access(user, db, workspace_id)
    q = select(Materialization).where(Materialization.workspace_id == workspace_id)
    if source_kind:
        q = q.where(Materialization.source_kind == source_kind)
    if source_id:
        q = q.where(Materialization.source_id == source_id)
    rows = db.scalars(q.order_by(Materialization.created_at.desc()).limit(500)).all()
    from pycaret_server.billing import plans

    _plan, lim = plans._workspace_limits(db, workspace_id)  # noqa: SLF001
    return {
        "items": [serialise(db, m) for m in rows],
        "usage": {
            "used": limits.materialization_count(db, workspace_id),
            "max": getattr(lim, "max_materializations", None) if lim is not None else None,
            "max_rows": getattr(lim, "max_materialize_rows", None) if lim is not None else None,
        },
    }


@router.get("/workspaces/{workspace_id}/materializations/{mat_id}")
def get_materialization(
    workspace_id: str, mat_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> dict[str, Any]:
    _require_access(user, db, workspace_id)
    return serialise(db, _get(db, workspace_id, mat_id))


@router.patch("/workspaces/{workspace_id}/materializations/{mat_id}")
def patch_materialization(
    workspace_id: str,
    mat_id: str,
    body: MaterializePatch,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    m = _get(db, workspace_id, mat_id)
    _may_change(user, db, m)
    data = body.model_dump(exclude_unset=True)
    if data.get("name"):
        m.name = data["name"].strip()
    if "params" in data:
        m.params = data["params"] or None
    if "row_limit" in data:
        m.row_limit = data["row_limit"]
    if "enabled" in data and data["enabled"] is not None:
        m.enabled = bool(data["enabled"])
    _audit(db, request, user, m, "edit", fields=sorted(data))
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise _name_taken() from exc
    return serialise(db, m)


@router.delete(
    "/workspaces/{workspace_id}/materializations/{mat_id}", status_code=status.HTTP_204_NO_CONTENT
)
def delete_materialization(
    workspace_id: str,
    mat_id: str,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> None:
    """Delete the recipe and its schedule. The dataset and every version already written stay."""
    m = _get(db, workspace_id, mat_id)
    _may_change(user, db, m)
    _audit(db, request, user, m, "delete")
    jobs.drop_schedule(db, m)
    db.delete(m)
    db.commit()


@router.post("/workspaces/{workspace_id}/materializations/{mat_id}/run")
def run_materialization(
    workspace_id: str,
    mat_id: str,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Run now, as the recipe's owner; a new version is written only when the data changed."""
    require_workspace_writer(user, db, workspace_id)
    m = _get(db, workspace_id, mat_id)
    owner = _owner(db, m, user)
    outcome = materialize.run(db, m, owner, request=request, trigger="manual")
    _audit(db, request, user, m, "run", status=outcome.status, version=outcome.version)
    db.commit()
    return {**serialise(db, m), "outcome": outcome.as_dict()}


def _owner(db: Session, m: Materialization, caller: Any) -> Any:
    from pycaret_server.db import User

    owner = db.get(User, m.owner_id) if m.owner_id else None
    if owner is None or not owner.is_active:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "materialize_owner_missing",
            "the owner of this dataset recipe no longer exists; take it over to run it as yourself",
        )
    return owner


@router.put("/workspaces/{workspace_id}/materializations/{mat_id}/schedule")
def set_schedule(
    workspace_id: str,
    mat_id: str,
    body: ScheduleBody,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    m = _get(db, workspace_id, mat_id)
    _may_change(user, db, m)
    jobs.set_schedule(db, m, user, body.frequency, body.hour, body.weekday)
    _audit(db, request, user, m, "schedule", frequency=body.frequency)
    db.commit()
    return serialise(db, m)


@router.post("/workspaces/{workspace_id}/materializations/{mat_id}/take-over")
def take_over(
    workspace_id: str,
    mat_id: str,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Run the recipe as yourself from now on (the new owner must be able to write datasets)."""
    m = _get(db, workspace_id, mat_id)
    require_workspace_writer(user, db, workspace_id)
    materialize.check_owner(db, m, user)
    m.owner_id = user.id
    _audit(db, request, user, m, "take_over")
    db.commit()
    return serialise(db, m)


@router.get("/workspaces/{workspace_id}/materializations/{mat_id}/versions")
def versions(
    workspace_id: str, mat_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> dict[str, Any]:
    from pycaret_server.dataval import versions as dv

    _require_access(user, db, workspace_id)
    m = _get(db, workspace_id, mat_id)
    ds = db.get(DataSource, m.data_source_id) if m.data_source_id else None
    if ds is None:
        return {"items": [], "data_source_id": None}
    items = []
    for v in dv.list_versions(db, ds):
        row = dv.serialise(v)
        marker = (v.schema_json or {}).get("materialized") or {}
        row["truncated"] = bool(marker.get("truncated"))
        items.append(row)
    return {"items": items, "data_source_id": ds.id}
