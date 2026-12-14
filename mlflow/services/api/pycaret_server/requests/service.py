"""Data-science requests: create, triage, deliver, comment, notify.

The status flow is ``open -> accepted -> in_progress -> delivered``. A request can also be
``declined`` (with a reason) by the team, or ``cancelled`` by the person who asked, and a closed
one can be reopened. Every change writes a :class:`RequestEvent` (the conversation), an audit
row, an activity event for the inbox (through :mod:`~pycaret_server.requests.seams`) and, where
data is involved, a lineage edge.

Authorisation lives in the routes (``api/requests.py``): who may ask, who may triage. This module
checks the *shape* (allowed transitions, the things linked belong to the workspace).
"""

from __future__ import annotations

import logging
import re
from datetime import UTC, date, datetime
from typing import Any

from fastapi import status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from pycaret_server.errors import ApiError
from pycaret_server.requests import limits, seams
from pycaret_server.requests.models import DataRequest, RequestEvent

_log = logging.getLogger(__name__)

STATUSES = ("open", "accepted", "in_progress", "delivered", "declined", "cancelled")
OPEN_STATES = limits.OPEN_STATES
PRIORITIES = ("low", "normal", "high", "urgent")
CONTEXT_KINDS = ("question", "query", "pivot", "dashboard", "dataset", "none")
#: Things that can answer a request: kind -> entity-graph kind.
DELIVERABLE_KINDS = {
    "run": "run",
    "experiment": "experiment",
    "registered_model": "registered_model",
    "deployment": "deployment",
    "dashboard": "dashboard",
    "project": "project",
    "data_source": "data_source",
    "query": "query",
    "pivot": "pivot",
}
#: Context kind -> entity-graph kind of the thing the question was asked about.
CONTEXT_ENTITY = {
    "query": "query",
    "pivot": "pivot",
    "dashboard": "dashboard",
    "dataset": "data_source",
}
MAX_DELIVERABLES = 20
MAX_SQL_SNAPSHOT = 4000

#: Allowed moves: from -> to.
TRANSITIONS: dict[str, tuple[str, ...]] = {
    "open": ("accepted", "declined", "cancelled"),
    "accepted": ("in_progress", "delivered", "declined", "cancelled"),
    "in_progress": ("delivered", "declined", "cancelled"),
    "delivered": ("open",),
    "declined": ("open",),
    "cancelled": ("open",),
}
#: Roles that triage (accept, assign, deliver): the ones with ``experiment.write``.
TRIAGE_PERMISSION = "experiment.write"


def _now() -> datetime:
    return datetime.now(UTC)


def _unprocessable(code: str, message: str, **params: Any) -> ApiError:
    return ApiError(status.HTTP_422_UNPROCESSABLE_CONTENT, code, message, **params)


# ------------------------------------------------------------------ lookups


def get_request(db: Session, workspace_id: str, request_id: str) -> DataRequest:
    r = db.get(DataRequest, request_id)
    if r is None or r.workspace_id != workspace_id:
        raise ApiError(
            status.HTTP_404_NOT_FOUND, "request_not_found", "that request does not exist"
        )
    return r


def _members(db: Session, workspace_id: str) -> dict[str, str]:
    """``user_id -> workspace role`` of the workspace."""
    from pycaret_server.db import WorkspaceMember

    rows = db.execute(
        select(WorkspaceMember.user_id, WorkspaceMember.role).where(
            WorkspaceMember.workspace_id == workspace_id
        )
    ).all()
    return {u: r for u, r in rows}


def can_triage_role(role: str | None) -> bool:
    from pycaret_server import authz

    return TRIAGE_PERMISSION in authz.role_permissions(role)


def triage_users(db: Session, workspace_id: str) -> list[dict[str, Any]]:
    """Members who can take a request: a role with ``experiment.write``."""
    from pycaret_server.db import User, WorkspaceMember

    rows = db.execute(
        select(User, WorkspaceMember.role)
        .join(WorkspaceMember, WorkspaceMember.user_id == User.id)
        .where(WorkspaceMember.workspace_id == workspace_id)
        .order_by(User.email)
    ).all()
    return [
        {"id": u.id, "name": u.display_name or u.email, "email": u.email, "role": role}
        for u, role in rows
        if can_triage_role(role)
    ]


