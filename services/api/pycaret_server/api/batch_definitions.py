"""Saved batch jobs: a named way of scoring a file, re-run with a new file.

- ``GET/POST /deployments/{ref}/batch-definitions``
- ``PATCH/DELETE /batch-definitions/{id}``
- ``POST /batch-definitions/{id}/run``   multipart ``file``; queues a normal batch job
- ``GET  /batch-definitions/{id}/runs``  its history (the usual batch jobs)
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, File, Request, UploadFile, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from pycaret_server import body_fields
from pycaret_server.api.batch_predictions import _get_deployment, _queue_batch_job
from pycaret_server.api.batch_predictions import _serialise as _serialise_batch
from pycaret_server.api.project_access import require_workspace_writer
from pycaret_server.api.workspaces import _require_access
from pycaret_server.auth import CurrentUser
from pycaret_server.db import BatchJobDefinition, BatchPrediction, get_db
from pycaret_server.errors import ApiError
from pycaret_server.ratelimit import enforce_limit

router = APIRouter(tags=["batch-predictions"])

MAX_PER_DEPLOYMENT = 20


def _serialise(s: BatchJobDefinition) -> dict:
    return {
        "id": s.id,
        "workspace_id": s.workspace_id,
        "deployment_id": s.deployment_id,
        "name": s.name,
        "description": s.description,
        "ignore_extra_columns": (s.options or {}).get("ignore_extra_columns") is not False,
        "run_count": s.run_count,
        "last_run_at": s.last_run_at.isoformat() if s.last_run_at else None,
        "created_at": s.created_at.isoformat() if s.created_at else None,
        "created_by": s.created_by,
    }


def _get(db: Session, definition_id: str) -> BatchJobDefinition:
    s = db.get(BatchJobDefinition, definition_id)
    if s is None:
        raise ApiError(
            status.HTTP_404_NOT_FOUND, "batch_definition_not_found", "saved batch job not found"
        )
    return s


def _name(payload: dict, *, required: bool) -> str | None:
    name = body_fields.text(payload, "name", max_length=120)
    if required and not (name and name.strip()):
        raise ApiError(
            status.HTTP_400_BAD_REQUEST, "batch_definition_name_required", "a name is required"
        )
    return name.strip() if name else None


def _flag(payload: dict) -> bool | None:
    v = payload.get("ignore_extra_columns")
    if v is not None and not isinstance(v, bool):
        raise body_fields.invalid("ignore_extra_columns")
    return v


@router.get("/deployments/{deployment_ref}/batch-definitions", summary="Saved batch jobs")
def list_definitions(
    deployment_ref: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> list[dict]:
    d = _get_deployment(db, deployment_ref)
    _require_access(user, db, d.workspace_id)
    rows = db.scalars(
        select(BatchJobDefinition)
        .where(BatchJobDefinition.deployment_id == d.id)
        .order_by(BatchJobDefinition.created_at)
    )
    return [_serialise(s) for s in rows]


@router.post(
    "/deployments/{deployment_ref}/batch-definitions",
    status_code=status.HTTP_201_CREATED,
    summary="Save a batch job",
)
def create_definition(
    deployment_ref: str,
    payload: dict[str, Any],
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    """Body: ``{name, description?, ignore_extra_columns?}``."""
    d = _get_deployment(db, deployment_ref)
    require_workspace_writer(user, db, d.workspace_id)
    name = _name(payload, required=True)
    count = db.scalar(
        select(func.count(BatchJobDefinition.id)).where(BatchJobDefinition.deployment_id == d.id)
    )
    if (count or 0) >= MAX_PER_DEPLOYMENT:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "batch_definition_limit",
            f"at most {MAX_PER_DEPLOYMENT} saved batch jobs per endpoint",
            max=MAX_PER_DEPLOYMENT,
        )
    flag = _flag(payload)
    s = BatchJobDefinition(
        workspace_id=d.workspace_id,
        deployment_id=d.id,
        name=name,
        description=body_fields.text(payload, "description", max_length=500),
        options={"ignore_extra_columns": True if flag is None else flag},
        created_by=user.id,
    )
    db.add(s)
    db.commit()
    db.refresh(s)
    return _serialise(s)


@router.patch("/batch-definitions/{definition_id}", summary="Change a saved batch job")
def patch_definition(
    definition_id: str,
    payload: dict[str, Any],
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    s = _get(db, definition_id)
    require_workspace_writer(user, db, s.workspace_id)
    if "name" in payload:
        s.name = _name(payload, required=True)
    if "description" in payload:
        s.description = body_fields.text(payload, "description", max_length=500)
    flag = _flag(payload)
    if flag is not None:
        s.options = {**(s.options or {}), "ignore_extra_columns": flag}
    db.commit()
    db.refresh(s)
    return _serialise(s)


@router.delete(
    "/batch-definitions/{definition_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a saved batch job",
)
def delete_definition(
    definition_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> None:
    s = _get(db, definition_id)
    require_workspace_writer(user, db, s.workspace_id)
    db.delete(s)
    db.commit()


@router.post(
    "/batch-definitions/{definition_id}/run",
    status_code=status.HTTP_202_ACCEPTED,
    summary="Score a file with a saved batch job",
)
async def run_definition(
    definition_id: str,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    file: Annotated[UploadFile, File(...)],
) -> dict:
    """Queues a normal batch job (poll ``GET /batch-jobs/{id}``) tagged with this definition."""
    s = _get(db, definition_id)
    d = _get_deployment(db, s.deployment_id)
    require_workspace_writer(user, db, d.workspace_id)
    enforce_limit(request, "batch-definition-run", user.id, 20, 60)
    b = await _queue_batch_job(
        db, d, user, file, (s.options or {}).get("ignore_extra_columns") is not False
    )
    b.options = {**(b.options or {}), "definition_id": s.id}
    s.run_count = (s.run_count or 0) + 1
    s.last_run_at = datetime.now(UTC)
    db.commit()
    db.refresh(b)
    return {**_serialise_batch(b), "definition_id": s.id}


@router.get("/batch-definitions/{definition_id}/runs", summary="History of a saved batch job")
def list_runs(
    definition_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    limit: int = 50,
) -> list[dict]:
    s = _get(db, definition_id)
    _require_access(user, db, s.workspace_id)
    recent = db.scalars(
        select(BatchPrediction)
        .where(BatchPrediction.deployment_id == s.deployment_id)
        .order_by(BatchPrediction.created_at.desc())
        .limit(500)
    )
    mine = [b for b in recent if (b.options or {}).get("definition_id") == s.id]
    return [_serialise_batch(b) for b in mine[: max(1, min(limit, 200))]]
