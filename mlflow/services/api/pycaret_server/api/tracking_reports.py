"""Shareable reports of tracked runs: versioned documents with live charts and tables.

Routes under ``/api/v1`` (tag ``tracking-reports``):

  GET    /workspaces/{ws}/tracking/reports        list, newest update first
  POST   /workspaces/{ws}/tracking/reports        create (version 1)
  GET    /tracking/reports/{id}                   current version
  PUT    /tracking/reports/{id}                   save: adds a version unless nothing changed
  DELETE /tracking/reports/{id}
  GET    /tracking/reports/{id}/versions          newest first
  GET    /tracking/reports/{id}/versions/{n}
  GET    /tracking/reports/{id}/export            ?format=html|pdf&version=N, as a download

Any workspace member reads; writing needs a role that is not read-only. An export
only shows the runs its caller may read.
"""

from __future__ import annotations

import re
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Request, status
from fastapi.responses import Response
from pydantic import BaseModel
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from pycaret_server import demo
from pycaret_server.api.project_access import own_project_id, require_workspace_writer
from pycaret_server.api.tracking import _reads, _writes
from pycaret_server.api.workspaces import _require_access
from pycaret_server.auth import CurrentUser
from pycaret_server.config import get_settings
from pycaret_server.db import (
    TrackingReport,
    TrackingReportVersion,
    Workspace,
    WorkspaceMember,
    get_db,
)
from pycaret_server.errors import ApiError
from pycaret_server.tracking import reports as rep
from pycaret_server.tracking import service as svc

router = APIRouter(tags=["tracking-reports"])
Db = Annotated[Session, Depends(get_db)]

_DEMO = demo.Limit("run_reports", "Reports are not available in the demo.")


class ReportCreate(BaseModel):
    title: str = ""
    project_id: str | None = None
    content: Any = None


class ReportSave(BaseModel):
    title: str = ""
    content: Any = None
    note: str | None = None


def _not_found() -> ApiError:
    return ApiError(status.HTTP_404_NOT_FOUND, "tracking_report_not_found", "report not found")


def _load(db: Session, user: Any, report_id: str, *, write: bool) -> TrackingReport:
    """The report, or 404 for a missing one and for one of a workspace the caller is not in."""
    r = db.get(TrackingReport, report_id)
    if r is None:
        raise _not_found()
    if not user.is_superuser:
        member = db.scalar(
            select(WorkspaceMember.user_id).where(
                WorkspaceMember.workspace_id == r.workspace_id, WorkspaceMember.user_id == user.id
            )
        )
        if member is None:
            raise _not_found()
    if write:
        if demo.is_demo(user):
            raise demo.restricted(_DEMO)
        require_workspace_writer(user, db, r.workspace_id)
    return r


def _workspace(db: Session, user: Any, workspace_id: str) -> Workspace:
    ws = db.get(Workspace, workspace_id)
    if ws is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "workspace_not_found", "workspace not found")
    _require_access(user, db, ws.id)
    return ws


@router.get("/workspaces/{workspace_id}/tracking/reports", summary="List the reports of a workspace")
def list_reports(
    workspace_id: str,
    request: Request,
    user: CurrentUser,
    db: Db,
    project_id: Annotated[str | None, Query(description="Only reports of this project.")] = None,
) -> list[dict[str, Any]]:
    """Reports of a workspace, newest update first."""
    _reads(request, user)
    ws = _workspace(db, user, workspace_id)
    q = select(TrackingReport).where(TrackingReport.workspace_id == ws.id)
    if project_id:
        q = q.where(TrackingReport.project_id == project_id)
    q = q.order_by(TrackingReport.updated_at.desc(), TrackingReport.id).limit(1000)
    return [rep.summary(r) for r in db.scalars(q)]


@router.post(
    "/workspaces/{workspace_id}/tracking/reports",
    status_code=status.HTTP_201_CREATED,
    summary="Create a report (version 1)",
)
def create_report(
    workspace_id: str, body: ReportCreate, request: Request, user: CurrentUser, db: Db
) -> dict[str, Any]:
    """Create a report; the content is validated block by block."""
    ws = _workspace(db, user, workspace_id)
    if demo.is_demo(user):
        raise demo.restricted(_DEMO)
    require_workspace_writer(user, db, ws.id)
    _writes(request, user)
    title = rep.clean_title(body.title)
    content = rep.parse_content(body.content)
    pid = own_project_id(db, user, ws.id, body.project_id)
    svc.check_workspace_cap(
        db,
        ws.id,
        "reports",
        get_settings().tracking_max_reports_per_workspace,
        select(func.count()).select_from(TrackingReport).where(TrackingReport.workspace_id == ws.id),
    )
    r, v = rep.create(db, user, ws.id, pid, title, content)
    return rep.full(r, v)


