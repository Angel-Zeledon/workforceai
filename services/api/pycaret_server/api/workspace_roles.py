"""Roles and permissions of a workspace: the matrix, custom roles, IdP group mappings, sign-in policy.

Routes under ``/workspaces/{workspace_id}``:

  GET    /permissions            the permission catalogue + every role's set
  GET    /my-permissions         what the caller may do here (the web app hides the rest)
  GET    /roles                  custom roles
  POST   /roles                  create a custom role (admin)
  PATCH  /roles/{role_id}        rename / change permissions or base role (admin)
  DELETE /roles/{role_id}        delete an unused custom role (admin)
  GET    /group-mappings         identity-provider group -> role
  PUT    /group-mappings         replace the whole list (admin)
  GET    /security-policy        two-factor requirement, group role sync
  PUT    /security-policy        change it (owner / admin, interactive session)

Enforcement lives in :mod:`pycaret_server.authz`; this module only manages
the data it reads.
"""

from __future__ import annotations

import re
from typing import Annotated

from fastapi import APIRouter, Depends, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from pycaret_server import audit, authz
from pycaret_server.api.workspaces import (
    ADMIN_ROLES,
    _require_access,
    _require_admin,
    _require_owner_or_admin,
)
from pycaret_server.auth import CurrentUser
from pycaret_server.db import (
    Workspace,
    WorkspaceGroupMapping,
    WorkspaceMember,
    WorkspaceRole,
    WorkspaceSecurityPolicy,
    get_db,
)
from pycaret_server.errors import ApiError

router = APIRouter(prefix="/workspaces/{workspace_id}", tags=["workspace-roles"])
policy_router = APIRouter(prefix="/workspaces/{workspace_id}", tags=["workspace-security"])

MAX_CUSTOM_ROLES = 50
MAX_GROUP_MAPPINGS = 200
_NAME_RE = re.compile(r"^[\w .()+-]{1,64}$", re.UNICODE)

DbDep = Annotated[Session, Depends(get_db)]


def _workspace(db: Session, workspace_id: str) -> Workspace:
    ws = db.get(Workspace, workspace_id)
    if ws is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "workspace_not_found", "workspace not found")
    return ws


# ------------------------------------------------------------------ matrix


class PermissionInfo(BaseModel):
    key: str = Field(description="Stable permission key, e.g. `deployment.manage`.")
    tier: str = Field(description="read, write, operate, admin or owner.")


class RoleInfo(BaseModel):
    role: str
    permissions: list[str]
    assignable: bool = Field(description="May be given to a member / used as a base role.")


class PermissionCatalogue(BaseModel):
    permissions: list[PermissionInfo]
    roles: list[RoleInfo]
    custom_roles: list[CustomRoleRead]


class MyPermissions(BaseModel):
    role: str | None
    custom_role_id: str | None = None
    permissions: list[str]


class CustomRoleRead(BaseModel):
    id: str
    name: str
    description: str | None
    base_role: str
    permissions: list[str] = Field(description="Effective: the stored list within the base role.")
    member_count: int


class CustomRoleWrite(BaseModel):
    name: str = Field(min_length=1, max_length=64)
    description: str | None = Field(default=None, max_length=512)
    base_role: str = Field(description="Built-in role this one narrows (not `owner`).")
    permissions: list[str] = Field(max_length=len(authz.PERMISSIONS))


class CustomRolePatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=64)
    description: str | None = Field(default=None, max_length=512)
    base_role: str | None = None
    permissions: list[str] | None = Field(default=None, max_length=len(authz.PERMISSIONS))


PermissionCatalogue.model_rebuild()


def _custom_read(db: Session, r: WorkspaceRole) -> CustomRoleRead:
    count = db.scalar(
        select(func.count()).select_from(WorkspaceMember).where(
            WorkspaceMember.custom_role_id == r.id
        )
    )
    return CustomRoleRead(
        id=r.id,
        name=r.name,
        description=r.description,
        base_role=r.base_role,
        permissions=sorted(authz.custom_permissions(r.base_role, r.permissions or [])),
        member_count=int(count or 0),
    )


