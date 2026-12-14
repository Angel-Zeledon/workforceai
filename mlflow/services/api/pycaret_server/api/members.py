"""Workspace member CRUD — multi-user collaboration.

Routes under ``/api/v1/workspaces/{workspace_id}/members``:

  GET    /members             list members with role
  POST   /members             invite an existing user (by email) with a role
  PATCH  /members/{user_id}   change a member's role
  DELETE /members/{user_id}   remove a member

v1 semantics:
- Only workspace admins (or superusers) can mutate membership.
- "Invite" looks up an existing ``User`` by email — we don't create accounts.
  Email-invite-with-account-creation is V2 (needs a mail pipeline).
- Can't remove / demote the last admin. The UI reflects this by disabling
  the destructive action on the last-admin row.
- Role values are every role the RBAC model defines (``VALID_ROLES`` in
  ``api/workspaces.py``); unknown roles are rejected with 422.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Request, status
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from pycaret_server import audit
from pycaret_server.api.workspaces import _require_access, _require_admin
from pycaret_server.auth import CurrentUser
from pycaret_server.config import get_settings
from pycaret_server.db import ApiKey, User, Workspace, WorkspaceMember, WorkspaceRole, get_db
from pycaret_server.errors import ApiError
from pycaret_server.ratelimit import enforce_limit

router = APIRouter(
    prefix="/workspaces/{workspace_id}/members",
    tags=["workspace-members"],
)

Role = Literal[
    "owner",
    "admin",
    "project_admin",
    "ml_engineer",
    "data_scientist",
    "analyst",
    "annotator",
    "viewer",
    "service_account",
    "annotator",
    "member",
]


class MemberRead(BaseModel):
    user_id: str
    email: str  # output only; may be a reserved ``demo.invalid`` address
    display_name: str | None
    role: Role
    custom_role_id: str | None = Field(
        default=None, description="Custom role narrowing `role` (its base role)."
    )
    custom_role_name: str | None = None
    is_active: bool
    created_at: str


class InviteRequest(BaseModel):
    email: EmailStr
    role: Role = Field(default="member")
    custom_role_id: str | None = Field(
        default=None,
        description="Give a custom role of this workspace instead; `role` becomes its base role.",
    )


class PatchRoleRequest(BaseModel):
    role: Role | None = None
    custom_role_id: str | None = Field(
        default=None,
        description="Give a custom role of this workspace; `role` becomes its base role.",
    )


def _serialise(m: WorkspaceMember, u: User, role_names: dict[str, str] | None = None) -> MemberRead:
    custom = getattr(m, "custom_role_id", None)
    return MemberRead(
        user_id=u.id,
        email=u.email,
        display_name=u.display_name,
        role=m.role,  # type: ignore[arg-type]
        custom_role_id=custom,
        custom_role_name=(role_names or {}).get(custom) if custom else None,
        is_active=u.is_active,
        created_at=m.created_at.isoformat(),
    )


def ws_owner_id(db: Session, workspace_id: str) -> str | None:
    """The owner of record (``Workspace.created_by``); only a transfer changes it."""
    return db.scalar(select(Workspace.created_by).where(Workspace.id == workspace_id))


def _role_names(db: Session, workspace_id: str) -> dict[str, str]:
    return {
        r.id: r.name
        for r in db.scalars(select(WorkspaceRole).where(WorkspaceRole.workspace_id == workspace_id))
    }


def _resolve_role(
    db: Session, workspace_id: str, role: str | None, custom_role_id: str | None
) -> tuple[str, str | None]:
    """``(role, custom_role_id)`` to store: a custom role stores its base role."""
    if custom_role_id:
        cr = db.get(WorkspaceRole, custom_role_id)
        if cr is None or cr.workspace_id != workspace_id:
            raise ApiError(
                status.HTTP_404_NOT_FOUND, "custom_role_not_found", "custom role not found"
            )
        return cr.base_role, cr.id
    if role is None:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "role_or_custom_role_required",
            "give a role or a custom role",
        )
    return role, None


def _admin_count(db: Session, workspace_id: str) -> int:
    """Count currently-active admin-class members in the workspace.

    "Last admin" guard reads this + refuses to drop below 1. Counts every
    role in ``ADMIN_ROLES`` since any of them can perform admin-only writes.
    """
    from pycaret_server.api.workspaces import ADMIN_ROLES

    return int(
        db.scalar(
            select(func.count())
            .select_from(WorkspaceMember)
            .where(
                WorkspaceMember.workspace_id == workspace_id,
                WorkspaceMember.role.in_(ADMIN_ROLES),
            )
        )
        or 0
    )


# ──────────────────────────────────────────────────────────────── routes


@router.get("", response_model=list[MemberRead])
def list_members(
    workspace_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> list[MemberRead]:
    """List members + roles. Any workspace member can read this."""
    if db.get(Workspace, workspace_id) is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "workspace_not_found", "workspace not found")
    _require_access(user, db, workspace_id)

    rows = db.execute(
        select(WorkspaceMember, User)
        .join(User, User.id == WorkspaceMember.user_id)
        .where(WorkspaceMember.workspace_id == workspace_id)
        .order_by(WorkspaceMember.created_at.asc())
    ).all()
    names = _role_names(db, workspace_id)
    return [_serialise(m, u, names) for (m, u) in rows]


@router.post("", response_model=MemberRead, status_code=status.HTTP_201_CREATED)
def invite_member(
    workspace_id: str,
    payload: InviteRequest,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> MemberRead:
    """Add an existing user to the workspace with the given role.

    v1: looks up by email. Returns 404 if no such user exists. V2 will add
    an email-invite flow that creates a pending-account row.
    """
    if db.get(Workspace, workspace_id) is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "workspace_not_found", "workspace not found")
    _require_admin(user, db, workspace_id)
    settings = get_settings()
    enforce_limit(
        request,
        "member-add",
        user.id,
        settings.rate_limit_member_add_user,
        settings.rate_limit_member_add_window_seconds,
    )

    target = db.scalar(select(User).where(User.email == payload.email))
    if target is None:
        raise ApiError(
            status.HTTP_404_NOT_FOUND,
            "no_user_with_email_email_ask_them",
            f"no user with email {payload.email!r}; ask them to sign up first "
            "(email invites arrive in V2).",
            email=payload.email,
        )
    if not target.is_active:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST, "target_user_is_deactivated", "target user is deactivated"
        )

    existing = db.scalar(
        select(WorkspaceMember).where(
            WorkspaceMember.workspace_id == workspace_id,
            WorkspaceMember.user_id == target.id,
        )
    )
    if existing is not None:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "user_is_already_a_member_of_this",
            "user is already a member of this workspace",
        )

    from pycaret_server.api.workspaces import VALID_ROLES

    new_role, custom_id = _resolve_role(db, workspace_id, payload.role, payload.custom_role_id)
    if new_role not in VALID_ROLES:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "invalid_role_role_valid_valid_roles",
            f"invalid role {new_role!r}; valid: {sorted(VALID_ROLES)}",
            role=new_role,
            valid_roles=sorted(VALID_ROLES),
        )

    from pycaret_server.billing.plans import check_member_invite

    check_member_invite(db, workspace_id)

    m = WorkspaceMember(
        workspace_id=workspace_id,
        user_id=target.id,
        role=new_role,
        custom_role_id=custom_id,
    )
    db.add(m)
    audit.record_event(
        db,
        "member.add",
        request=request,
        user_id=user.id,
        workspace_id=workspace_id,
        target_type="user",
        target_id=target.id,
        payload={"email": target.email, "role": new_role, "custom_role_id": custom_id},
    )
    db.commit()
    db.refresh(m)
    return _serialise(m, target, _role_names(db, workspace_id))


@router.patch("/{user_id}", response_model=MemberRead)
def change_role(
    workspace_id: str,
    user_id: str,
    payload: PatchRoleRequest,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> MemberRead:
    """Change a member's role. Last-admin protection applies."""
    if db.get(Workspace, workspace_id) is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "workspace_not_found", "workspace not found")
    _require_admin(user, db, workspace_id)

    m = db.scalar(
        select(WorkspaceMember).where(
            WorkspaceMember.workspace_id == workspace_id,
            WorkspaceMember.user_id == user_id,
        )
    )
    if m is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "member_not_found", "member not found")

    from pycaret_server.api.workspaces import ADMIN_ROLES, VALID_ROLES

    new_role, custom_id = _resolve_role(db, workspace_id, payload.role, payload.custom_role_id)
    if new_role not in VALID_ROLES:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "invalid_role_role_valid_valid_roles",
            f"invalid role {new_role!r}; valid: {sorted(VALID_ROLES)}",
            role=new_role,
            valid_roles=sorted(VALID_ROLES),
        )

    # Last-admin guard: refuse if this change drops the admin-class count to 0
    # (an admin-based custom role still counts as admin-class here).
    is_demotion = m.role in ADMIN_ROLES and new_role not in ADMIN_ROLES
    if is_demotion and _admin_count(db, workspace_id) <= 1:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "cannot_demote_the_last_admin_of_this",
            "cannot demote the last admin of this workspace",
        )

    if user_id == ws_owner_id(db, workspace_id) and new_role not in ADMIN_ROLES:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "workspace_owner_cannot_be_demoted",
            "the workspace owner cannot be demoted; transfer ownership first",
        )
    old_role, old_custom = m.role, m.custom_role_id
    m.role = new_role
    m.custom_role_id = custom_id
    audit.record_event(
        db,
        "member.role.change",
        request=request,
        user_id=user.id,
        workspace_id=workspace_id,
        target_type="user",
        target_id=user_id,
        payload={
            "from": old_role,
            "to": new_role,
            "custom_role_from": old_custom,
            "custom_role_to": custom_id,
        },
    )
    db.commit()
    db.refresh(m)
    target = db.get(User, user_id)
    if target is None:
        raise ApiError(
            status.HTTP_500_INTERNAL_SERVER_ERROR, "user_disappeared", "user disappeared"
        )
    return _serialise(m, target, _role_names(db, workspace_id))


