"""Catalog logic: assets, column notes, certification, trust score, usage, facets.

Read paths take care to stay cheap: the list of a workspace is a handful of grouped queries (never
one per dataset), and the lineage of one dataset is the entity graph's own walk. Writes validate
people against the workspace's members and record an audit event.
"""

from __future__ import annotations

import re
from datetime import UTC, date, datetime, timedelta
from typing import Any

from fastapi import status
from sqlalchemy import String, cast, func, or_, select
from sqlalchemy.orm import Session

from pycaret_server import audit
from pycaret_server.catalog import columns as col_index
from pycaret_server.catalog import sensitivity
from pycaret_server.catalog.models import CatalogAsset, CatalogColumn, CatalogView, GlossaryTerm
from pycaret_server.db import DataSource, Lineage, User, WorkspaceMember
from pycaret_server.errors import ApiError

CERTIFICATIONS = ("none", "certified", "deprecated")
MAX_TAGS = 20
TAG_MAX = 40
DESC_MAX = 4000
COL_DESC_MAX = 1000
NOTE_MAX = 500
USAGE_DAYS = 30
_TAG_RE = re.compile(r"^[\w][\w .:/+\-]*$", re.UNICODE)


def _aware(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def iso(dt: datetime | None) -> str | None:
    dt = _aware(dt)
    return dt.isoformat() if dt else None


# ------------------------------------------------------------------ validation


def clean_tags(raw: Any) -> list[str]:
    """Lower-cased, trimmed, unique tags; a tag that is not a short plain word raises."""
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise ApiError(status.HTTP_422_UNPROCESSABLE_ENTITY, "catalog_tags_invalid", "tags is a list of short words", reason="type")
    out: list[str] = []
    for item in raw:
        tag = re.sub(r"\s+", " ", str(item or "")).strip().lower()
        if not tag:
            continue
        if len(tag) > TAG_MAX or not _TAG_RE.match(tag):
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_ENTITY, "catalog_tags_invalid",
                f"{tag[:20]!r} is not a valid tag", reason="tag", tag=tag[:TAG_MAX],
            )
        if tag not in out:
            out.append(tag)
    if len(out) > MAX_TAGS:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_ENTITY, "catalog_tags_invalid", f"at most {MAX_TAGS} tags", reason="count", limit=MAX_TAGS
        )
    return out


def require_member(db: Session, workspace_id: str, user_id: str | None, field: str) -> str | None:
    """``user_id`` must belong to a member of the workspace (``None`` clears the field)."""
    if not user_id:
        return None
    ok = db.scalar(
        select(WorkspaceMember.id).where(WorkspaceMember.workspace_id == workspace_id, WorkspaceMember.user_id == user_id)
    )
    if ok is None:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_ENTITY, "catalog_person_invalid",
            "that person is not a member of this workspace", field=field,
        )
    return user_id


def people(db: Session, ids: set[str | None]) -> dict[str, dict[str, str | None]]:
    keep = [i for i in ids if i]
    if not keep:
        return {}
    return {
        u.id: {"id": u.id, "name": u.display_name or u.email.split("@")[0], "email": u.email}
        for u in db.scalars(select(User).where(User.id.in_(keep)))
    }


# ------------------------------------------------------------------ assets


def get_asset(db: Session, data_source_id: str) -> CatalogAsset | None:
    return db.scalar(select(CatalogAsset).where(CatalogAsset.data_source_id == data_source_id))


def ensure_asset(db: Session, ds: DataSource) -> CatalogAsset:
    a = get_asset(db, ds.id)
    if a is None:
        a = CatalogAsset(workspace_id=ds.workspace_id, data_source_id=ds.id, certification="none", tags=[])
        db.add(a)
        db.flush()
    return a