@router.get("/permissions", response_model=PermissionCatalogue)
def permission_catalogue(workspace_id: str, user: CurrentUser, db: DbDep) -> PermissionCatalogue:
    """Every permission, what each built-in role holds, and this workspace's custom roles."""
    _workspace(db, workspace_id)
    _require_access(user, db, workspace_id)
    return PermissionCatalogue(
        permissions=[PermissionInfo(key=k, tier=t) for k, t in authz.PERMISSIONS.items()],
        roles=[
            RoleInfo(
                role=r,
                permissions=sorted(authz.ROLE_PERMISSIONS[r]),
                assignable=r in authz.ASSIGNABLE_BASE_ROLES,
            )
            for r in authz.ROLE_ORDER
        ],
        custom_roles=[
            _custom_read(db, r)
            for r in db.scalars(
                select(WorkspaceRole)
                .where(WorkspaceRole.workspace_id == workspace_id)
                .order_by(WorkspaceRole.name)
            )
        ],
    )


@router.get("/my-permissions", response_model=MyPermissions)
def my_permissions(workspace_id: str, user: CurrentUser, db: DbDep) -> MyPermissions:
    """The caller's effective permissions in this workspace."""
    _workspace(db, workspace_id)
    m = _require_access(user, db, workspace_id, allow_annotator=True)
    return MyPermissions(
        role=m.role if m is not None else ("owner" if user.is_superuser else None),
        custom_role_id=m.custom_role_id if m is not None else None,
        permissions=sorted(authz.effective_permissions(db, user, workspace_id)),
    )


def _check_role_body(base_role: str, permissions: list[str]) -> list[str]:
    if base_role not in authz.ASSIGNABLE_BASE_ROLES:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "custom_role_base_invalid",
            f"{base_role!r} cannot be the base of a custom role",
            role=base_role,
        )
    allowed = authz.role_permissions(base_role)
    out: list[str] = []
    for p in permissions:
        if p not in authz.PERMISSIONS:
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "unknown_permission",
                f"unknown permission {p!r}",
                permission=p,
            )
        if p not in allowed:
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "custom_role_permission_outside_base",
                f"the base role {base_role} does not include {p}",
                permission=p,
                role=base_role,
            )
        if p not in out:
            out.append(p)
    if "workspace.read" not in out:
        out.insert(0, "workspace.read")  # a role that cannot read the workspace is useless
    return sorted(out)


def _check_name(db: Session, workspace_id: str, name: str, *, exclude_id: str | None = None) -> str:
    name = name.strip()
    if not _NAME_RE.match(name):
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "custom_role_name_invalid", "invalid role name"
        )
    if name.lower() in authz.ROLE_PERMISSIONS:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "custom_role_name_taken",
            f"a role named {name!r} already exists",
            name=name,
        )
    q = select(WorkspaceRole.id).where(
        WorkspaceRole.workspace_id == workspace_id, func.lower(WorkspaceRole.name) == name.lower()
    )
    if exclude_id:
        q = q.where(WorkspaceRole.id != exclude_id)
    if db.scalar(q) is not None:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "custom_role_name_taken",
            f"a role named {name!r} already exists",
            name=name,
        )
    return name


def _get_role(db: Session, workspace_id: str, role_id: str) -> WorkspaceRole:
    r = db.get(WorkspaceRole, role_id)
    if r is None or r.workspace_id != workspace_id:
        raise ApiError(status.HTTP_404_NOT_FOUND, "custom_role_not_found", "custom role not found")
    return r


