"""Effective access to one resource, hidden ids for lists and search, and grant changes.

Effective level of a member on a resource (``viewer`` < ``editor`` < ``owner``), first match:

1. superuser, or an admin-class workspace role: ``owner``;
2. not a member, an annotator, or a role without ``workspace.read``: no access;
3. the resource sits in a project the member cannot read: no access (grants never cross a
   private project);
4. the highest of: the workspace default (every member by role, unless the resource is
   ``restricted``), the creator / transferred owner (``owner``), and every grant that names the
   member, one of their groups, or one of their identity-provider groups.

A grant never gives more than the workspace role: a member whose role lacks the kind's write
permission (``analysis.write`` for dashboards...) is capped at ``viewer`` whatever they were granted.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import Any

from fastapi import Request, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from pycaret_server import audit, authz
from pycaret_server.errors import ApiError
from pycaret_server.perms import kinds
from pycaret_server.perms.models import PermGroup, PermGroupMember, ResourceAcl, ResourceGrant

NONE, VIEWER, EDITOR, OWNER = 0, 1, 2, 3
ROLE_LEVEL = {"viewer": VIEWER, "editor": EDITOR, "owner": OWNER}
LEVEL_ROLE = {VIEWER: "viewer", EDITOR: "editor", OWNER: "owner"}
PRINCIPAL_TYPES = ("user", "group", "idp_group")
VISIBILITIES = ("workspace", "restricted")
#: Most rows the "who has access" panel computes (a workspace has far fewer members).
PANEL_LIMIT = 1000

_CACHE = "pycaret_perms_cache"


def invalidate(db: Session) -> None:
    db.info.pop(_CACHE, None)


def _cache(db: Session) -> dict[Any, Any]:
    return db.info.setdefault(_CACHE, {})


def _admin_roles() -> frozenset[str]:
    from pycaret_server.api.workspaces import ADMIN_ROLES

    return ADMIN_ROLES


# ------------------------------------------------------------------ rows


def load(db: Session, kind: str, resource_id: str | None) -> Any | None:
    spec = kinds.get(kind)
    cls = spec.cls() if spec else None
    if cls is None or not resource_id:
        return None
    return db.get(cls, resource_id)


def workspace_of(row: Any) -> str:
    return str(row.workspace_id)


def _acl(db: Session, kind: str, resource_id: str) -> ResourceAcl | None:
    return db.scalar(
        select(ResourceAcl).where(ResourceAcl.kind == kind, ResourceAcl.resource_id == resource_id)
    )


def owner_id_of(spec: kinds.ShareKind, row: Any, acl: ResourceAcl | None) -> str | None:
    if acl is not None and acl.owner_id:
        return acl.owner_id
    return getattr(row, spec.owner_attr, None) if spec.owner_attr else None


def _member(db: Session, user_id: str, workspace_id: str) -> Any | None:
    from pycaret_server.db import WorkspaceMember

    c = _cache(db)
    key = ("member", user_id, workspace_id)
    if key not in c:
        c[key] = db.scalar(
            select(WorkspaceMember).where(
                WorkspaceMember.workspace_id == workspace_id, WorkspaceMember.user_id == user_id
            )
        )
    return c[key]


def principals_of(db: Session, user_id: str, workspace_id: str) -> set[tuple[str, str]]:
    """``{("user", id), ("group", id)..., ("idp_group", id)...}`` the user acts as in the workspace."""
    from pycaret_server.db import ScimGroup, ScimGroupMember

    c = _cache(db)
    key = ("principals", user_id, workspace_id)
    if key not in c:
        out: set[tuple[str, str]] = {("user", user_id)}
        for gid in db.scalars(
            select(PermGroupMember.group_id)
            .join(PermGroup, PermGroup.id == PermGroupMember.group_id)
            .where(PermGroup.workspace_id == workspace_id, PermGroupMember.user_id == user_id)
        ):
            out.add(("group", gid))
        for gid in db.scalars(
            select(ScimGroupMember.group_id)
            .join(ScimGroup, ScimGroup.id == ScimGroupMember.group_id)
            .where(ScimGroup.workspace_id == workspace_id, ScimGroupMember.user_id == user_id)
        ):
            out.add(("idp_group", gid))
        c[key] = out
    return c[key]


def _project_ok(db: Session, user: Any, spec: kinds.ShareKind, row: Any) -> bool:
    pid = getattr(row, spec.project_attr, None) if spec.project_attr else None
    if not pid:
        return True
    from pycaret_server.api.project_access import effective_role
    from pycaret_server.db import Project

    p = db.get(Project, pid)
    return p is not None and effective_role(db, user, p) is not None


@dataclass
class Computed:
    level: int
    #: ``(source, level)`` of every source that gives access: ``workspace``, ``owner``, ``admin``,
    #: ``user``, ``group:<name>``, ``idp_group:<name>``.
    sources: list[tuple[str, int]] = field(default_factory=list)


def _compute(
    *,
    spec: kinds.ShareKind,
    member: Any,
    perms: frozenset[str],
    acl: ResourceAcl | None,
    owner_id: str | None,
    grants: Iterable[tuple[int, str]],
    user_id: str,
    project_ok: bool,
) -> Computed:
    if member.role in _admin_roles():
        return Computed(OWNER, [("admin", OWNER)])
    if member.role == "annotator" or "workspace.read" not in perms or not project_ok:
        return Computed(NONE)
    can_write = spec.write_perm in perms
    sources: list[tuple[str, int]] = []
    if acl is None or acl.visibility != "restricted":
        sources.append(("workspace", EDITOR if (can_write and spec.workspace_edit) else VIEWER))
    if owner_id == user_id:
        sources.append(("owner", OWNER if can_write else VIEWER))
    for level, via in grants:
        sources.append((via, level if can_write else min(level, VIEWER)))
    return Computed(max((lv for _, lv in sources), default=NONE), sources)


def compute_for(db: Session, user: Any, kind: str, row: Any) -> Computed:
    """Effective access of ``user`` (an object with ``id`` and ``is_superuser``) on ``row``."""
    spec = kinds.get(kind)
    if spec is None or row is None:
        return Computed(NONE)
    if getattr(user, "is_superuser", False):
        return Computed(OWNER, [("admin", OWNER)])
    ws = workspace_of(row)
    member = _member(db, user.id, ws)
    if member is None:
        return Computed(NONE)
    acl = _acl(db, kind, row.id)
    pr = principals_of(db, user.id, ws)
    grants = [
        (ROLE_LEVEL.get(g.role, NONE), g.principal_type)
        for g in db.scalars(
            select(ResourceGrant).where(ResourceGrant.kind == kind, ResourceGrant.resource_id == row.id)
        )
        if (g.principal_type, g.principal_id) in pr
    ]
    return _compute(
        spec=spec,
        member=member,
        perms=authz.member_permissions(db, member),
        acl=acl,
        owner_id=owner_id_of(spec, row, acl),
        grants=grants,
        user_id=user.id,
        project_ok=_project_ok(db, user, spec, row),
    )


def level_of(db: Session, user: Any, kind: str, row: Any) -> int:
    return compute_for(db, user, kind, row).level


def can_edit(db: Session, user: Any, kind: str, row: Any) -> bool:
    return level_of(db, user, kind, row) >= EDITOR


# ------------------------------------------------------------------ errors


def not_found(kind: str) -> ApiError:
    """The same 404 every route of the kind already answers for a missing row."""
    if kind == "dashboard":
        return ApiError(status.HTTP_404_NOT_FOUND, "dashboard_not_found", "dashboard not found")
    if kind == "query":
        return ApiError(status.HTTP_404_NOT_FOUND, "saved_query_not_found", "saved query not found")
    if kind == "pivot":
        return ApiError(status.HTTP_404_NOT_FOUND, "pivot_not_found", "pivot not found")
    if kind == "semantic_model":
        return ApiError(status.HTTP_404_NOT_FOUND, "semantic_not_found", "semantic model not found")
    if kind == "agent":
        return ApiError(status.HTTP_404_NOT_FOUND, "agent_not_found", "agent not found")
    if kind == "workflow":
        return ApiError(status.HTTP_404_NOT_FOUND, "pipeline_not_found", "pipeline not found")
    if kind == "notebook":
        return ApiError(status.HTTP_404_NOT_FOUND, "notebook_not_found", "notebook not found")
    if kind == "data_source":
        return ApiError(status.HTTP_404_NOT_FOUND, "data_source_not_found", "data source not found")
    return ApiError(
        status.HTTP_404_NOT_FOUND, "resource_kind_unsupported", "this kind of item has no access list"
    )


def require_level(db: Session, user: Any, kind: str, row: Any, need: int) -> Computed:
    """404 when the caller cannot see the row at all, 403 when they can but lack ``need``."""
    c = compute_for(db, user, kind, row)
    if c.level == NONE:
        raise not_found(kind)
    if c.level < need:
        raise ApiError(
            status.HTTP_403_FORBIDDEN,
            "resource_role_insufficient",
            "you can see this item but your access to it does not allow this action",
            needed=LEVEL_ROLE.get(need, "editor"),
        )
    return c


def require_viewer_of(db: Session, user: Any, kind: str, resource_id: str | None) -> None:
    """For an id taken from a request body (a panel's dataset, a pivot's source): the caller must see it.

    A missing row is left to the caller's own check; a row the caller cannot see is a 404, exactly
    like a missing one, so ids of restricted items cannot be probed.
    """
    if not resource_id:
        return
    row = load(db, kind, resource_id)
    if row is None:
        return
    require_level(db, user, kind, row, VIEWER)


# ------------------------------------------------------------------ lists and search


def hidden_ids(db: Session, user: Any, workspace_id: str, kind: str) -> set[str]:
    """Ids of ``kind`` in the workspace that ``user`` may not see (restricted, not theirs)."""
    spec = kinds.get(kind)
    cls = spec.cls() if spec else None
    if spec is None or cls is None or getattr(user, "is_superuser", False):
        return set()
    member = _member(db, user.id, workspace_id)
    if member is None or member.role in _admin_roles():
        return set()
    restricted = {
        rid: owner
        for rid, owner in db.execute(
            select(ResourceAcl.resource_id, ResourceAcl.owner_id).where(
                ResourceAcl.workspace_id == workspace_id,
                ResourceAcl.kind == kind,
                ResourceAcl.visibility == "restricted",
            )
        )
    }
    if not restricted:
        return set()
    ids = list(restricted)
    pr = principals_of(db, user.id, workspace_id)
    granted: set[str] = set()
    for i in range(0, len(ids), 400):
        chunk = ids[i : i + 400]
        for rid, ptype, pid in db.execute(
            select(ResourceGrant.resource_id, ResourceGrant.principal_type, ResourceGrant.principal_id).where(
                ResourceGrant.kind == kind, ResourceGrant.resource_id.in_(chunk)
            )
        ):
            if (ptype, pid) in pr:
                granted.add(rid)
    creators: dict[str, str | None] = {}
    if spec.owner_attr and hasattr(cls, spec.owner_attr):
        for i in range(0, len(ids), 400):
            chunk = ids[i : i + 400]
            creators.update(
                dict(db.execute(select(cls.id, getattr(cls, spec.owner_attr)).where(cls.id.in_(chunk))).all())
            )
    me = user.id
    return {rid for rid in ids if rid not in granted and (restricted[rid] or creators.get(rid)) != me}


def hidden_nodes(db: Session, user: Any, workspace_id: str) -> set[tuple[str, str]]:
    """``{(kind, id)}`` of every restricted resource the caller cannot see (for lineage masking)."""
    out: set[tuple[str, str]] = set()
    for kind in kinds.KINDS:
        out |= {(kind, rid) for rid in hidden_ids(db, user, workspace_id, kind)}
    return out


def filter_visible(db: Session, user: Any, workspace_id: str, kind: str, rows: Iterable[Any]) -> list[Any]:
    hidden = hidden_ids(db, user, workspace_id, kind)
    return [r for r in rows if r.id not in hidden] if hidden else list(rows)


# ------------------------------------------------------------------ the panel


def principal_label(db: Session, ptype: str, pid: str) -> str | None:
    from pycaret_server.db import ScimGroup, User

    if ptype == "user":
        u = db.get(User, pid)
        return (u.display_name or u.email) if u else None
    if ptype == "group":
        g = db.get(PermGroup, pid)
        return g.name if g else None
    g2 = db.get(ScimGroup, pid)
    return g2.display_name if g2 else None


def access_report(db: Session, kind: str, row: Any) -> dict[str, Any]:
    """Visibility, owner, grants and every member's effective access (the "who has access" panel)."""
    from pycaret_server.db import ScimGroup, ScimGroupMember, User, WorkspaceMember

    spec = kinds.KINDS[kind]
    ws = workspace_of(row)
    acl = _acl(db, kind, row.id)
    owner = owner_id_of(spec, row, acl)
    grants = list(
        db.scalars(
            select(ResourceGrant)
            .where(ResourceGrant.kind == kind, ResourceGrant.resource_id == row.id)
            .order_by(ResourceGrant.created_at, ResourceGrant.id)
        )
    )
    group_name = {g.id: g.name for g in db.scalars(select(PermGroup).where(PermGroup.workspace_id == ws))}
    idp_name = {
        g.id: g.display_name for g in db.scalars(select(ScimGroup).where(ScimGroup.workspace_id == ws))
    }
    members_of: dict[tuple[str, str], set[str]] = {}
    for gid, uid in db.execute(
        select(PermGroupMember.group_id, PermGroupMember.user_id)
        .join(PermGroup, PermGroup.id == PermGroupMember.group_id)
        .where(PermGroup.workspace_id == ws)
    ):
        members_of.setdefault(("group", gid), set()).add(uid)
    for gid, uid in db.execute(
        select(ScimGroupMember.group_id, ScimGroupMember.user_id)
        .join(ScimGroup, ScimGroup.id == ScimGroupMember.group_id)
        .where(ScimGroup.workspace_id == ws)
    ):
        members_of.setdefault(("idp_group", gid), set()).add(uid)
    wms = db.execute(
        select(WorkspaceMember, User)
        .join(User, User.id == WorkspaceMember.user_id)
        .where(WorkspaceMember.workspace_id == ws)
        .order_by(User.email)
        .limit(PANEL_LIMIT + 1)
    ).all()
    truncated = len(wms) > PANEL_LIMIT
    people: list[dict[str, Any]] = []
    owner_info: dict[str, Any] | None = None
    for wm, u in wms[:PANEL_LIMIT]:
        mine: list[tuple[int, str]] = []
        for g in grants:
            if g.principal_type == "user":
                if g.principal_id == u.id:
                    mine.append((ROLE_LEVEL.get(g.role, NONE), "user"))
            elif u.id in members_of.get((g.principal_type, g.principal_id), ()):
                names = group_name if g.principal_type == "group" else idp_name
                mine.append((ROLE_LEVEL.get(g.role, NONE), f"{g.principal_type}:{names.get(g.principal_id, '?')}"))
        c = _compute(
            spec=spec,
            member=wm,
            perms=authz.member_permissions(db, wm),
            acl=acl,
            owner_id=owner,
            grants=mine,
            user_id=u.id,
            project_ok=_project_ok(db, SimpleNamespace(id=u.id, is_superuser=False), spec, row),
        )
        if u.id == owner:
            owner_info = {"user_id": u.id, "name": u.display_name or u.email, "email": u.email}
        if c.level == NONE:
            continue
        people.append(
            {
                "user_id": u.id,
                "name": u.display_name or u.email,
                "email": u.email,
                "workspace_role": wm.role,
                "level": LEVEL_ROLE[c.level],
                "via": [{"source": s, "level": LEVEL_ROLE.get(lv, "viewer")} for s, lv in c.sources],
            }
        )
    people.sort(key=lambda p: (-ROLE_LEVEL[p["level"]], p["name"].lower()))
    return {
        "kind": kind,
        "resource_id": row.id,
        "workspace_id": ws,
        "visibility": acl.visibility if acl is not None else "workspace",
        "owner": owner_info,
        "grants": [
            {
                "id": g.id,
                "principal_type": g.principal_type,
                "principal_id": g.principal_id,
                "principal": principal_label(db, g.principal_type, g.principal_id),
                "role": g.role,
                "granted_by": g.granted_by,
                "created_at": g.created_at,
                "members": (
                    None
                    if g.principal_type == "user"
                    else len(members_of.get((g.principal_type, g.principal_id), ()))
                ),
            }
            for g in grants
        ],
        "people": people,
        "truncated": truncated,
        "public_links": _public_links(db, kind, row),
    }