def update_asset(db: Session, ds: DataSource, user: Any, body: dict[str, Any], request: Any = None) -> CatalogAsset:
    a = ensure_asset(db, ds)
    changed: list[str] = []
    if "tags" in body:
        a.tags = clean_tags(body["tags"])
        changed.append("tags")
    for field in ("owner_id", "steward_id"):
        if field in body:
            setattr(a, field, require_member(db, ds.workspace_id, body[field], field))
            changed.append(field)
    if "description" in body:
        text = (body["description"] or "").strip()
        if len(text) > DESC_MAX:
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_ENTITY, "catalog_text_too_long", "the description is too long",
                field="description", limit=DESC_MAX,
            )
        ds.description = text or None
        changed.append("description")
    a.updated_by = user.id
    audit.record_event(
        db, "catalog.asset.update", request=request, user_id=user.id, workspace_id=ds.workspace_id,
        target_type="data_source", target_id=ds.id, payload={"fields": changed},
    )
    db.commit()
    db.refresh(a)
    return a


# ------------------------------------------------------------------ columns


def list_columns(db: Session, data_source_id: str, *, include_gone: bool = False) -> list[CatalogColumn]:
    q = select(CatalogColumn).where(CatalogColumn.data_source_id == data_source_id)
    if not include_gone:
        q = q.where(CatalogColumn.present.is_(True))
    return list(db.scalars(q.order_by(CatalogColumn.ordinal, CatalogColumn.name)))


def column_fields(body: dict[str, Any]) -> dict[str, Any]:
    """Validated column changes (``description``, ``tags``, ``sensitivity``)."""
    out: dict[str, Any] = {}
    if "description" in body:
        text = (body["description"] or "").strip()
        if len(text) > COL_DESC_MAX:
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_ENTITY, "catalog_text_too_long", "the description is too long",
                field="description", limit=COL_DESC_MAX,
            )
        out["description"] = text or None
    if "tags" in body:
        out["tags"] = clean_tags(body["tags"])
    if "sensitivity" in body:
        klass = body["sensitivity"]
        if klass in (None, ""):
            out["sensitivity"], out["sensitivity_source"] = None, None
        elif klass in sensitivity.CLASSES:
            src = body.get("sensitivity_source") if body.get("sensitivity_source") in ("rule", "llm") else "manual"
            out["sensitivity"], out["sensitivity_source"] = klass, src
        else:
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_ENTITY, "catalog_sensitivity_invalid",
                "choose one of the sensitivity classes", classes=list(sensitivity.CLASSES),
            )
    return out


def update_column(db: Session, col: CatalogColumn, user: Any, body: dict[str, Any], request: Any = None) -> CatalogColumn:
    for k, v in column_fields(body).items():
        setattr(col, k, v)
    col.updated_by = user.id
    audit.record_event(
        db, "catalog.column.update", request=request, user_id=user.id, workspace_id=col.workspace_id,
        target_type="data_source", target_id=col.data_source_id, payload={"column": col.name[:64], "fields": sorted(body)},
    )
    db.commit()
    db.refresh(col)
    return col


def suggestions(db: Session, ds: DataSource, *, with_llm: bool, user: Any, language: str | None) -> dict[str, Any]:
    """Rule suggestions for unclassified columns, plus the LLM's when asked (advisory, nothing is applied)."""
    snap = col_index.latest_version(db, ds.id)
    cols = col_index.columns_of(snap.schema_json) if snap is not None else []
    sample = (snap.schema_json or {}).get("sample_rows") if snap is not None else None
    done = {c.name for c in list_columns(db, ds.id) if c.sensitivity}
    out = [s for s in sensitivity.suggest(cols, sample) if s["column"] not in done]
    fallback: str | None = None
    advice_summary = ""
    if with_llm:
        from pycaret_server.catalog import limits
        from pycaret_server.llm.router import ConsultationContext, ConsultationFailed, NoLLMConfigured, get_router

        limits.check_llm_quota(db, ds.workspace_id)
        try:
            advice, _row = get_router().consult(
                db,
                ConsultationContext(
                    workspace_id=ds.workspace_id, user_id=user.id, consultation_type=limits.LLM_CONSULTATION,
                    system=sensitivity.SYSTEM, user=sensitivity.llm_prompt(ds.name, cols), output_schema=sensitivity.OUTPUT_SCHEMA,
                    language=language, max_tokens=1500, redact=True,
                ),
            )
            have = {s["column"] for s in out}
            for s in sensitivity.clean_llm(advice, cols):
                if s["column"] not in done and s["column"] not in have:
                    out.append(s)
            advice_summary = (advice.reasoning_summary or "")[:500]
        except NoLLMConfigured:
            fallback = "no_llm"
        except ConsultationFailed:
            fallback = "llm_failed"
    return {"data_source_id": ds.id, "suggestions": out, "llm_fallback": fallback, "summary": advice_summary}


