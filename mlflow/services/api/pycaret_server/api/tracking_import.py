"""Import runs from another tracking server or from W&B export files.

Routes under ``/api/v1`` (tag ``tracking-import``):

  POST /workspaces/{ws}/tracking/imports/mlflow   read a server that speaks the MLflow REST protocol
  POST /workspaces/{ws}/tracking/imports/wandb    a runs-table CSV and / or history JSON files
  GET  /workspaces/{ws}/tracking/imports          the workspace's import jobs (newest first)
  GET  /tracking/imports/{id}                     one job

Each import is a background job (queued, running, then succeeded, partial or failed) with
counts. A token or password in the request is used by the job only and never stored.
See ``tracking/importer.py`` for the source client and the mapping.
"""

from __future__ import annotations

import os
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any

from fastapi import APIRouter, Depends, File, Form, Request, UploadFile, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from pycaret_server import demo
from pycaret_server.api.project_access import require_project_role, visible_project_ids
from pycaret_server.api.tracking import _reads, _writes
from pycaret_server.api.workspaces import _require_access
from pycaret_server.auth import CurrentUser
from pycaret_server.auth.workspace_binding import bound_workspace_id
from pycaret_server.config import get_settings
from pycaret_server.db import Project, TrackingImport, get_db
from pycaret_server.errors import ApiError
from pycaret_server.tracking import import_wandb, importer
from pycaret_server.tracking import service as svc

router = APIRouter(tags=["tracking-import"])
Db = Annotated[Session, Depends(get_db)]

_DEMO = demo.Limit("run_import", "Importing runs is not available in the demo.")
_MAX_FILES = 200
_MAX_CSV_ROWS = 50_000


class MlflowImportIn(BaseModel):
    """Where to read from and what to bring over."""

    url: str = Field(max_length=1000, description="Address of the server (https://host[:port][/prefix]).")
    token: str | None = Field(
        default=None, max_length=4096, repr=False, description="Bearer token; used for this job only, never stored."
    )
    username: str | None = Field(default=None, max_length=256, repr=False)
    password: str | None = Field(default=None, max_length=512, repr=False)
    project_id: str = Field(max_length=64, description="Project that receives the experiments.")
    experiment_names: list[Annotated[str, Field(min_length=1, max_length=128)]] | None = Field(
        default=None, max_length=100, description="Only these experiments (default: all)."
    )
    max_runs: int = Field(default=1000, ge=1, le=5000)
    include_artifacts: bool = False
    include_models: bool = False


def _view(j: TrackingImport) -> dict[str, Any]:
    return {
        "id": j.id,
        "workspace_id": j.workspace_id,
        "project_id": j.project_id,
        "kind": j.kind,
        "source": j.source or "",
        "status": j.status,
        "options": j.options or {},
        "counts": j.counts or {},
        "error": j.error,
        "created_by": j.created_by,
        "started_at": j.started_at,
        "finished_at": j.finished_at,
        "created_at": j.created_at,
    }


def _admit(db: Session, user: Any, ws: str, project_id: str) -> Project:
    """Demo block, project editor in this workspace, one job at a time, the per-day count."""
    if demo.is_demo(user):
        raise demo.restricted(_DEMO)
    project = require_project_role(db, user, project_id, "editor")
    if project.workspace_id != ws:
        raise ApiError(status.HTTP_404_NOT_FOUND, "tracking_project_not_found", "project not found", name=project_id)
    importer.mark_stale(db, ws)
    busy = db.scalar(
        select(func.count())
        .select_from(TrackingImport)
        .where(TrackingImport.workspace_id == ws, TrackingImport.status.in_(("queued", "running")))
    )
    if busy:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "tracking_import_busy",
            "an import is already running in this workspace",
        )
    base = get_settings().tracking_max_imports_per_day
    # The evaluation cap (5 a day) applies on top of the install's own per-day setting.
    per_day = svc.workspace_cap(db, ws, "max_tracking_imports_per_day", base) if base > 0 else 0
    if per_day > 0:
        since = datetime.now(UTC) - timedelta(days=1)
        n = db.scalar(
            select(func.count())
            .select_from(TrackingImport)
            .where(TrackingImport.workspace_id == ws, TrackingImport.created_at >= since)
        )
        if int(n or 0) >= per_day:
            raise ApiError(
                status.HTTP_429_TOO_MANY_REQUESTS,
                "tracking_import_limit_per_day",
                f"this workspace can start at most {per_day} imports a day",
                max=per_day,
                headers={"Retry-After": "3600"},
            )
    return project


def _launch(db: Session, job: TrackingImport, secret: dict[str, Any], user: Any) -> dict[str, Any]:
    secret["bound"] = bound_workspace_id(db)
    importer.start(job.id, secret)
    db.expire_all()
    fresh = db.get(TrackingImport, job.id)
    assert fresh is not None
    return _view(fresh)


