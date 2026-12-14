"""The catalog page of one dataset: notes, columns, trust score, freshness, usage, lineage."""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server.catalog import columns as col_index
from pycaret_server.catalog import glossary, service
from pycaret_server.catalog.models import CatalogColumn
from pycaret_server.db import Dataset, DataSource


def column_json(c: CatalogColumn, terms: list[dict[str, str]]) -> dict[str, Any]:
    return {
        "id": c.id, "name": c.name, "dtype": c.dtype, "ordinal": c.ordinal, "description": c.description,
        "tags": list(c.tags or []), "sensitivity": c.sensitivity, "sensitivity_source": c.sensitivity_source,
        "present": c.present, "terms": terms,
    }


def versions_json(db: Session, ds: DataSource, limit: int = 5) -> list[dict[str, Any]]:
    rows = db.scalars(select(Dataset).where(Dataset.data_source_id == ds.id).order_by(Dataset.version.desc()).limit(limit))
    return [
        {
            "id": v.id, "version": v.version, "status": v.status, "rows": v.row_count, "bytes": v.byte_count,
            "trigger": v.trigger, "created_at": service.iso(v.created_at), "columns": len(col_index.columns_of(v.schema_json)),
        }
        for v in rows
    ]


def build(db: Session, user: Any, ds: DataSource, *, with_lineage: bool = True) -> dict[str, Any]:
    from pycaret_server.contracts import service as contracts

    col_index.ensure_synced(db, ds.workspace_id)
    f = service.facts(db, ds.workspace_id, [ds])[ds.id]
    asset = f["asset"]
    cols = service.list_columns(db, ds.id, include_gone=True)
    terms = glossary.terms_for(db, ds.workspace_id, "catalog_column", [c.id for c in cols])
    ds_terms = glossary.terms_for(db, ds.workspace_id, "data_source", [ds.id]).get(ds.id, [])
    contract = contracts.get(db, ds.id)
    out = service.summary_json(ds, f)
    out.update(
        {
            "workspace_id": ds.workspace_id,
            "columns_list": [column_json(c, terms.get(c.id, [])) for c in cols],
            "terms": ds_terms,
            "quality": f["quality"],
            "contract": (
                {
                    "status": contract.last_status, "enabled": contract.enabled, "checked_at": service.iso(contract.last_checked_at),
                    "violations": (contract.last_violations or [])[:5],
                }
                if contract is not None
                else None
            ),
            "certification_detail": {
                "state": asset.certification if asset else "none",
                "note": asset.certification_note if asset else None,
                "certified_by": service.people(db, {asset.certified_by}).get(asset.certified_by) if asset and asset.certified_by else None,
                "certified_at": service.iso(asset.certified_at) if asset else None,
                "deprecation_note": asset.deprecation_note if asset else None,
                "deprecated_at": service.iso(asset.deprecated_at) if asset else None,
                "replaced_by": None,
            },
            "versions": versions_json(db, ds),
            "can_certify": service.can_certify(db, user, ds, asset),
        }
    )
    if asset and asset.replaced_by_id:
        other = db.get(DataSource, asset.replaced_by_id)
        if other is not None and other.workspace_id == ds.workspace_id:
            out["certification_detail"]["replaced_by"] = {"id": other.id, "name": other.name}
    if with_lineage:
        try:
            out["consumers"] = service.consumers_of(db, user, ds.workspace_id, ds.id)
        except Exception:  # noqa: BLE001 - lineage never takes the catalog page down
            out["consumers"] = None
    return out