def apply_columns(db: Session, ds: DataSource, user: Any, items: list[dict[str, Any]], request: Any = None) -> int:
    """Set description / tags / sensitivity of several columns at once (accepting suggestions)."""
    by_name = {c.name: c for c in list_columns(db, ds.id, include_gone=True)}
    n = 0
    for item in items:
        col = by_name.get(str(item.get("column", "")))
        if col is None:
            raise ApiError(
                status.HTTP_404_NOT_FOUND, "catalog_column_not_found", "that column does not exist in this dataset",
                column=str(item.get("column", ""))[:64],
            )
        for k, v in column_fields(item).items():
            setattr(col, k, v)
        col.updated_by = user.id
        n += 1
    audit.record_event(
        db, "catalog.column.bulk", request=request, user_id=user.id, workspace_id=ds.workspace_id,
        target_type="data_source", target_id=ds.id, payload={"columns": n},
    )
    db.commit()
    return n


# ------------------------------------------------------------------ certification


def can_certify(db: Session, user: Any, ds: DataSource, asset: CatalogAsset | None) -> bool:
    """Workspace admins, and the owner or steward of the dataset, vouch for it."""
    from pycaret_server import authz

    if "settings.manage" in authz.effective_permissions(db, user, ds.workspace_id):
        return True
    return asset is not None and user.id in (asset.owner_id, asset.steward_id)


def certify(db: Session, ds: DataSource, user: Any, note: str | None, request: Any = None) -> CatalogAsset:
    a = ensure_asset(db, ds)
    if not can_certify(db, user, ds, a):
        raise ApiError(
            status.HTTP_403_FORBIDDEN, "catalog_certify_forbidden",
            "only an admin, the owner or the steward of a dataset can certify it",
        )
    missing: list[str] = []
    if not (ds.description or "").strip():
        missing.append("description")
    if not (a.owner_id or a.steward_id):
        missing.append("owner")
    if missing:
        raise ApiError(
            status.HTTP_409_CONFLICT, "catalog_certify_requirements",
            "a dataset needs a description and an owner or steward before it is certified", missing=missing,
        )
    a.certification, a.certified_by, a.certified_at = "certified", user.id, datetime.now(UTC)
    a.certification_note = (note or "").strip()[:NOTE_MAX] or None
    a.deprecated_at = a.deprecation_note = a.replaced_by_id = None
    _announce(db, ds, user, "certified", request, note=a.certification_note)
    return a


def uncertify(db: Session, ds: DataSource, user: Any, request: Any = None) -> CatalogAsset:
    a = ensure_asset(db, ds)
    if not can_certify(db, user, ds, a):
        raise ApiError(
            status.HTTP_403_FORBIDDEN, "catalog_certify_forbidden",
            "only an admin, the owner or the steward of a dataset can certify it",
        )
    a.certification = "none"
    a.certified_by = a.certified_at = a.certification_note = None
    a.deprecated_at = a.deprecation_note = a.replaced_by_id = None
    _announce(db, ds, user, "uncertified", request)
    return a


def deprecate(
    db: Session, ds: DataSource, user: Any, note: str | None, replaced_by: str | None, request: Any = None
) -> CatalogAsset:
    a = ensure_asset(db, ds)
    if not can_certify(db, user, ds, a):
        raise ApiError(
            status.HTTP_403_FORBIDDEN, "catalog_certify_forbidden",
            "only an admin, the owner or the steward of a dataset can certify it",
        )
    if replaced_by:
        if replaced_by == ds.id:
            raise ApiError(status.HTTP_422_UNPROCESSABLE_ENTITY, "catalog_replacement_invalid", "a dataset cannot replace itself")
        other = db.get(DataSource, replaced_by)
        if other is None or other.workspace_id != ds.workspace_id:
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_ENTITY, "catalog_replacement_invalid",
                "the replacement must be a dataset of this workspace",
            )
    a.certification, a.deprecated_at = "deprecated", datetime.now(UTC)
    a.deprecation_note = (note or "").strip()[:NOTE_MAX] or None
    a.replaced_by_id = replaced_by or None
    a.certified_by = a.certified_at = a.certification_note = None
    _announce(db, ds, user, "deprecated", request, note=a.deprecation_note, replaced_by=replaced_by)
    return a


