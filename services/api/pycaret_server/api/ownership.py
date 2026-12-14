"""Workspace ownership transfer (GTM-5).

The owner of a workspace is ``Workspace.created_by``: limits, storage and the
owned-workspace cap are counted on it. This module moves it between people
the way hosted products do:

  GET    /workspaces/{id}/ownership                    who owns it, pending transfer
  GET    /workspaces/{id}/ownership/impact             what a transfer changes (owner)
  POST   /workspaces/{id}/ownership/transfers          propose a transfer (owner)
  GET    /workspaces/{id}/ownership/transfers          history (workspace admins)
  DELETE /workspaces/{id}/ownership/transfers/{tid}    cancel a pending transfer
  POST   /workspaces/{id}/ownership/recover            superuser: owner is gone
  GET    /workspace-transfers                          transfers waiting for me
  GET    /workspace-transfers/{tid}                    one transfer
  POST   /workspace-transfers/{tid}/accept             become the owner
  POST   /workspace-transfers/{tid}/decline            refuse

A transfer waits 7 days for the recipient. On accept the recipient becomes the
owner, the previous owner becomes an admin (or leaves, if they chose to), and
the previous owner's API keys bound to this workspace are revoked. Connections
and secrets the previous owner created stay in the workspace (they belong to it,
encrypted, never readable through the API); they are only listed so the new
owner can re-enter or rotate them. Nothing secret is ever copied or returned.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request, status
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from pycaret_server import audit, mailer
from pycaret_server.api.workspaces import _require_access, _require_admin
from pycaret_server.auth import CurrentUser
from pycaret_server.config import get_settings
from pycaret_server.db import (
    ApiKey,
    Connection,
    Secret,
    User,
    Workspace,
    WorkspaceMember,
    WorkspaceOwnershipTransfer,
    get_db,
)
from pycaret_server.demo import as_utc
from pycaret_server.errors import ApiError
from pycaret_server.ratelimit import enforce_limit

TAG = "workspace-ownership"
router = APIRouter(prefix="/workspaces/{workspace_id}/ownership", tags=[TAG])
incoming_router = APIRouter(prefix="/workspace-transfers", tags=[TAG])

#: How long the recipient has to accept.
TRANSFER_TTL = timedelta(days=7)


# ---------------------------------------------------------------- schemas


class TransferRead(BaseModel):
    id: str
    workspace_id: str
    workspace_name: str
    from_user_id: str
    from_name: str
    to_user_id: str | None
    to_email: str
    leave_workspace: bool
    status: str = Field(description="pending, accepted, declined, cancelled or expired.")
    expires_at: str
    created_at: str
    resolved_at: str | None


class OwnershipRead(BaseModel):
    owner_user_id: str | None
    owner_name: str | None
    owner_email: str | None
    owner_active: bool
    you_are_owner: bool
    can_transfer: bool = Field(description="The caller is the owner or a superuser.")
    can_recover: bool = Field(description="The owner is gone and the caller is a superuser.")
    pending: TransferRead | None


class ImpactItem(BaseModel):
    id: str
    name: str
    kind: str | None = None
    prefix: str | None = None


class ImpactRead(BaseModel):
    api_keys_to_revoke: list[ImpactItem]
    connections_to_reconnect: list[ImpactItem]
    secrets_to_replace: list[ImpactItem]
    expires_in_days: int


class ProposeRequest(BaseModel):
    to_user_id: str | None = Field(default=None, description="A current member of the workspace.")
    to_email: EmailStr | None = Field(
        default=None, description="Anyone, with or without an account yet."
    )
    leave_workspace: bool = Field(
        default=False, description="The previous owner leaves instead of staying as admin."
    )
    confirm_impact: bool = Field(
        default=False,
        description="Must be true: the caller has seen the impact (keys revoked, secrets to redo).",
    )


class RecoverRequest(BaseModel):
    user_id: str = Field(description="An active member who becomes the owner.")
    reason: str = Field(min_length=10, max_length=500, description="Kept in the audit log.")


# ---------------------------------------------------------------- helpers


def _now() -> datetime:
    return datetime.now(UTC)


def _name(u: User | None) -> str:
    if u is None:
        return ""
    return u.display_name or u.email


def _ws_or_404(db: Session, workspace_id: str) -> Workspace:
    ws = db.get(Workspace, workspace_id)
    if ws is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "workspace_not_found", "workspace not found")
    return ws


def _is_owner(user: User, ws: Workspace) -> bool:
    return ws.created_by == user.id


def _require_owner(user: User, ws: Workspace, db: Session) -> None:
    # Membership first: a key bound to another workspace, or an annotator, never gets as
    # far as the owner check (and so never learns who owns what).
    _require_access(user, db, ws.id)
    if user.is_superuser or _is_owner(user, ws):
        return
    raise ApiError(
        status.HTTP_403_FORBIDDEN,
        "workspace_owner_required",
        "only the workspace owner can do this",
    )


def _owner_gone(owner: User | None) -> bool:
    return owner is None or not owner.is_active


def expire_stale(db: Session, workspace_id: str | None = None) -> None:
    """Mark pending transfers past their expiry as ``expired``."""
    q = update(WorkspaceOwnershipTransfer).where(
        WorkspaceOwnershipTransfer.status == "pending",
        WorkspaceOwnershipTransfer.expires_at < _now(),
    )
    if workspace_id is not None:
        q = q.where(WorkspaceOwnershipTransfer.workspace_id == workspace_id)
    db.execute(
        q.values(status="expired", resolved_at=_now()).execution_options(
            synchronize_session=False
        )
    )


def _pending(db: Session, workspace_id: str) -> WorkspaceOwnershipTransfer | None:
    expire_stale(db, workspace_id)
    return db.scalar(
        select(WorkspaceOwnershipTransfer).where(
            WorkspaceOwnershipTransfer.workspace_id == workspace_id,
            WorkspaceOwnershipTransfer.status == "pending",
        )
    )


def _is_recipient(user: User, t: WorkspaceOwnershipTransfer) -> bool:
    """The transfer was meant for this person: same account, or same verified email."""
    if t.to_user_id is not None and t.to_user_id == user.id:
        return True
    return bool(user.email_verified_at) and user.email.strip().lower() == t.to_email


def _read(db: Session, t: WorkspaceOwnershipTransfer) -> TransferRead:
    ws = db.get(Workspace, t.workspace_id)
    return TransferRead(
        id=t.id,
        workspace_id=t.workspace_id,
        workspace_name=ws.name if ws else "",
        from_user_id=t.from_user_id,
        from_name=_name(db.get(User, t.from_user_id)),
        to_user_id=t.to_user_id,
        to_email=t.to_email,
        leave_workspace=t.leave_workspace,
        status=t.status,
        expires_at=as_utc(t.expires_at).isoformat(),  # type: ignore[union-attr]
        created_at=as_utc(t.created_at).isoformat(),  # type: ignore[union-attr]
        resolved_at=as_utc(t.resolved_at).isoformat() if t.resolved_at else None,
    )


def compute_impact(db: Session, ws: Workspace, owner: User | None) -> dict[str, list[dict[str, Any]]]:
    """What changes for the previous owner's things. Names only, never values."""
    if owner is None:
        return {"api_keys": [], "connections": [], "secrets": []}
    keys = db.scalars(
        select(ApiKey).where(
            ApiKey.workspace_id == ws.id,
            ApiKey.user_id == owner.id,
            ApiKey.revoked_at.is_(None),
        )
    ).all()
    conns = db.scalars(
        select(Connection).where(Connection.workspace_id == ws.id, Connection.created_by == owner.id)
    ).all()
    secs = db.scalars(
        select(Secret).where(Secret.workspace_id == ws.id, Secret.created_by == owner.id)
    ).all()
    return {
        "api_keys": [{"id": k.id, "name": k.name, "prefix": k.prefix} for k in keys],
        "connections": [{"id": c.id, "name": c.name, "kind": c.kind} for c in conns],
        "secrets": [{"id": s.id, "name": s.name, "kind": s.kind} for s in secs],
    }


