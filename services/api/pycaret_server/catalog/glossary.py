"""Glossary terms and what they define.

A term links to columns, datasets and metrics with an ordinary entity-graph edge
(``glossary_term --defines--> catalog_column | data_source | metric``), so the same links show up in
lineage, in the side panel of every page and in search, and nothing is stored twice.
"""

from __future__ import annotations

from typing import Any

from fastapi import status
from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server import audit
from pycaret_server.catalog import limits, service
from pycaret_server.catalog.models import CatalogColumn, GlossaryTerm
from pycaret_server.db import DataSource, Lineage
from pycaret_server.entities import links, scope
from pycaret_server.entities import registry as entity_registry
from pycaret_server.errors import ApiError

RELATION = "defines"
TARGET_KINDS = {"column": "catalog_column", "dataset": "data_source", "metric": "metric"}
STATUSES = ("draft", "approved")
NAME_MAX = 128
DEF_MAX = 4000
MAX_SYNONYMS = 20
MAX_LINKS = 500


def _key(name: str) -> str:
    return " ".join(name.split()).lower()[:NAME_MAX]


def clean(body: dict[str, Any], *, partial: bool) -> dict[str, Any]:
    out: dict[str, Any] = {}
    if "name" in body or not partial:
        name = " ".join(str(body.get("name") or "").split())
        if not name or len(name) > NAME_MAX:
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_ENTITY, "catalog_term_invalid", "a term needs a name of up to 128 characters", field="name"
            )
        out["name"], out["name_key"] = name, _key(name)
    if "definition" in body or not partial:
        text = str(body.get("definition") or "").strip()
        if len(text) > DEF_MAX:
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_ENTITY, "catalog_text_too_long", "the definition is too long",
                field="definition", limit=DEF_MAX,
            )
        out["definition"] = text
    if "synonyms" in body:
        raw = body["synonyms"] if isinstance(body["synonyms"], list) else []
        syn = [" ".join(str(x).split())[:NAME_MAX] for x in raw if str(x).strip()]
        out["synonyms"] = list(dict.fromkeys(syn))[:MAX_SYNONYMS]
    if "status" in body:
        if body["status"] not in STATUSES:
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_ENTITY, "catalog_term_invalid", "status is draft or approved", field="status"
            )
        out["status"] = body["status"]
    return out


def _taken(db: Session, workspace_id: str, key: str, except_id: str | None = None) -> None:
    row = db.scalar(select(GlossaryTerm).where(GlossaryTerm.workspace_id == workspace_id, GlossaryTerm.name_key == key))
    if row is not None and row.id != except_id:
        raise ApiError(status.HTTP_409_CONFLICT, "catalog_term_exists", "a term with this name already exists", name=row.name)


def create(db: Session, workspace_id: str, user: Any, body: dict[str, Any], request: Any = None) -> GlossaryTerm:
    fields = clean(body, partial=False)
    _taken(db, workspace_id, fields["name_key"])
    limits.check_term_quota(db, workspace_id)
    owner = service.require_member(db, workspace_id, body.get("owner_id"), "owner_id") if body.get("owner_id") else None
    term = GlossaryTerm(workspace_id=workspace_id, owner_id=owner, created_by=user.id, status=fields.pop("status", "draft"), **fields)
    db.add(term)
    db.flush()
    audit.record_event(
        db, "catalog.term.create", request=request, user_id=user.id, workspace_id=workspace_id,
        target_type="glossary_term", target_id=term.id, payload={"name": term.name},
    )
    db.commit()
    db.refresh(term)
    return term


def update(db: Session, term: GlossaryTerm, user: Any, body: dict[str, Any], request: Any = None) -> GlossaryTerm:
    fields = clean(body, partial=True)
    if "name_key" in fields:
        _taken(db, term.workspace_id, fields["name_key"], term.id)
    if "owner_id" in body:
        term.owner_id = service.require_member(db, term.workspace_id, body["owner_id"], "owner_id")
    for k, v in fields.items():
        setattr(term, k, v)
    audit.record_event(
        db, "catalog.term.update", request=request, user_id=user.id, workspace_id=term.workspace_id,
        target_type="glossary_term", target_id=term.id, payload={"fields": sorted(body)},
    )
    db.commit()
    db.refresh(term)
    return term


def delete(db: Session, term: GlossaryTerm, user: Any, request: Any = None) -> None:
    for row in db.scalars(select(Lineage).where(Lineage.source_kind == "glossary_term", Lineage.source_id == term.id)):
        db.delete(row)
    audit.record_event(
        db, "catalog.term.delete", request=request, user_id=user.id, workspace_id=term.workspace_id,
        target_type="glossary_term", target_id=term.id, payload={"name": term.name},
    )
    db.delete(term)
    db.commit()


# ------------------------------------------------------------------ links


def _kind(kind: str) -> str:
    entity = TARGET_KINDS.get(kind)
    if entity is None:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_ENTITY, "catalog_term_link_invalid",
            "a term links to a column, a dataset or a metric", kind=str(kind)[:20],
        )
    return entity


