"""Workspace CRUD.

For v1, workspace visibility is determined by membership — users only see
workspaces where they have a ``WorkspaceMember`` row. Admins (superuser) see
all workspaces.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server import authz
from pycaret_server.api.delete_guard import active_deployment_count
from pycaret_server.api.schemas import WorkspaceCreate, WorkspaceResponse, WorkspaceUpdate
from pycaret_server.auth import CurrentUser
from pycaret_server.db import DriverDigest, Workspace, WorkspaceMember, get_db
from pycaret_server.errors import ApiError
from pycaret_server.storage.purge import collect_workspace_objects, purge_objects

router = APIRouter(prefix="/workspaces", tags=["workspaces"])


def _serialize(ws: Workspace) -> WorkspaceResponse:
    return WorkspaceResponse(
        id=ws.id,
        name=ws.name,
        description=ws.description,
        created_at=ws.created_at,
        created_by=ws.created_by,
    )


@router.get("", response_model=list[WorkspaceResponse])
def list_workspaces(
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> list[WorkspaceResponse]:
    """List workspaces the current user has access to."""
    if user.is_superuser:
        q = select(Workspace).order_by(Workspace.created_at.desc(), Workspace.id)
    else:
        q = (
            select(Workspace)
            .join(WorkspaceMember, WorkspaceMember.workspace_id == Workspace.id)
            .where(WorkspaceMember.user_id == user.id)
            .order_by(Workspace.created_at.desc(), Workspace.id)
        )
    return [_serialize(w) for w in db.scalars(q).all()]


@router.post("", response_model=WorkspaceResponse, status_code=status.HTTP_201_CREATED)
def create_workspace(
    payload: WorkspaceCreate,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> WorkspaceResponse:
    """Create a new workspace. The creator becomes its admin automatically.

    On a hosted server a plan limits how many workspaces one person owns
    (402 ``workspace_limit_reached``).
    """
    from pycaret_server.billing.account_limits import check_workspace_create

    check_workspace_create(db, user)
    name = _free_workspace_name(db, user.id, payload.name)
    ws = Workspace(
        name=name,
        description=payload.description,
        created_by=user.id,
    )
    db.add(ws)
    db.flush()
    db.add(WorkspaceMember(workspace_id=ws.id, user_id=user.id, role="admin"))
    db.commit()
    db.refresh(ws)
    return _serialize(ws)


@router.get("/{workspace_id}", response_model=WorkspaceResponse)
def get_workspace(
    workspace_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> WorkspaceResponse:
    ws = db.get(Workspace, workspace_id)
    if ws is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "workspace_not_found", "workspace not found")
    _require_access(user, db, ws.id, allow_annotator=True)
    return _serialize(ws)


@router.patch("/{workspace_id}", response_model=WorkspaceResponse)
def update_workspace(
    workspace_id: str,
    payload: WorkspaceUpdate,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> WorkspaceResponse:
    """Rename a workspace and/or change its description (workspace admins)."""
    ws = db.get(Workspace, workspace_id)
    if ws is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "workspace_not_found", "workspace not found")
    _require_admin(user, db, ws.id)
    fields = payload.model_fields_set
    if "name" in fields and payload.name is not None and payload.name != ws.name:
        ws.name = _free_workspace_name(db, user.id, payload.name, exclude_id=ws.id)
    if "description" in fields:
        ws.description = payload.description
    db.commit()
    db.refresh(ws)
    return _serialize(ws)


@router.delete("/{workspace_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_workspace(
    workspace_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> None:
    ws = db.get(Workspace, workspace_id)
    if ws is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "workspace_not_found", "workspace not found")
    _require_admin(user, db, ws.id)
    live = active_deployment_count(db, workspace_id=ws.id)
    if live:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "workspace_has_live_deployments",
            f"workspace has {live} live deployment(s); pause or delete them first",
            count=live,
        )
    stored = collect_workspace_objects(db, [ws.id])
    from pycaret_server.drivers import digest as _digests
    from pycaret_server.scale import service as _scale

    _scale.purge_workspace(db, ws.id)  # Parquet parts of large datasets

    _digests.unschedule_where(db, DriverDigest.workspace_id == ws.id)
    db.delete(ws)
    db.commit()
    purge_objects(stored)


# ---------------------------------------------------------------- helpers


def _free_workspace_name(
    db: Session, user_id: str, requested: str, *, exclude_id: str | None = None
) -> str:
    """Return a storable name for ``requested``.

    The database keeps workspace names globally unique, but a name that is only
    taken by *someone else's* workspace must not fail (and must not reveal that
    the workspace exists), so it gets a `` (2)``, `` (3)`` suffix. A name the
    caller already uses for another of their own workspaces is a real
    duplicate and raises 409.
    """
    own = (
        select(Workspace.id)
        .join(WorkspaceMember, WorkspaceMember.workspace_id == Workspace.id)
        .where(WorkspaceMember.user_id == user_id)
    )
    others = select(Workspace.id)
    if exclude_id is not None:
        others = others.where(Workspace.id != exclude_id)
    if db.scalar(others.where(Workspace.name == requested, Workspace.id.in_(own))) is not None:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "workspace_name_already_exists",
            f"workspace {requested!r} already exists",
            name=requested,
        )
    name = requested
    n = 1
    while db.scalar(others.where(Workspace.name == name)) is not None:
        n += 1
        tag = f" ({n})"
        name = f"{requested[: 128 - len(tag)]}{tag}"
    return name


def _require_access(
    user, db: Session, workspace_id: str, *, allow_annotator: bool = False
) -> WorkspaceMember | None:
    """Raise 403 unless user is superuser or a member of the workspace.

    Returns the membership row when present (handy for role checks). The
    ``annotator`` role is a member of nothing but the labeling queue: it is
    refused here, the check every per-resource route goes through, unless the
    caller is the labeling code (``allow_annotator=True``).
    """
    if user.is_superuser:
        return None
    m = db.scalar(
        select(WorkspaceMember).where(
            WorkspaceMember.workspace_id == workspace_id,
            WorkspaceMember.user_id == user.id,
        )
    )
    if m is None:
        raise ApiError(
            status.HTTP_403_FORBIDDEN,
            "not_a_member_of_this_workspace",
            "not a member of this workspace",
        )
    if m.role == "annotator" and not allow_annotator:
        raise ApiError(
            status.HTTP_403_FORBIDDEN,
            "annotator_access_only",
            "Your role can only label the items assigned to you.",
        )
    # The route's permission (role matrix / custom role) and the MFA policy.
    authz.enforce_membership(db, m)
    return m


# Roles with admin-equivalent privileges. Spec § 17.2 expanded the set
# from {admin, member} to a 7-role lattice; ``ADMIN_ROLES`` are the ones
# that still pass ``_require_admin`` (workspace-wide write access).
ADMIN_ROLES = frozenset({"owner", "admin", "project_admin"})

# All recognised roles. Used to validate writes via the members API.
VALID_ROLES = frozenset(
    {
        "owner",
        "admin",
        "project_admin",
        "ml_engineer",
        "data_scientist",
        # Real job roles (``pycaret_server.authz``): analyses and reports only /
        # labeling only (the labeling feature defines what annotators do).
        "analyst",
        "annotator",
        "viewer",
        "service_account",
        "annotator",
        "member",
    }
)


def _require_admin(user, db: Session, workspace_id: str) -> None:
    """Raise 403 unless user is superuser OR holds an admin-class workspace role."""
    if user.is_superuser:
        return
    m = _require_access(user, db, workspace_id)
    if m is None or m.role not in ADMIN_ROLES:
        raise ApiError(
            status.HTTP_403_FORBIDDEN, "workspace_admin_required", "workspace admin required"
        )


def _require_owner_or_admin(user, db: Session, workspace_id: str) -> None:
    """Like ``_require_admin`` but a project-scoped admin does not pass (sign-in policy, retention)."""
    if user.is_superuser:
        return
    m = _require_access(user, db, workspace_id)
    if m is None or m.role not in ("owner", "admin"):
        raise ApiError(
            status.HTTP_403_FORBIDDEN, "workspace_admin_required", "workspace admin required"
        )