# ---------------------------------------------------------------- email (English, then Spanish)


def _send(to: str, subject: str, en: list[str], es: list[str], link: str | None, *, cta=None) -> None:
    """One message with an English part and a Spanish part (no per-user language is stored)."""
    heading = subject.split(" / ")[0]
    label_en, label_es = cta or ("Open in mymlflow", "Abrir en mymlflow")
    paragraphs = [*en, "-", *es]
    text = "\n".join(en) + "\n\n" + "\n".join(es)
    if link:
        text += f"\n\n{label_en} / {label_es}: {link}"
    page = mailer.render_html(
        heading=heading,
        paragraphs=paragraphs,
        cta=(f"{label_en} / {label_es}", link) if link else None,
    )
    mailer.send_async(to, subject, text + "\n", page)


def _mail_proposed(t: WorkspaceOwnershipTransfer, ws_name: str, from_name: str) -> None:
    link = f"{mailer.web_base_url()}/workspace-transfers/{t.id}"
    days = TRANSFER_TTL.days
    _send(
        t.to_email,
        f"{from_name} wants to hand you the workspace {ws_name} / "
        f"{from_name} quiere traspasarte el espacio {ws_name}",
        [
            f"{from_name} wants to make you the owner of the mymlflow workspace \"{ws_name}\".",
            f"Review it and accept within {days} days. If you do nothing, nothing changes.",
        ],
        [
            f"{from_name} quiere que seas el propietario del espacio de trabajo \"{ws_name}\" de mymlflow.",
            f"Revisalo y acepta en un maximo de {days} dias. Si no haces nada, no cambia nada.",
        ],
        link,
        cta=("Review the transfer", "Revisar el traspaso"),
    )


