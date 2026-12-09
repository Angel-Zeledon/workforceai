"""Metric definitions in the database: create, edit (versioning), approve, archive, match words.

Rules (see ``design-metrics.md``): a draft is edited in place; editing an approved
metric makes version N+1 as a draft while N stays in force; approving N+1 makes N
``superseded``. Each change writes an audit event. Nothing here is reachable from
the LLM path: the model only receives the definitions as text.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from pycaret_server.audit import record_event
from pycaret_server.db import MetricDefinition, MetricVersion, User
from pycaret_server.metrics import compute, spec as specmod
from pycaret_server.metrics.spec import MetricError, fold

MAX_PER_WORKSPACE = 200


def _now() -> datetime:
    return datetime.now(UTC)


def _iso(v: datetime | None) -> str | None:
    if v is None:
        return None
    if v.tzinfo is None:
        v = v.replace(tzinfo=UTC)
    return v.isoformat()


def versions_of(db: Session, metric_id: str) -> list[MetricVersion]:
    return list(
        db.scalars(
            select(MetricVersion).where(MetricVersion.metric_id == metric_id).order_by(MetricVersion.version)
        )
    )


def _user_names(db: Session, ids: set[str | None]) -> dict[str, str]:
    ids2 = {i for i in ids if i}
    if not ids2:
        return {}
    rows = db.execute(select(User.id, User.display_name, User.email).where(User.id.in_(ids2))).all()
    return {r[0]: (r[1] or r[2].split("@")[0]) for r in rows}


def active_definitions(db: Session, workspace_id: str, data_source_id: str | None = None) -> list[MetricDefinition]:
    stmt = select(MetricDefinition).where(
        MetricDefinition.workspace_id == workspace_id, MetricDefinition.archived_at.is_(None)
    )
    if data_source_id:
        stmt = stmt.where(MetricDefinition.data_source_id == data_source_id)
    return list(db.scalars(stmt.order_by(MetricDefinition.name, MetricDefinition.id)))


def get_active(db: Session, metric_id: str) -> MetricDefinition | None:
    d = db.get(MetricDefinition, metric_id)
    return d if d is not None and d.archived_at is None else None


# --------------------------------------------------------------- serialising


def serialise(db: Session, d: MetricDefinition, *, detail: bool = False, lang: str = "en") -> dict[str, Any]:
    vs = versions_of(db, d.id)
    approved = next((v for v in reversed(vs) if v.status == "approved"), None)
    latest = vs[-1] if vs else None
    pending = latest if latest is not None and latest.status == "draft" and approved is not None else None
    current = approved or latest
    names = _user_names(db, {d.owner_id, d.created_by} | {v.approved_by for v in vs})
    slug_names = {x.slug: x.name for x in active_definitions(db, d.workspace_id, d.data_source_id)}
    out: dict[str, Any] = {
        "id": d.id,
        "workspace_id": d.workspace_id,
        "data_source_id": d.data_source_id,
        "slug": d.slug,
        "name": d.name,
        "status": "approved" if approved else "draft",
        "approved_version": approved.version if approved else None,
        "latest_version": latest.version if latest else None,
        "has_pending_draft": pending is not None,
        "seeded": d.seeded,
        "owner": {"id": d.owner_id, "name": names.get(d.owner_id or "")} if d.owner_id else None,
        "approved_by": names.get(approved.approved_by or "") if approved else None,
        "approved_at": _iso(approved.approved_at) if approved else None,
        "created_at": _iso(d.created_at),
        "updated_at": _iso(d.updated_at),
        "spec": current.spec if current else None,
        "formula_text": specmod.describe(current.spec, slug_names, lang) if current else None,
    }
    if pending is not None:
        out["draft_spec"] = pending.spec
        out["draft_version"] = pending.version
    if detail:
        out["versions"] = [
            {
                "version": v.version,
                "status": v.status,
                "note": v.note,
                "spec": v.spec,
                "created_at": _iso(v.created_at),
                "created_by": names.get(v.created_by or ""),
                "approved_by": names.get(v.approved_by or ""),
                "approved_at": _iso(v.approved_at),
            }
            for v in vs
        ]
    return out


# ----------------------------------------------------------------- catalogue


def load_catalog(db: Session, workspace_id: str, data_source_id: str) -> dict[str, compute.Resolved]:
    """Approved metrics of a data source by slug (ratios carry their components)."""
    defs = active_definitions(db, workspace_id, data_source_id)
    if not defs:
        return {}
    ids = [d.id for d in defs]
    rows = db.scalars(
        select(MetricVersion).where(MetricVersion.metric_id.in_(ids), MetricVersion.status == "approved")
    ).all()
    by_metric = {v.metric_id: v for v in rows}
    names = _user_names(db, {v.approved_by for v in rows})
    base: dict[str, compute.Resolved] = {}
    for d in defs:
        v = by_metric.get(d.id)
        if v is None:
            continue
        base[d.slug] = compute.Resolved(
            id=d.id,
            slug=d.slug,
            name=v.spec["name"],
            version=v.version,
            spec=v.spec,
            approved_by=names.get(v.approved_by or ""),
            approved_at=_iso(v.approved_at),
        )
    out: dict[str, compute.Resolved] = {}
    for slug, m in base.items():
        if m.spec["aggregation"] == "ratio":
            comps = {s: base.get(s) for s in (m.spec["numerator"], m.spec["denominator"])}
            if any(c is None for c in comps.values()):
                continue
            m.components = {k: v for k, v in comps.items() if v is not None}
        out[slug] = m
    return out


def match_words(question: str, catalog: dict[str, compute.Resolved]) -> list[compute.Resolved]:
    """Approved metrics whose name or a synonym appears in ``question`` (whole words, longest first)."""
    text = f" {fold(question)} "
    phrases: list[tuple[str, compute.Resolved]] = []
    for m in catalog.values():
        words = [m.name, *m.spec["synonyms"]["en"], *m.spec["synonyms"]["es"]]
        phrases += [(fold(w), m) for w in words if fold(w)]
    phrases.sort(key=lambda p: -len(p[0]))
    found: list[compute.Resolved] = []
    for ph, m in phrases:
        needle = f" {ph} "
        if needle in text:
            text = text.replace(needle, " " * len(needle), 1)
            if m not in found:
                found.append(m)
    return found


def prompt_context(catalog: dict[str, compute.Resolved]) -> list[dict[str, Any]]:
    """What the model may read about the approved definitions (text only, read-only)."""
    out = []
    for m in catalog.values():
        s = m.spec
        names = {c.slug: c.name for c in m.components.values()}
        out.append(
            {
                "slug": m.slug,
                "name": m.name,
                "synonyms": [*s["synonyms"]["en"], *s["synonyms"]["es"]][:12],
                "means": specmod.describe(s, names),
                "description": s.get("description"),
                "unit": s.get("unit"),
                "currency": s.get("currency"),
            }
        )
    return out


# ------------------------------------------------------------------ changes


def _slug_for(db: Session, ws: str, ds: str, name: str) -> str:
    base = specmod.slugify(name)
    taken = set(
        db.scalars(
            select(MetricDefinition.slug).where(
                MetricDefinition.workspace_id == ws, MetricDefinition.data_source_id == ds
            )
        )
    )
    slug, n = base, 2
    while slug in taken:
        suffix = f"_{n}"
        slug = base[: 48 - len(suffix)] + suffix
        n += 1
    return slug


def sibling_specs(db: Session, ws: str, ds: str, exclude_id: str | None = None) -> dict[str, dict]:
    """Spec of the newest approved-or-latest version of every other metric of the source."""
    out: dict[str, dict] = {}
    for d in active_definitions(db, ws, ds):
        if d.id == exclude_id:
            continue
        vs = versions_of(db, d.id)
        cur = next((v for v in reversed(vs) if v.status == "approved"), vs[-1] if vs else None)
        if cur is not None:
            out[d.slug] = cur.spec
    return out


def create(
    db: Session,
    *,
    workspace_id: str,
    data_source_id: str,
    spec: dict[str, Any],
    user: Any,
    owner_id: str | None,
    note: str | None = None,
    seeded: bool = False,
    request: Any = None,
    audit_action: str = "metrics.create",
) -> MetricDefinition:
    count = db.scalar(
        select(func.count()).select_from(MetricDefinition).where(
            MetricDefinition.workspace_id == workspace_id, MetricDefinition.archived_at.is_(None)
        )
    )
    if (count or 0) >= MAX_PER_WORKSPACE:
        raise MetricError("limit", "too many metric definitions", max=MAX_PER_WORKSPACE)
    slug = _slug_for(db, workspace_id, data_source_id, spec["name"])
    d = MetricDefinition(
        workspace_id=workspace_id,
        data_source_id=data_source_id,
        slug=slug,
        name=spec["name"],
        owner_id=owner_id or user.id,
        created_by=user.id,
        seeded=seeded,
    )
    db.add(d)
    db.flush()
    db.add(MetricVersion(metric_id=d.id, version=1, status="draft", spec=spec, note=note, created_by=user.id))
    record_event(
        db,
        audit_action,
        request=request,
        user_id=user.id,
        workspace_id=workspace_id,
        target_type="metric",
        target_id=d.id,
        payload={"slug": slug, "version": 1, "data_source_id": data_source_id},
    )
    return d


def edit(
    db: Session,
    d: MetricDefinition,
    *,
    spec: dict[str, Any],
    user: Any,
    note: str | None = None,
    owner_id: str | None = None,
    request: Any = None,
) -> MetricVersion:
    vs = versions_of(db, d.id)
    latest = vs[-1]
    if latest.status == "draft":
        latest.spec = spec
        latest.note = note if note is not None else latest.note
        version = latest
    else:
        version = MetricVersion(
            metric_id=d.id, version=latest.version + 1, status="draft", spec=spec, note=note, created_by=user.id
        )
        db.add(version)
    if not any(v.status in ("approved", "superseded") for v in vs):
        d.name = spec["name"]
    if owner_id:
        d.owner_id = owner_id
    d.updated_at = _now()
    record_event(
        db,
        "metrics.edit",
        request=request,
        user_id=user.id,
        workspace_id=d.workspace_id,
        target_type="metric",
        target_id=d.id,
        payload={"slug": d.slug, "version": version.version},
    )
    return version


def _words(spec: dict[str, Any]) -> set[str]:
    return {fold(w) for w in [spec["name"], *spec["synonyms"]["en"], *spec["synonyms"]["es"]] if fold(w)}


def approve(db: Session, d: MetricDefinition, *, user: Any, request: Any = None) -> MetricVersion:
    vs = versions_of(db, d.id)
    draft = vs[-1] if vs and vs[-1].status == "draft" else None
    if draft is None:
        raise MetricError("nothing_to_approve", "no draft to approve")
    spec = draft.spec
    catalog_defs = active_definitions(db, d.workspace_id, d.data_source_id)
    if spec["aggregation"] == "ratio":
        approved_slugs = {
            x.slug
            for x in catalog_defs
            if db.scalar(
                select(func.count()).select_from(MetricVersion).where(
                    MetricVersion.metric_id == x.id, MetricVersion.status == "approved"
                )
            )
        }
        for field in ("numerator", "denominator"):
            if spec[field] not in approved_slugs:
                raise MetricError("component_not_approved", "approve the metrics it uses first", slug=spec[field])
    mine = _words(spec)
    for other in catalog_defs:
        if other.id == d.id:
            continue
        ov = next((v for v in reversed(versions_of(db, other.id)) if v.status == "approved"), None)
        if ov is not None and (clash := mine & _words(ov.spec)):
            raise MetricError("word_taken", "that word already belongs to another metric", word=sorted(clash)[0][:40], metric=other.name)
    for v in vs:
        if v.status == "approved":
            v.status = "superseded"
    draft.status = "approved"
    draft.approved_by = user.id
    draft.approved_at = _now()
    d.name = spec["name"]
    d.updated_at = _now()
    record_event(
        db,
        "metrics.approve",
        request=request,
        user_id=user.id,
        workspace_id=d.workspace_id,
        target_type="metric",
        target_id=d.id,
        payload={"slug": d.slug, "version": draft.version},
    )
    return draft


def archive(db: Session, d: MetricDefinition, *, user: Any, request: Any = None) -> None:
    for other in active_definitions(db, d.workspace_id, d.data_source_id):
        if other.id == d.id:
            continue
        for v in versions_of(db, other.id)[-2:]:
            if v.spec["aggregation"] == "ratio" and d.slug in (v.spec["numerator"], v.spec["denominator"]):
                raise MetricError("in_use", "another metric uses this one", metric=other.name)
    d.archived_at = _now()
    record_event(
        db,
        "metrics.archive",
        request=request,
        user_id=user.id,
        workspace_id=d.workspace_id,
        target_type="metric",
        target_id=d.id,
        payload={"slug": d.slug},
    )


# ---------------------------------------------------------------------- seeds

_EXCLUDED = None


def _excluded_values() -> set[str]:
    global _EXCLUDED
    if _EXCLUDED is None:
        from pycaret_server.customers.orders import EXCLUDED_STATUS

        _EXCLUDED = {fold(x) for x in EXCLUDED_STATUS}
    return _EXCLUDED


def _q(col: str) -> str:
    return col if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.]*", col) else f'"{col}"'


def suggest_specs(facts: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Draft specs for an orders-like table (column facts: name, kind, samples, distinct)."""
    from pycaret_server.customers.mapping import NET_OF_RETURNS, _norm, amount_basis, detect_mapping

    kinds = {f["name"]: f["kind"] for f in facts}
    by_name = {f["name"]: f for f in facts}
    m = detect_mapping(list(kinds))
    amount, date = m.get("amount"), m.get("date")
    if not amount or kinds.get(amount) != "numeric":
        return []
    filters: list[dict[str, Any]] = []
    st = m.get("status")
    if st:
        key = _norm(st)
        if kinds[st] == "boolean" and key in ("counts_as_sale", "is_sale"):
            filters.append({"column": st, "op": "eq", "value": True})
        elif "cancel" in key or "anulad" in key:
            filters.append({"column": st, "op": "is_null"})
        elif kinds[st] == "categorical":
            bad = [s for s in by_name[st].get("samples", []) if fold(s) in _excluded_values()]
            if bad:
                filters.append({"column": st, "op": "not_in", "value": bad})
    test = m.get("test")
    if test and kinds.get(test) == "boolean":
        filters.append({"column": test, "op": "eq", "value": False})
    formula = _q(amount)
    if amount_basis(amount) == "gross":
        for role in ("tax", "shipping"):
            c = m.get(role)
            if c and kinds.get(c) == "numeric":
                formula += f" - coalesce({_q(c)}, 0)"
    refund = m.get("refund")
    if refund and kinds.get(refund) == "numeric" and _norm(amount) not in NET_OF_RETURNS:
        formula += f" - coalesce({_q(refund)}, 0)"
    time_col = date if date and kinds.get(date) == "datetime" else None
    currency = None
    cc = m.get("currency")
    if cc and by_name[cc].get("distinct") == 1 and by_name[cc].get("samples"):
        currency = str(by_name[cc]["samples"][0]).upper()
    base = {"filters": filters, "time_column": time_col}
    out: list[dict[str, Any]] = [
        {
            **base,
            "name": "Net sales",
            "synonyms": {
                "en": ["sales", "revenue", "net revenue", "turnover"],
                "es": ["ventas", "ventas netas", "ingresos", "facturacion"],
            },
            "description": "Sales without tax, shipping and refunds; cancelled and test orders are left out.",
            "aggregation": "sum",
            "expression": formula,
            "unit": "money" if currency else "other",
            "currency": currency,
        }
    ]
    oid = m.get("order_id")
    out.append(
        {
            **base,
            "name": "Orders",
            "synonyms": {"en": ["orders", "number of orders"], "es": ["pedidos", "numero de pedidos", "ordenes"]},
            "description": "Number of orders that count as a sale.",
            "aggregation": "count_distinct" if oid else "count",
            "column": oid if oid else None,
            "unit": "count",
        }
    )
    cust = m.get("customer") or m.get("email")
    if cust:
        out.append(
            {
                **base,
                "name": "Customers",
                "synonyms": {"en": ["customers", "buyers"], "es": ["clientes", "compradores"]},
                "description": "Different customers with at least one order that counts as a sale.",
                "aggregation": "count_distinct",
                "column": cust,
                "unit": "count",
            }
        )
    out.append(
        {
            "name": "Average order value",
            "synonyms": {
                "en": ["aov", "average ticket", "basket size", "average basket"],
                "es": ["ticket medio", "valor medio del pedido", "pedido medio"],
            },
            "description": "Net sales divided by orders.",
            "aggregation": "ratio",
            "numerator": "net_sales",
            "denominator": "orders",
            "filters": [],
            "time_column": time_col,
            "unit": "money" if currency else "other",
            "currency": currency,
        }
    )
    return out
