"""Model approvals: a gate between a model and live traffic.

Per-workspace setting ``Workspace.config["model_approvals"]``::

    {"required": bool, "approver_ids": [user id, ...]}

While ``required`` is on, putting a model in front of traffic is a request
(:class:`ModelApproval`) that an approver signs. Approvers are the workspace
admins plus the members an admin designated. Nobody signs their own request
unless no one else could. Routes live in ``api/model_approvals.py``.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import Any

from fastapi import status
from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server import mailer
from pycaret_server.api.workspaces import ADMIN_ROLES
from pycaret_server.billing import plans
from pycaret_server.db import (
    AuditLog,
    Deployment,
    DeploymentChallenger,
    ModelApproval,
    User,
    Workspace,
    WorkspaceMember,
)
from pycaret_server.errors import ApiError

_log = logging.getLogger(__name__)

SETTING_KEY = "model_approvals"
GO_LIVE = "go_live"
PROMOTE_CHALLENGER = "promote_challenger"
MAX_APPROVERS = 20
MIN_REASON = 3
MAX_TEXT = 500
READ_ONLY = frozenset({"viewer", "service_account"})

PENDING_STATUS = "pending_approval"
REJECTED_STATUS = "rejected"


# ---------------------------------------------------------------- settings


def read_settings(ws: Workspace | None) -> dict[str, Any]:
    raw = (ws.config or {}).get(SETTING_KEY) if ws is not None else None
    raw = raw if isinstance(raw, dict) else {}
    ids = [i for i in raw.get("approver_ids") or [] if isinstance(i, str)]
    return {"required": raw.get("required") is True, "approver_ids": ids}


def is_required(db: Session, workspace_id: str) -> bool:
    return read_settings(db.get(Workspace, workspace_id))["required"]


def plan_allows(db: Session, workspace_id: str) -> bool:
    _plan, limits = plans._workspace_limits(db, workspace_id)  # noqa: SLF001
    return limits is None or limits.model_approvals


def write_settings(
    db: Session, ws: Workspace, *, required: bool | None, approver_ids: list[str] | None
) -> dict[str, Any]:
    current = read_settings(ws)
    new_required = current["required"] if required is None else required
    new_ids = current["approver_ids"] if approver_ids is None else approver_ids
    if new_required and not current["required"] and not plan_allows(db, ws.id):
        raise ApiError(
            status.HTTP_402_PAYMENT_REQUIRED,
            "model_approvals_not_in_plan",
            "Requiring approval before a model goes live is not included in this workspace's retired plan. "
            "A license includes every feature (sales@mlflow.es).",
        )
    if len(new_ids) > MAX_APPROVERS:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "too_many_approvers",
            f"at most {MAX_APPROVERS} approvers",
            max=MAX_APPROVERS,
        )
    members = {
        m.user_id: m.role
        for m in db.scalars(select(WorkspaceMember).where(WorkspaceMember.workspace_id == ws.id))
    }
    for uid in new_ids:
        if uid not in members or members[uid] in READ_ONLY:
            raise ApiError(
                status.HTTP_400_BAD_REQUEST,
                "approver_must_be_member",
                "approvers must be members of this workspace who can edit",
            )
    cfg = dict(ws.config or {})
    cfg[SETTING_KEY] = {"required": bool(new_required), "approver_ids": list(dict.fromkeys(new_ids))}
    ws.config = cfg
    return read_settings(ws)


# ---------------------------------------------------------------- who signs


def approver_ids(db: Session, workspace_id: str) -> set[str]:
    """Admins plus designated approvers (members who are not read-only)."""
    ws = db.get(Workspace, workspace_id)
    designated = set(read_settings(ws)["approver_ids"])
    out: set[str] = set()
    for m in db.scalars(select(WorkspaceMember).where(WorkspaceMember.workspace_id == workspace_id)):
        if m.role in ADMIN_ROLES or (m.user_id in designated and m.role not in READ_ONLY):
            out.add(m.user_id)
    return out


def can_decide(db: Session, user: Any, workspace_id: str) -> bool:
    return bool(user.is_superuser) or user.id in approver_ids(db, workspace_id)


# ---------------------------------------------------------------- audit / notify


def audit(db: Session, row: ModelApproval | None, action: str, user: Any, payload: dict) -> None:
    """One semantic audit row (the HTTP middleware logs the raw call separately)."""
    db.add(
        AuditLog(
            workspace_id=row.workspace_id if row is not None else payload.get("workspace_id"),
            user_id=getattr(user, "id", None),
            action=action,
            method="EVENT",
            path=(f"model-approvals/{row.id}" if row is not None else "approval-settings")[:512],
            target_type="deployment" if row is not None else "workspace",
            target_id=row.deployment_id if row is not None else payload.get("workspace_id"),
            status_code=200,
            payload=payload,
        )
    )


def _fire(event: str, payload: dict) -> None:
    try:
        from pycaret_server.webhooks import fire_event_async

        fire_event_async(event, payload)
    except Exception:  # noqa: BLE001
        _log.exception("webhook %s failed", event)


def _event_payload(db: Session, row: ModelApproval) -> dict:
    d = db.get(Deployment, row.deployment_id)
    return {
        "workspace_id": row.workspace_id,
        "approval_id": row.id,
        "kind": row.kind,
        "state": row.state,
        "deployment_id": row.deployment_id,
        "endpoint_slug": d.endpoint_slug if d is not None else None,
        "model": row.model_label,
        "requested_by": row.requested_by,
        "decided_by": row.decided_by,
        "reason": row.decision_reason,
    }


def _link(row: ModelApproval) -> str | None:
    base = mailer.web_base_url()
    return f"{base}/deployments/{row.deployment_id}" if base else None


def _mail(db: Session, user_ids: set[str], subject: str, lines: list[str], row: ModelApproval) -> None:
    if not mailer.email_enabled():
        return
    for uid in user_ids:
        u = db.get(User, uid)
        if u is None or not u.email:
            continue
        try:
            text, page = mailer.notification_message(
                heading=subject, lines=lines, link=_link(row), link_label="Review in mlflow"
            )
            mailer.send_async(u.email, subject, text, page)
        except Exception:  # noqa: BLE001
            _log.exception("approval email failed")


def model_is_approved(db: Session, workspace_id: str, pipeline_id: str | None) -> bool:
    """True when an approver already signed a request for this exact model."""
    if not pipeline_id:
        return False
    return (
        db.scalar(
            select(ModelApproval.id)
            .where(
                ModelApproval.workspace_id == workspace_id,
                ModelApproval.pipeline_id == pipeline_id,
                ModelApproval.state == "approved",
            )
            .limit(1)
        )
        is not None
    )


def require_approved_for_traffic(db: Session, d: Deployment, pipeline_id: str | None) -> None:
    """While approvals are required, a challenger may answer live requests only if approved."""
    if is_required(db, d.workspace_id) and not model_is_approved(db, d.workspace_id, pipeline_id):
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "challenger_not_approved",
            "this workspace requires approval: ask for approval before this model answers requests",
        )



# ---------------------------------------------------------------- requests


def find_pending(
    db: Session, deployment_id: str, kind: str, challenger_id: str | None = None
) -> ModelApproval | None:
    q = select(ModelApproval).where(
        ModelApproval.deployment_id == deployment_id,
        ModelApproval.kind == kind,
        ModelApproval.state == "pending",
    )
    if challenger_id is not None:
        q = q.where(ModelApproval.challenger_id == challenger_id)
    return db.scalars(q).first()


def open_request(
    db: Session,
    d: Deployment,
    kind: str,
    user: Any,
    *,
    note: str | None = None,
    challenger: DeploymentChallenger | None = None,
    label: str | None = None,
    commit: bool = True,
) -> ModelApproval:
    """Create a pending request, audit it and tell the approvers."""
    existing = find_pending(db, d.id, kind, challenger.id if challenger else None)
    if existing is not None:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "approval_already_requested",
            "a request for this change is already waiting for an approver",
            approval_id=existing.id,
        )
    row = ModelApproval(
        workspace_id=d.workspace_id,
        deployment_id=d.id,
        kind=kind,
        state="pending",
        challenger_id=challenger.id if challenger else None,
        pipeline_id=challenger.pipeline_id if challenger else d.pipeline_id,
        model_label=(label or (challenger.label if challenger else None) or d.endpoint_slug)[:160],
        requested_by=getattr(user, "id", None),
        request_note=(note or None),
    )
    db.add(row)
    db.flush()
    audit(db, row, "approval.requested", user, {"kind": kind, "note": note, "slug": d.endpoint_slug})
    if commit:
        db.commit()
        db.refresh(row)
    _fire("approval.requested", _event_payload(db, row))
    who = getattr(user, "display_name", None) or getattr(user, "email", "Someone")
    _mail(
        db,
        approver_ids(db, d.workspace_id) - {getattr(user, "id", None)},
        "A model is waiting for your approval",
        [f"{who} asked to put {row.model_label} live on endpoint {d.endpoint_slug}."]
        + ([f"Note: {note}"] if note else []),
        row,
    )
    return row


def check_reason(raw: Any, *, required: bool) -> str | None:
    text = raw.strip() if isinstance(raw, str) else ""
    if len(text) > MAX_TEXT:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "field_out_of_range",
            "'reason' is too long",
            field="reason",
        )
    if required and len(text) < MIN_REASON:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "approval_reason_required",
            "a reason is required to reject",
        )
    return text or None


def decide(db: Session, row: ModelApproval, user: Any, approve: bool, reason: str | None) -> ModelApproval:
    """Approve or reject a pending request, running its effect when approved."""
    if row.state != "pending":
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "model_approval_not_pending",
            f"this request is already {row.state}",
            state=row.state,
        )
    eligible = approver_ids(db, row.workspace_id)
    if not (user.is_superuser or user.id in eligible):
        raise ApiError(
            status.HTTP_403_FORBIDDEN,
            "not_an_approver",
            "only a workspace admin or a designated approver can decide this",
        )
    if user.id == row.requested_by and (eligible - {user.id}):
        raise ApiError(
            status.HTTP_403_FORBIDDEN,
            "cannot_decide_own_request",
            "you cannot decide your own request: ask another approver",
        )
    d = db.get(Deployment, row.deployment_id)
    if d is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "deployment_not_found", "deployment not found")
    row.decided_by = user.id
    row.decided_at = datetime.now(UTC)
    row.decision_reason = reason
    if not approve:
        row.state = "rejected"
        if row.kind == GO_LIVE and d.status == PENDING_STATUS:
            d.status = REJECTED_STATUS
    else:
        row.state = "approved"
        try:
            _apply(db, row, d, user)
        except ApiError:
            db.rollback()
            raise
    audit(
        db,
        row,
        "approval.approved" if approve else "approval.rejected",
        user,
        {"kind": row.kind, "reason": reason, "slug": d.endpoint_slug, "model": row.model_label},
    )
    db.commit()
    db.refresh(row)
    _fire("approval.approved" if approve else "approval.rejected", _event_payload(db, row))
    verdict = "approved" if approve else "rejected"
    _mail(
        db,
        {row.requested_by} - {user.id} if row.requested_by else set(),
        f"Your model request was {verdict}",
        [f"{row.model_label} on endpoint {d.endpoint_slug} was {verdict}."]
        + ([f"Reason: {reason}"] if reason else []),
        row,
    )
    return row


def _apply(db: Session, row: ModelApproval, d: Deployment, user: Any) -> None:
    from pycaret_server.serving import get_registry

    from pycaret_server import validation

    if row.kind == GO_LIVE:
        validation.require_validated(
            db,
            workspace_id=d.workspace_id,
            pipeline_id=d.pipeline_id,
            version_id=d.registered_model_version_id,
            actor_id=row.requested_by,
            deployment=d,
            action="deploy",
            override_since=row.created_at,
        )
        d.status = "active"
        d.live_since = datetime.now(UTC)
        db.flush()
        get_registry().evict(d.endpoint_slug)
        _fire(
            "deployment.created",
            {
                "workspace_id": d.workspace_id,
                "deployment_id": d.id,
                "endpoint_slug": d.endpoint_slug,
                "status": d.status,
                "pipeline_id": d.pipeline_id,
                "registered_model_version_id": d.registered_model_version_id,
                "actor_user_id": row.requested_by,
            },
        )
        return
    if row.kind == PROMOTE_CHALLENGER:
        c = db.get(DeploymentChallenger, row.challenger_id) if row.challenger_id else None
        if c is None or c.deployment_id != d.id:
            row.state = "cancelled"
            db.commit()
            raise ApiError(
                status.HTTP_409_CONFLICT,
                "approval_target_gone",
                "the model of this request is no longer a challenger of the endpoint",
            )
        validation.require_validated(
            db,
            workspace_id=d.workspace_id,
            pipeline_id=c.pipeline_id,
            version_id=c.registered_model_version_id,
            actor_id=row.requested_by,
            deployment=d,
            action="rollback" if c.former_champion else "promote_challenger",
            rollback=bool(c.former_champion),
            override_since=row.created_at,
        )
        from pycaret_server.api.challengers import promote_and_report

        promote_and_report(db, d, c, user)