def _mail_result(to: str, kind: str, ws_name: str, who: str) -> None:
    """``kind``: accepted, declined, cancelled, recovered."""
    en = {
        "accepted": f"{who} accepted the ownership of \"{ws_name}\".",
        "declined": f"{who} declined the ownership of \"{ws_name}\". You are still the owner.",
        "cancelled": f"The ownership transfer of \"{ws_name}\" was cancelled by {who}.",
        "recovered": f"{who} is now the owner of \"{ws_name}\" (assigned by support).",
    }[kind]
    es = {
        "accepted": f"{who} acepto la propiedad de \"{ws_name}\".",
        "declined": f"{who} rechazo la propiedad de \"{ws_name}\". Sigues siendo el propietario.",
        "cancelled": f"{who} cancelo el traspaso de \"{ws_name}\".",
        "recovered": f"{who} es ahora el propietario de \"{ws_name}\" (asignado por soporte).",
    }[kind]
    _send(
        to,
        f"Workspace ownership: {kind} / Propiedad del espacio: {kind}",
        [en],
        [es],
        mailer.web_base_url() or None,
    )


# ---------------------------------------------------------------- workspace routes


@router.get(
    "",
    response_model=OwnershipRead,
    summary="Who owns a workspace",
    description="The owner, whether that account is still active, and the pending transfer, if any.",
)
def get_ownership(
    workspace_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> OwnershipRead:
    ws = _ws_or_404(db, workspace_id)
    _require_access(user, db, ws.id)
    owner = db.get(User, ws.created_by)
    gone = _owner_gone(owner)
    pending = _pending(db, ws.id)
    db.commit()
    return OwnershipRead(
        owner_user_id=owner.id if owner else None,
        owner_name=_name(owner) if owner and not gone else None,
        owner_email=owner.email if owner and not gone else None,
        owner_active=not gone,
        you_are_owner=_is_owner(user, ws),
        can_transfer=bool(user.is_superuser or _is_owner(user, ws)) and not gone,
        can_recover=bool(user.is_superuser) and gone,
        pending=_read(db, pending) if pending else None,
    )


@router.get(
    "/impact",
    response_model=ImpactRead,
    summary="What a transfer changes",
    description=(
        "Lists what happens to the owner's things: workspace API keys that will be revoked, and "
        "connections and secrets they created that the new owner should reconnect or replace. "
        "Names only; secret values are never returned."
    ),
)
def get_impact(
    workspace_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> ImpactRead:
    ws = _ws_or_404(db, workspace_id)
    _require_owner(user, ws, db)
    imp = compute_impact(db, ws, db.get(User, ws.created_by))
    return ImpactRead(
        api_keys_to_revoke=[ImpactItem(**i) for i in imp["api_keys"]],
        connections_to_reconnect=[ImpactItem(**i) for i in imp["connections"]],
        secrets_to_replace=[ImpactItem(**i) for i in imp["secrets"]],
        expires_in_days=TRANSFER_TTL.days,
    )


@router.post(
    "/transfers",
    response_model=TransferRead,
    status_code=status.HTTP_201_CREATED,
    summary="Propose handing the workspace to someone",
    description=(
        "The owner (or a superuser) offers ownership to a member or to an email address. "
        "The recipient has 7 days to accept. One offer at a time per workspace."
    ),
)
def propose_transfer(
    workspace_id: str,
    payload: ProposeRequest,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> TransferRead:
    ws = _ws_or_404(db, workspace_id)
    _require_owner(user, ws, db)
    settings = get_settings()
    enforce_limit(
        request,
        "ownership-transfer",
        user.id,
        settings.rate_limit_member_add_user,
        settings.rate_limit_member_add_window_seconds,
    )
    owner = db.get(User, ws.created_by)
    if _owner_gone(owner) or owner is None:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "workspace_owner_inactive",
            "the owner account is no longer active; a superuser can assign a new owner",
        )
    if (payload.to_user_id is None) == (payload.to_email is None):
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "choose_one_recipient",
            "choose exactly one recipient: a member or an email address",
        )
    if not payload.confirm_impact:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "confirm_ownership_impact",
            "confirm that you reviewed what the transfer changes",
        )

    target: User | None
    if payload.to_user_id is not None:
        target = db.get(User, payload.to_user_id)
        member = db.scalar(
            select(WorkspaceMember).where(
                WorkspaceMember.workspace_id == ws.id,
                WorkspaceMember.user_id == payload.to_user_id,
            )
        )
        if target is None or member is None:
            raise ApiError(
                status.HTTP_400_BAD_REQUEST,
                "recipient_must_be_member",
                "the new owner must be an active member of this workspace",
            )
        email = target.email.strip().lower()
    else:
        email = str(payload.to_email).strip().lower()
        target = db.scalar(select(User).where(User.email == email))
    if target is not None:
        if target.id == owner.id:
            raise ApiError(
                status.HTTP_400_BAD_REQUEST,
                "cannot_transfer_to_yourself",
                "you already own this workspace",
            )
        if not target.is_active or target.is_demo:
            raise ApiError(
                status.HTTP_400_BAD_REQUEST,
                "target_user_is_deactivated",
                "target user is deactivated",
            )
    elif email == owner.email.strip().lower():
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "cannot_transfer_to_yourself",
            "you already own this workspace",
        )

    if _pending(db, ws.id) is not None:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "ownership_transfer_already_pending",
            "this workspace already has a pending ownership transfer; cancel it first",
        )
    t = WorkspaceOwnershipTransfer(
        workspace_id=ws.id,
        from_user_id=owner.id,
        to_user_id=target.id if target else None,
        to_email=email,
        leave_workspace=payload.leave_workspace,
        status="pending",
        expires_at=_now() + TRANSFER_TTL,
    )
    db.add(t)
    db.flush()
    audit.record_event(
        db,
        "workspace.ownership.propose",
        request=request,
        user_id=user.id,
        workspace_id=ws.id,
        target_type="workspace",
        target_id=ws.id,
        payload={"to_email": email, "to_user_id": t.to_user_id, "leave": t.leave_workspace},
    )
    db.commit()
    db.refresh(t)
    _mail_proposed(t, ws.name, _name(owner))
    return _read(db, t)