def _public_links(db: Session, kind: str, row: Any) -> dict[str, int]:
    """Live public links and embed tokens that outlive a restriction (the owner decides to revoke)."""
    from datetime import UTC, datetime

    from pycaret_server.db import DashboardShare, EmbedToken

    now = datetime.now(UTC)
    out = {"share_links": 0, "embed_tokens": 0}
    if kind == "dashboard":
        out["share_links"] = int(
            db.scalar(
                select(func.count())
                .select_from(DashboardShare)
                .where(DashboardShare.dashboard_id == row.id, DashboardShare.revoked_at.is_(None))
            )
            or 0
        )
    if kind in ("dashboard", "data_source"):
        out["embed_tokens"] = int(
            db.scalar(
                select(func.count())
                .select_from(EmbedToken)
                .where(
                    EmbedToken.kind == kind,
                    EmbedToken.object_id == row.id,
                    EmbedToken.revoked_at.is_(None),
                    EmbedToken.expires_at > now,
                )
            )
            or 0
        )
    return out


# ------------------------------------------------------------------ changes


def _ensure_acl(db: Session, kind: str, row: Any) -> ResourceAcl:
    acl = _acl(db, kind, row.id)
    if acl is None:
        acl = ResourceAcl(workspace_id=workspace_of(row), kind=kind, resource_id=row.id, visibility="workspace")
        db.add(acl)
        db.flush()
    return acl


