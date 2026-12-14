"""Access groups and the access list of one resource ("who has access").

Routes (all under ``/api/v1``):

- ``GET|POST /workspaces/{ws}/access-groups``; ``GET|PATCH|DELETE /workspaces/{ws}/access-groups/{id}``;
  ``POST /workspaces/{ws}/access-groups/{id}/members`` and ``DELETE .../members/{user_id}``.
  Reading is open to members; changing needs ``member.manage``.
- ``GET /workspaces/{ws}/resources/{kind}/{id}/access``: visibility, owner, grants and, for editors and
  owners, every member's effective access with the reason (the panel). Viewers get their own level.
- ``PUT .../access/visibility``, ``POST .../access/grants``, ``DELETE .../access/grants/{grant_id}``,
  ``PUT .../access/owner``: owners of the resource (and workspace admins) only.

Kinds: ``dashboard``, ``query``, ``pivot``, ``semantic_model``, ``agent``, ``workflow``, ``notebook``,
``data_source``. Every change writes an audit event (``resource.access.*``, ``access_group.*``).
"""

from __future__ import annotations

from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Request, status
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from pycaret_server import audit
from pycaret_server.api.workspaces import _require_access
from pycaret_server.auth import CurrentUser
from pycaret_server.db import ScimGroup, ScimGroupMember, User, WorkspaceMember, get_db
from pycaret_server.errors import ApiError
from pycaret_server.perms import kinds, service
from pycaret_server.perms import limits as perm_limits
from pycaret_server.perms.models import PermGroup, PermGroupMember, PermSettings, ResourceGrant

router = APIRouter(tags=["resource-access"])
Db = Annotated[Session, Depends(get_db)]


# ------------------------------------------------------------------ groups


class GroupBody(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    description: str | None = Field(default=None, max_length=500)
    user_ids: list[str] = Field(default_factory=list, max_length=500)


class GroupPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=80)
    description: str | None = Field(default=None, max_length=500)


class MemberBody(BaseModel):
    user_id: str = Field(min_length=1, max_length=36)


def _group(db: Session, workspace_id: str, group_id: str) -> PermGroup:
    g = db.get(PermGroup, group_id)
    if g is None or g.workspace_id != workspace_id:
        raise ApiError(status.HTTP_404_NOT_FOUND, "group_not_found", "access group not found")
    return g


def _ws_user_ids(db: Session, workspace_id: str, ids: list[str]) -> list[str]:
    ok = set(
        db.scalars(
            select(WorkspaceMember.user_id).where(
                WorkspaceMember.workspace_id == workspace_id,
                WorkspaceMember.user_id.in_(ids or [""]),
                WorkspaceMember.role != "annotator",
            )
        )
    )
    if any(i not in ok for i in ids):
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "group_member_invalid",
            "every group member must be a member of this workspace",
        )
    return list(dict.fromkeys(ids))


def _group_out(db: Session, g: PermGroup, *, members: bool = False) -> dict[str, Any]:
    ids = list(db.scalars(select(PermGroupMember.user_id).where(PermGroupMember.group_id == g.id)))
    out: dict[str, Any] = {
        "id": g.id,
        "name": g.name,
        "description": g.description,
        "member_count": len(ids),
        "created_at": g.created_at,
    }
    if members:
        users = db.scalars(select(User).where(User.id.in_(ids or [""]))).all()
        out["members"] = sorted(
            ({"user_id": u.id, "name": u.display_name or u.email, "email": u.email} for u in users),
            key=lambda m: m["name"].lower(),
        )
    return out


def _group_event(db: Session, request: Request, user: Any, action: str, g: PermGroup, **payload: Any) -> None:
    audit.record_event(
        db, action, request=request, user_id=user.id, workspace_id=g.workspace_id,
        target_type="access_group", target_id=g.id, payload={"name": g.name, **payload},
    )