def _announce(db: Session, ds: DataSource, user: Any, event: str, request: Any, **fields: Any) -> None:
    from pycaret_server.transforms import seams

    a = get_asset(db, ds.id)
    if a is not None:
        a.updated_by = user.id
    audit.record_event(
        db, f"catalog.{event}", request=request, user_id=user.id, workspace_id=ds.workspace_id,
        target_type="data_source", target_id=ds.id, payload={k: v for k, v in fields.items() if v},
    )
    db.commit()
    seams.emit_activity(db, ds.workspace_id, f"catalog.{event}", data_source_id=ds.id, name=ds.name, actor=user.id)


# ------------------------------------------------------------------ freshness, trust score

#: Points a quality part can earn; parts that do not apply to a dataset are left out of the score.
QUALITY_MAX = {"freshness": 25, "contract": 25, "documentation": 20, "ownership": 10, "validation": 20}


def _suite_status(db: Session, data_source_ids: list[str]) -> dict[str, str]:
    """Worst status of the latest run of each enabled validation suite, per dataset (suites optional)."""
    try:
        from pycaret_server.dataval.models import DataSuite, DataSuiteRun
    except Exception:  # noqa: BLE001 - validation package absent from this build
        return {}
    if not data_source_ids:
        return {}
    suites = db.execute(
        select(DataSuite.id, DataSuite.data_source_id).where(DataSuite.data_source_id.in_(data_source_ids), DataSuite.enabled.is_(True))
    ).all()
    if not suites:
        return {}
    suite_ds = {sid: dsid for sid, dsid in suites}
    newest = (
        select(DataSuiteRun.suite_id, func.max(DataSuiteRun.created_at).label("at"))
        .where(DataSuiteRun.suite_id.in_(list(suite_ds)))
        .group_by(DataSuiteRun.suite_id)
        .subquery()
    )
    runs = db.execute(
        select(DataSuiteRun.suite_id, DataSuiteRun.status).join(
            newest, (DataSuiteRun.suite_id == newest.c.suite_id) & (DataSuiteRun.created_at == newest.c.at)
        )
    ).all()
    rank = {"pass": 0, "warn": 1, "error": 2, "fail": 3}
    out: dict[str, str] = {}
    for sid, st in runs:
        dsid = suite_ds[sid]
        if dsid not in out or rank.get(st, 2) > rank.get(out[dsid], 0):
            out[dsid] = st
    for dsid in set(suite_ds.values()):
        out.setdefault(dsid, "never")
    return out


def quality(
    *, freshness: dict[str, Any], contract_status: str | None, has_contract: bool, columns_total: int, columns_documented: int,
    has_description: bool, owner: bool, steward: bool, suite: str | None,
) -> dict[str, Any]:
    """A transparent 0-100 trust score: what each part earned, out of what it could."""
    parts: list[dict[str, Any]] = []

    def add(key: str, points: float, hint: str) -> None:
        parts.append({"key": key, "points": round(points, 1), "max": QUALITY_MAX[key], "hint": hint})

    fs = freshness.get("status")
    if fs == "fresh":
        add("freshness", 25, "fresh")
    elif fs == "no_sla":
        add("freshness", 10, "no_sla")
    elif fs == "stale":
        add("freshness", 0, "stale")
    else:
        add("freshness", 0, "unknown")
    if not has_contract:
        add("contract", 0, "no_contract")
    elif contract_status == "ok":
        add("contract", 25, "ok")
    elif contract_status in ("breached", "error"):
        add("contract", 0, contract_status)
    else:
        add("contract", 10, "unchecked")
    doc_share = (columns_documented / columns_total) if columns_total else 0.0
    add("documentation", 15 * doc_share + (5 if has_description else 0), "columns_documented")
    add("ownership", (6 if owner else 0) + (4 if steward else 0), "owner_steward")
    if suite is not None:
        add("validation", {"pass": 20, "warn": 12, "never": 6}.get(suite, 0), suite)
    got = sum(p["points"] for p in parts)
    cap = sum(p["max"] for p in parts)
    return {"score": round(100 * got / cap) if cap else 0, "parts": parts}