def link_term(db: Session, term: GlossaryTerm, user: Any, kind: str, target_id: str, request: Any = None) -> None:
    entity = _kind(kind)
    spec = entity_registry.get(entity)
    if spec is None or not scope.rows_by_id(db, spec, term.workspace_id, [target_id]):
        raise ApiError(status.HTTP_404_NOT_FOUND, "entity_not_found", "that item was not found in this workspace", kind=entity)
    used = db.scalar(select(Lineage.id).where(Lineage.source_kind == "glossary_term", Lineage.source_id == term.id).limit(MAX_LINKS + 1).offset(MAX_LINKS))
    if used is not None:
        raise ApiError(
            status.HTTP_409_CONFLICT, "catalog_term_link_limit", "a term links to at most 500 items", limit=MAX_LINKS
        )
    links.link(
        db, ("glossary_term", term.id), (entity, target_id), RELATION, workspace_id=term.workspace_id,
        meta={"by": user.id}, verify=False,
    )
    audit.record_event(
        db, "catalog.term.link", request=request, user_id=user.id, workspace_id=term.workspace_id,
        target_type="glossary_term", target_id=term.id, payload={"kind": entity, "id": target_id},
    )
    db.commit()


def unlink_term(db: Session, term: GlossaryTerm, user: Any, kind: str, target_id: str, request: Any = None) -> None:
    entity = _kind(kind)
    links.unlink(db, ("glossary_term", term.id), (entity, target_id), RELATION, workspace_id=term.workspace_id)
    audit.record_event(
        db, "catalog.term.unlink", request=request, user_id=user.id, workspace_id=term.workspace_id,
        target_type="glossary_term", target_id=term.id, payload={"kind": entity, "id": target_id},
    )
    db.commit()


def targets_of(db: Session, term: GlossaryTerm) -> list[dict[str, Any]]:
    """What the term defines, each with the dataset it sits in and a readable label."""
    rows = list(
        db.scalars(
            select(Lineage).where(
                Lineage.workspace_id == term.workspace_id, Lineage.source_kind == "glossary_term",
                Lineage.source_id == term.id, Lineage.relation == RELATION,
            ).limit(MAX_LINKS)
        )
    )
    col_ids = [r.target_id for r in rows if r.target_kind == "catalog_column"]
    ds_ids = [r.target_id for r in rows if r.target_kind == "data_source"]
    cols = {c.id: c for c in db.scalars(select(CatalogColumn).where(CatalogColumn.id.in_(col_ids)))} if col_ids else {}
    sources = {d.id: d for d in db.scalars(select(DataSource).where(DataSource.id.in_(ds_ids)))} if ds_ids else {}
    metrics: dict[str, str] = {}
    metric_ids = [r.target_id for r in rows if r.target_kind == "metric"]
    if metric_ids:
        from pycaret_server.db import MetricDefinition

        metrics = {m.id: m.name for m in db.scalars(select(MetricDefinition).where(MetricDefinition.id.in_(metric_ids)))}
    out: list[dict[str, Any]] = []
    for r in rows:
        if r.target_kind == "catalog_column":
            c = cols.get(r.target_id)
            if c is None:
                continue
            out.append({"kind": "column", "id": c.id, "label": f"{c.asset_name}.{c.name}", "data_source_id": c.data_source_id})
        elif r.target_kind == "data_source":
            d = sources.get(r.target_id)
            if d is not None:
                out.append({"kind": "dataset", "id": d.id, "label": d.name, "data_source_id": d.id})
        elif r.target_kind == "metric" and r.target_id in metrics:
            out.append({"kind": "metric", "id": r.target_id, "label": metrics[r.target_id], "data_source_id": None})
    return out


def terms_for(db: Session, workspace_id: str, kind: str, ids: list[str]) -> dict[str, list[dict[str, str]]]:
    """``{target id: [{id, name}]}``: the terms that define each of ``ids`` (a ``catalog_column`` / ``data_source`` / ``metric``)."""
    if not ids:
        return {}
    rows = db.execute(
        select(Lineage.target_id, GlossaryTerm.id, GlossaryTerm.name)
        .join(GlossaryTerm, GlossaryTerm.id == Lineage.source_id)
        .where(
            Lineage.workspace_id == workspace_id, Lineage.source_kind == "glossary_term",
            Lineage.target_kind == kind, Lineage.target_id.in_(ids), Lineage.relation == RELATION,
        )
        .order_by(GlossaryTerm.name)
    ).all()
    out: dict[str, list[dict[str, str]]] = {}
    for target, tid, name in rows:
        out.setdefault(target, []).append({"id": tid, "name": name})
    return out


def term_json(db: Session, term: GlossaryTerm, *, with_targets: bool = True) -> dict[str, Any]:
    owner = service.people(db, {term.owner_id}).get(term.owner_id) if term.owner_id else None
    out: dict[str, Any] = {
        "id": term.id, "name": term.name, "definition": term.definition, "synonyms": list(term.synonyms or []),
        "status": term.status, "owner": owner, "created_at": service.iso(term.created_at), "updated_at": service.iso(term.updated_at),
    }
    if with_targets:
        out["targets"] = targets_of(db, term)
    return out
