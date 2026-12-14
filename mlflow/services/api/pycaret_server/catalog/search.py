"""Catalog search: the entity graph's search, regrouped by dataset and narrowed by facets.

The words go to :func:`pycaret_server.entities.search.search` (so the same ranking, the same
authorization and the same trigram / full-text support apply) restricted to the kinds that mean
"data": datasets, columns, glossary terms, metrics and feature views. Every hit is then traced to
the dataset it belongs to, so "which table has a customer email" answers with tables, each saying
which of its columns matched. Tags are matched here, since they live on the asset.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import String, cast, select
from sqlalchemy.orm import Session

from pycaret_server.catalog import columns as col_index
from pycaret_server.catalog import service
from pycaret_server.catalog.models import CatalogAsset, CatalogColumn, GlossaryTerm
from pycaret_server.db import Lineage
from pycaret_server.entities import search as entity_search

KINDS = ["data_source", "catalog_column", "glossary_term", "metric", "feature_view"]
MIN_QUERY = entity_search.MIN_QUERY
HITS = 200


def _assets_of_metrics(db: Session, workspace_id: str, ids: list[str]) -> dict[str, str]:
    from pycaret_server.db import MetricDefinition

    return {
        m.id: m.data_source_id
        for m in db.scalars(select(MetricDefinition).where(MetricDefinition.workspace_id == workspace_id, MetricDefinition.id.in_(ids)))
        if m.data_source_id
    }


def _assets_of_views(db: Session, workspace_id: str, ids: list[str]) -> dict[str, str]:
    from pycaret_server.db import FeatureView

    return {
        v.id: v.data_source_id
        for v in db.scalars(select(FeatureView).where(FeatureView.workspace_id == workspace_id, FeatureView.id.in_(ids)))
        if v.data_source_id
    }


def search(
    db: Session, user: Any, workspace_id: str, q: str, *, limit: int = 50, offset: int = 0, sort: str = "relevance",
    **facets: Any,
) -> dict[str, Any]:
    """Datasets matching ``q`` (name, description, tag, column, glossary term), with facets applied."""
    q = (q or "").strip()[: entity_search.MAX_QUERY]
    if len(q) < MIN_QUERY:
        out = service.list_assets(db, workspace_id, user=user, sort="name" if sort == "relevance" else sort, limit=limit, offset=offset, **facets)
        return {"query": q, "terms": [], **out, "too_short": bool(q)}
    col_index.ensure_synced(db, workspace_id)
    res = entity_search.search(db, user, workspace_id, q, kinds=KINDS, limit=HITS, per_kind=HITS // 2)
    by_kind: dict[str, list[dict[str, Any]]] = {}
    for hit in res["results"]:
        by_kind.setdefault(hit["kind"], []).append(hit)

    found: dict[str, dict[str, Any]] = {}

    def add(asset_id: str | None, score: float, match: dict[str, Any]) -> None:
        if not asset_id:
            return
        slot = found.setdefault(asset_id, {"score": 0.0, "matched": []})
        slot["score"] = max(slot["score"], score)
        if match not in slot["matched"] and len(slot["matched"]) < 8:
            slot["matched"].append(match)

    for hit in by_kind.get("data_source", []):
        add(hit["id"], hit["score"] + 5, {"type": "dataset", "label": hit["label"]})
    col_hits = {h["id"]: h for h in by_kind.get("catalog_column", [])}
    if col_hits:
        for c in db.scalars(select(CatalogColumn).where(CatalogColumn.id.in_(list(col_hits)))):
            add(c.data_source_id, col_hits[c.id]["score"], {"type": "column", "id": c.id, "name": c.name, "description": c.description})
    terms: list[GlossaryTerm] = []
    term_hits = {h["id"]: h for h in by_kind.get("glossary_term", [])}
    if term_hits:
        terms = list(db.scalars(select(GlossaryTerm).where(GlossaryTerm.id.in_(list(term_hits)))))
        for t in terms:
            for r in db.scalars(
                select(Lineage).where(
                    Lineage.workspace_id == workspace_id, Lineage.source_kind == "glossary_term", Lineage.source_id == t.id
                ).limit(500)
            ):
                match = {"type": "term", "id": t.id, "name": t.name}
                if r.target_kind == "data_source":
                    add(r.target_id, term_hits[t.id]["score"] - 5, match)
                elif r.target_kind == "catalog_column":
                    col = db.get(CatalogColumn, r.target_id)
                    if col is not None:
                        add(col.data_source_id, term_hits[t.id]["score"] - 5, {**match, "column": col.name})
    metric_hits = {h["id"]: h for h in by_kind.get("metric", [])}
    for mid, asset in (_assets_of_metrics(db, workspace_id, list(metric_hits)).items() if metric_hits else []):
        add(asset, metric_hits[mid]["score"] - 10, {"type": "metric", "label": metric_hits[mid]["label"]})
    view_hits = {h["id"]: h for h in by_kind.get("feature_view", [])}
    for vid, asset in (_assets_of_views(db, workspace_id, list(view_hits)).items() if view_hits else []):
        add(asset, view_hits[vid]["score"] - 10, {"type": "feature_view", "label": view_hits[vid]["label"]})
    low = q.lower()
    for asset_id, tags in db.execute(
        select(CatalogAsset.data_source_id, CatalogAsset.tags).where(
            CatalogAsset.workspace_id == workspace_id, cast(CatalogAsset.tags, String).ilike(f"%{low}%")
        )
    ):
        for tag in tags or []:
            if low in tag:
                add(asset_id, 60.0, {"type": "tag", "name": tag})
    out = service.list_assets(db, workspace_id, user=user, ids=list(found), sort="name", limit=len(found) + 1, offset=0, **facets)
    items = out["items"]
    for it in items:
        it["matched"] = found[it["id"]]["matched"]
        it["score"] = round(found[it["id"]]["score"], 2)
    if sort == "relevance":
        items.sort(key=lambda r: (-r["score"], r["name"].lower()))
    else:
        key = {"quality": lambda r: (-r["quality_score"], r["name"]), "views": lambda r: (-r["usage"]["views"], r["name"])}.get(
            sort, lambda r: r["name"].lower()
        )
        items.sort(key=key)
    total = len(items)
    return {
        "query": q, "too_short": False, "items": items[offset : offset + limit], "total": total, "limit": limit, "offset": offset,
        "facets": out["facets"],
        "terms": [{"id": t.id, "name": t.name, "definition": t.definition, "status": t.status} for t in terms][:10],
    }