def _user_label(db: Session, user_id: str | None) -> dict[str, Any] | None:
    if not user_id:
        return None
    from pycaret_server.db import User

    u = db.get(User, user_id)
    return {"id": u.id, "name": u.display_name or u.email} if u else None


# ------------------------------------------------------------------ context


def _exists(db: Session, workspace_id: str, kind: str, ident: str) -> str | None:
    """The name of ``kind``/``ident`` when it belongs to the workspace, else ``None``."""
    from pycaret_server import db as m

    if kind == "run":
        row = db.execute(
            select(m.Run.id, m.Experiment.name)
            .join(m.Experiment, m.Experiment.id == m.Run.experiment_id)
            .join(m.Project, m.Project.id == m.Experiment.project_id)
            .where(m.Run.id == ident, m.Project.workspace_id == workspace_id)
        ).first()
        return f"run {ident[:8]} ({row[1]})" if row else None
    if kind == "experiment":
        row = db.execute(
            select(m.Experiment.name)
            .join(m.Project, m.Project.id == m.Experiment.project_id)
            .where(m.Experiment.id == ident, m.Project.workspace_id == workspace_id)
        ).first()
        return row[0] if row else None
    model = {
        "registered_model": m.RegisteredModel,
        "project": m.Project,
        "data_source": m.DataSource,
        "query": m.SavedQuery,
    }.get(kind)
    if kind == "pivot":
        from pycaret_server.pivot.models import SavedPivot

        model = SavedPivot
    if kind == "deployment":
        d = db.get(m.Deployment, ident)
        if d is None or d.workspace_id != workspace_id:
            return None
        return (
            getattr(d, "name", None)
            or getattr(d, "endpoint_slug", None)
            or f"deployment {ident[:8]}"
        )
    if kind == "dashboard":
        return _dashboard_name(db, workspace_id, ident)
    if model is None:
        return None
    row = db.get(model, ident)
    if row is None or getattr(row, "workspace_id", None) != workspace_id:
        return None
    return str(getattr(row, "name", None) or ident)


def _dashboard_name(db: Session, workspace_id: str, ident: str) -> str | None:
    """Dashboards come from the analyst-dashboards package; without it nothing can be linked."""
    try:
        from pycaret_server.db import Dashboard  # analyst-dash keeps its tables in db.models
    except ImportError:
        return None
    row = db.get(Dashboard, ident)
    if row is None or getattr(row, "workspace_id", None) != workspace_id:
        return None
    return str(getattr(row, "name", None) or ident)


def resolve_context(
    db: Session,
    workspace_id: str,
    kind: str,
    ident: str | None,
    name: str | None,
    extra: dict | None,
) -> tuple[str | None, str | None, dict | None]:
    """``(context_id, context_name, snapshot)`` of what the question is about; verified."""
    if kind not in CONTEXT_KINDS:
        raise _unprocessable(
            "request_context_invalid", "that kind of context is not supported", kind=str(kind)[:20]
        )
    if kind == "none":
        return None, None, None
    if kind == "question":
        text = (extra or {}).get("text") or name or ""
        text = str(text).strip()[:1000]
        snap: dict[str, Any] = {"text": text}
        if (extra or {}).get("data_source_id"):
            ds_id = str(extra["data_source_id"])
            if _exists(db, workspace_id, "data_source", ds_id) is None:
                raise _unprocessable(
                    "request_context_not_found",
                    "the item this request is about does not exist",
                    kind="dataset",
                )
            snap["data_source_id"] = ds_id
        return None, (text[:80] or None), snap
    if not ident:
        raise _unprocessable(
            "request_context_not_found", "the item this request is about does not exist", kind=kind
        )
    ident = str(ident)[:64]
    ent = {"query": "query", "pivot": "pivot", "dashboard": "dashboard", "dataset": "data_source"}[
        kind
    ]
    found = _exists(db, workspace_id, ent, ident)
    if found is None:
        # A dashboard may come from a package that is not on this server: keep what the caller named.
        if kind == "dashboard" and _dashboards_missing():
            return ident, (name or "dashboard")[:200], {"unverified": True}
        raise _unprocessable(
            "request_context_not_found", "the item this request is about does not exist", kind=kind
        )
    snap = _snapshot(db, kind, ident)
    return ident, found[:200], snap