def _audit(db: Session, request: Request | None, actor: Any, action: str, kind: str, row: Any, **payload: Any) -> None:
    audit.record_event(
        db,
        action,
        request=request,
        user_id=actor.id,
        workspace_id=workspace_of(row),
        target_type=kind,
        target_id=row.id,
        payload={"kind": kind, **payload},
    )


def check_principal(db: Session, workspace_id: str, ptype: str, pid: str) -> None:
    """422 unless the principal is a member / group of THIS workspace (never another's)."""
    from pycaret_server.db import ScimGroup

    ok = False
    if ptype == "user":
        m = _member(db, pid, workspace_id)
        ok = m is not None and m.role != "annotator"
    elif ptype == "group":
        g = db.get(PermGroup, pid)
        ok = g is not None and g.workspace_id == workspace_id
    elif ptype == "idp_group":
        g2 = db.get(ScimGroup, pid)
        ok = g2 is not None and g2.workspace_id == workspace_id
    if not ok:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "acl_principal_invalid",
            "that person or group is not part of this workspace",
        )


def _cap_for_user(db: Session, spec: kinds.ShareKind, workspace_id: str, user_id: str, level: int) -> None:
    m = _member(db, user_id, workspace_id)
    if (
        m is not None
        and level >= EDITOR
        and m.role not in _admin_roles()
        and spec.write_perm not in authz.member_permissions(db, m)
    ):
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "acl_role_exceeds_workspace_role",
            "that person's workspace role can only view this kind of item",
        )


