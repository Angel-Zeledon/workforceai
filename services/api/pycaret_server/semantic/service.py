"""Semantic models in the database: save versions, read, query, import governed metrics."""

from __future__ import annotations

import re
import unicodedata
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from pycaret_server.audit import record_event
from pycaret_server.billing import plans
from pycaret_server.config import get_settings
from pycaret_server.db import SemanticModel, SemanticModelVersion, User
from pycaret_server.metrics import service as metric_service
from pycaret_server.semantic import query as qmod
from pycaret_server.semantic import spec as specmod
from pycaret_server.semantic.spec import SemanticError

KEEP_VERSIONS = 30
MAX_PER_WORKSPACE = 100


def _iso(v: datetime | None) -> str | None:
    if v is None:
        return None
    if v.tzinfo is None:
        v = v.replace(tzinfo=UTC)
    return v.isoformat()


def cap(db: Session, workspace_id: str, attr: str) -> int | None:
    _plan, limits = plans._workspace_limits(db, workspace_id)  # noqa: SLF001
    return getattr(limits, attr, None) if limits is not None else None


def model_count(db: Session, workspace_id: str) -> int:
    return int(
        db.scalar(
            select(func.count()).select_from(SemanticModel).where(
                SemanticModel.workspace_id == workspace_id, SemanticModel.archived_at.is_(None)
            )
        )
        or 0
    )


def active_models(db: Session, workspace_id: str) -> list[SemanticModel]:
    return list(
        db.scalars(
            select(SemanticModel)
            .where(SemanticModel.workspace_id == workspace_id, SemanticModel.archived_at.is_(None))
            .order_by(SemanticModel.name, SemanticModel.id)
        )
    )


def get_active(db: Session, workspace_id: str, model_id: str) -> SemanticModel | None:
    m = db.get(SemanticModel, model_id)
    if m is None or m.archived_at is not None or m.workspace_id != workspace_id:
        return None
    return m


def versions_of(db: Session, model_id: str) -> list[SemanticModelVersion]:
    return list(
        db.scalars(
            select(SemanticModelVersion).where(SemanticModelVersion.model_id == model_id).order_by(SemanticModelVersion.version)
        )
    )


def version(db: Session, m: SemanticModel, number: int | None = None) -> SemanticModelVersion | None:
    return db.scalar(
        select(SemanticModelVersion).where(
            SemanticModelVersion.model_id == m.id, SemanticModelVersion.version == (number or m.current_version)
        )
    )


def _names(db: Session, ids: set[str | None]) -> dict[str, str]:
    ids2 = {i for i in ids if i}
    if not ids2:
        return {}
    rows = db.execute(select(User.id, User.display_name, User.email).where(User.id.in_(ids2))).all()
    return {r[0]: (r[1] or r[2].split("@")[0]) for r in rows}


def serialise(db: Session, m: SemanticModel, *, detail: bool = False) -> dict[str, Any]:
    cur = version(db, m)
    names = _names(db, {m.created_by})
    spec = cur.spec if cur else None
    out: dict[str, Any] = {
        "id": m.id,
        "workspace_id": m.workspace_id,
        "slug": m.slug,
        "name": m.name,
        "description": m.description,
        "current_version": m.current_version,
        "created_by": names.get(m.created_by or ""),
        "created_at": _iso(m.created_at),
        "updated_at": _iso(m.updated_at),
        "counts": {
            "entities": len(spec["entities"]) if spec else 0,
            "relationships": len(spec["relationships"]) if spec else 0,
            "measures": len(spec["measures"]) if spec else 0,
            "hierarchies": len(spec["hierarchies"]) if spec else 0,
        },
    }
    if detail:
        out["spec"] = spec
        out["versions"] = [
            {"version": v.version, "note": v.note, "created_at": _iso(v.created_at)} for v in versions_of(db, m.id)
        ]
    return out