@router.delete("/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_member(
    workspace_id: str,
    user_id: str,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> None:
    """Remove a member. Last-admin protection applies."""
    if db.get(Workspace, workspace_id) is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "workspace_not_found", "workspace not found")
    _require_admin(user, db, workspace_id)

    m = db.scalar(
        select(WorkspaceMember).where(
            WorkspaceMember.workspace_id == workspace_id,
            WorkspaceMember.user_id == user_id,
        )
    )
    if m is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "member_not_found", "member not found")

    from pycaret_server.api.workspaces import ADMIN_ROLES

    if m.role in ADMIN_ROLES and _admin_count(db, workspace_id) <= 1:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "cannot_remove_the_last_admin_of_this",
            "cannot remove the last admin of this workspace",
        )

    if user_id == ws_owner_id(db, workspace_id):
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "workspace_owner_cannot_be_removed",
            "the workspace owner cannot be removed; transfer ownership first",
        )
    from pycaret_server.api.project_access import drop_project_roles

    drop_project_roles(db, workspace_id, user_id)
    # Their workspace-bound keys stop working with the membership; mark them revoked.
    revoked = db.execute(
        update(ApiKey)
        .where(
            ApiKey.workspace_id == workspace_id,
            ApiKey.user_id == user_id,
            ApiKey.revoked_at.is_(None),
        )
        .values(revoked_at=datetime.now(UTC))
    ).rowcount
    audit.record_event(
        db,
        "member.remove",
        request=request,
        user_id=user.id,
        workspace_id=workspace_id,
        target_type="user",
        target_id=user_id,
        payload={"role": m.role, "api_keys_revoked": revoked or 0},
    )
    db.delete(m)
    db.commit()
