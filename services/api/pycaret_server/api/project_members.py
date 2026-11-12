"""Project roles: who can see and change a project.

Routes under ``/api/v1/projects/{project_id}``:

  GET    /access              the caller's effective role
  GET    /members             every workspace member with their project role
  POST   /members             grant an explicit role to a workspace member
  PATCH  /members/{user_id}   change an explicit role
  DELETE /members/{user_id}   drop the explicit role (back to the default)

Reading needs ``viewer`` (the list also feeds @mention suggestions);
changing roles needs ``owner``. Workspace admins are always owners and
cannot be given a project role. See ``project_access`` for the rules.
"""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server.api.project_access import (
    default_role_label,
    effective_role,
    member_roles,
    require_project_role,
    role_at_least,
)
from pycaret_server.api.workspaces import ADMIN_ROLES
from pycaret_server.auth import CurrentUser
from pycaret_server.db import Project, ProjectMember, User, WorkspaceMember, get_db

router = APIRouter(prefix="/projects/{project_id}", tags=["project-members"])

Role = Literal["viewer", "editor", "owner"]


class ProjectAccessRead(BaseModel):
    project_id: str
    workspace_id: str
    role: Role
    can_edit: bool
    can_manage: bool
    default_role: str


class ProjectMemberRead(BaseModel):
    user_id: str
    email: str
    display_name: str | None
    # Token that @-mentions this user in comments.
    handle: str
    workspace_role: str
    explicit_role: Role | None
    # ``None``: no access (only when the default role is ``none``).
    role: Role | None
    source: Literal["workspace_admin", "explicit", "default"]
    is_active: bool


class ProjectMembersRead(BaseModel):
    default_role: str
    items: list[ProjectMemberRead]


class GrantRequest(BaseModel):
    user_id: str
    role: Role


class ChangeRoleRequest(BaseModel):
    role: Role


def mention_handles(users: list[User]) -> dict[str, str]:
    """Map user id -> mention handle: the email local part when unique, else the email."""
    locals_: dict[str, int] = {}
    for u in users:
        local = u.email.split("@", 1)[0].lower()
        locals_[local] = locals_.get(local, 0) + 1
    out: dict[str, str] = {}
    for u in users:
        local = u.email.split("@", 1)[0].lower()
        out[u.id] = local if locals_[local] == 1 else u.email.lower()
    return out


def _members(db: Session, project: Project) -> list[ProjectMemberRead]:
    rows = member_roles(db, project)
    handles = mention_handles([u for u, *_ in rows])
    return [
        ProjectMemberRead(
            user_id=u.id,
            email=u.email,
            display_name=u.display_name,
            handle=handles[u.id],
            workspace_role=m.role,
            explicit_role=explicit,  # type: ignore[arg-type]
            role=role,  # type: ignore[arg-type]
            source=source,  # type: ignore[arg-type]
            is_active=u.is_active,
        )
        for u, m, explicit, role, source in rows
    ]


def _one(db: Session, project: Project, user_id: str) -> ProjectMemberRead:
    for item in _members(db, project):
        if item.user_id == user_id:
            return item
    raise HTTPException(status.HTTP_404_NOT_FOUND, "member not found")


def _target_member(db: Session, project: Project, user_id: str) -> WorkspaceMember:
    m = db.scalar(
        select(WorkspaceMember).where(
            WorkspaceMember.workspace_id == project.workspace_id,
            WorkspaceMember.user_id == user_id,
        )
    )
    if m is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "not a member of this workspace")
    target = db.get(User, user_id)
    if m.role in ADMIN_ROLES or (target is not None and target.is_superuser):
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            "workspace admins are owners of every project; change their workspace role instead",
        )
    return m


def _explicit(db: Session, project_id: str, user_id: str) -> ProjectMember | None:
    return db.scalar(
        select(ProjectMember).where(
            ProjectMember.project_id == project_id, ProjectMember.user_id == user_id
        )
    )


@router.get("/access", response_model=ProjectAccessRead)
def get_access(
    project_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> ProjectAccessRead:
    """The caller's role, so the UI can hide actions it would refuse."""
    p = require_project_role(db, user, project_id, "viewer")
    role = effective_role(db, user, p) or "viewer"
    return ProjectAccessRead(
        project_id=p.id,
        workspace_id=p.workspace_id,
        role=role,  # type: ignore[arg-type]
        can_edit=role_at_least(role, "editor"),
        can_manage=role_at_least(role, "owner"),
        default_role=default_role_label(),
    )


@router.get("/members", response_model=ProjectMembersRead)
def list_project_members(
    project_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> ProjectMembersRead:
    p = require_project_role(db, user, project_id, "viewer")
    return ProjectMembersRead(default_role=default_role_label(), items=_members(db, p))


@router.post("/members", response_model=ProjectMemberRead, status_code=status.HTTP_201_CREATED)
def grant_project_role(
    project_id: str,
    payload: GrantRequest,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> ProjectMemberRead:
    """Give a workspace member an explicit role on this project."""
    p = require_project_role(db, user, project_id, "owner")
    _target_member(db, p, payload.user_id)
    if _explicit(db, p.id, payload.user_id) is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, "user already has a role on this project")
    db.add(ProjectMember(project_id=p.id, user_id=payload.user_id, role=payload.role))
    db.commit()
    return _one(db, p, payload.user_id)


@router.patch("/members/{user_id}", response_model=ProjectMemberRead)
def change_project_role(
    project_id: str,
    user_id: str,
    payload: ChangeRoleRequest,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> ProjectMemberRead:
    p = require_project_role(db, user, project_id, "owner")
    _target_member(db, p, user_id)
    row = _explicit(db, p.id, user_id)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "user has no role on this project")
    row.role = payload.role
    db.commit()
    return _one(db, p, user_id)


@router.delete("/members/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_project_role(
    project_id: str,
    user_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> None:
    """Drop the explicit role; the user falls back to the default role."""
    p = require_project_role(db, user, project_id, "owner")
    row = _explicit(db, p.id, user_id)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "user has no role on this project")
    db.delete(row)
    db.commit()