@router.get("/workspaces/{workspace_id}/access-groups", summary="List access groups")
def list_groups(workspace_id: str, user: CurrentUser, db: Db) -> dict[str, Any]:
    """Native groups of the workspace and the identity-provider (SCIM) groups grants may also name."""
    _require_access(user, db, workspace_id)
    counts = dict(
        db.execute(
            select(PermGroupMember.group_id, func.count())
            .join(PermGroup, PermGroup.id == PermGroupMember.group_id)
            .where(PermGroup.workspace_id == workspace_id)
            .group_by(PermGroupMember.group_id)
        ).all()
    )
    groups = db.scalars(select(PermGroup).where(PermGroup.workspace_id == workspace_id).order_by(PermGroup.name)).all()
    idp_counts = dict(
        db.execute(
            select(ScimGroupMember.group_id, func.count())
            .join(ScimGroup, ScimGroup.id == ScimGroupMember.group_id)
            .where(ScimGroup.workspace_id == workspace_id)
            .group_by(ScimGroupMember.group_id)
        ).all()
    )
    idp = db.scalars(select(ScimGroup).where(ScimGroup.workspace_id == workspace_id).order_by(ScimGroup.display_name)).all()
    return {
        "items": [
            {"id": g.id, "name": g.name, "description": g.description, "member_count": int(counts.get(g.id, 0)),
             "created_at": g.created_at}
            for g in groups
        ],
        "idp_groups": [
            {"id": g.id, "name": g.display_name, "member_count": int(idp_counts.get(g.id, 0))} for g in idp
        ],
        "used": len(groups),
    }


@router.post("/workspaces/{workspace_id}/access-groups", status_code=status.HTTP_201_CREATED, summary="Create an access group")
def create_group(workspace_id: str, body: GroupBody, request: Request, user: CurrentUser, db: Db) -> dict[str, Any]:
    _require_access(user, db, workspace_id)
    name = body.name.strip()
    if not name:
        raise ApiError(status.HTTP_422_UNPROCESSABLE_CONTENT, "group_name_required", "give the group a name")
    if db.scalar(select(PermGroup.id).where(PermGroup.workspace_id == workspace_id, func.lower(PermGroup.name) == name.lower())):
        raise ApiError(status.HTTP_409_CONFLICT, "group_name_taken", "a group with this name already exists")
    ids = _ws_user_ids(db, workspace_id, body.user_ids)
    perm_limits.check_group_quota(db, workspace_id)
    g = PermGroup(workspace_id=workspace_id, name=name, description=body.description, created_by=user.id)
    db.add(g)
    db.flush()
    for uid in ids:
        db.add(PermGroupMember(group_id=g.id, user_id=uid))
    _group_event(db, request, user, "access_group.create", g, members=len(ids))
    db.commit()
    return _group_out(db, g, members=True)


@router.get("/workspaces/{workspace_id}/access-groups/{group_id}", summary="One access group with its members")
def get_group(workspace_id: str, group_id: str, user: CurrentUser, db: Db) -> dict[str, Any]:
    _require_access(user, db, workspace_id)
    return _group_out(db, _group(db, workspace_id, group_id), members=True)


@router.patch("/workspaces/{workspace_id}/access-groups/{group_id}", summary="Rename an access group")
def update_group(
    workspace_id: str, group_id: str, body: GroupPatch, request: Request, user: CurrentUser, db: Db
) -> dict[str, Any]:
    _require_access(user, db, workspace_id)
    g = _group(db, workspace_id, group_id)
    if body.name is not None:
        name = body.name.strip()
        clash = db.scalar(
            select(PermGroup.id).where(
                PermGroup.workspace_id == workspace_id, func.lower(PermGroup.name) == name.lower(), PermGroup.id != g.id
            )
        )
        if not name or clash:
            raise ApiError(status.HTTP_409_CONFLICT, "group_name_taken", "a group with this name already exists")
        g.name = name
    if body.description is not None:
        g.description = body.description
    _group_event(db, request, user, "access_group.update", g)
    db.commit()
    return _group_out(db, g, members=True)