def grant_count(db: Session, workspace_id: str) -> int:
    return int(
        db.scalar(select(func.count()).select_from(ResourceGrant).where(ResourceGrant.workspace_id == workspace_id))
        or 0
    )


def set_grant(
    db: Session, request: Request | None, actor: Any, kind: str, row: Any, ptype: str, pid: str, role: str
) -> ResourceGrant:
    spec = kinds.KINDS[kind]
    ws = workspace_of(row)
    if ptype not in PRINCIPAL_TYPES:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "acl_principal_invalid",
            "that person or group is not part of this workspace",
        )
    if role not in ROLE_LEVEL:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "acl_role_invalid", "the access role must be viewer, editor or owner"
        )
    check_principal(db, ws, ptype, pid)
    require_sources_readable(db, actor, kind, row)
    if ptype == "user":
        _cap_for_user(db, spec, ws, pid, ROLE_LEVEL[role])
    existing = db.scalar(
        select(ResourceGrant).where(
            ResourceGrant.kind == kind,
            ResourceGrant.resource_id == row.id,
            ResourceGrant.principal_type == ptype,
            ResourceGrant.principal_id == pid,
        )
    )
    before = existing.role if existing is not None else None
    if existing is None:
        from pycaret_server.perms import limits

        limits.check_grant_quota(db, ws)
        existing = ResourceGrant(
            workspace_id=ws,
            kind=kind,
            resource_id=row.id,
            principal_type=ptype,
            principal_id=pid,
            role=role,
            granted_by=actor.id,
        )
        db.add(existing)
    else:
        existing.role, existing.granted_by = role, actor.id
    db.flush()
    _audit(
        db, request, actor, "resource.access.grant", kind, row,
        principal_type=ptype, principal_id=pid, role=role, previous_role=before,
    )
    invalidate(db)
    return existing


