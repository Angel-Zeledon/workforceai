"""Audit-log viewer routes.

Two surfaces:

- ``GET /admin/audit-logs``                  — installation-wide, superuser only.
- ``GET /workspaces/{workspace_id}/audit-logs`` — workspace-scoped, workspace
  admin or superuser.

Both support pagination (``limit``, ``offset``) + filters
(``action``, ``user_id``, ``target_type``, ``target_id``, ``since``, ``until``).

Reads are not themselves audited (that would be infinite recursion once the
admin opens the viewer). The middleware that *writes* rows lives in
``pycaret_server.audit``.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated

from typing import Literal

from fastapi import APIRouter, Depends, Query, Request, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import and_, select
from sqlalchemy.orm import Session

from pycaret_server import audit, audit_export
from pycaret_server.api.workspaces import _require_admin, _require_owner_or_admin
from pycaret_server.auth import CurrentUser
from pycaret_server.auth.deps import require_admin as superuser_required
from pycaret_server.db import AuditLog, User, Workspace, get_db
from pycaret_server.billing.plans import require_team_feature
from pycaret_server.config import get_settings
from pycaret_server.errors import ApiError
from pycaret_server.ratelimit import enforce_limit

router = APIRouter(tags=["audit-logs"])


class AuditLogRead(BaseModel):
    id: str
    workspace_id: str | None
    user_id: str | None
    user_email: str | None = None
    action: str
    method: str
    path: str
    target_type: str | None
    target_id: str | None
    status_code: int | None
    payload: dict | None
    ip_address: str | None
    user_agent: str | None
    created_at: datetime


def _serialise(row: AuditLog, emails: dict[str, str] | None = None) -> AuditLogRead:
    return AuditLogRead(
        id=row.id,
        workspace_id=row.workspace_id,
        user_id=row.user_id,
        user_email=(emails or {}).get(row.user_id) if row.user_id else None,
        action=row.action,
        method=row.method,
        path=row.path,
        target_type=row.target_type,
        target_id=row.target_id,
        status_code=row.status_code,
        payload=dict(row.payload) if row.payload else None,
        ip_address=row.ip_address,
        user_agent=row.user_agent,
        created_at=row.created_at,
    )


def _serialise_all(db: Session, rows) -> list[AuditLogRead]:
    """Serialise rows, resolving each actor's email in one query (no N+1)."""
    ids = {r.user_id for r in rows if r.user_id}
    emails: dict[str, str] = {}
    if ids:
        emails = dict(db.execute(select(User.id, User.email).where(User.id.in_(ids))).all())
    return [_serialise(r, emails) for r in rows]


def _apply_filters(
    stmt,
    *,
    action: str | None,
    user_id: str | None,
    target_type: str | None,
    target_id: str | None,
    since: datetime | None,
    until: datetime | None,
):
    """Append optional filter clauses."""
    conds = []
    if action:
        conds.append(AuditLog.action == action)
    if user_id:
        conds.append(AuditLog.user_id == user_id)
    if target_type:
        conds.append(AuditLog.target_type == target_type)
    if target_id:
        conds.append(AuditLog.target_id == target_id)
    if since:
        conds.append(AuditLog.created_at >= since)
    if until:
        conds.append(AuditLog.created_at <= until)
    return stmt.where(and_(*conds)) if conds else stmt


@router.get(
    "/admin/audit-logs",
    response_model=list[AuditLogRead],
    dependencies=[Depends(superuser_required)],
)
def list_audit_logs_admin(
    db: Annotated[Session, Depends(get_db)],
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
    action: str | None = None,
    user_id: str | None = None,
    workspace_id: str | None = None,
    target_type: str | None = None,
    target_id: str | None = None,
    since: datetime | None = None,
    until: datetime | None = None,
) -> list[AuditLogRead]:
    """Installation-wide audit log, superuser only."""
    stmt = select(AuditLog)
    stmt = _apply_filters(
        stmt,
        action=action,
        user_id=user_id,
        target_type=target_type,
        target_id=target_id,
        since=since,
        until=until,
    )
    if workspace_id:
        stmt = stmt.where(AuditLog.workspace_id == workspace_id)
    stmt = stmt.order_by(AuditLog.created_at.desc()).limit(limit).offset(offset)
    rows = db.scalars(stmt).all()
    return _serialise_all(db, rows)


@router.get(
    "/workspaces/{workspace_id}/audit-logs",
    response_model=list[AuditLogRead],
)
def list_audit_logs_for_workspace(
    workspace_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
    action: str | None = None,
    user_id: str | None = None,
    target_type: str | None = None,
    target_id: str | None = None,
    since: datetime | None = None,
    until: datetime | None = None,
) -> list[AuditLogRead]:
    """Workspace-scoped audit log, workspace admin or superuser."""
    if db.get(Workspace, workspace_id) is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "workspace_not_found", "workspace not found")
    _require_admin(user, db, workspace_id)

    stmt = select(AuditLog).where(audit_export.workspace_scope(workspace_id))
    stmt = _apply_filters(
        stmt,
        action=action,
        user_id=user_id,
        target_type=target_type,
        target_id=target_id,
        since=since,
        until=until,
    )
    stmt = stmt.order_by(AuditLog.created_at.desc()).limit(limit).offset(offset)
    rows = db.scalars(stmt).all()
    return _serialise_all(db, rows)


