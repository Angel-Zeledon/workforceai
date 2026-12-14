"""Global search, the entity registry and hand-made links of the lineage graph.

* ``GET /workspaces/{id}/search``: every kind of entity by name (or id prefix), filtered by what the
  caller may read, rate limited.
* ``GET /workspaces/{id}/entities/{kind}/{entity_id}``: name and page of one entity.
* ``GET /workspaces/{id}/entities/{kind}/{entity_id}/lineage``: what it came from, what depends on
  it, the links stored for it (feeds the side panel every detail page can mount).
* ``POST|DELETE /workspaces/{id}/lineage/links``: connect two entities by hand when no feature
  recorded the edge (a notebook that reads a table, a dashboard fed by a query).
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server import audit, ratelimit
from pycaret_server.api.project_access import require_workspace_writer, visible_project_ids
from pycaret_server.api.workspaces import _require_access
from pycaret_server.auth import CurrentUser
from pycaret_server.config import get_settings
from pycaret_server.dataval import lineage
from pycaret_server.db import Lineage, get_db
from pycaret_server.entities import graph as entity_graph
from pycaret_server.entities import limits, links, registry, search
from pycaret_server.errors import ApiError

router = APIRouter(tags=["entity-graph"])
Db = Annotated[Session, Depends(get_db)]


def _known(kind: str) -> registry.EntityKind:
    spec = registry.get(kind)
    if spec is None:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_ENTITY, "entity_kind_unknown", f"unknown kind of item: {kind[:40]!r}", kind=kind[:40]
        )
    return spec


def _found(db: Session, user: Any, workspace_id: str, kind: str, ident: str) -> dict[str, Any]:
    _known(kind)
    info = search.resolve(db, user, workspace_id, kind, ident)
    if info is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "entity_not_found", "that item was not found in this workspace", kind=kind)
    return info


@router.get("/workspaces/{workspace_id}/search", summary="Search every kind of entity of a workspace")
def search_entities(
    workspace_id: str,
    request: Request,
    user: CurrentUser,
    db: Db,
    q: Annotated[str, Query(max_length=200, description="Words of the name, or the start of an id.")] = "",
    kinds: Annotated[str | None, Query(description="Comma separated kinds to search; default all.")] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 30,
    per_kind: Annotated[int, Query(ge=1, le=20)] = 6,
) -> dict[str, Any]:
    """Data, models, runs, deployments, notebooks, workflows, prompts, dashboards, agents and more, best match first."""
    _require_access(user, db, workspace_id)
    settings = get_settings()
    ratelimit.enforce_limit(
        request, "entity-search", user.id, settings.rate_limit_search, settings.rate_limit_search_window_seconds
    )
    wanted = [k.strip() for k in kinds.split(",") if k.strip()] if kinds else None
    if wanted:
        for k in wanted:
            _known(k)
    return search.search(db, user, workspace_id, q, kinds=wanted, limit=limit, per_kind=per_kind)


@router.get("/workspaces/{workspace_id}/entities/kinds", summary="The kinds of entity this server knows")
def entity_kinds(workspace_id: str, user: CurrentUser, db: Db) -> dict[str, Any]:
    """Kind, group, whether it has a page and whether search finds it (a kind of an absent package is listed unavailable)."""
    _require_access(user, db, workspace_id)
    return {
        "groups": list(registry.GROUPS),
        "kinds": [
            {
                "kind": k.kind,
                "group": k.group,
                "available": k.available,
                "searchable": bool(k.model and (k.searchable or k.id_only) and k.available),
                "has_page": bool(k.url),
            }
            for k in registry.REGISTRY.values()
        ],
    }


@router.get("/workspaces/{workspace_id}/entities/{kind}/{entity_id}", summary="Name and page of one entity")
def entity_get(workspace_id: str, kind: str, entity_id: str, user: CurrentUser, db: Db) -> dict[str, Any]:
    _require_access(user, db, workspace_id)
    return _found(db, user, workspace_id, kind, entity_id)


def _link_view(row: Lineage, ent: tuple[str, str], g: Any) -> dict[str, Any]:
    outgoing = (row.source_kind, row.source_id) == ent
    other = (row.target_kind, row.target_id) if outgoing else (row.source_kind, row.source_id)
    node = g.nodes.get(other, {})
    return {
        "id": row.id,
        "direction": "down" if outgoing else "up",
        "relation": row.relation,
        "manual": bool((row.metadata_json or {}).get("manual")),
        "other": {
            "kind": other[0],
            "id": other[1],
            "label": node.get("label") or f"{other[0]} {other[1][:8]}",
            "url": node.get("url"),
        },
    }


@router.get(
    "/workspaces/{workspace_id}/entities/{kind}/{entity_id}/lineage",
    summary="What an entity came from and what depends on it",
)
def entity_lineage(
    workspace_id: str,
    kind: str,
    entity_id: str,
    user: CurrentUser,
    db: Db,
    depth: Annotated[int, Query(ge=1, le=12)] = 6,
) -> dict[str, Any]:
    """Upstream and downstream entities grouped by kind (nearest first), the impact summary and the stored links."""
    _require_access(user, db, workspace_id)
    info = _found(db, user, workspace_id, kind, entity_id)
    start = (kind, entity_id)
    g = lineage.build(db, workspace_id)
    from pycaret_server.perms import service as perms

    entity_graph.apply_visibility(
        g, visible_project_ids(db, user, workspace_id), perms.hidden_nodes(db, user, workspace_id)
    )
    out = entity_graph.neighborhood(g, start, depth)
    out["entity"] = info
    out["impact"] = lineage.impact(g, start)["summary"]
    out["links"] = [_link_view(r, start, g) for r in links.links_of(db, workspace_id, start)]
    return out


class EntityRef(BaseModel):
    kind: str = Field(min_length=1, max_length=registry.KIND_MAX)
    id: str = Field(min_length=1, max_length=36)


class LinkIn(BaseModel):
    source: EntityRef
    target: EntityRef
    relation: str = Field(default="related_to", min_length=1, max_length=32)
    note: str | None = Field(default=None, max_length=500)


@router.post(
    "/workspaces/{workspace_id}/lineage/links",
    status_code=status.HTTP_201_CREATED,
    summary="Connect two entities by hand",
)
def create_link(workspace_id: str, payload: LinkIn, user: CurrentUser, db: Db) -> dict[str, Any]:
    """Data flows from ``source`` to ``target``. The same link twice is one link."""
    require_workspace_writer(user, db, workspace_id)
    for ref in (payload.source, payload.target):
        _found(db, user, workspace_id, ref.kind, ref.id)
    existing = db.scalar(
        select(Lineage).where(
            Lineage.workspace_id == workspace_id,
            Lineage.source_kind == payload.source.kind, Lineage.source_id == payload.source.id,
            Lineage.target_kind == payload.target.kind, Lineage.target_id == payload.target.id,
            Lineage.relation == payload.relation,
        ).limit(1)
    )
    if existing is None:
        limits.check_manual_link_create(db, workspace_id)
    meta: dict[str, Any] = {"manual": True, "by": user.id}
    if payload.note:
        meta["note"] = payload.note
    row = links.link(
        db, (payload.source.kind, payload.source.id), (payload.target.kind, payload.target.id), payload.relation,
        workspace_id=workspace_id, meta=meta, verify=True,
    )
    assert row is not None
    db.flush()
    audit.record_event(
        db, "lineage.link.create", user_id=user.id, workspace_id=workspace_id, target_type="lineage", target_id=row.id,
        payload={"source": payload.source.model_dump(), "target": payload.target.model_dump(), "relation": payload.relation},
    )
    db.commit()
    return {
        "id": row.id,
        "source": payload.source.model_dump(),
        "target": payload.target.model_dump(),
        "relation": row.relation,
        "manual": True,
    }


@router.delete(
    "/workspaces/{workspace_id}/lineage/links/{link_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Remove a stored link",
)
def delete_link(workspace_id: str, link_id: str, user: CurrentUser, db: Db) -> None:
    require_workspace_writer(user, db, workspace_id)
    row = db.get(Lineage, link_id)
    if row is None or row.workspace_id != workspace_id:
        raise ApiError(status.HTTP_404_NOT_FOUND, "entity_link_not_found", "that link was not found")
    if not (row.metadata_json or {}).get("manual"):
        raise ApiError(
            status.HTTP_409_CONFLICT, "entity_link_not_manual", "only links added by hand can be removed here"
        )
    audit.record_event(
        db, "lineage.link.delete", user_id=user.id, workspace_id=workspace_id, target_type="lineage", target_id=row.id,
        payload={"relation": row.relation},
    )
    db.delete(row)
    db.commit()