def slugify(name: str) -> str:
    nfd = unicodedata.normalize("NFD", name.lower())
    plain = "".join(c for c in nfd if not unicodedata.combining(c))
    s = re.sub(r"[^a-z0-9]+", "_", plain).strip("_")[:48]
    return s if s and s[0].isalpha() else "model"


def _slug_for(db: Session, ws: str, name: str) -> str:
    base = slugify(name)
    taken = set(db.scalars(select(SemanticModel.slug).where(SemanticModel.workspace_id == ws)))
    slug, n = base, 2
    while slug in taken:
        suffix = f"_{n}"
        slug = base[: 48 - len(suffix)] + suffix
        n += 1
    return slug


def catalogs_for(db: Session, workspace_id: str, data_source_ids: set[str]) -> dict[str, dict[str, Any]]:
    return {ds: metric_service.load_catalog(db, workspace_id, ds) for ds in data_source_ids}


def create(
    db: Session, *, workspace_id: str, name: str, description: str | None, spec: dict[str, Any],
    user: Any, note: str | None = None, request: Any = None,
) -> SemanticModel:
    if model_count(db, workspace_id) >= MAX_PER_WORKSPACE:
        raise SemanticError("limit", "too many semantic models", max=MAX_PER_WORKSPACE)
    limit = cap(db, workspace_id, "max_semantic_models")
    if limit is not None and model_count(db, workspace_id) >= limit:
        raise SemanticError("plan_limit", "the model limit is reached", max=limit)
    m = SemanticModel(
        workspace_id=workspace_id, slug=_slug_for(db, workspace_id, name), name=name,
        description=description, current_version=1, created_by=user.id,
    )
    db.add(m)
    db.flush()
    db.add(SemanticModelVersion(model_id=m.id, version=1, spec=spec, note=note, created_by=user.id))
    record_event(
        db, "semantic.create", request=request, user_id=user.id, workspace_id=workspace_id,
        target_type="semantic_model", target_id=m.id, payload={"slug": m.slug, "version": 1},
    )
    return m


def save_version(
    db: Session, m: SemanticModel, *, spec: dict[str, Any], user: Any, name: str | None = None,
    description: str | None = None, note: str | None = None, request: Any = None, action: str = "semantic.update",
) -> SemanticModelVersion:
    latest = versions_of(db, m.id)[-1].version
    v = SemanticModelVersion(model_id=m.id, version=latest + 1, spec=spec, note=note, created_by=user.id)
    db.add(v)
    m.current_version = v.version
    if name:
        m.name = name
    if description is not None:
        m.description = description or None
    m.updated_at = datetime.now(UTC)
    db.flush()
    old = versions_of(db, m.id)
    for o in old[:-KEEP_VERSIONS]:
        db.delete(o)
    record_event(
        db, action, request=request, user_id=user.id, workspace_id=m.workspace_id,
        target_type="semantic_model", target_id=m.id, payload={"slug": m.slug, "version": v.version},
    )
    return v


def archive(db: Session, m: SemanticModel, *, user: Any, request: Any = None) -> None:
    m.archived_at = datetime.now(UTC)
    record_event(
        db, "semantic.delete", request=request, user_id=user.id, workspace_id=m.workspace_id,
        target_type="semantic_model", target_id=m.id, payload={"slug": m.slug},
    )


# ----------------------------------------------------------- data access


def schemas_for(db: Session, user: Any, data_source_ids: set[str], workspace_id: str) -> dict[str, list[Any]]:
    """Column kinds per data source (a source of another workspace is refused)."""
    from fastapi import status

    from pycaret_server.api.ask_data import _data_source, _schema
    from pycaret_server.ask_data.dsl import Column
    from pycaret_server.errors import ApiError

    out: dict[str, list[Any]] = {}
    for ds_id in data_source_ids:
        ds = _data_source(db, user, ds_id)
        if ds.workspace_id != workspace_id:
            raise ApiError(status.HTTP_404_NOT_FOUND, "data_source_not_found", "data source not found")
        out[ds_id] = [Column(f["name"], f["kind"]) for f in _schema(ds, user, db)["columns"]]
    return out


