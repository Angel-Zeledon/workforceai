"""Global search over every kind of entity of one workspace.

Postgres: ``ILIKE`` and, when the ``pg_trgm`` extension is installed, trigram similarity (typos and
partial words) plus full-text search on the name and description columns. SQLite (tests, small
installs): ``LIKE``. Whatever the database says is re-ranked the same way in Python (exact name,
prefix, word prefix, substring, id prefix), so the order does not depend on the engine.

Authorization is applied in the query: only the workspace's rows, only kinds the caller's role can
read, and rows of projects the caller cannot read are never selected. Each kind is one small
query capped at a few rows, so the cost of a keystroke is bounded by the number of kinds.
"""

from __future__ import annotations

import logging
import re
from typing import Any

from sqlalchemy import func, literal_column, or_, text
from sqlalchemy.orm import Session

from pycaret_server import authz
from pycaret_server.entities import registry, scope
from pycaret_server.perms import service as perms


log = logging.getLogger(__name__)

MIN_QUERY = 2
MAX_QUERY = 100
_ID_PREFIX = re.compile(r"^[0-9a-f][0-9a-f-]{5,35}$")
_WORDS = re.compile(r"[\s_\-./:]+")
_TRGM: dict[str, bool] = {}


def _escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _has_trgm(db: Session) -> bool:
    """True when this Postgres has ``pg_trgm`` (cached per database URL)."""
    bind = db.get_bind()
    key = str(getattr(bind, "url", "")) or "default"
    if key not in _TRGM:
        try:
            _TRGM[key] = db.execute(text("SELECT 1 FROM pg_extension WHERE extname = 'pg_trgm'")).first() is not None
        except Exception:  # noqa: BLE001
            db.rollback()
            _TRGM[key] = False
    return _TRGM[key]


def _is_postgres(db: Session) -> bool:
    return db.get_bind().dialect.name == "postgresql"


def score(query: str, text: str, ident: str) -> float:
    """Higher is better: exact > prefix > word prefix > substring > all words > id prefix > fuzzy."""
    q, t = query.lower(), (text or "").lower()
    if t == q:
        base = 100.0
    elif t.startswith(q):
        base = 90.0
    elif any(w.startswith(q) for w in _WORDS.split(t) if w):
        base = 80.0
    elif q in t:
        base = 60.0
    elif ident.lower().startswith(q):
        base = 70.0
    elif all(tok in t for tok in q.split()):
        base = 50.0
    else:
        base = 30.0
    return base - min(len(t), 60) / 100.0


def _text_filter(db: Session, plan: scope.Plan, q: str, pg: bool, trgm: bool) -> Any | None:
    spec, m = plan.spec, plan.model
    clauses: list[Any] = []
    if _ID_PREFIX.match(q.lower()):
        clauses.append(m.id.like(q.lower() + "%"))
    if spec.id_only:
        return or_(*clauses) if clauses else None
    cols = [c for c in (spec.column(a) for a in (spec.name_attr, *spec.extra_attrs)) if c is not None]
    like = f"%{_escape(q)}%"
    clauses += [c.ilike(like, escape="\\") for c in cols]
    if pg and cols:
        name_col = spec.column(spec.name_attr)
        if trgm and name_col is not None:
            clauses.append(func.similarity(name_col, q) > 0.3)
        doc = func.to_tsvector(literal_column("'simple'::regconfig"), func.concat_ws(" ", *cols))
        clauses.append(doc.op("@@")(func.plainto_tsquery(literal_column("'simple'::regconfig"), q)))
    return or_(*clauses) if clauses else None


def search(
    db: Session,
    user: Any,
    workspace_id: str,
    query: str,
    *,
    kinds: list[str] | None = None,
    limit: int = 30,
    per_kind: int = 6,
) -> dict[str, Any]:
    """Entities of the workspace matching ``query``, best first, at most ``per_kind`` of each kind."""
    from pycaret_server.api.project_access import visible_project_ids

    q = (query or "").strip()[:MAX_QUERY]
    if len(q) < MIN_QUERY:
        return {"query": q, "results": [], "counts": {}, "truncated": False, "too_short": True}
    visible = visible_project_ids(db, user, workspace_id)
    perms = authz.effective_permissions(db, user, workspace_id)
    pg = _is_postgres(db)
    trgm = pg and _has_trgm(db)
    wanted = set(kinds) if kinds else None
    hits: list[dict[str, Any]] = []
    counts: dict[str, int] = {}
    truncated = False
    for spec in registry.searchable_kinds():
        if wanted is not None and spec.kind not in wanted:
            continue
        if spec.permission not in perms:
            continue
        plan = scope.plan_for(spec)
        if plan is None:
            continue
        cond = _text_filter(db, plan, q, pg, trgm)
        if cond is None:
            continue
        hidden = perms.hidden_ids(db, user, workspace_id, spec.kind)
        stmt = plan.select().where(plan.in_workspace(workspace_id, visible, hidden_ids=hidden), cond)
        name_col = spec.column(spec.name_attr)
        stmt = stmt.order_by(func.length(name_col) if name_col is not None else plan.model.id).limit(per_kind * 4)
        try:
            rows = db.execute(stmt).mappings().all()
        except Exception:  # noqa: BLE001  one broken kind must not take the palette down
            log.warning("search over %s failed", spec.kind, exc_info=True)
            db.rollback()
            continue
        ranked: list[dict[str, Any]] = []
        for row in rows:
            values = {k: v for k, v in row.items() if not k.startswith("_")}
            ident = row["_id"]
            label = spec.label_for(ident, values)
            ranked.append(
                {
                    "kind": spec.kind,
                    "id": ident,
                    "label": label,
                    "group": spec.group,
                    "url": spec.url_for(workspace_id, ident, project_id=row["_project_id"], parent_id=row["_parent_id"]),
                    "workspace_id": workspace_id,
                    "project_id": row["_project_id"],
                    "score": round(score(q, label if not spec.id_only else "", ident), 2),
                }
            )
        ranked.sort(key=lambda r: (-r["score"], r["label"]))
        if len(ranked) > per_kind:
            truncated = True
        ranked = ranked[:per_kind]
        counts[spec.kind] = len(ranked)
        hits += ranked
    hits.sort(key=lambda r: (-r["score"], r["kind"], r["label"]))
    if len(hits) > limit:
        truncated = True
    return {"query": q, "results": hits[:limit], "counts": counts, "truncated": truncated, "too_short": False}


def resolve(
    db: Session, user: Any, workspace_id: str, kind: str, ident: str
) -> dict[str, Any] | None:
    """Name, page and project of one entity the caller may read, or ``None``."""
    from pycaret_server.api.project_access import visible_project_ids

    spec = registry.get(kind)
    plan = scope.plan_for(spec) if spec else None
    if spec is None or plan is None:
        return None
    if spec.permission not in authz.effective_permissions(db, user, workspace_id):
        return None
    hidden = perms.hidden_ids(db, user, workspace_id, spec.kind)
    row = db.execute(
        plan.select().where(
            plan.in_workspace(workspace_id, visible_project_ids(db, user, workspace_id), listing=False, hidden_ids=hidden),
            plan.model.id == ident,
        )
    ).mappings().first()
    if row is None:
        return None
    values = {k: v for k, v in row.items() if not k.startswith("_")}
    return {
        "kind": kind,
        "id": ident,
        "label": spec.label_for(ident, values),
        "group": spec.group,
        "url": spec.url_for(workspace_id, ident, project_id=row["_project_id"], parent_id=row["_parent_id"]),
        "workspace_id": workspace_id,
        "project_id": row["_project_id"],
    }