# ------------------------------------------------------------ export + retention


@router.get(
    "/workspaces/{workspace_id}/audit-logs/export",
    response_class=StreamingResponse,
    responses={
        200: {
            "description": "The audit log as a download. Headers `X-Export-Rows` and "
            "`X-Export-Truncated` say how many rows follow and whether the cap cut it short.",
            "content": {"text/csv": {}, "application/x-ndjson": {}},
        }
    },
)
def export_audit_logs(
    workspace_id: str,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    format: Annotated[Literal["csv", "jsonl"], Query()] = "csv",
    action: str | None = None,
    user_id: str | None = None,
    since: datetime | None = None,
    until: datetime | None = None,
    limit: Annotated[int | None, Query(ge=1, description="Lower the row cap for this export.")] = None,
) -> StreamingResponse:
    """Download the workspace audit log as CSV or JSON lines (Team plan, workspace admin).

    Same filters as the list endpoint. Streamed newest first and capped at
    `PYCARET_AUDIT_EXPORT_MAX_ROWS`; every export is itself recorded.
    """
    if db.get(Workspace, workspace_id) is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "workspace_not_found", "workspace not found")
    _require_admin(user, db, workspace_id)
    if getattr(request.state, "api_key_id", None) and not getattr(
        request.state, "api_key_workspace_id", None
    ):  # a personal key reaches every workspace of its user: only a bound key may export
        raise ApiError(
            status.HTTP_403_FORBIDDEN,
            "this_endpoint_needs_an_interactive_session_api",
            "this endpoint needs an interactive session or a workspace-bound API key",
        )
    require_team_feature(db, workspace_id, "Audit export")
    settings = get_settings()
    enforce_limit(request, "audit-export", user.id, settings.audit_export_per_hour, 3600)
    cap = min(limit or settings.audit_export_max_rows, settings.audit_export_max_rows)
    where = audit_export.filtered(
        workspace_id, action=action, user_id=user_id, since=since, until=until
    )
    total = audit_export.count_rows(db, where)
    rows = min(total, cap)
    audit.record_event(
        db,
        "audit.export",
        request=request,
        user_id=user.id,
        workspace_id=workspace_id,
        target_type="workspace",
        target_id=workspace_id,
        payload={
            "format": format,
            "rows": rows,
            "truncated": total > cap,
            "filters": {
                "action": action,
                "user_id": user_id,
                "since": since.isoformat() if since else None,
                "until": until.isoformat() if until else None,
            },
        },
    )
    db.commit()
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    media = "text/csv; charset=utf-8" if format == "csv" else "application/x-ndjson"
    return StreamingResponse(
        audit_export.stream(where, format, cap),
        media_type=media,
        headers={
            "Content-Disposition": f'attachment; filename="audit-log-{stamp}.{format}"',
            "X-Export-Rows": str(rows),
            "X-Export-Truncated": "true" if total > cap else "false",
            "Cache-Control": "no-store",
        },
    )


class AuditRetention(BaseModel):
    days: int | None = Field(
        default=None,
        ge=audit_export.RETENTION_MIN_DAYS,
        le=audit_export.RETENTION_MAX_DAYS,
        description="Delete this workspace's audit rows older than this many days; null keeps them.",
    )


@router.get("/workspaces/{workspace_id}/audit-retention", response_model=AuditRetention)
def get_audit_retention(
    workspace_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> AuditRetention:
    """How long the workspace keeps its audit log (workspace admin)."""
    ws = db.get(Workspace, workspace_id)
    if ws is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "workspace_not_found", "workspace not found")
    _require_admin(user, db, workspace_id)
    return AuditRetention(days=audit_export.retention_days(ws))


@router.put("/workspaces/{workspace_id}/audit-retention", response_model=AuditRetention)
def put_audit_retention(
    workspace_id: str,
    payload: AuditRetention,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> AuditRetention:
    """Set (or clear) the audit retention window, 30 to 3650 days (Team plan, workspace admin)."""
    ws = db.get(Workspace, workspace_id)
    if ws is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "workspace_not_found", "workspace not found")
    _require_owner_or_admin(user, db, workspace_id)
    require_team_feature(db, workspace_id, "Audit retention")
    config = dict(ws.config or {})
    before = config.get(audit_export.RETENTION_KEY)
    if payload.days is None:
        config.pop(audit_export.RETENTION_KEY, None)
    else:
        config[audit_export.RETENTION_KEY] = payload.days
    ws.config = config
    audit.record_event(
        db,
        "audit.retention.update",
        request=request,
        user_id=user.id,
        workspace_id=workspace_id,
        target_type="workspace",
        target_id=workspace_id,
        payload={"from_days": before, "to_days": payload.days},
    )
    db.commit()
    return AuditRetention(days=payload.days)