@router.get("/roles", response_model=list[CustomRoleRead])
def list_roles(workspace_id: str, user: CurrentUser, db: DbDep) -> list[CustomRoleRead]:
    """Custom roles of this workspace."""
    _workspace(db, workspace_id)
    _require_access(user, db, workspace_id)
    rows = db.scalars(
        select(WorkspaceRole)
        .where(WorkspaceRole.workspace_id == workspace_id)
        .order_by(WorkspaceRole.name)
    )
    return [_custom_read(db, r) for r in rows]


@router.post("/roles", response_model=CustomRoleRead, status_code=status.HTTP_201_CREATED)
def create_role(
    workspace_id: str, payload: CustomRoleWrite, request: Request, user: CurrentUser, db: DbDep
) -> CustomRoleRead:
    """Create a custom role: a named subset of a built-in role's permissions."""
    _workspace(db, workspace_id)
    _require_admin(user, db, workspace_id)
    count = db.scalar(
        select(func.count()).select_from(WorkspaceRole).where(
            WorkspaceRole.workspace_id == workspace_id
        )
    )
    if int(count or 0) >= MAX_CUSTOM_ROLES:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "custom_role_limit",
            f"a workspace can have at most {MAX_CUSTOM_ROLES} custom roles",
            limit=MAX_CUSTOM_ROLES,
        )
    name = _check_name(db, workspace_id, payload.name)
    perms = _check_role_body(payload.base_role, payload.permissions)
    r = WorkspaceRole(
        workspace_id=workspace_id,
        name=name,
        description=(payload.description or "").strip() or None,
        base_role=payload.base_role,
        permissions=perms,
        created_by=user.id,
    )
    db.add(r)
    db.flush()
    audit.record_event(
        db,
        "role.custom.create",
        request=request,
        user_id=user.id,
        workspace_id=workspace_id,
        target_type="workspace_role",
        target_id=r.id,
        payload={"name": name, "base_role": r.base_role, "permissions": perms},
    )
    db.commit()
    return _custom_read(db, r)


@router.patch("/roles/{role_id}", response_model=CustomRoleRead)
def update_role(
    workspace_id: str,
    role_id: str,
    payload: CustomRolePatch,
    request: Request,
    user: CurrentUser,
    db: DbDep,
) -> CustomRoleRead:
    """Change a custom role; its members follow (their base role too)."""
    _workspace(db, workspace_id)
    _require_admin(user, db, workspace_id)
    r = _get_role(db, workspace_id, role_id)
    before = {"name": r.name, "base_role": r.base_role, "permissions": list(r.permissions or [])}
    if payload.name is not None:
        r.name = _check_name(db, workspace_id, payload.name, exclude_id=r.id)
    if payload.description is not None:
        r.description = payload.description.strip() or None
    base = payload.base_role or r.base_role
    perms = payload.permissions if payload.permissions is not None else list(r.permissions or [])
    if payload.base_role is not None or payload.permissions is not None:
        perms = _check_role_body(base, perms)
    if base != r.base_role:
        members = list(
            db.scalars(select(WorkspaceMember).where(WorkspaceMember.custom_role_id == r.id))
        )
        if r.base_role in ADMIN_ROLES and base not in ADMIN_ROLES and members:
            admins = db.scalar(
                select(func.count()).select_from(WorkspaceMember).where(
                    WorkspaceMember.workspace_id == workspace_id,
                    WorkspaceMember.role.in_(ADMIN_ROLES),
                )
            )
            if int(admins or 0) - len(members) < 1:
                raise ApiError(
                    status.HTTP_400_BAD_REQUEST,
                    "cannot_demote_the_last_admin_of_this",
                    "cannot demote the last admin of this workspace",
                )
        for m in members:
            m.role = base
    r.base_role = base
    r.permissions = perms
    audit.record_event(
        db,
        "role.custom.update",
        request=request,
        user_id=user.id,
        workspace_id=workspace_id,
        target_type="workspace_role",
        target_id=r.id,
        payload={"before": before, "after": {"name": r.name, "base_role": base, "permissions": perms}},
    )
    db.commit()
    authz.invalidate(db)
    return _custom_read(db, r)