def _dashboards_missing() -> bool:
    try:
        from pycaret_server.db import Dashboard  # noqa: F401  (analyst-dash)
    except ImportError:
        return True
    return False


def _snapshot(db: Session, kind: str, ident: str) -> dict[str, Any] | None:
    from pycaret_server.db import SavedQuery

    if kind == "query":
        q = db.get(SavedQuery, ident)
        if q is None:
            return None
        return {
            "mode": q.mode,
            "sql": (q.sql_text or "")[:MAX_SQL_SNAPSHOT] if q.mode == "sql" else None,
            "spec": q.spec if q.mode == "visual" else None,
            "parameters": q.parameters or [],
            "connection_id": q.connection_id,
            "data_source_id": q.data_source_id,
            "version": q.version,
        }
    if kind == "pivot":
        from pycaret_server.pivot.models import SavedPivot

        p = db.get(SavedPivot, ident)
        return {"spec": p.spec, "data_source_id": p.data_source_id} if p else None
    return None


# ------------------------------------------------------------------ create


def _next_number(db: Session, workspace_id: str) -> int:
    top = db.scalar(
        select(func.max(DataRequest.number)).where(DataRequest.workspace_id == workspace_id)
    )
    return int(top or 0) + 1


def _clean(text: str | None, limit: int) -> str | None:
    if text is None:
        return None
    out = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", str(text)).strip()
    return out[:limit] or None


def event(
    db: Session,
    r: DataRequest,
    actor_id: str | None,
    kind: str,
    body: str | None = None,
    meta: dict | None = None,
) -> RequestEvent:
    e = RequestEvent(
        request_id=r.id,
        workspace_id=r.workspace_id,
        actor_id=actor_id,
        kind=kind,
        body=_clean(body, 10_000),
        meta=meta,
    )
    db.add(e)
    db.flush()
    return e


def create_request(db: Session, user: Any, workspace_id: str, data: dict[str, Any]) -> DataRequest:
    """Create an open request (flushed, not committed). ``data`` is validated by the route."""
    limits.check_open_request_quota(db, workspace_id)
    title = _clean(data.get("title"), 160)
    question = _clean(data.get("question"), 8000)
    if not title or not question:
        raise _unprocessable("request_text_required", "a request needs a title and a question")
    priority = data.get("priority") or "normal"
    if priority not in PRIORITIES:
        raise _unprocessable(
            "request_priority_invalid", "priority must be low, normal, high or urgent"
        )
    due = data.get("due_date")
    if isinstance(due, str):
        try:
            due = date.fromisoformat(due)
        except ValueError as exc:
            raise _unprocessable("request_due_invalid", "the due date is not a valid date") from exc
    ctx_id, ctx_name, snap = resolve_context(
        db,
        workspace_id,
        data.get("context_kind") or "none",
        data.get("context_id"),
        data.get("context_name"),
        data.get("context"),
    )
    assignee = data.get("assignee_id")
    if assignee:
        _check_assignee(db, workspace_id, assignee)
    r: DataRequest | None = None
    for _ in range(3):
        r = DataRequest(
            workspace_id=workspace_id,
            number=_next_number(db, workspace_id),
            title=title,
            question=question,
            target_metric=_clean(data.get("target_metric"), 200),
            priority=priority,
            due_date=due,
            status="open",
            requester_id=user.id,
            assignee_id=assignee or None,
            context_kind=data.get("context_kind") or "none",
            context_id=ctx_id,
            context_name=ctx_name,
            context_json=snap,
            deliverables=[],
        )
        try:
            with db.begin_nested():
                db.add(r)
                db.flush()
            break
        except IntegrityError:  # two requests took the same number: take the next one
            r = None
    if r is None:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "request_number_conflict",
            "could not create the request, try again",
        )
    event(db, r, user.id, "status", None, {"to": "open"})
    kind = CONTEXT_ENTITY.get(r.context_kind)
    if kind and r.context_id:
        seams.link(
            db,
            (kind, r.context_id),
            (seams.REQUEST_KIND, r.id),
            "asked_in",
            workspace_id=workspace_id,
        )
    return r