# ------------------------------------------------------------------ usage


def record_view(db: Session, ds: DataSource, user_id: str) -> None:
    today = datetime.now(UTC).date()
    row = db.scalar(
        select(CatalogView).where(
            CatalogView.data_source_id == ds.id, CatalogView.user_id == user_id, CatalogView.day == today
        )
    )
    if row is None:
        db.add(CatalogView(workspace_id=ds.workspace_id, data_source_id=ds.id, user_id=user_id, day=today, views=1))
    else:
        row.views += 1
    db.commit()


def views_of(db: Session, data_source_ids: list[str]) -> dict[str, dict[str, Any]]:
    """``{id: {views, viewers, last_viewed_on}}`` of the last :data:`USAGE_DAYS` days, one query."""
    if not data_source_ids:
        return {}
    since = datetime.now(UTC).date() - timedelta(days=USAGE_DAYS)
    out: dict[str, dict[str, Any]] = {}
    for dsid, views, viewers, last in db.execute(
        select(
            CatalogView.data_source_id, func.sum(CatalogView.views), func.count(func.distinct(CatalogView.user_id)),
            func.max(CatalogView.day),
        )
        .where(CatalogView.data_source_id.in_(data_source_ids), CatalogView.day >= since)
        .group_by(CatalogView.data_source_id)
    ):
        out[dsid] = {"views": int(views or 0), "viewers": int(viewers or 0), "last_viewed_on": last.isoformat() if isinstance(last, date) else None}
    return out


def consumers_of(db: Session, user: Any, workspace_id: str, data_source_id: str) -> dict[str, Any]:
    """Who uses the dataset: the entity graph's downstream (hops 1..3), counted by kind, plus the nearest names."""
    from pycaret_server.api.project_access import visible_project_ids
    from pycaret_server.dataval import lineage
    from pycaret_server.entities import graph as entity_graph

    g = lineage.build(db, workspace_id)
    entity_graph.apply_visibility(g, visible_project_ids(db, user, workspace_id))
    hood = entity_graph.neighborhood(g, ("data_source", data_source_id), 3)
    counts = {k: len(v) for k, v in hood["downstream"].items() if k not in ("dataset_version",)}
    return {"by_kind": counts, "total": sum(counts.values()), "upstream": hood["upstream"], "downstream": hood["downstream"],
            "impact": lineage.impact(g, ("data_source", data_source_id))["summary"], "truncated": hood["truncated"]}


# ------------------------------------------------------------------ facts for many datasets (list view)