@router.delete("/roles/{role_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_role(
    workspace_id: str, role_id: str, request: Request, user: CurrentUser, db: DbDep
) -> None:
    """Delete a custom role nobody holds and no group mapping uses.

    Deleting a role in use would silently widen those members to the base
    role, so it is refused (409) until they are moved.
    """
    _workspace(db, workspace_id)
    _require_admin(user, db, workspace_id)
    r = _get_role(db, workspace_id, role_id)
    used = db.scalar(select(WorkspaceMember.id).where(WorkspaceMember.custom_role_id == r.id))
    mapped = db.scalar(
        select(WorkspaceGroupMapping.id).where(WorkspaceGroupMapping.custom_role_id == r.id)
    )
    if used is not None or mapped is not None:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "custom_role_in_use",
            "move the members and group mappings that use this role first",
        )
    audit.record_event(
        db,
        "role.custom.delete",
        request=request,
        user_id=user.id,
        workspace_id=workspace_id,
        target_type="workspace_role",
        target_id=r.id,
        payload={"name": r.name},
    )
    db.delete(r)
    db.commit()


# ---------------------------------------------------------- group mappings


class GroupMapping(BaseModel):
    group: str = Field(
        min_length=1,
        max_length=256,
        description="Group name or id exactly as the identity provider sends it.",
    )
    role: str | None = Field(default=None, description="Built-in role (not `owner`).")
    custom_role_id: str | None = None


class GroupMappingsWrite(BaseModel):
    mappings: list[GroupMapping] = Field(max_length=MAX_GROUP_MAPPINGS)


class GroupMappingsRead(BaseModel):
    mappings: list[GroupMapping]
    group_role_sync: bool = Field(
        description="Roles follow these mappings at every SSO sign-in and SCIM change."
    )


def _mappings_read(db: Session, workspace_id: str) -> GroupMappingsRead:
    rows = db.scalars(
        select(WorkspaceGroupMapping)
        .where(WorkspaceGroupMapping.workspace_id == workspace_id)
        .order_by(WorkspaceGroupMapping.group_name)
    )
    pol = get_policy(db, workspace_id)
    return GroupMappingsRead(
        mappings=[
            GroupMapping(group=r.group_name, role=r.role, custom_role_id=r.custom_role_id)
            for r in rows
        ],
        group_role_sync=bool(pol and pol.group_role_sync),
    )


@router.get("/group-mappings", response_model=GroupMappingsRead)
def get_group_mappings(workspace_id: str, user: CurrentUser, db: DbDep) -> GroupMappingsRead:
    """Identity-provider groups (SAML / OIDC `groups` / SCIM) and the role each one gives."""
    _workspace(db, workspace_id)
    _require_admin(user, db, workspace_id)
    return _mappings_read(db, workspace_id)


@router.put("/group-mappings", response_model=GroupMappingsRead)
def put_group_mappings(
    workspace_id: str,
    payload: GroupMappingsWrite,
    request: Request,
    user: CurrentUser,
    db: DbDep,
) -> GroupMappingsRead:
    """Replace the group -> role list."""
    _workspace(db, workspace_id)
    _require_admin(user, db, workspace_id)
    seen: set[str] = set()
    rows: list[WorkspaceGroupMapping] = []
    for g in payload.mappings:
        name = g.group.strip()
        if not name or name.lower() in seen:
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "group_mapping_duplicate",
                f"group {name!r} is listed twice",
                group=name[:256],
            )
        seen.add(name.lower())
        if g.custom_role_id:
            cr = _get_role(db, workspace_id, g.custom_role_id)
            role, custom = cr.base_role, cr.id
        elif g.role in authz.ASSIGNABLE_BASE_ROLES:
            role, custom = g.role, None
        else:
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "group_mapping_role_invalid",
                f"{g.role!r} cannot be given through a group",
                role=str(g.role),
            )
        rows.append(
            WorkspaceGroupMapping(
                workspace_id=workspace_id, group_name=name, role=role, custom_role_id=custom
            )
        )
    for old in db.scalars(
        select(WorkspaceGroupMapping).where(WorkspaceGroupMapping.workspace_id == workspace_id)
    ):
        db.delete(old)
    db.flush()
    db.add_all(rows)
    audit.record_event(
        db,
        "role.group_mappings.update",
        request=request,
        user_id=user.id,
        workspace_id=workspace_id,
        target_type="workspace",
        target_id=workspace_id,
        payload={"count": len(rows), "groups": [r.group_name for r in rows][:50]},
    )
    db.commit()
    return _mappings_read(db, workspace_id)