@router.delete(
    "/workspaces/{workspace_id}/access-groups/{group_id}", status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete an access group and the grants that named it",
)
def delete_group(workspace_id: str, group_id: str, request: Request, user: CurrentUser, db: Db) -> Response:
    _require_access(user, db, workspace_id)
    g = _group(db, workspace_id, group_id)
    removed = db.execute(
        delete(ResourceGrant).where(ResourceGrant.principal_type == "group", ResourceGrant.principal_id == g.id)
    ).rowcount
    _group_event(db, request, user, "access_group.delete", g, grants_removed=int(removed or 0))
    db.delete(g)
    db.commit()
    service.invalidate(db)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/workspaces/{workspace_id}/access-groups/{group_id}/members", summary="Add a member to a group")
def add_group_member(
    workspace_id: str, group_id: str, body: MemberBody, request: Request, user: CurrentUser, db: Db
) -> dict[str, Any]:
    _require_access(user, db, workspace_id)
    g = _group(db, workspace_id, group_id)
    uid = _ws_user_ids(db, workspace_id, [body.user_id])[0]
    if db.scalar(select(PermGroupMember.id).where(PermGroupMember.group_id == g.id, PermGroupMember.user_id == uid)) is None:
        db.add(PermGroupMember(group_id=g.id, user_id=uid))
        _group_event(db, request, user, "access_group.member.add", g, user_id=uid)
    db.commit()
    return _group_out(db, g, members=True)


@router.delete(
    "/workspaces/{workspace_id}/access-groups/{group_id}/members/{member_user_id}",
    summary="Remove a member from a group",
)
def remove_group_member(
    workspace_id: str, group_id: str, member_user_id: str, request: Request, user: CurrentUser, db: Db
) -> dict[str, Any]:
    _require_access(user, db, workspace_id)
    g = _group(db, workspace_id, group_id)
    row = db.scalar(
        select(PermGroupMember).where(PermGroupMember.group_id == g.id, PermGroupMember.user_id == member_user_id)
    )
    if row is not None:
        db.delete(row)
        _group_event(db, request, user, "access_group.member.remove", g, user_id=member_user_id)
    db.commit()
    return _group_out(db, g, members=True)


# ------------------------------------------------------------------ resource access


class VisibilityBody(BaseModel):
    visibility: Literal["workspace", "restricted"]


class GrantBody(BaseModel):
    principal_type: Literal["user", "group", "idp_group"]
    principal_id: str = Field(min_length=1, max_length=36)
    role: Literal["viewer", "editor", "owner"]


class OwnerBody(BaseModel):
    user_id: str = Field(min_length=1, max_length=36)


def _resource(db: Session, user: Any, workspace_id: str, kind: str, resource_id: str, need: int) -> Any:
    _require_access(user, db, workspace_id)
    if kinds.get(kind) is None:
        raise service.not_found(kind)
    row = service.load(db, kind, resource_id)
    if row is None or service.workspace_of(row) != workspace_id:
        raise service.not_found(kind)
    service.require_level(db, user, kind, row, need)
    return row


@router.get(
    "/workspaces/{workspace_id}/resources/{kind}/{resource_id}/access",
    summary="Who has access to a resource",
)
def get_access(workspace_id: str, kind: str, resource_id: str, user: CurrentUser, db: Db) -> dict[str, Any]:
    """Editors and owners get the full panel; a viewer gets visibility, owner and their own level."""
    row = _resource(db, user, workspace_id, kind, resource_id, service.VIEWER)
    c = service.compute_for(db, user, kind, row)
    report = service.access_report(db, kind, row)
    report["my_level"] = service.LEVEL_ROLE[c.level]
    report["can_manage"] = c.level >= service.OWNER
    if c.level < service.EDITOR:
        report["people"] = []
        report["grants"] = []
        report["public_links"] = {"share_links": 0, "embed_tokens": 0}
        report["limited"] = True
    else:
        report["limited"] = False
    return report