def revoke_grant(db: Session, request: Request | None, actor: Any, kind: str, row: Any, grant_id: str) -> None:
    g = db.get(ResourceGrant, grant_id)
    if g is None or g.kind != kind or g.resource_id != row.id:
        raise ApiError(status.HTTP_404_NOT_FOUND, "acl_grant_not_found", "that access grant does not exist")
    detail = {"principal_type": g.principal_type, "principal_id": g.principal_id, "role": g.role}
    db.delete(g)
    db.flush()
    _audit(db, request, actor, "resource.access.revoke", kind, row, **detail)
    invalidate(db)


def set_visibility(
    db: Session, request: Request | None, actor: Any, kind: str, row: Any, visibility: str
) -> ResourceAcl:
    if visibility not in VISIBILITIES:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "acl_visibility_invalid", "visibility must be workspace or restricted"
        )
    if visibility == "workspace":
        require_sources_readable(db, actor, kind, row)
    acl = _ensure_acl(db, kind, row)
    before = acl.visibility
    acl.visibility = visibility
    db.flush()
    _audit(db, request, actor, "resource.access.visibility", kind, row, visibility=visibility, previous=before)
    invalidate(db)
    return acl


def transfer_owner(
    db: Session, request: Request | None, actor: Any, kind: str, row: Any, new_owner: str
) -> ResourceAcl:
    spec = kinds.KINDS[kind]
    ws = workspace_of(row)
    check_principal(db, ws, "user", new_owner)
    m = _member(db, new_owner, ws)
    if m is not None and m.role not in _admin_roles() and spec.write_perm not in authz.member_permissions(db, m):
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "acl_role_exceeds_workspace_role",
            "that person's workspace role can only view this kind of item",
        )
    acl = _ensure_acl(db, kind, row)
    before = owner_id_of(spec, row, acl)
    acl.owner_id = new_owner
    db.flush()
    _audit(db, request, actor, "resource.access.owner", kind, row, owner_id=new_owner, previous_owner_id=before)
    invalidate(db)
    return acl