def facts(db: Session, workspace_id: str, sources: list[DataSource]) -> dict[str, dict[str, Any]]:
    """Everything the catalog list shows per dataset, in a fixed number of queries."""
    from pycaret_server.contracts import service as contracts
    from pycaret_server.contracts.models import DataContract

    ids = [s.id for s in sources]
    if not ids:
        return {}
    assets = {a.data_source_id: a for a in db.scalars(select(CatalogAsset).where(CatalogAsset.data_source_id.in_(ids)))}
    cons = {c.data_source_id: c for c in db.scalars(select(DataContract).where(DataContract.data_source_id.in_(ids)))}
    col_rows = db.execute(
        select(CatalogColumn.data_source_id, func.count(), func.count(CatalogColumn.description)).where(CatalogColumn.data_source_id.in_(ids), CatalogColumn.present.is_(True)).group_by(CatalogColumn.data_source_id)
    ).all()
    col_stats = {dsid: (int(total), int(documented)) for dsid, total, documented in col_rows}
    sens: dict[str, list[str | None]] = {}
    for dsid, klass in db.execute(
        select(CatalogColumn.data_source_id, CatalogColumn.sensitivity).where(
            CatalogColumn.data_source_id.in_(ids), CatalogColumn.present.is_(True), CatalogColumn.sensitivity.is_not(None)
        ).distinct()
    ):
        sens.setdefault(dsid, []).append(klass)
    suites = _suite_status(db, ids)
    views = views_of(db, ids)
    owners = people(db, {a.owner_id for a in assets.values()} | {a.steward_id for a in assets.values()})
    out: dict[str, dict[str, Any]] = {}
    for ds in sources:
        a, c = assets.get(ds.id), cons.get(ds.id)
        fresh = contracts.freshness_of(db, ds, c)
        total, documented = col_stats.get(ds.id, (0, 0))
        q = quality(
            freshness=fresh, contract_status=c.last_status if c is not None else None, has_contract=c is not None,
            columns_total=total, columns_documented=documented, has_description=bool((ds.description or "").strip()),
            owner=bool(a and a.owner_id), steward=bool(a and a.steward_id), suite=suites.get(ds.id),
        )
        out[ds.id] = {
            "asset": a, "freshness": fresh, "contract_status": c.last_status if c is not None else None,
            "has_contract": c is not None, "columns": total, "columns_documented": documented,
            "sensitivity": sensitivity.top_class(sens.get(ds.id, [])), "quality": q,
            "usage": views.get(ds.id, {"views": 0, "viewers": 0, "last_viewed_on": None}),
            "owner": owners.get(a.owner_id) if a and a.owner_id else None,
            "steward": owners.get(a.steward_id) if a and a.steward_id else None,
        }
    return out


def summary_json(ds: DataSource, f: dict[str, Any]) -> dict[str, Any]:
    a: CatalogAsset | None = f["asset"]
    return {
        "id": ds.id, "name": ds.name, "kind": ds.kind, "description": ds.description,
        "tags": list(a.tags or []) if a else [], "owner": f["owner"], "steward": f["steward"],
        "certification": a.certification if a else "none", "certified_at": iso(a.certified_at) if a else None,
        "deprecated_at": iso(a.deprecated_at) if a else None, "replaced_by_id": a.replaced_by_id if a else None,
        "sensitivity": f["sensitivity"], "freshness": f["freshness"], "contract_status": f["contract_status"],
        "has_contract": f["has_contract"], "columns": f["columns"], "columns_documented": f["columns_documented"],
        "quality_score": f["quality"]["score"], "usage": f["usage"], "updated_at": iso(ds.updated_at),
    }


# ------------------------------------------------------------------ listing with facets

SORTS = ("name", "quality", "views", "updated")