# ---------------------------------------------------------- security policy


class SecurityPolicy(BaseModel):
    require_mfa: bool = Field(
        default=False,
        description="Members must sign in with a second factor to use this workspace.",
    )
    sso_satisfies_mfa: bool = Field(
        default=True,
        description="A sign-in through the workspace's identity provider counts as two-factor.",
    )
    group_role_sync: bool = Field(
        default=False, description="Roles follow the identity provider's group mappings."
    )


def get_policy(db: Session, workspace_id: str) -> WorkspaceSecurityPolicy | None:
    return db.scalar(
        select(WorkspaceSecurityPolicy).where(WorkspaceSecurityPolicy.workspace_id == workspace_id)
    )


@policy_router.get("/security-policy", response_model=SecurityPolicy)
def get_security_policy(workspace_id: str, user: CurrentUser, db: DbDep) -> SecurityPolicy:
    """The workspace's sign-in policy (any member may read it: it explains a 403)."""
    _workspace(db, workspace_id)
    _require_access(user, db, workspace_id)
    pol = get_policy(db, workspace_id)
    if pol is None:
        return SecurityPolicy()
    return SecurityPolicy(
        require_mfa=pol.require_mfa,
        sso_satisfies_mfa=pol.sso_satisfies_mfa,
        group_role_sync=pol.group_role_sync,
    )


@policy_router.put("/security-policy", response_model=SecurityPolicy)
def put_security_policy(
    workspace_id: str,
    payload: SecurityPolicy,
    request: Request,
    user: CurrentUser,
    db: DbDep,
) -> SecurityPolicy:
    """Change the sign-in policy.

    Turning on the two-factor requirement needs the caller's own session to
    meet it, so an administrator cannot lock themselves out.
    """
    _workspace(db, workspace_id)
    _require_owner_or_admin(user, db, workspace_id)
    pol = get_policy(db, workspace_id)
    if payload.require_mfa and not (pol is not None and pol.require_mfa):
        strength = authz.request_strength(request)
        candidate = SecurityPolicy.model_validate(payload.model_dump())
        if not authz.mfa_satisfied(strength, candidate):
            raise ApiError(
                status.HTTP_409_CONFLICT,
                "mfa_policy_needs_your_mfa",
                "Set up two-factor authentication and sign in with it before requiring it "
                "for everyone.",
            )
    before = SecurityPolicy() if pol is None else SecurityPolicy(
        require_mfa=pol.require_mfa,
        sso_satisfies_mfa=pol.sso_satisfies_mfa,
        group_role_sync=pol.group_role_sync,
    )
    if pol is None:
        pol = WorkspaceSecurityPolicy(workspace_id=workspace_id)
        db.add(pol)
    pol.require_mfa = payload.require_mfa
    pol.sso_satisfies_mfa = payload.sso_satisfies_mfa
    pol.group_role_sync = payload.group_role_sync
    audit.record_event(
        db,
        "security.policy.update",
        request=request,
        user_id=user.id,
        workspace_id=workspace_id,
        target_type="workspace",
        target_id=workspace_id,
        payload={"before": before.model_dump(), "after": payload.model_dump()},
    )
    db.commit()
    authz.invalidate(db)
    return payload