def source_refs(db: Session, kind: str, row: Any) -> list[tuple[str, str]]:
    """The datasets and saved queries whose results an item shows (what sharing it passes on)."""
    out: list[tuple[str, str]] = []
    if kind in ("pivot", "query"):
        if getattr(row, "data_source_id", None):
            out.append(("data_source", row.data_source_id))
    elif kind == "semantic_model":
        from pycaret_server.db import SemanticModelVersion

        spec = db.scalar(
            select(SemanticModelVersion.spec).where(
                SemanticModelVersion.model_id == row.id, SemanticModelVersion.version == row.current_version
            )
        )
        for e in (spec or {}).get("entities", []) if isinstance(spec, dict) else []:
            if isinstance(e, dict) and isinstance(e.get("data_source_id"), str):
                out.append(("data_source", e["data_source_id"]))
    elif kind == "dashboard":
        from pycaret_server.db import DashboardVersion

        spec = db.scalar(
            select(DashboardVersion.spec).where(
                DashboardVersion.dashboard_id == row.id, DashboardVersion.version == row.current_version
            )
        )
        for panel in (spec or {}).get("panels", []) if isinstance(spec, dict) else []:
            if isinstance(panel, dict):
                if isinstance(panel.get("data_source_id"), str):
                    out.append(("data_source", panel["data_source_id"]))
                if isinstance(panel.get("saved_query_id"), str):
                    out.append(("query", panel["saved_query_id"]))
    return list(dict.fromkeys(out))


def require_sources_readable(db: Session, actor: Any, kind: str, row: Any) -> None:
    """Sharing an item shares its results, so only someone who can read what it reads may share it.

    The people it is shared with need no access to those datasets: they see the results through
    their own row-security rules (``bi_security`` runs with the viewer, never the sharer).
    """
    for k, rid in source_refs(db, kind, row):
        src = load(db, k, rid)
        if src is not None and compute_for(db, actor, k, src).level < VIEWER:
            raise ApiError(
                status.HTTP_403_FORBIDDEN,
                "share_requires_source_access",
                "you can only share an item whose data you can read yourself",
            )


def forget_resource(db: Session, kind: str, resource_id: str) -> None:
    """Drop the access list of a deleted resource (rows are keyed by id, with no foreign key)."""
    for g in db.scalars(
        select(ResourceGrant).where(ResourceGrant.kind == kind, ResourceGrant.resource_id == resource_id)
    ):
        db.delete(g)
    a = db.scalar(select(ResourceAcl).where(ResourceAcl.kind == kind, ResourceAcl.resource_id == resource_id))
    if a is not None:
        db.delete(a)