def _check_assignee(db: Session, workspace_id: str, user_id: str) -> None:
    role = _members(db, workspace_id).get(user_id)
    if role is None or not can_triage_role(role):
        raise _unprocessable(
            "request_assignee_invalid",
            "the assignee must be a workspace member who can work on models",
        )


# ------------------------------------------------------------------ notify


def _recipients(db: Session, r: DataRequest, actor_id: str | None, *, to_team: bool) -> list[str]:
    """Who hears about a change: the people on the request, or the team when it is new."""
    ids: list[str] = []
    if r.requester_id:
        ids.append(r.requester_id)
    if r.assignee_id:
        ids.append(r.assignee_id)
    if to_team and not r.assignee_id:
        ids += [u["id"] for u in triage_users(db, r.workspace_id)][:25]
    seen: list[str] = []
    for i in ids:
        if i and i != actor_id and i not in seen:
            seen.append(i)
    return seen


def notify(
    db: Session,
    r: DataRequest,
    verb: str,
    actor: Any,
    *,
    to_team: bool = False,
    summary: str | None = None,
) -> None:
    """Record ``request.<verb>`` in the activity feed and the inbox of the people involved."""
    seams.emit(
        f"request.{verb}",
        workspace_id=r.workspace_id,
        entity_kind=seams.REQUEST_KIND,
        entity_id=r.id,
        entity_name=f"#{r.number} {r.title}",
        actor_id=getattr(actor, "id", None),
        summary=summary,
        notify=_recipients(db, r, getattr(actor, "id", None), to_team=to_team),
        notify_category="request",
        payload={"number": r.number, "status": r.status, "priority": r.priority},
        link=f"/workspaces/{r.workspace_id}/requests?request={r.id}",
    )


# ------------------------------------------------------------------ transitions


def _move(r: DataRequest, to: str) -> None:
    if to not in TRANSITIONS.get(r.status, ()):
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "request_transition_invalid",
            f"a {r.status} request cannot become {to}",
            current=r.status,
            to=to,
        )
    r.status = to


def move(db: Session, user: Any, r: DataRequest, to: str, *, note: str | None = None) -> None:
    """Change the status with the checks every move shares (flushed, not committed)."""
    before = r.status
    _move(r, to)
    now = _now()
    if to == "accepted":
        r.accepted_at = now
        r.assignee_id = r.assignee_id or user.id
    if to == "delivered":
        r.delivered_at = now
    if to in ("delivered", "declined", "cancelled"):
        r.closed_at = now
    if to == "open":
        r.closed_at = None
        r.delivered_at = None
        r.decline_reason = None
    event(db, r, user.id, "status", note, {"from": before, "to": to})


def accept(db: Session, user: Any, r: DataRequest, assignee_id: str | None = None) -> None:
    if assignee_id:
        _check_assignee(db, r.workspace_id, assignee_id)
        r.assignee_id = assignee_id
    move(db, user, r, "accepted")


def start(db: Session, user: Any, r: DataRequest) -> None:
    move(db, user, r, "in_progress")


def decline(db: Session, user: Any, r: DataRequest, reason: str) -> None:
    text = _clean(reason, 500)
    if not text:
        raise _unprocessable("request_decline_reason_required", "say why the request is declined")
    r.decline_reason = text
    move(db, user, r, "declined", note=text)


def cancel(db: Session, user: Any, r: DataRequest) -> None:
    move(db, user, r, "cancelled")


def reopen(db: Session, user: Any, r: DataRequest) -> None:
    limits.check_open_request_quota(db, r.workspace_id)
    move(db, user, r, "open")


def assign(db: Session, user: Any, r: DataRequest, assignee_id: str | None) -> None:
    if r.status not in OPEN_STATES:
        raise ApiError(
            status.HTTP_409_CONFLICT, "request_closed", "this request is closed", current=r.status
        )
    if assignee_id:
        _check_assignee(db, r.workspace_id, assignee_id)
    r.assignee_id = assignee_id or None
    event(db, r, user.id, "assign", None, {"assignee_id": assignee_id})


