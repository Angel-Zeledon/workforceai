"""Model approvals: settings, inbox, history and decisions.

- ``GET/PUT /workspaces/{ws}/approval-settings``   require approval + approvers
- ``GET     /workspaces/{ws}/model-approvals``      inbox (``?state=``)
- ``GET     /deployments/{id}/model-approvals``     history of one endpoint
- ``POST    /model-approvals/{id}/approve|reject``  decide (approvers only)
- ``POST    /deployments/{id}/approval-requests``   ask again after a rejection
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server import body_fields, model_approvals as svc
from pycaret_server.api.deployments import _get_internal_deployment
from pycaret_server.api.project_access import require_workspace_writer
from pycaret_server.api.workspaces import ADMIN_ROLES, _require_access, _require_admin
from pycaret_server.auth import CurrentUser
from pycaret_server.db import (
    ModelApproval,
    User,
    Workspace,
    WorkspaceMember,
    get_db,
)
from pycaret_server.errors import ApiError

router = APIRouter(tags=["model-approvals"])

STATES = ("pending", "approved", "rejected", "cancelled")


def _person(db: Session, uid: str | None) -> dict | None:
    u = db.get(User, uid) if uid else None
    if u is None:
        return None
    return {"id": u.id, "name": u.display_name or u.email, "email": u.email}


def _serialise(db: Session, a: ModelApproval, viewer: Any = None) -> dict:
    return {
        "id": a.id,
        "workspace_id": a.workspace_id,
        "deployment_id": a.deployment_id,
        "kind": a.kind,
        "state": a.state,
        "model_label": a.model_label,
        "challenger_id": a.challenger_id,
        "request_note": a.request_note,
        "requested_by": _person(db, a.requested_by),
        "decided_by": _person(db, a.decided_by),
        "decided_at": a.decided_at.isoformat() if a.decided_at else None,
        "decision_reason": a.decision_reason,
        "created_at": a.created_at.isoformat() if a.created_at else None,
        "can_decide": bool(
            viewer is not None
            and a.state == "pending"
            and svc.can_decide(db, viewer, a.workspace_id)
            and (
                viewer.id != a.requested_by
                or not (svc.approver_ids(db, a.workspace_id) - {viewer.id})
            )
        ),
    }


def _settings_view(db: Session, ws: Workspace) -> dict:
    cfg = svc.read_settings(ws)
    ids = svc.approver_ids(db, ws.id)
    admins = {
        m.user_id
        for m in db.scalars(select(WorkspaceMember).where(WorkspaceMember.workspace_id == ws.id))
        if m.role in ADMIN_ROLES
    }
    approvers = []
    for uid in sorted(ids):
        p = _person(db, uid)
        if p is not None:
            approvers.append({**p, "kind": "admin" if uid in admins else "designated"})
    return {
        "required": cfg["required"],
        "approver_ids": cfg["approver_ids"],
        "approvers": approvers,
        "plan_allows": svc.plan_allows(db, ws.id),
    }


def _workspace(db: Session, workspace_id: str) -> Workspace:
    ws = db.get(Workspace, workspace_id)
    if ws is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "workspace_not_found", "workspace not found")
    return ws


@router.get("/workspaces/{workspace_id}/approval-settings", summary="Approval settings")
def get_settings(
    workspace_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> dict:
    _require_access(user, db, workspace_id)
    return _settings_view(db, _workspace(db, workspace_id))


@router.put(
    "/workspaces/{workspace_id}/approval-settings",
    summary="Require approval before a model goes live (workspace admins)",
)
def put_settings(
    workspace_id: str,
    payload: dict[str, Any],
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    """Body: ``{required?: bool, approver_ids?: [user id]}``. Admins are always approvers."""
    _require_admin(user, db, workspace_id)
    ws = _workspace(db, workspace_id)
    required = payload.get("required")
    if required is not None and not isinstance(required, bool):
        raise body_fields.invalid("required")
    ids = payload.get("approver_ids")
    if ids is not None and not (isinstance(ids, list) and all(isinstance(i, str) for i in ids)):
        raise body_fields.invalid("approver_ids")
    before = svc.read_settings(ws)
    after = svc.write_settings(db, ws, required=required, approver_ids=ids)
    svc.audit(
        db,
        None,
        "approval_settings.changed",
        user,
        {"workspace_id": ws.id, "before": before, "after": after},
    )
    db.commit()
    return _settings_view(db, ws)


@router.get("/workspaces/{workspace_id}/model-approvals", summary="Approval requests")
def list_workspace(
    workspace_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    state: str | None = None,
    limit: int = 100,
) -> list[dict]:
    _require_access(user, db, workspace_id)
    q = select(ModelApproval).where(ModelApproval.workspace_id == workspace_id)
    if state in STATES:
        q = q.where(ModelApproval.state == state)
    rows = db.scalars(q.order_by(ModelApproval.created_at.desc()).limit(max(1, min(limit, 200))))
    return [_serialise(db, a, user) for a in rows]


@router.get("/deployments/{deployment_id}/model-approvals", summary="Approval history of an endpoint")
def list_deployment(
    deployment_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> list[dict]:
    d = _get_internal_deployment(db, deployment_id)
    _require_access(user, db, d.workspace_id)
    rows = db.scalars(
        select(ModelApproval)
        .where(ModelApproval.deployment_id == d.id)
        .order_by(ModelApproval.created_at.desc())
        .limit(200)
    )
    return [_serialise(db, a, user) for a in rows]


def _get(db: Session, user: Any, approval_id: str) -> ModelApproval:
    a = db.get(ModelApproval, approval_id)
    if a is None:
        raise ApiError(
            status.HTTP_404_NOT_FOUND, "model_approval_not_found", "approval request not found"
        )
    _require_access(user, db, a.workspace_id)
    return a


@router.post("/model-approvals/{approval_id}/approve", summary="Approve a request")
def approve(
    approval_id: str,
    payload: dict[str, Any],
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    """Body: ``{reason?}``. The change takes effect now (a new endpoint goes live)."""
    a = _get(db, user, approval_id)
    reason = svc.check_reason((payload or {}).get("reason"), required=False)
    return _serialise(db, svc.decide(db, a, user, True, reason), user)


@router.post("/model-approvals/{approval_id}/reject", summary="Reject a request")
def reject(
    approval_id: str,
    payload: dict[str, Any],
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    """Body: ``{reason}`` (3 to 500 characters, mandatory)."""
    a = _get(db, user, approval_id)
    reason = svc.check_reason((payload or {}).get("reason"), required=True)
    return _serialise(db, svc.decide(db, a, user, False, reason), user)


@router.post(
    "/deployments/{deployment_id}/approval-requests",
    status_code=status.HTTP_201_CREATED,
    summary="Ask for approval again after a rejection",
)
def request_again(
    deployment_id: str,
    payload: dict[str, Any],
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    d = _get_internal_deployment(db, deployment_id)
    require_workspace_writer(user, db, d.workspace_id)
    if d.status != svc.REJECTED_STATUS:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "deployment_not_rejected",
            "only a rejected endpoint can be sent for approval again",
        )
    note = body_fields.text(payload or {}, "note", max_length=svc.MAX_TEXT)
    d.status = svc.PENDING_STATUS
    row = svc.open_request(db, d, svc.GO_LIVE, user, note=note, label=d.endpoint_slug)
    return _serialise(db, row, user)