@router.get(
    "/transfers",
    response_model=list[TransferRead],
    summary="Ownership transfer history",
    description="Every transfer offered for this workspace, newest first. Workspace admins only.",
)
def list_transfers(
    workspace_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> list[TransferRead]:
    ws = _ws_or_404(db, workspace_id)
    _require_admin(user, db, ws.id)
    expire_stale(db, ws.id)
    db.commit()
    rows = db.scalars(
        select(WorkspaceOwnershipTransfer)
        .where(WorkspaceOwnershipTransfer.workspace_id == ws.id)
        .order_by(WorkspaceOwnershipTransfer.created_at.desc())
        .limit(50)
    ).all()
    return [_read(db, t) for t in rows]


@router.delete(
    "/transfers/{transfer_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Cancel a pending ownership transfer",
    description="The owner (or a superuser) withdraws the offer before it is accepted.",
)
def cancel_transfer(
    workspace_id: str,
    transfer_id: str,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> None:
    ws = _ws_or_404(db, workspace_id)
    _require_owner(user, ws, db)
    t = _pending_transfer(db, transfer_id, workspace_id=ws.id)
    t.status = "cancelled"
    t.resolved_at = _now()
    t.resolved_by = user.id
    audit.record_event(
        db,
        "workspace.ownership.cancel",
        request=request,
        user_id=user.id,
        workspace_id=ws.id,
        target_type="workspace",
        target_id=ws.id,
        payload={"to_email": t.to_email},
    )
    db.commit()
    _mail_result(t.to_email, "cancelled", ws.name, _name(user))


@router.post(
    "/recover",
    response_model=OwnershipRead,
    summary="Assign a new owner when the owner is gone",
    description=(
        "Superuser only, and only when the owner account is deactivated or deleted. "
        "The new owner must be an active member. The reason is kept in the audit log."
    ),
)
def recover_owner(
    workspace_id: str,
    payload: RecoverRequest,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> OwnershipRead:
    ws = _ws_or_404(db, workspace_id)
    if not user.is_superuser:
        raise ApiError(
            status.HTTP_403_FORBIDDEN,
            "superuser_required",
            "only a superuser can assign an owner",
        )
    old = db.get(User, ws.created_by)
    if not _owner_gone(old):
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "workspace_owner_still_active",
            "the owner account is still active; ask the owner to transfer the workspace",
        )
    new = db.get(User, payload.user_id)
    member = db.scalar(
        select(WorkspaceMember).where(
            WorkspaceMember.workspace_id == ws.id, WorkspaceMember.user_id == payload.user_id
        )
    )
    if new is None or member is None or not new.is_active or new.is_demo:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "recipient_must_be_member",
            "the new owner must be an active member of this workspace",
        )
    _pending_cancel(db, ws.id, user.id)
    old_id = ws.created_by
    revoked = _revoke_keys(db, ws.id, old_id)
    ws.created_by = new.id
    member.role = "owner"
    old_member = db.scalar(
        select(WorkspaceMember).where(
            WorkspaceMember.workspace_id == ws.id, WorkspaceMember.user_id == old_id
        )
    )
    if old_member is not None and old_member.role == "owner":
        old_member.role = "admin"
    audit.record_event(
        db,
        "workspace.ownership.recover",
        request=request,
        user_id=user.id,
        workspace_id=ws.id,
        target_type="user",
        target_id=new.id,
        payload={
            "from": old_id,
            "to": new.id,
            "reason": payload.reason.strip(),
            "api_keys_revoked": revoked,
        },
    )
    db.commit()
    _mail_result(new.email, "recovered", ws.name, _name(new))
    return get_ownership(workspace_id, user, db)


def _revoke_keys(db: Session, workspace_id: str, user_id: str) -> int:
    return int(
        db.execute(
            update(ApiKey)
            .where(
                ApiKey.workspace_id == workspace_id,
                ApiKey.user_id == user_id,
                ApiKey.revoked_at.is_(None),
            )
            .values(revoked_at=_now())
            .execution_options(synchronize_session=False)
        ).rowcount
        or 0
    )


def _pending_cancel(db: Session, workspace_id: str, by: str) -> None:
    db.execute(
        update(WorkspaceOwnershipTransfer)
        .where(
            WorkspaceOwnershipTransfer.workspace_id == workspace_id,
            WorkspaceOwnershipTransfer.status == "pending",
        )
        .values(status="cancelled", resolved_at=_now(), resolved_by=by)
        .execution_options(synchronize_session=False)
    )


def _pending_transfer(
    db: Session, transfer_id: str, *, workspace_id: str | None = None
) -> WorkspaceOwnershipTransfer:
    expire_stale(db)
    t = db.get(WorkspaceOwnershipTransfer, transfer_id)
    if t is None or (workspace_id is not None and t.workspace_id != workspace_id):
        raise ApiError(
            status.HTTP_404_NOT_FOUND, "ownership_transfer_not_found", "ownership transfer not found"
        )
    if t.status != "pending":
        db.commit()
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "ownership_transfer_not_pending",
            "this ownership transfer is no longer pending",
        )
    return t


