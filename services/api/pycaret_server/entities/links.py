"""``entities.link``: the one way to record that one entity came from, feeds or uses another.

Packages call ``link(db, ("notebook", nb.id), ("data_source", ds.id), "reads")`` where something is
created or run; the edge lands in the ``lineage`` table the graph, the impact analysis and the side
panel already read, so every feature shows up in the same picture with no extra wiring.

``link`` is idempotent (the same edge twice is one row), adds the row to the caller's session and
leaves the commit to the caller, like ``db.add``.
"""

from __future__ import annotations

import json
import logging
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from pycaret_server.db import Lineage
from pycaret_server.entities import registry, scope
from pycaret_server.errors import ApiError

log = logging.getLogger(__name__)

Ref = tuple[str, str]
META_MAX_BYTES = 4096


def ref(kind: str, ident: str) -> Ref:
    return (kind, ident)


def _kind(kind: str) -> registry.EntityKind:
    spec = registry.get(kind)
    if spec is None:
        raise ApiError(422, "entity_kind_unknown", f"unknown kind of item: {str(kind)[:40]!r}", kind=str(kind)[:40])
    return spec


def _ident(kind: str, ident: Any) -> str:
    text = str(ident or "")
    if not text or len(text) > 36:
        raise ApiError(
            422, "entity_link_invalid", f"the id of the {kind} is not valid", reason="id", kind=kind
        )
    return text


def workspace_of(db: Session, ent: Ref) -> str | None:
    """The workspace a row belongs to (``None`` when the kind has no table or the row is gone)."""
    spec = registry.get(ent[0])
    plan = scope.plan_for(spec) if spec else None
    if plan is None:
        return None
    return db.execute(plan.workspace_select().where(plan.model.id == ent[1])).scalar()


def exists_in_workspace(db: Session, ent: Ref, workspace_id: str) -> bool | None:
    """``True``/``False``, or ``None`` when this kind cannot be checked (no table in this build)."""
    spec = registry.get(ent[0])
    plan = scope.plan_for(spec) if spec else None
    if plan is None:
        return None
    return bool(scope.rows_by_id(db, spec, workspace_id, [ent[1]]))


def _pending(db: Session, key: tuple[Any, ...]) -> Lineage | None:
    for obj in db.new:
        if isinstance(obj, Lineage) and (
            obj.workspace_id, obj.source_kind, obj.source_id, obj.target_kind, obj.target_id, obj.relation
        ) == key:
            return obj
    return None


def link(
    db: Session,
    src: Ref,
    dst: Ref,
    relation: str,
    *,
    workspace_id: str | None = None,
    meta: dict[str, Any] | None = None,
    verify: bool = False,
    strict: bool = True,
) -> Lineage | None:
    """Record ``src --relation--> dst`` (data flows from ``src`` to ``dst``); returns the edge row.

    ``workspace_id`` defaults to the workspace of ``src`` (or ``dst``). ``verify`` checks that both
    entities exist in that workspace (the API does; trusted code that just created both may skip it).
    With ``strict=False`` an invalid edge is logged and ``None`` is returned instead of raising, so a
    lineage problem never breaks the action that called it.
    """
    try:
        return _link(db, src, dst, relation, workspace_id, meta, verify)
    except ApiError:
        if strict:
            raise
        log.warning("lineage edge %s -%s-> %s was not recorded", src, relation, dst, exc_info=True)
        return None


def _link(
    db: Session, src: Ref, dst: Ref, relation: str, workspace_id: str | None, meta: dict[str, Any] | None, verify: bool
) -> Lineage:
    src_kind, src_id = _kind(src[0]).kind, _ident(src[0], src[1])
    dst_kind, dst_id = _kind(dst[0]).kind, _ident(dst[0], dst[1])
    if not registry.RELATION_RE.match(relation or ""):
        raise ApiError(
            422, "entity_link_invalid", "the relation is a short lowercase word, for example reads or feeds",
            reason="relation",
        )
    if (src_kind, src_id) == (dst_kind, dst_id):
        raise ApiError(422, "entity_link_invalid", "an item cannot be linked to itself", reason="self")
    if meta is not None and len(json.dumps(meta, default=str)) > META_MAX_BYTES:
        raise ApiError(422, "entity_link_invalid", "the link note is too long", reason="meta")
    ws = workspace_id or workspace_of(db, (src_kind, src_id)) or workspace_of(db, (dst_kind, dst_id))
    if not ws:
        raise ApiError(422, "entity_link_invalid", "the workspace of the link is unknown", reason="workspace")
    if verify:
        for ent in ((src_kind, src_id), (dst_kind, dst_id)):
            if exists_in_workspace(db, ent, ws) is False:
                raise ApiError(404, "entity_not_found", "that item was not found in this workspace", kind=ent[0])
    key = (ws, src_kind, src_id, dst_kind, dst_id, relation)
    row = _pending(db, key) or db.scalar(
        select(Lineage).where(
            Lineage.workspace_id == ws,
            Lineage.source_kind == src_kind,
            Lineage.source_id == src_id,
            Lineage.target_kind == dst_kind,
            Lineage.target_id == dst_id,
            Lineage.relation == relation,
        ).limit(1)
    )
    if row is not None:
        if meta:
            row.metadata_json = {**(row.metadata_json or {}), **meta}
        return row
    row = Lineage(
        workspace_id=ws, source_kind=src_kind, source_id=src_id, target_kind=dst_kind, target_id=dst_id,
        relation=relation, metadata_json=dict(meta) if meta else None,
    )
    db.add(row)
    return row


def unlink(db: Session, src: Ref, dst: Ref, relation: str | None = None, *, workspace_id: str) -> int:
    """Remove the stored edge(s) from ``src`` to ``dst`` (every relation unless one is named)."""
    stmt = delete(Lineage).where(
        Lineage.workspace_id == workspace_id,
        Lineage.source_kind == src[0], Lineage.source_id == src[1],
        Lineage.target_kind == dst[0], Lineage.target_id == dst[1],
    )
    if relation:
        stmt = stmt.where(Lineage.relation == relation)
    return int(db.execute(stmt).rowcount or 0)


def links_of(db: Session, workspace_id: str, ent: Ref, *, limit: int = 200) -> list[Lineage]:
    """Stored edges that start or end at ``ent`` (the edges ``link`` and older code recorded)."""
    return list(
        db.scalars(
            select(Lineage)
            .where(
                Lineage.workspace_id == workspace_id,
                ((Lineage.source_kind == ent[0]) & (Lineage.source_id == ent[1]))
                | ((Lineage.target_kind == ent[0]) & (Lineage.target_id == ent[1])),
            )
            .order_by(Lineage.created_at.desc())
            .limit(limit)
        ).all()
    )