def list_assets(
    db: Session, workspace_id: str, *, ids: list[str] | None = None, tag: str | None = None, owner: str | None = None,
    steward: str | None = None, certification: str | None = None, sensitivity_class: str | None = None,
    term: str | None = None, freshness: str | None = None, sort: str = "name", limit: int = 50, offset: int = 0,
    q: str | None = None, user: Any = None,
) -> dict[str, Any]:
    """One page of the catalog plus facet counts over the matching datasets.

    With ``user``, datasets restricted away from them (perm-coherence) are left out, facets included.
    """
    col_index.ensure_synced(db, workspace_id)
    stmt = select(DataSource).where(DataSource.workspace_id == workspace_id)
    if ids is not None:
        stmt = stmt.where(DataSource.id.in_(ids or ["-"]))
    if certification:
        if certification == "none":
            stmt = stmt.where(
                ~select(CatalogAsset.id).where(
                    CatalogAsset.data_source_id == DataSource.id, CatalogAsset.certification != "none"
                ).exists()
            )
        else:
            stmt = stmt.where(
                select(CatalogAsset.id).where(
                    CatalogAsset.data_source_id == DataSource.id, CatalogAsset.certification == certification
                ).exists()
            )
    for who, field in ((owner, CatalogAsset.owner_id), (steward, CatalogAsset.steward_id)):
        if who:
            stmt = stmt.where(select(CatalogAsset.id).where(CatalogAsset.data_source_id == DataSource.id, field == who).exists())
    if tag:
        like = f'%"{tag.strip().lower()}"%'
        stmt = stmt.where(
            select(CatalogAsset.id).where(CatalogAsset.data_source_id == DataSource.id, cast(CatalogAsset.tags, String).like(like)).exists()
        )
    if sensitivity_class:
        stmt = stmt.where(
            select(CatalogColumn.id).where(
                CatalogColumn.data_source_id == DataSource.id, CatalogColumn.present.is_(True),
                CatalogColumn.sensitivity == sensitivity_class,
            ).exists()
        )
    if term:
        col_ids = select(CatalogColumn.id).where(CatalogColumn.data_source_id == DataSource.id)
        stmt = stmt.where(
            or_(
                select(Lineage.id).where(
                    Lineage.workspace_id == workspace_id, Lineage.source_kind == "glossary_term", Lineage.source_id == term,
                    Lineage.target_kind == "data_source", Lineage.target_id == DataSource.id,
                ).exists(),
                select(Lineage.id).where(
                    Lineage.workspace_id == workspace_id, Lineage.source_kind == "glossary_term", Lineage.source_id == term,
                    Lineage.target_kind == "catalog_column", Lineage.target_id.in_(col_ids),
                ).exists(),
            )
        )
    if q:
        like = f"%{q.strip()}%"
        stmt = stmt.where(or_(DataSource.name.ilike(like), DataSource.description.ilike(like)))
    sources = list(db.scalars(stmt.order_by(DataSource.name)))
    if user is not None:
        from pycaret_server.perms import service as perms

        sources = perms.filter_visible(db, user, workspace_id, "data_source", sources)
    f = facts(db, workspace_id, sources)
    if freshness:
        sources = [s for s in sources if f[s.id]["freshness"]["status"] == freshness]
    rows = [summary_json(s, f[s.id]) for s in sources]
    facets = _facets(rows)
    if sort == "quality":
        rows.sort(key=lambda r: (-r["quality_score"], r["name"]))
    elif sort == "views":
        rows.sort(key=lambda r: (-r["usage"]["views"], r["name"]))
    elif sort == "updated":
        rows.sort(key=lambda r: r["updated_at"] or "", reverse=True)
    else:
        rows.sort(key=lambda r: r["name"].lower())
    total = len(rows)
    return {"items": rows[offset : offset + limit], "total": total, "limit": limit, "offset": offset, "facets": facets}


def _facets(rows: list[dict[str, Any]]) -> dict[str, Any]:
    def count(values: list[str | None]) -> dict[str, int]:
        out: dict[str, int] = {}
        for v in values:
            if v:
                out[v] = out.get(v, 0) + 1
        return dict(sorted(out.items(), key=lambda kv: (-kv[1], kv[0])))

    owners: dict[str, dict[str, Any]] = {}
    for r in rows:
        o = r["owner"]
        if o:
            owners.setdefault(o["id"], {**o, "count": 0})["count"] += 1
    return {
        "certification": count([r["certification"] for r in rows]),
        "sensitivity": count([r["sensitivity"] for r in rows]),
        "freshness": count([r["freshness"]["status"] for r in rows]),
        "tags": dict(list(count([t for r in rows for t in r["tags"]]).items())[:50]),
        "owners": sorted(owners.values(), key=lambda o: (-o["count"], o["name"])),
    }


def tag_counts(db: Session, workspace_id: str) -> dict[str, int]:
    out: dict[str, int] = {}
    for (tags,) in db.execute(select(CatalogAsset.tags).where(CatalogAsset.workspace_id == workspace_id)):
        for t in tags or []:
            out[t] = out.get(t, 0) + 1
    return dict(sorted(out.items(), key=lambda kv: (-kv[1], kv[0])))


def term_names(db: Session, workspace_id: str, term_ids: list[str]) -> dict[str, str]:
    if not term_ids:
        return {}
    return {t.id: t.name for t in db.scalars(select(GlossaryTerm).where(GlossaryTerm.workspace_id == workspace_id, GlossaryTerm.id.in_(term_ids)))}