# ---------------------------------------------------------------- recipient routes


@incoming_router.get(
    "",
    response_model=list[TransferRead],
    summary="Ownership transfers waiting for me",
    description="Pending offers addressed to the caller (by account, or by verified email).",
)
def list_incoming(user: CurrentUser, db: Annotated[Session, Depends(get_db)]) -> list[TransferRead]:
    expire_stale(db)
    db.commit()
    rows = db.scalars(
        select(WorkspaceOwnershipTransfer)
        .where(WorkspaceOwnershipTransfer.status == "pending")
        .order_by(WorkspaceOwnershipTransfer.created_at.desc())
    ).all()
    return [_read(db, t) for t in rows if _is_recipient(user, t)]


def _visible(db: Session, user: User, transfer_id: str) -> WorkspaceOwnershipTransfer:
    expire_stale(db)
    t = db.get(WorkspaceOwnershipTransfer, transfer_id)
    ws = db.get(Workspace, t.workspace_id) if t else None
    if t is None or ws is None:
        raise ApiError(
            status.HTTP_404_NOT_FOUND, "ownership_transfer_not_found", "ownership transfer not found"
        )
    if not (user.is_superuser or t.from_user_id == user.id or _is_recipient(user, t)):
        # Same answer as a missing one: ids are not worth confirming to strangers.
        raise ApiError(
            status.HTTP_404_NOT_FOUND, "ownership_transfer_not_found", "ownership transfer not found"
        )
    return t


