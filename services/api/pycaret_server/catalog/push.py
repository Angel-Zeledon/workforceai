"""What the catalog adds to the entities published to an external data catalog (Microsoft Purview).

``govern2.catalogs.purview_entities`` calls :func:`enrich_purview` last: every dataset that carries
catalog notes (a description, an owner, tags, a certification) becomes, or updates, the Atlas
``DataSet`` that holds its qualified name. Atlas rejects attributes its type does not define, so only
standard ones travel: the ``description``, a one-line ``userDescription`` with owner, steward,
certification, sensitivity and trust, and the entity ``labels`` (the tags plus ``certified`` /
``deprecated``). Unity Catalog stores models only in this connector, so it carries no dataset tags.
"""

from __future__ import annotations

import logging
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server.catalog import service
from pycaret_server.catalog.models import CatalogAsset
from pycaret_server.db import DataSource, Workspace

_log = logging.getLogger(__name__)
MAX_DATASETS = 500
LABEL_MAX = 50


def labels_for(asset: CatalogAsset | None, sensitivity: str | None) -> list[str]:
    out: list[str] = []
    if asset is not None:
        out += [t for t in (asset.tags or [])]
        if asset.certification in ("certified", "deprecated"):
            out.append(asset.certification)
    if sensitivity:
        out.append(f"sensitivity:{sensitivity}")
    return list(dict.fromkeys(x[:LABEL_MAX] for x in out))[:30]


def enrich_purview(db: Session, ws: Workspace, entities: dict[str, dict[str, Any]]) -> int:
    """Add or update the dataset entities of ``entities`` (keyed by qualified name); returns how many."""
    from pycaret_server.govern2 import openlineage

    assets = {
        a.data_source_id: a
        for a in db.scalars(select(CatalogAsset).where(CatalogAsset.workspace_id == ws.id).limit(MAX_DATASETS))
    }
    sources = list(db.scalars(select(DataSource).where(DataSource.workspace_id == ws.id).limit(MAX_DATASETS)))
    facts = service.facts(db, ws.id, [s for s in sources if s.id in assets or (s.description or "").strip()])
    n = 0
    for ds in sources:
        f = facts.get(ds.id)
        if f is None:
            continue
        asset: CatalogAsset | None = f["asset"]
        if asset is None and not (ds.description or "").strip():
            continue
        qn = f"{openlineage.namespace(ws)}/datasource/{ds.name}"
        ent = entities.setdefault(
            qn, {"typeName": "DataSet", "attributes": {"qualifiedName": qn, "name": f"datasource/{ds.name}", "description": "Data source"}}
        )
        attrs = ent.setdefault("attributes", {})
        if (ds.description or "").strip():
            attrs["description"] = ds.description.strip()[:4000]
        facts_line = [
            f"owner {f['owner']['email']}" if f["owner"] else None,
            f"steward {f['steward']['email']}" if f["steward"] else None,
            asset.certification if asset is not None and asset.certification != "none" else None,
            f"sensitivity {f['sensitivity']}" if f["sensitivity"] else None,
            f"trust {f['quality']['score']}/100",
        ]
        attrs["userDescription"] = ("mymlflow catalog: " + ", ".join(x for x in facts_line if x))[:1000]
        labels = labels_for(asset, f["sensitivity"])
        if labels:
            ent["labels"] = labels
        n += 1
    return n