@router.get("/tracking/reports/{report_id}", summary="Get a report (current version)")
def get_report(report_id: str, request: Request, user: CurrentUser, db: Db) -> dict[str, Any]:
    """The report with the content of its current version."""
    _reads(request, user)
    r = _load(db, user, report_id, write=False)
    return rep.full(r, rep.version_of(db, r.id, r.current_version))


@router.put("/tracking/reports/{report_id}", summary="Save a report (adds a version)")
def save_report(
    report_id: str, body: ReportSave, request: Request, user: CurrentUser, db: Db
) -> dict[str, Any]:
    """Add a version; the same title and content as the current one change nothing."""
    r = _load(db, user, report_id, write=True)
    _writes(request, user)
    title = rep.clean_title(body.title)
    content = rep.parse_content(body.content)
    note = rep.clean_note(body.note)
    try:
        r, v = rep.save(db, user, r, title, content, note)
    except IntegrityError:
        db.rollback()
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "tracking_report_conflict",
            "the report was saved by someone else at the same time; reload it and try again",
        ) from None
    return rep.full(r, v)


@router.delete(
    "/tracking/reports/{report_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Delete a report"
)
def delete_report(report_id: str, request: Request, user: CurrentUser, db: Db) -> Response:
    """Delete a report and all its versions."""
    r = _load(db, user, report_id, write=True)
    _writes(request, user)
    db.execute(delete(TrackingReportVersion).where(TrackingReportVersion.report_id == r.id))
    db.delete(r)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/tracking/reports/{report_id}/versions", summary="Versions of a report, newest first")
def list_versions(report_id: str, request: Request, user: CurrentUser, db: Db) -> list[dict[str, Any]]:
    """Version numbers with title, note, author and date (no content)."""
    _reads(request, user)
    r = _load(db, user, report_id, write=False)
    rows = db.scalars(
        select(TrackingReportVersion)
        .where(TrackingReportVersion.report_id == r.id)
        .order_by(TrackingReportVersion.version.desc())
    )
    return [rep.version_info(v) for v in rows]


@router.get("/tracking/reports/{report_id}/versions/{version}", summary="One version of a report")
def get_version(
    report_id: str, version: int, request: Request, user: CurrentUser, db: Db
) -> dict[str, Any]:
    """A saved version with its content."""
    _reads(request, user)
    r = _load(db, user, report_id, write=False)
    v = rep.version_of(db, r.id, version)
    return {**rep.version_info(v), "content": v.content}


def _slug(title: str) -> str:
    s = re.sub(r"[^A-Za-z0-9]+", "-", title).strip("-").lower()
    return s[:60] or "report"


@router.get("/tracking/reports/{report_id}/export", summary="Download a report as HTML or PDF")
def export_report(
    report_id: str,
    request: Request,
    user: CurrentUser,
    db: Db,
    format: Annotated[str, Query(pattern="^(html|pdf)$", description="html or pdf")] = "html",  # noqa: A002
    version: Annotated[int | None, Query(ge=1, description="Version to export (default: current).")] = None,
) -> Response:
    """A self-contained file with the numbers read now, only for runs the caller can read."""
    _reads(request, user)
    r = _load(db, user, report_id, write=False)
    v = rep.version_of(db, r.id, version or r.current_version)
    lang = "es" if request.headers.get("accept-language", "").lower().startswith("es") else "en"
    name = f"{_slug(v.title)}-v{v.version}.{format}"
    headers = {"Content-Disposition": f'attachment; filename="{name}"', "Cache-Control": "no-store"}
    if format == "pdf":
        data = rep.render_pdf(db, user, v.title, v.version, v.created_at, v.content, lang)
        return Response(data, media_type="application/pdf", headers=headers)
    doc = rep.render_html(db, user, v.title, v.version, v.created_at, v.content, lang)
    headers["Content-Security-Policy"] = rep.CSP
    headers["X-Content-Type-Options"] = "nosniff"
    return Response(doc, media_type="text/html; charset=utf-8", headers=headers)