def add_deliverables(
    db: Session, user: Any, r: DataRequest, items: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Verify and attach the things that answer the request; writes the lineage edges."""
    current = list(r.deliverables or [])
    added: list[dict[str, Any]] = []
    for raw in items:
        kind, ident = str(raw.get("kind") or ""), str(raw.get("id") or "")
        if kind not in DELIVERABLE_KINDS:
            raise _unprocessable(
                "request_link_kind_invalid",
                "that kind of item cannot answer a request",
                kind=kind[:30],
            )
        name = _exists(db, r.workspace_id, kind, ident) if ident else None
        if name is None:
            raise _unprocessable(
                "request_link_not_found",
                "the item you linked does not exist in this workspace",
                kind=kind,
            )
        if any(c["kind"] == kind and c["id"] == ident for c in current):
            continue
        entry = {"kind": kind, "id": ident, "name": name[:200]}
        current.append(entry)
        added.append(entry)
        seams.link(
            db,
            (seams.REQUEST_KIND, r.id),
            (DELIVERABLE_KINDS[kind], ident),
            "answered_by",
            workspace_id=r.workspace_id,
        )
    if len(current) > MAX_DELIVERABLES:
        raise _unprocessable(
            "request_too_many_links", "a request can link at most 20 items", max=MAX_DELIVERABLES
        )
    r.deliverables = current
    for entry in added:
        event(db, r, user.id, "link", entry["name"], {"kind": entry["kind"], "id": entry["id"]})
    return added


def remove_deliverable(db: Session, user: Any, r: DataRequest, kind: str, ident: str) -> None:
    kept = [c for c in (r.deliverables or []) if not (c["kind"] == kind and c["id"] == ident)]
    if len(kept) == len(r.deliverables or []):
        raise ApiError(
            status.HTTP_404_NOT_FOUND,
            "request_link_absent",
            "that item is not linked to this request",
        )
    r.deliverables = kept
    event(db, r, user.id, "link", None, {"kind": kind, "id": ident, "removed": True})


def deliver(
    db: Session, user: Any, r: DataRequest, items: list[dict[str, Any]], note: str | None
) -> None:
    add_deliverables(db, user, r, items)
    if not r.deliverables and not _clean(note, 2000):
        raise _unprocessable(
            "request_deliver_needs_link",
            "link what answers the request (a model, a run, a dashboard) or add a note",
        )
    move(db, user, r, "delivered", note=note)


def comment(db: Session, user: Any, r: DataRequest, body: str) -> RequestEvent:
    text = _clean(body, 5000)
    if not text:
        raise _unprocessable("request_comment_empty", "write something to comment")
    mentioned = mentions(db, r.workspace_id, text)
    e = event(db, r, user.id, "comment", text, {"mentions": mentioned} if mentioned else None)
    people = set(_recipients(db, r, user.id, to_team=False)) | set(mentioned)
    people.discard(user.id)
    seams.emit(
        "request.commented",
        workspace_id=r.workspace_id,
        entity_kind=seams.REQUEST_KIND,
        entity_id=r.id,
        entity_name=f"#{r.number} {r.title}",
        actor_id=user.id,
        summary=text[:160],
        notify=sorted(people),
        notify_category="mention" if mentioned else "request",
        link=f"/workspaces/{r.workspace_id}/requests?request={r.id}",
    )
    return e


def mentions(db: Session, workspace_id: str, body: str) -> list[str]:
    """User ids of workspace members ``@mention``-ed in ``body`` (handle = email local part)."""
    from pycaret_server.api.comments import _MENTION_RE
    from pycaret_server.api.project_members import mention_handles
    from pycaret_server.db import User, WorkspaceMember

    tokens = [t.rstrip(".").lower() for t in _MENTION_RE.findall(body)]
    if not tokens:
        return []
    users = db.scalars(
        select(User)
        .join(WorkspaceMember, WorkspaceMember.user_id == User.id)
        .where(WorkspaceMember.workspace_id == workspace_id)
    ).all()
    handles = mention_handles(list(users))
    lookup: dict[str, str] = {}
    for u in users:
        lookup[u.email.lower()] = u.id
        lookup.setdefault(handles[u.id], u.id)
    out: list[str] = []
    for t in tokens:
        uid = lookup.get(t)
        if uid and uid not in out:
            out.append(uid)
    return out


# ------------------------------------------------------------------ brief


def template_brief(db: Session, r: DataRequest, lang: str = "en") -> str:
    """A plain brief from the request itself (no model involved)."""
    es = lang == "es"
    lines = [
        f"{'Pregunta' if es else 'Question'}: {r.question}",
    ]
    if r.target_metric:
        lines.append(f"{'Métrica objetivo' if es else 'Target metric'}: {r.target_metric}")
    lines.append(f"{'Prioridad' if es else 'Priority'}: {r.priority}")
    if r.due_date:
        lines.append(f"{'Fecha límite' if es else 'Due'}: {r.due_date.isoformat()}")
    if r.context_kind != "none" and r.context_name:
        label = (
            {
                "query": "consulta",
                "pivot": "tabla dinámica",
                "dashboard": "panel",
                "dataset": "conjunto de datos",
                "question": "pregunta",
            }
            if es
            else {}
        )
        lines.append(
            f'{"Contexto" if es else "Context"}: {label.get(r.context_kind, r.context_kind)} "{r.context_name}"'
        )
    snap = r.context_json or {}
    if snap.get("sql"):
        lines.append(("Consulta" if es else "Query") + ":\n" + str(snap["sql"])[:1500])
    if r.data_source_id:
        lines.append(
            "Los datos de la consulta están materializados como un conjunto de datos versionado."
            if es
            else "The data behind the query is materialised as a versioned dataset."
        )
    lines.append(
        "Siguiente paso: confirmar con quien pregunta qué decisión se tomará con la respuesta."
        if es
        else "Next step: confirm with the requester which decision the answer will feed."
    )
    return "\n".join(lines)


# ------------------------------------------------------------------ read


def serialise(db: Session, r: DataRequest, *, detail: bool = False) -> dict[str, Any]:
    out: dict[str, Any] = {
        "id": r.id,
        "workspace_id": r.workspace_id,
        "number": r.number,
        "title": r.title,
        "question": r.question,
        "target_metric": r.target_metric,
        "priority": r.priority,
        "due_date": r.due_date.isoformat() if r.due_date else None,
        "overdue": bool(r.due_date and r.status in OPEN_STATES and r.due_date < _now().date()),
        "status": r.status,
        "requester": _user_label(db, r.requester_id),
        "assignee": _user_label(db, r.assignee_id),
        "context": {"kind": r.context_kind, "id": r.context_id, "name": r.context_name},
        "project_id": r.project_id,
        "data_source_id": r.data_source_id,
        "materialization_id": r.materialization_id,
        "deliverables": list(r.deliverables or []),
        "decline_reason": r.decline_reason,
        "created_at": r.created_at,
        "updated_at": r.updated_at,
        "accepted_at": r.accepted_at,
        "delivered_at": r.delivered_at,
        "closed_at": r.closed_at,
    }
    if detail:
        out["brief"] = r.brief
        out["brief_by"] = r.brief_by
        out["context"]["snapshot"] = r.context_json
        events = db.scalars(
            select(RequestEvent)
            .where(RequestEvent.request_id == r.id)
            .order_by(RequestEvent.created_at, RequestEvent.id)
        ).all()
        out["events"] = [
            {
                "id": e.id,
                "kind": e.kind,
                "body": e.body,
                "meta": e.meta,
                "actor": _user_label(db, e.actor_id),
                "created_at": e.created_at,
            }
            for e in events
        ]
    return out


# ------------------------------------------------------------------ accept with setup


def _free_project_name(db: Session, workspace_id: str, base: str) -> str:
    from pycaret_server.db import Project

    name, n = base[:128], 1
    while db.scalar(
        select(Project.id).where(Project.workspace_id == workspace_id, Project.name == name)
    ):
        n += 1
        suffix = f" ({n})"
        name = base[: 128 - len(suffix)] + suffix
    return name


def create_draft_project(db: Session, user: Any, r: DataRequest, name: str | None) -> str:
    """A project for the work this request asks for; the assignee owns it, the requester can read it."""
    from pycaret_server.billing.account_limits import check_project_create
    from pycaret_server.db import Project, ProjectMember

    check_project_create(db, r.workspace_id)
    p = Project(
        workspace_id=r.workspace_id,
        name=_free_project_name(
            db, r.workspace_id, _clean(name, 128) or f"Request #{r.number}: {r.title}"
        ),
        description=f"Draft opened for data-science request #{r.number}.",
        tags=["request"],
        created_by=user.id,
    )
    db.add(p)
    db.flush()
    owner = r.assignee_id or user.id
    db.add(ProjectMember(project_id=p.id, user_id=owner, role="owner"))
    if (
        r.requester_id
        and r.requester_id != owner
        and r.requester_id in _members(db, r.workspace_id)
    ):
        db.add(ProjectMember(project_id=p.id, user_id=r.requester_id, role="viewer"))
    r.project_id = p.id
    seams.link(
        db, (seams.REQUEST_KIND, r.id), ("project", p.id), "opened_as", workspace_id=r.workspace_id
    )
    return p.id


def create_recipe_for_context(db: Session, user: Any, r: DataRequest) -> Any | None:
    """A materialisation of the saved query or pivot the request is about (not run yet)."""
    from pycaret_server.requests.models import Materialization

    if r.context_kind not in ("query", "pivot") or not r.context_id:
        return None
    limits.check_materialization_quota(db, r.workspace_id)
    base = f"Request #{r.number}: {r.context_name or r.context_kind}"[:110]
    name, n = base, 1
    while db.scalar(
        select(Materialization.id).where(
            Materialization.workspace_id == r.workspace_id, Materialization.name == name
        )
    ):
        n += 1
        name = f"{base} ({n})"
    mat = Materialization(
        workspace_id=r.workspace_id,
        name=name,
        source_kind=r.context_kind,
        source_id=r.context_id,
        params=None,
        frequency="off",
        owner_id=user.id,
        request_id=r.id,
    )
    db.add(mat)
    db.flush()
    r.materialization_id = mat.id
    return mat


def accept_with_setup(
    db: Session,
    user: Any,
    r: DataRequest,
    *,
    assignee_id: str | None,
    create_project: bool,
    materialize_data: bool,
    project_name: str | None,
    brief: str | None,
    lang: str = "en",
    request: Any = None,
) -> dict[str, Any]:
    """Accept, then open the draft project and materialise the data the question is about.

    The acceptance is committed first; a failing materialisation is reported, never fatal.
    """
    from pycaret_server.requests import materialize as mat_mod

    accept(db, user, r, assignee_id)
    result: dict[str, Any] = {
        "project_id": None,
        "materialization": None,
        "materialize_error": None,
    }
    if create_project:
        result["project_id"] = create_draft_project(db, user, r, project_name)
    mat = None
    if materialize_data:
        try:
            with db.begin_nested():
                mat = create_recipe_for_context(db, user, r)
        except ApiError as exc:
            result["materialize_error"] = {"code": exc.code, "message": str(exc.detail)}
    db.commit()
    outcome = None
    if mat is not None:
        try:
            outcome = mat_mod.run(db, mat, user, request=request, trigger="manual")
            r = db.get(DataRequest, r.id)  # type: ignore[assignment]
            result["materialization"] = {"id": mat.id, **outcome.as_dict()}
        except ApiError as exc:
            result["materialize_error"] = {"code": exc.code, "message": str(exc.detail)}
        except Exception as exc:  # noqa: BLE001 - accepting must not fail because the data would not load
            _log.warning("materialisation for request %s failed", r.id, exc_info=True)
            result["materialize_error"] = {
                "code": "materialize_failed",
                "message": type(exc).__name__,
            }
        r = db.get(DataRequest, r.id)  # type: ignore[assignment]
        event(
            db,
            r,
            user.id,
            "materialize",
            None,
            result["materialization"] or {"error": result["materialize_error"]},
        )
    clean_brief = _clean(brief, 8000)
    r.brief = clean_brief or template_brief(db, r, lang)
    r.brief_by = "human" if clean_brief else "template"
    event(db, r, user.id, "brief", None, {"by": r.brief_by})
    notify(db, r, "accepted", user, summary=r.title[:160])
    db.commit()
    return result