def validate(db: Session, user: Any, workspace_id: str, raw: Any) -> dict[str, Any]:
    ds_ids: set[str] = set()
    if isinstance(raw, dict):
        for e in raw.get("entities") or []:
            if isinstance(e, dict) and isinstance(e.get("data_source_id"), str):
                ds_ids.add(e["data_source_id"])
    from pycaret_server.perms import service as perms

    for ds_id in ds_ids:
        perms.require_viewer_of(db, user, "data_source", ds_id)  # an author reads only what they can see
    schemas = schemas_for(db, user, ds_ids, workspace_id)
    return specmod.normalise_spec(raw, schemas, catalogs_for(db, workspace_id, ds_ids))


def run_query(
    db: Session, user: Any, m: SemanticModel, request_body: Any, number: int | None = None, *, hold_slot: bool = True
) -> dict[str, Any]:
    """Run a query. ``hold_slot=False`` when the caller already holds the Ask concurrency slot (a dashboard render)."""
    from contextlib import nullcontext

    from pycaret_server.api.ask_data import _data_source, _prepare, _slot

    v = version(db, m, number)
    if v is None:
        raise SemanticError("not_found", "version not found")
    spec = v.spec
    ents = {e["key"]: e for e in spec["entities"]}
    ds_ids = {e["data_source_id"] for e in spec["entities"]}
    for ds_id in ds_ids:
        _data_source(db, user, ds_id)  # the caller may read every source the model reads
    catalogs = catalogs_for(db, m.workspace_id, ds_ids)
    s = get_settings()
    touched = cap(db, m.workspace_id, "max_semantic_join_rows") or s.semantic_max_join_rows

    from pycaret_server import bi_security

    # Row security (bi-rls): every entity frame is limited to the rows this caller may see.
    viewer = bi_security.viewer_for(db, user, m.workspace_id)

    def loader(key: str):
        ds = _data_source(db, user, ents[key]["data_source_id"])
        prepared = _prepare(ds, user, db, viewer)
        kinds = {c.name: c.kind for c in prepared.columns}
        return prepared.df, kinds, prepared.truncated

    with _slot() if hold_slot else nullcontext():
        return qmod.resolve_query(
            spec, request_body, loader, catalogs=catalogs,
            max_touched=min(touched, s.semantic_max_join_rows), time_limit_s=s.semantic_time_limit_seconds,
        )


def import_metrics(db: Session, user: Any, m: SemanticModel, request: Any = None) -> tuple[SemanticModelVersion | None, int]:
    """Add one measure per approved governed metric of the entities' data sources (idempotent)."""
    v = version(db, m)
    assert v is not None
    spec = {k: list(val) for k, val in v.spec.items()}
    have = {x["key"] for x in spec["measures"]}
    have_metrics = {(x["entity"], x["metric"]) for x in spec["measures"] if x["kind"] == "metric"}
    seen_ds: set[str] = set()
    added = 0
    for e in spec["entities"]:
        ds = e["data_source_id"]
        if ds in seen_ds:
            continue
        seen_ds.add(ds)
        for slug, r in metric_service.load_catalog(db, m.workspace_id, ds).items():
            if (e["key"], slug) in have_metrics or len(spec["measures"]) >= specmod.MAX_MEASURES:
                continue
            key = slug[:32] if slug[:1].isalpha() else f"m_{slug}"[:32]
            base, n = key, 2
            while key in have:
                key = f"{base[:28]}_{n}"
                n += 1
            have.add(key)
            u = r.spec.get("unit") or "other"
            spec["measures"].append({
                "key": key, "label": r.name, "description": r.spec.get("description"),
                "unit": u, "currency": r.spec.get("currency") if u == "money" else None,
                "decimals": None, "kind": "metric", "entity": e["key"], "agg": None, "expression": None,
                "column": None, "filters": [], "metric": slug, "formula": None,
            })
            added += 1
    if not added:
        return None, 0
    return save_version(db, m, spec=spec, user=user, note="import-metrics", request=request, action="semantic.import_metrics"), added
