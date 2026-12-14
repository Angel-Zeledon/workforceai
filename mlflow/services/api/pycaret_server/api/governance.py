"""Phase 12: governance + approval workflow routes.

Endpoints:

- ``GET    /workspaces/{ws}/approvals``                 list
- ``POST   /workspaces/{ws}/approvals``                 open a new request
- ``POST   /approvals/{id}/approve``                    sign off
- ``POST   /approvals/{id}/reject``                     deny
- ``POST   /approvals/{id}/execute``                    run the gated action

The approval lifecycle is intentionally narrow for v1:

1. A user (or backend, on behalf of a user) opens an Approval row with
   the target+action+payload they want gated.
2. Approvers ``POST .../approve`` until ``len(approvals) >= required``.
3. The original requester (or any admin) calls ``execute`` — backend
   dispatches the action and marks the row ``executed``.

Phase 7's "promote to production" is the canonical use-case; the model
is open enough to extend to deployment delete, project archive, etc.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server import body_fields, validation
from pycaret_server.api.project_access import is_workspace_admin, require_workspace_writer
from pycaret_server.api.workspaces import ADMIN_ROLES, _require_access
from pycaret_server.auth import CurrentUser
from pycaret_server.db import (
    ApprovalWorkflow,
    RegisteredModel,
    RegisteredModelVersion,
    Workspace,
    WorkspaceMember,
    get_db,
)
from pycaret_server.errors import ApiError

router = APIRouter(tags=["governance"])

PROMOTE_ACTION = ("registered_model_version", "promote_to_production")
CHALLENGER_ACTION = ("deployment_challenger", "promote_challenger")
#: Gated promotions: signed by a workspace admin other than the requester.
PROMOTE_ACTIONS = (PROMOTE_ACTION, CHALLENGER_ACTION)


def min_production_approvals(db: Session, workspace_id: str) -> int:
    """Signatures a promotion to production needs at least in this workspace.

    Read from ``Workspace.config["min_production_approvals"]`` (default 1),
    so a requester cannot lower the bar by asking for fewer approvals.
    """
    ws = db.get(Workspace, workspace_id)
    raw = (ws.config or {}).get("min_production_approvals") if ws is not None else None
    try:
        return max(1, int(raw or 1))
    except (TypeError, ValueError):
        return 1


def requested_approvals(raw: Any) -> int:
    """``required_approvals`` from a request body: a whole number >= 1 (else 400)."""
    if raw is None or raw == "":
        return 1
    if isinstance(raw, bool):
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "required_approvals_must_be_an_integer",
            "required_approvals must be an integer",
        )
    try:
        value = int(raw)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "required_approvals_must_be_an_integer",
            "required_approvals must be an integer",
        ) from exc
    if value != raw and not (isinstance(raw, str) and raw.strip().isdigit()):
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "required_approvals_must_be_an_integer",
            "required_approvals must be an integer",
        )
    if value > 1000:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "field_out_of_range",
            "'required_approvals' is out of range",
            field="required_approvals",
        )
    if value < 1:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "required_approvals_must_be_at_least_1",
            "required_approvals must be at least 1",
        )
    return value


def _sole_admin(db: Session, user: Any, workspace_id: str) -> bool:
    """True when ``user`` is a workspace admin and no other member is one."""
    if not is_workspace_admin(db, user, workspace_id):
        return False
    others = db.scalars(
        select(WorkspaceMember.user_id).where(
            WorkspaceMember.workspace_id == workspace_id,
            WorkspaceMember.role.in_(ADMIN_ROLES),
            WorkspaceMember.user_id != user.id,
        )
    ).first()
    return others is None


def promotion_is_approved(db: Session, w: ApprovalWorkflow) -> bool:
    """Whether a promotion to production has the signatures it needs.

    - The requester's own signature never counts, except that in a
      workspace with a single admin, that admin may approve their own
      request (always as an explicit ``approve`` call; requests are never
      auto-signed).
    - At least one counted signature comes from a workspace admin.
    - The counted signatures reach ``required_approvals`` and the
      workspace floor.
    """
    from pycaret_server.db import User

    counted = 0
    admin_signed = False
    for sig in w.approvals or []:
        uid = (sig or {}).get("user_id")
        if not uid or "approved_at" not in (sig or {}):
            continue
        signer = db.get(User, uid)
        if signer is None:
            continue
        if uid == w.requested_by and not _sole_admin(db, signer, w.workspace_id):
            continue
        counted += 1
        admin_signed = admin_signed or is_workspace_admin(db, signer, w.workspace_id)
    needed = max(int(w.required_approvals or 1), min_production_approvals(db, w.workspace_id))
    return admin_signed and counted >= needed


def promotion_target(db: Session, workspace_id: str, version_id: str | None):
    """The version a promotion targets, only when it lives in ``workspace_id``."""
    v = db.get(RegisteredModelVersion, version_id) if version_id else None
    m = db.get(RegisteredModel, v.registered_model_id) if v is not None else None
    if v is None or m is None or m.workspace_id != workspace_id:
        raise ApiError(
            status.HTTP_404_NOT_FOUND, "target_version_not_found", "target version not found"
        )
    return v, m


def _serialise(w: ApprovalWorkflow) -> dict:
    return {
        "id": w.id,
        "workspace_id": w.workspace_id,
        "target_kind": w.target_kind,
        "target_id": w.target_id,
        "action": w.action,
        "status": w.status,
        "required_approvals": w.required_approvals,
        "approvals": list(w.approvals or []),
        "request_payload": w.request_payload,
        "requested_by": w.requested_by,
        "created_at": w.created_at.isoformat() if w.created_at else None,
        "updated_at": w.updated_at.isoformat() if w.updated_at else None,
    }


@router.get("/workspaces/{workspace_id}/approvals")
def list_approvals(
    workspace_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    status_filter: str | None = None,
) -> list[dict]:
    _require_access(user, db, workspace_id)
    q = (
        select(ApprovalWorkflow)
        .where(ApprovalWorkflow.workspace_id == workspace_id)
        .order_by(ApprovalWorkflow.created_at.desc())
    )
    if status_filter:
        q = q.where(ApprovalWorkflow.status == status_filter)
    rows = db.scalars(q).all()
    return [_serialise(w) for w in rows]


@router.post(
    "/workspaces/{workspace_id}/approvals",
    status_code=status.HTTP_201_CREATED,
)
def open_approval(
    workspace_id: str,
    payload: dict[str, Any],
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    """Body: ``{target_kind, target_id?, action, required_approvals?, request_payload?}``."""
    require_workspace_writer(user, db, workspace_id)
    target_kind = body_fields.text(payload, "target_kind", max_length=64)
    action = body_fields.text(payload, "action", max_length=64)
    target_id = body_fields.text(payload, "target_id", max_length=36)
    if not target_kind or not action:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "target_kind_action_required",
            "target_kind + action required",
        )
    required = requested_approvals(payload.get("required_approvals"))
    if (str(target_kind), str(action)) == PROMOTE_ACTION:
        promotion_target(db, workspace_id, target_id)
        required = max(required, min_production_approvals(db, workspace_id))
    w = ApprovalWorkflow(
        workspace_id=workspace_id,
        target_kind=str(target_kind),
        target_id=target_id,
        action=str(action),
        status="pending",
        required_approvals=required,
        approvals=[],
        request_payload=payload.get("request_payload"),
        requested_by=user.id,
    )
    db.add(w)
    db.commit()
    db.refresh(w)
    return _serialise(w)


def _approval_access(approval_id: str, user, db: Session) -> ApprovalWorkflow:
    w = db.get(ApprovalWorkflow, approval_id)
    if w is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "approval_not_found", "approval not found")
    # Signing, rejecting and executing are writes: read-only roles only list.
    require_workspace_writer(user, db, w.workspace_id)
    return w


@router.post("/approvals/{approval_id}/approve")
def approve(
    approval_id: str,
    payload: dict[str, Any],
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    """Add the calling user to the approvals list.

    If the row already has enough signatures, status flips to
    ``approved`` (still needs an explicit ``execute`` to take effect).
    A promotion to production can only be signed by a workspace admin, and
    not by its requester unless they are the workspace's only admin (see
    ``promotion_is_approved``).
    """
    w = _approval_access(approval_id, user, db)
    if w.status not in ("pending",):
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "approval_is_status_can_t_approve",
            f"approval is {w.status!r}, can't approve",
            status_=w.status,
        )
    is_promotion = (w.target_kind, w.action) in PROMOTE_ACTIONS
    if is_promotion:
        if not is_workspace_admin(db, user, w.workspace_id):
            raise ApiError(
                status.HTTP_403_FORBIDDEN,
                "only_a_workspace_admin_can_approve_a",
                "only a workspace admin can approve a promotion to production",
            )
        if user.id == w.requested_by and not _sole_admin(db, user, w.workspace_id):
            raise ApiError(
                status.HTTP_403_FORBIDDEN,
                "you_cannot_approve_your_own_promotion_request",
                "you cannot approve your own promotion request",
            )
    existing = list(w.approvals or [])
    if any((a or {}).get("user_id") == user.id for a in existing):
        raise ApiError(
            status.HTTP_400_BAD_REQUEST, "user_has_already_approved", "user has already approved"
        )
    existing.append(
        {
            "user_id": user.id,
            "approved_at": datetime.now(UTC).isoformat(),
            "comment": (payload or {}).get("comment"),
        }
    )
    w.approvals = existing
    if is_promotion:
        if promotion_is_approved(db, w):
            w.status = "approved"
    elif len(existing) >= int(w.required_approvals or 1):
        w.status = "approved"
    db.commit()
    db.refresh(w)
    return _serialise(w)


@router.post("/approvals/{approval_id}/reject")
def reject(
    approval_id: str,
    payload: dict[str, Any],
    user: CurrentUser,  # noqa: ARG001 — used by _approval_access
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    w = _approval_access(approval_id, user, db)
    if w.status not in ("pending", "approved"):
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "approval_is_status_can_t_reject",
            f"approval is {w.status!r}, can't reject",
            status_=w.status,
        )
    w.status = "rejected"
    existing = list(w.approvals or [])
    existing.append(
        {
            "user_id": user.id,
            "rejected_at": datetime.now(UTC).isoformat(),
            "comment": (payload or {}).get("comment"),
        }
    )
    w.approvals = existing
    db.commit()
    db.refresh(w)
    return _serialise(w)


@router.post("/approvals/{approval_id}/execute")
def execute(
    approval_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    """Run the gated action. The dispatcher is a thin registry — each
    (target_kind, action) wires up to a callback.

    v1 supports ``registered_model_version.promote_to_production`` —
    flips the version to ``production`` via the registry endpoint's
    logic. Other actions register themselves over time.
    """
    w = _approval_access(approval_id, user, db)
    if w.status != "approved":
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "approval_is_status_must_be_approved_first",
            f"approval is {w.status!r}, must be ``approved`` first",
            status_=w.status,
        )
    if (w.target_kind, w.action) in PROMOTE_ACTIONS and not promotion_is_approved(db, w):
        # Rows approved under the old rules (auto-signed requester) or whose
        # signer has since lost the admin role do not pass.
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "this_promotion_needs_an_approval_from_a",
            "this promotion needs an approval from a workspace admin other than the requester",
        )
    try:
        _dispatch_action(db, w, user.id)
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001
        raise ApiError(
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            "action_failed_name_exc",
            f"action failed: {type(exc).__name__}: {exc}",
            name__=type(exc).__name__,
            exc=exc,
        ) from exc
    w.status = "executed"
    db.commit()
    db.refresh(w)
    return _serialise(w)


def _dispatch_action(db: Session, w: ApprovalWorkflow, executor_user_id: str) -> None:
    """Tiny dispatch table for governed actions.

    Add new entries here as Phase 12 grows. Each branch's contract is
    "raise on failure, return on success" — the wrapping endpoint
    converts exceptions to HTTP errors.
    """
    if (w.target_kind, w.action) == PROMOTE_ACTION:
        # The target must belong to the approval's workspace, or a request
        # opened elsewhere could promote another tenant's version.
        v, m = promotion_target(db, w.workspace_id, w.target_id)
        validation.require_validated_for_version(
            db,
            v,
            w.workspace_id,
            actor_id=w.requested_by,
            action="registry_production",
            override_since=w.created_at,
            label=m.name,
        )
        # Archive any current production version, then flip.
        others = db.scalars(
            select(RegisteredModelVersion).where(
                RegisteredModelVersion.registered_model_id == m.id,
                RegisteredModelVersion.status == "production",
                RegisteredModelVersion.id != v.id,
            )
        ).all()
        for old in others:
            old.status = "archived"
        v.status = "production"
        v.promoted_by = executor_user_id
        v.promoted_at = datetime.now(UTC)
        m.current_version_id = v.id
        return
    if (w.target_kind, w.action) == CHALLENGER_ACTION:
        from pycaret_server import challengers
        from pycaret_server.db import Deployment, DeploymentChallenger

        c = db.get(DeploymentChallenger, w.target_id) if w.target_id else None
        d = db.get(Deployment, c.deployment_id) if c is not None else None
        if c is None or d is None or d.workspace_id != w.workspace_id:
            raise ApiError(
                status.HTTP_404_NOT_FOUND, "challenger_not_found", "challenger not found"
            )
        validation.require_validated(
            db,
            workspace_id=d.workspace_id,
            pipeline_id=c.pipeline_id,
            version_id=c.registered_model_version_id,
            actor_id=w.requested_by,
            deployment=d,
            action="rollback" if c.former_champion else "promote_challenger",
            rollback=bool(c.former_champion),
            override_since=w.created_at,
        )
        challengers.promote_now(db, d, c, executor_user_id)
        return
    raise ApiError(
        status.HTTP_400_BAD_REQUEST,
        "no_handler_for_target_kind_target_kind",
        f"no handler for (target_kind={w.target_kind!r}, action={w.action!r})",
        target_kind=w.target_kind,
        action=w.action,
    )