@router.post(
    "/workspaces/{workspace_id}/tracking/imports/mlflow",
    status_code=status.HTTP_201_CREATED,
    summary="Import runs from a server that speaks the MLflow REST protocol",
)
def import_from_server(
    workspace_id: str, payload: MlflowImportIn, request: Request, user: CurrentUser, db: Db
) -> dict[str, Any]:
    """Start a background job that reads experiments, runs, metric history and (optionally) files and models.

    The token is used by the job only. Private and loopback addresses are refused unless the
    operator allows them.
    """
    _writes(request, user)
    _admit(db, user, workspace_id, payload.project_id)
    base, shown = importer.clean_source_url(payload.url)
    job = TrackingImport(
        workspace_id=workspace_id,
        project_id=payload.project_id,
        kind="mlflow",
        source=shown[:1024],
        status="queued",
        options={
            "experiment_names": payload.experiment_names or [],
            "max_runs": payload.max_runs,
            "include_artifacts": payload.include_artifacts,
            "include_models": payload.include_models,
        },
        counts={},
        created_by=user.id,
    )
    db.add(job)
    db.commit()
    secret = {"base": base, "token": payload.token, "username": payload.username, "password": payload.password}
    return _launch(db, job, secret, user)


async def _read(f: UploadFile, cap: int, left: list[int]) -> bytes:
    data = await f.read(min(cap, left[0]) + 1)
    if len(data) > min(cap, left[0]):
        mb = max(1, cap // (1024 * 1024))
        raise ApiError(
            status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            "tracking_import_file_too_large",
            f"the files are larger than {mb} MB in total",
            max_mb=mb,
        )
    left[0] -= len(data)
    return data


@router.post(
    "/workspaces/{workspace_id}/tracking/imports/wandb",
    status_code=status.HTTP_201_CREATED,
    summary="Import runs from W&B export files",
)
async def import_from_files(
    workspace_id: str,
    request: Request,
    user: CurrentUser,
    db: Db,
    project_id: Annotated[str, Form(max_length=64)],
    runs_csv: Annotated[UploadFile | None, File()] = None,
    history: Annotated[list[UploadFile] | None, File()] = None,
) -> dict[str, Any]:
    """Read a runs-table CSV and / or history JSON files (see ``tracking/import_wandb.py``).

    Files are parsed with the standard library under caps on bytes, rows and columns; a bad
    file is a coded 422 before any job starts.
    """
    _writes(request, user)
    s = get_settings()
    cap = s.tracking_import_upload_bytes
    history = [h for h in (history or []) if h.filename]
    if runs_csv is not None and not runs_csv.filename:
        runs_csv = None
    if runs_csv is None and not history:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "tracking_import_files_required",
            "send a runs CSV, history JSON files, or both",
        )
    if len(history) > _MAX_FILES:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "tracking_import_too_many_rows",
            "too many files",
            max=_MAX_FILES,
        )
    _admit(db, user, workspace_id, project_id)
    max_runs = max(1, int(s.tracking_import_max_runs * svc.plan_scale(db, workspace_id)))
    left = [cap]
    runs: list[import_wandb.WandbRun] = []
    names: list[str] = []
    if runs_csv is not None:
        runs = import_wandb.parse_runs_csv(await _read(runs_csv, cap, left), max_rows=_MAX_CSV_ROWS)
        names.append(_safe_name(runs_csv.filename))
    files: list[tuple[str, bytes]] = []
    for h in history:
        files.append((_safe_name(h.filename), await _read(h, cap, left)))
        names.append(files[-1][0])
    points = import_wandb.parse_history(files) if files else {}
    job = TrackingImport(
        workspace_id=workspace_id,
        project_id=project_id,
        kind="wandb",
        source=", ".join(names)[:1024],
        status="queued",
        options={"max_runs": max_runs, "files": names[:50]},
        counts={},
        created_by=user.id,
    )
    db.add(job)
    db.commit()
    return _launch(db, job, {"runs": runs, "history": points}, user)


def _safe_name(name: str | None) -> str:
    base = os.path.basename((name or "file").replace("\\", "/"))
    return "".join(c for c in base if ord(c) >= 32)[:120] or "file"


@router.get(
    "/workspaces/{workspace_id}/tracking/imports",
    summary="List the workspace's import jobs",
)
def list_imports(workspace_id: str, request: Request, user: CurrentUser, db: Db) -> list[dict[str, Any]]:
    """Newest first (at most 50); jobs of projects the caller cannot see are left out."""
    _reads(request, user)
    _require_access(user, db, workspace_id)
    importer.mark_stale(db, workspace_id)
    visible = visible_project_ids(db, user, workspace_id)
    q = select(TrackingImport).where(TrackingImport.workspace_id == workspace_id)
    if visible is not None:
        q = q.where(TrackingImport.project_id.in_(visible))
    rows = db.scalars(q.order_by(TrackingImport.created_at.desc()).limit(50)).all()
    return [_view(r) for r in rows]


@router.get("/tracking/imports/{import_id}", summary="One import job")
def get_import(import_id: str, user: CurrentUser, db: Db) -> dict[str, Any]:
    """Status and counts of an import job (404 when it is not visible to the caller)."""
    missing = ApiError(status.HTTP_404_NOT_FOUND, "tracking_import_not_found", "import not found")
    job = db.get(TrackingImport, import_id)
    if job is None:
        raise missing
    try:
        _require_access(user, db, job.workspace_id)
        visible = visible_project_ids(db, user, job.workspace_id)
    except ApiError as err:
        raise missing from err
    if visible is not None and job.project_id not in visible:
        raise missing
    return _view(job)