@incoming_router.get(
    "/{transfer_id}",
    response_model=TransferRead,
    summary="Read one ownership transfer",
    description="Visible to the recipient, the person who offered it, and superusers.",
)
def get_transfer(
    transfer_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> TransferRead:
    t = _visible(db, user, transfer_id)
    db.commit()
    return _read(db, t)


@incoming_router.post(
    "/{transfer_id}/accept",
    response_model=TransferRead,
    summary="Accept ownership of a workspace",
    description=(
        "The recipient becomes the owner; the previous owner becomes an admin (or leaves). "
        "The previous owner's API keys bound to the workspace are revoked. "
        "The recipient's own workspace limits apply."
    ),
)
def accept_transfer(
    transfer_id: str,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> TransferRead:
    t = _pending_transfer(db, transfer_id)
    if not _is_recipient(user, t):
        raise ApiError(
            status.HTTP_404_NOT_FOUND, "ownership_transfer_not_found", "ownership transfer not found"
        )
    ws = db.get(Workspace, t.workspace_id)
    if ws is None or ws.created_by != t.from_user_id:
        t.status = "cancelled"
        t.resolved_at = _now()
        db.commit()
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "ownership_transfer_not_pending",
            "this ownership transfer is no longer pending",
        )
    from pycaret_server.billing.account_limits import check_workspace_create

    check_workspace_create(db, user)

    old = db.get(User, t.from_user_id)
    impact = compute_impact(db, ws, old)
    revoked = _revoke_keys(db, ws.id, t.from_user_id)

    mine = db.scalar(
        select(WorkspaceMember).where(
            WorkspaceMember.workspace_id == ws.id, WorkspaceMember.user_id == user.id
        )
    )
    if mine is None:
        if not t.leave_workspace:
            from pycaret_server.billing.plans import check_member_invite

            check_member_invite(db, ws.id)
        mine = WorkspaceMember(workspace_id=ws.id, user_id=user.id, role="owner")
        db.add(mine)
    else:
        mine.role = "owner"
    old_member = db.scalar(
        select(WorkspaceMember).where(
            WorkspaceMember.workspace_id == ws.id, WorkspaceMember.user_id == t.from_user_id
        )
    )
    if old_member is not None:
        if t.leave_workspace:
            from pycaret_server.api.project_access import drop_project_roles

            drop_project_roles(db, ws.id, t.from_user_id)
            db.delete(old_member)
        else:
            old_member.role = "admin"
    ws.created_by = user.id
    t.to_user_id = user.id
    t.status = "accepted"
    t.resolved_at = _now()
    t.resolved_by = user.id
    t.impact = {**impact, "api_keys_revoked": revoked}
    audit.record_event(
        db,
        "workspace.ownership.accept",
        request=request,
        user_id=user.id,
        workspace_id=ws.id,
        target_type="workspace",
        target_id=ws.id,
        payload={
            "from": t.from_user_id,
            "to": user.id,
            "left": t.leave_workspace,
            "api_keys_revoked": revoked,
            "connections_to_reconnect": len(impact["connections"]),
            "secrets_to_replace": len(impact["secrets"]),
        },
    )
    db.commit()
    if old is not None:
        _mail_result(old.email, "accepted", ws.name, _name(user))
    return _read(db, t)


@incoming_router.post(
    "/{transfer_id}/decline",
    response_model=TransferRead,
    summary="Decline ownership of a workspace",
    description="The recipient refuses the offer; the owner stays the owner and is told.",
)
def decline_transfer(
    transfer_id: str,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> TransferRead:
    t = _pending_transfer(db, transfer_id)
    if not _is_recipient(user, t):
        raise ApiError(
            status.HTTP_404_NOT_FOUND, "ownership_transfer_not_found", "ownership transfer not found"
        )
    t.status = "declined"
    t.resolved_at = _now()
    t.resolved_by = user.id
    ws = db.get(Workspace, t.workspace_id)
    audit.record_event(
        db,
        "workspace.ownership.decline",
        request=request,
        user_id=user.id,
        workspace_id=t.workspace_id,
        target_type="workspace",
        target_id=t.workspace_id,
        payload={"to_email": t.to_email},
    )
    db.commit()
    owner = db.get(User, t.from_user_id)
    if owner is not None and ws is not None:
        _mail_result(owner.email, "declined", ws.name, _name(user))
    return _read(db, t)


def close_transfers_of(db: Session, user: User) -> None:
    """Account deletion: cancel the user's outgoing offers, decline the ones addressed to them."""
    now = _now()
    for t in db.scalars(
        select(WorkspaceOwnershipTransfer).where(WorkspaceOwnershipTransfer.status == "pending")
    ).all():
        if t.from_user_id == user.id:
            t.status, t.resolved_at, t.resolved_by = "cancelled", now, user.id
        elif _is_recipient(user, t):
            t.status, t.resolved_at, t.resolved_by = "declined", now, user.id