def _manage(db: Session, user: Any, workspace_id: str, kind: str, resource_id: str) -> Any:
    row = _resource(db, user, workspace_id, kind, resource_id, service.VIEWER)
    service.require_level(db, user, kind, row, service.OWNER)
    return row


@router.put("/workspaces/{workspace_id}/resources/{kind}/{resource_id}/access/visibility", summary="Restrict or open a resource")
def put_visibility(
    workspace_id: str, kind: str, resource_id: str, body: VisibilityBody, request: Request, user: CurrentUser, db: Db
) -> dict[str, Any]:
    row = _manage(db, user, workspace_id, kind, resource_id)
    service.set_visibility(db, request, user, kind, row, body.visibility)
    db.commit()
    return service.access_report(db, kind, row)


@router.post(
    "/workspaces/{workspace_id}/resources/{kind}/{resource_id}/access/grants",
    status_code=status.HTTP_201_CREATED,
    summary="Give a person or group access",
)
def post_grant(
    workspace_id: str, kind: str, resource_id: str, body: GrantBody, request: Request, user: CurrentUser, db: Db
) -> dict[str, Any]:
    row = _manage(db, user, workspace_id, kind, resource_id)
    service.set_grant(db, request, user, kind, row, body.principal_type, body.principal_id, body.role)
    db.commit()
    return service.access_report(db, kind, row)


@router.delete(
    "/workspaces/{workspace_id}/resources/{kind}/{resource_id}/access/grants/{grant_id}",
    summary="Remove an access grant",
)
def delete_grant(
    workspace_id: str, kind: str, resource_id: str, grant_id: str, request: Request, user: CurrentUser, db: Db
) -> dict[str, Any]:
    row = _manage(db, user, workspace_id, kind, resource_id)
    service.revoke_grant(db, request, user, kind, row, grant_id)
    db.commit()
    return service.access_report(db, kind, row)


@router.put("/workspaces/{workspace_id}/resources/{kind}/{resource_id}/access/owner", summary="Transfer ownership")
def put_owner(
    workspace_id: str, kind: str, resource_id: str, body: OwnerBody, request: Request, user: CurrentUser, db: Db
) -> dict[str, Any]:
    row = _manage(db, user, workspace_id, kind, resource_id)
    service.transfer_owner(db, request, user, kind, row, body.user_id)
    db.commit()
    return service.access_report(db, kind, row)


# ------------------------------------------------------------------ workspace default


class SettingsBody(BaseModel):
    default_visibility: Literal["workspace", "restricted"]


@router.get("/workspaces/{workspace_id}/access-settings", summary="Default visibility of new items")
def get_settings_(workspace_id: str, user: CurrentUser, db: Db) -> dict[str, Any]:
    _require_access(user, db, workspace_id)
    row = db.scalar(select(PermSettings).where(PermSettings.workspace_id == workspace_id))
    return {"default_visibility": row.default_visibility if row is not None else "workspace"}


@router.put("/workspaces/{workspace_id}/access-settings", summary="Set the default visibility of new items")
def put_settings(
    workspace_id: str, body: SettingsBody, request: Request, user: CurrentUser, db: Db
) -> dict[str, Any]:
    """Admins only. ``restricted``: new items start visible to their creator and admins only."""
    from pycaret_server.api.workspaces import _require_admin

    _require_admin(user, db, workspace_id)
    row = db.scalar(select(PermSettings).where(PermSettings.workspace_id == workspace_id))
    before = row.default_visibility if row is not None else "workspace"
    if row is None:
        row = PermSettings(workspace_id=workspace_id, default_visibility=body.default_visibility)
        db.add(row)
    row.default_visibility = body.default_visibility
    row.updated_by = user.id
    audit.record_event(
        db, "access_settings.update", request=request, user_id=user.id, workspace_id=workspace_id,
        target_type="workspace", target_id=workspace_id,
        payload={"default_visibility": body.default_visibility, "previous": before},
    )
    db.commit()
    return {"default_visibility": row.default_visibility}
