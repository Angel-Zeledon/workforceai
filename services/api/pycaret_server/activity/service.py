"""Emit events, fan them out to the people who should see them, and read the feeds back.

``emit`` is the one entry point other code calls (see :mod:`pycaret_server.activity`). It never
raises and uses its own database session, so a bug here can never break the action that
caused the event, in the same way ``webhooks.fire_event`` behaves.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import delete, func, or_, select
from sqlalchemy.orm import Session

from pycaret_server.activity import catalog, links, prefs
from pycaret_server.activity.models import ActivityEvent, ActivityWatch, InboxItem
from pycaret_server.db import (
    Deployment,
    Experiment,
    Project,
    RegisteredModel,
    Run,
    User,
    Workspace,
    WorkspaceMember,
    get_session,
)

_log = logging.getLogger(__name__)

MAX_RECIPIENTS = 200


# ----------------------------------------------------------------- entities


@dataclass(frozen=True)
class EntityInfo:
    kind: str
    id: str
    workspace_id: str
    project_id: str | None
    name: str | None
    owner_id: str | None


def resolve_entity(db: Session, kind: str | None, entity_id: str | None) -> EntityInfo | None:
    """Where an entity lives and who made it, for the kinds this install stores locally.

    Other kinds (dashboards, agents, ...) are resolved through the entity registry when it exists
    (``pycaret_server.entities.resolve``); until then they are simply unknown (``None``).
    """
    if not kind or not entity_id:
        return None
    try:
        if kind == "project":
            p = db.get(Project, entity_id)
            return EntityInfo(kind, p.id, p.workspace_id, p.id, p.name, p.created_by) if p else None
        if kind == "experiment":
            e = db.get(Experiment, entity_id)
            if e is None:
                return None
            p = db.get(Project, e.project_id)
            return EntityInfo(kind, e.id, p.workspace_id, e.project_id, e.name, e.created_by) if p else None
        if kind == "run":
            r = db.get(Run, entity_id)
            e = db.get(Experiment, r.experiment_id) if r else None
            p = db.get(Project, e.project_id) if e else None
            return EntityInfo(kind, r.id, p.workspace_id, p.id, e.name if e else None, r.created_by) if r and p else None
        if kind == "deployment":
            d = db.get(Deployment, entity_id)
            return EntityInfo(kind, d.id, d.workspace_id, None, d.endpoint_slug, d.created_by) if d else None
        if kind == "registered_model":
            m = db.get(RegisteredModel, entity_id)
            return EntityInfo(kind, m.id, m.workspace_id, m.project_id, m.name, m.created_by) if m else None
        if kind == "data_source":
            from pycaret_server.db import DataSource

            s = db.get(DataSource, entity_id)
            return EntityInfo(kind, s.id, s.workspace_id, None, s.name, s.created_by) if s else None
        if kind == "workspace":
            w = db.get(Workspace, entity_id)
            return EntityInfo(kind, w.id, w.id, None, w.name, None) if w else None
    except Exception:  # noqa: BLE001 - a lookup must never break an emit
        _log.debug("entity lookup failed", exc_info=True)
        return None
    try:  # seam: entity-graph's registry
        from pycaret_server import entities as _entities  # type: ignore[attr-defined]

        fn: Any = getattr(_entities, "resolve", None)
        if callable(fn):
            hit = fn(db, kind, entity_id)
            if hit is not None:
                g = hit.get if isinstance(hit, dict) else (lambda k, _h=hit: getattr(_h, k, None))
                if g("workspace_id"):
                    return EntityInfo(
                        kind, entity_id, g("workspace_id"), g("project_id"), g("name"), g("owner_id")
                    )
    except ImportError:
        pass
    except Exception:  # noqa: BLE001
        _log.debug("entity registry lookup failed", exc_info=True)
    return None


# --------------------------------------------------------------------- emit


def _clip(text: str | None, n: int) -> str | None:
    if text is None:
        return None
    text = " ".join(str(text).split())
    return text if len(text) <= n else text[: n - 1] + "…"


def _small(payload: dict | None) -> dict | None:
    """Keep the payload under the byte cap (drop it when it is too big: the event stays)."""
    if not payload:
        return None
    try:
        raw = json.dumps(payload, default=str)
    except (TypeError, ValueError):
        return None
    if len(raw) > catalog.MAX_PAYLOAD_BYTES:
        return {"truncated": True}
    return json.loads(raw)


def _readers(db: Session, workspace_id: str, project_id: str | None, user_ids: Iterable[str]) -> list[User]:
    """The active workspace members among ``user_ids`` who can read where the event happened."""
    ids = list(dict.fromkeys(i for i in user_ids if i))[:MAX_RECIPIENTS]
    if not ids:
        return []
    from pycaret_server.api.project_access import visible_project_ids

    rows = db.execute(
        select(User, WorkspaceMember.role)
        .join(WorkspaceMember, WorkspaceMember.user_id == User.id)
        .where(WorkspaceMember.workspace_id == workspace_id, User.id.in_(ids))
    ).all()
    out: list[User] = []
    for u, role in rows:
        if not u.is_active or role == "annotator" or (u.email or "").endswith("@invalid"):
            continue
        if project_id:
            vis = visible_project_ids(db, u, workspace_id)
            if vis is not None and project_id not in vis:
                continue
        out.append(u)
    return out


def _watch_allows(level: str, severity: str, category: str) -> bool:
    if level == "mute":
        return False
    if level == "failures":
        return severity in ("warning", "error") or category == "failure"
    return True


def emit(
    verb: str,
    *,
    workspace_id: str | None,
    entity_kind: str | None = None,
    entity_id: str | None = None,
    entity_name: str | None = None,
    actor_id: str | None = None,
    actor_label: str | None = None,
    project_id: str | None = None,
    summary: str | None = None,
    severity: str | None = None,
    category: str | None = None,
    payload: dict | None = None,
    notify: Iterable[str] = (),
    notify_category: str | None = None,
    owners: Iterable[str] = (),
    link: str | None = None,
) -> str | None:
    """Record an event and put it in the inbox of whoever should see it. Returns the event id.

    Parameters
    ----------
    verb
        ``<area>.<what>``, e.g. ``run.failed`` or ``approval.requested``.
    workspace_id
        The workspace the event belongs to (nothing is recorded without one).
    entity_kind, entity_id, entity_name
        The thing it is about (``run`` / ``deployment`` / ``registered_model`` ...). The project is
        filled in for the kinds this install knows.
    actor_id, actor_label
        A person, or a name for a machine ("scheduler"). The actor is never notified of their own act.
    notify, notify_category
        People who must hear about it whether or not they follow the entity (approvers, the
        mentioned). ``notify_category`` is the category of those items (``approval``, ``mention`` ...).
    owners
        The owners of the entity: they follow it unless they muted it.
    severity, category, summary, link, payload
        ``info`` / ``warning`` / ``error``; the category is inferred from the verb when left out.

    Never raises: a failure is logged and ``None`` is returned.
    """
    if not workspace_id or not verb:
        return None
    try:
        with get_session() as db:
            return _emit(
                db,
                verb=verb,
                workspace_id=workspace_id,
                entity_kind=entity_kind,
                entity_id=entity_id,
                entity_name=entity_name,
                actor_id=actor_id,
                actor_label=actor_label,
                project_id=project_id,
                summary=summary,
                severity=severity,
                category=category,
                payload=payload,
                notify=list(notify or ()),
                notify_category=notify_category,
                owners=list(owners or ()),
                link=link,
            )
    except Exception:  # noqa: BLE001 - an event must never break the action that caused it
        _log.exception("activity.emit(%s) failed", verb)
        return None


def _emit(
    db: Session,
    *,
    verb: str,
    workspace_id: str,
    entity_kind: str | None,
    entity_id: str | None,
    entity_name: str | None,
    actor_id: str | None,
    actor_label: str | None,
    project_id: str | None,
    summary: str | None,
    severity: str | None,
    category: str | None,
    payload: dict | None,
    notify: list[str],
    notify_category: str | None,
    owners: list[str],
    link: str | None,
) -> str | None:
    if db.get(Workspace, workspace_id) is None:
        return None
    verb = verb.strip().lower()[:64]
    if entity_kind and not catalog.KIND_RE.match(entity_kind):
        entity_kind = None
    sev = severity if severity in catalog.SEVERITIES else catalog.infer_severity(verb)
    cat = category if category in catalog.CATEGORIES else catalog.infer_category(verb, sev)
    info = resolve_entity(db, entity_kind, entity_id) if entity_kind and entity_id else None
    if info is not None and info.workspace_id != workspace_id:
        info = None  # an id of another workspace: do not borrow its project or name
    if project_id is None and info is not None:
        project_id = info.project_id
    name = entity_name or (info.name if info else None)
    event = ActivityEvent(
        workspace_id=workspace_id,
        project_id=project_id,
        actor_id=actor_id,
        actor_label=_clip(actor_label, 160),
        verb=verb,
        category=cat,
        severity=sev,
        entity_kind=entity_kind,
        entity_id=_clip(entity_id, 64),
        entity_name=_clip(name, 200),
        summary=_clip(summary, catalog.MAX_SUMMARY),
        link=_clip(link or links.path_for(entity_kind, entity_id, workspace_id=workspace_id, project_id=project_id), 300),
        payload=_small(payload),
    )
    db.add(event)
    db.flush()

    # Who hears about it: explicit ``notify`` (with their own category), then owners and followers.
    reasons: dict[str, tuple[str, str]] = {}  # user id -> (reason, category)
    explicit_cat = notify_category if notify_category in catalog.CATEGORIES else cat
    explicit_reason = "mention" if explicit_cat == "mention" else "assigned"
    for uid in notify:
        reasons.setdefault(uid, (explicit_reason, explicit_cat))
    levels: dict[str, str] = {}
    if entity_kind and entity_id:
        for w in db.scalars(
            select(ActivityWatch).where(
                ActivityWatch.entity_kind == entity_kind,
                ActivityWatch.entity_id == entity_id,
                ActivityWatch.workspace_id == workspace_id,
            )
        ):
            levels[w.user_id] = w.level
    default_owners = [info.owner_id] if info is not None and info.owner_id else []
    for uid in [*owners, *default_owners]:
        if uid and uid not in levels:
            levels[uid] = "owner"
    for uid, level in levels.items():
        if uid in reasons:
            continue
        if level == "owner":
            reasons[uid] = ("owner", cat)
        elif _watch_allows(level, sev, cat):
            reasons[uid] = ("watch", cat)
    # A muted entity stays quiet for the person even for the owner default; explicit notifies still land.
    reasons.pop(actor_id or "", None)

    now = datetime.now(UTC)
    for u in _readers(db, workspace_id, project_id, reasons):
        reason, item_cat = reasons[u.id]
        sw = prefs.get(db, u.id)
        ch = sw["channels"][item_cat]
        wants_email = ch["email"] and sw["digest"] != "off"
        if not ch["in_app"] and not wants_email:
            continue
        item = InboxItem(
            user_id=u.id,
            workspace_id=workspace_id,
            event_id=event.id,
            category=item_cat,
            reason=reason,
            in_app=ch["in_app"],
            email_pending=wants_email and sw["digest"] == "daily",
        )
        db.add(item)
        if wants_email and sw["digest"] == "instant":
            _send_instant(u, event, item_cat, now, item)
    from pycaret_server.activity.models import InboxRoute

    has_routes = bool(
        db.scalar(
            select(InboxRoute.id).where(InboxRoute.workspace_id == workspace_id, InboxRoute.enabled.is_(True)).limit(1)
        )
    )
    db.commit()
    # Routes to chat / paging: bounded background work, never in the caller's thread. Queued after the
    # commit, with no transaction left open, so the delivery can write its own status.
    if has_routes:
        try:
            from pycaret_server.activity import channels

            channels.dispatch_async(event.id)
        except Exception:  # noqa: BLE001
            _log.debug("activity routes not dispatched", exc_info=True)
    return event.id


def _send_instant(user: User, event: ActivityEvent, category: str, now: datetime, item: InboxItem) -> None:
    from pycaret_server.activity import digest

    if digest.send_one(user, event, category):
        item.emailed_at = now


# ------------------------------------------------------------------ watches


def watch(
    db: Session,
    user: Any,
    *,
    workspace_id: str,
    entity_kind: str,
    entity_id: str,
    entity_name: str | None = None,
    level: str = "all",
) -> ActivityWatch:
    """Follow an entity (or change the level of an existing follow). Commits."""
    row = db.scalar(
        select(ActivityWatch).where(
            ActivityWatch.user_id == user.id,
            ActivityWatch.entity_kind == entity_kind,
            ActivityWatch.entity_id == entity_id,
        )
    )
    if row is None:
        from pycaret_server.activity import limits

        limits.check_watches(db, workspace_id)
        row = ActivityWatch(
            user_id=user.id,
            workspace_id=workspace_id,
            entity_kind=entity_kind,
            entity_id=entity_id,
            entity_name=_clip(entity_name, 200),
            level=level,
        )
        db.add(row)
    else:
        row.level = level
        if entity_name:
            row.entity_name = _clip(entity_name, 200)
    db.commit()
    db.refresh(row)
    return row


def unwatch(db: Session, user: Any, entity_kind: str, entity_id: str) -> bool:
    n = db.execute(
        delete(ActivityWatch).where(
            ActivityWatch.user_id == user.id,
            ActivityWatch.entity_kind == entity_kind,
            ActivityWatch.entity_id == entity_id,
        )
    ).rowcount
    db.commit()
    return bool(n)


def watch_state(db: Session, user: Any, entity_kind: str, entity_id: str) -> dict[str, Any]:
    """``{"watching": bool, "level": ..., "implicit": bool}``: owners follow by default."""
    row = db.scalar(
        select(ActivityWatch).where(
            ActivityWatch.user_id == user.id,
            ActivityWatch.entity_kind == entity_kind,
            ActivityWatch.entity_id == entity_id,
        )
    )
    if row is not None:
        return {"watching": row.level != "mute", "level": row.level, "implicit": False}
    info = resolve_entity(db, entity_kind, entity_id)
    if info is not None and info.owner_id == user.id:
        return {"watching": True, "level": "all", "implicit": True}
    return {"watching": False, "level": None, "implicit": False}


# -------------------------------------------------------------------- feeds


def _my_workspaces(user: Any):
    """Subquery of the workspaces the person still belongs to: items of one they left stay hidden."""
    return select(WorkspaceMember.workspace_id).where(WorkspaceMember.user_id == user.id)


def _visible_projects(db: Session, user: Any, workspace_id: str) -> set[str] | None:
    from pycaret_server.api.project_access import visible_project_ids

    return visible_project_ids(db, user, workspace_id)


def feed(
    db: Session,
    user: Any,
    *,
    workspace_id: str,
    project_id: str | None = None,
    entity_kind: str | None = None,
    entity_id: str | None = None,
    category: str | None = None,
    before: datetime | None = None,
    limit: int = 50,
) -> list[ActivityEvent]:
    """Newest first. Events of projects the caller cannot read are left out."""
    limit = max(1, min(limit, catalog.MAX_FEED_PAGE))
    q = select(ActivityEvent).where(ActivityEvent.workspace_id == workspace_id)
    if project_id:
        q = q.where(ActivityEvent.project_id == project_id)
    else:
        vis = _visible_projects(db, user, workspace_id)
        if vis is not None:
            q = q.where(or_(ActivityEvent.project_id.is_(None), ActivityEvent.project_id.in_(vis or {""})))
    if entity_kind and entity_id:
        q = q.where(ActivityEvent.entity_kind == entity_kind, ActivityEvent.entity_id == entity_id)
    if category in catalog.CATEGORIES:
        q = q.where(ActivityEvent.category == category)
    if before is not None:
        q = q.where(ActivityEvent.created_at < before)
    return list(db.scalars(q.order_by(ActivityEvent.created_at.desc(), ActivityEvent.id.desc()).limit(limit)))


def inbox(
    db: Session,
    user: Any,
    *,
    workspace_id: str | None = None,
    unread_only: bool = False,
    category: str | None = None,
    before: datetime | None = None,
    limit: int = 30,
) -> list[tuple[InboxItem, ActivityEvent]]:
    limit = max(1, min(limit, catalog.MAX_FEED_PAGE))
    q = (
        select(InboxItem, ActivityEvent)
        .join(ActivityEvent, ActivityEvent.id == InboxItem.event_id)
        .where(
            InboxItem.user_id == user.id,
            InboxItem.in_app.is_(True),
            InboxItem.workspace_id.in_(_my_workspaces(user)),
        )
    )
    if workspace_id:
        q = q.where(InboxItem.workspace_id == workspace_id)
    if unread_only:
        q = q.where(InboxItem.read_at.is_(None))
    if category in catalog.CATEGORIES:
        q = q.where(InboxItem.category == category)
    if before is not None:
        q = q.where(InboxItem.created_at < before)
    rows = db.execute(q.order_by(InboxItem.created_at.desc(), InboxItem.id.desc()).limit(limit)).all()
    return [(i, e) for i, e in rows]


def unread_count(db: Session, user: Any, workspace_id: str | None = None) -> int:
    q = select(func.count()).select_from(InboxItem).where(
        InboxItem.user_id == user.id,
        InboxItem.in_app.is_(True),
        InboxItem.read_at.is_(None),
        InboxItem.workspace_id.in_(_my_workspaces(user)),
    )
    if workspace_id:
        q = q.where(InboxItem.workspace_id == workspace_id)
    return int(db.scalar(q) or 0)


def mark_read(db: Session, user: Any, ids: list[str] | None, *, workspace_id: str | None = None, read: bool = True) -> int:
    """Mark the given items (or, with ``ids=None``, every item) read or unread. Returns how many changed."""
    q = select(InboxItem).where(
        InboxItem.user_id == user.id, InboxItem.in_app.is_(True), InboxItem.workspace_id.in_(_my_workspaces(user))
    )
    if ids is not None:
        q = q.where(InboxItem.id.in_(ids[:500]))
    if workspace_id:
        q = q.where(InboxItem.workspace_id == workspace_id)
    q = q.where(InboxItem.read_at.is_(None) if read else InboxItem.read_at.is_not(None))
    now = datetime.now(UTC)
    n = 0
    for it in db.scalars(q):
        it.read_at = now if read else None
        n += 1
    db.commit()
    return n


# -------------------------------------------------------------------- prune


def prune(db: Session) -> dict[str, int]:
    """Delete events older than each workspace's retention and the oldest above its event cap.

    Inbox items of a deleted event go with it (foreign key). Idempotent; called by the scheduler.
    """
    from pycaret_server.activity import limits

    removed_age = removed_cap = 0
    now = datetime.now(UTC)
    for ws_id in db.scalars(select(ActivityEvent.workspace_id).distinct()):
        cutoff = now - timedelta(days=limits.retention_days(db, ws_id))
        ids = list(
            db.scalars(
                select(ActivityEvent.id)
                .where(ActivityEvent.workspace_id == ws_id, ActivityEvent.created_at < cutoff)
                .limit(5000)
            )
        )
        if ids:
            _delete_events(db, ids)
            removed_age += len(ids)
        cap = limits.cap(db, ws_id, "max_activity_events")
        if cap is not None:
            total = limits.event_count(db, ws_id)
            if total > cap:
                extra = list(
                    db.scalars(
                        select(ActivityEvent.id)
                        .where(ActivityEvent.workspace_id == ws_id)
                        .order_by(ActivityEvent.created_at.asc())
                        .limit(min(total - cap, 5000))
                    )
                )
                _delete_events(db, extra)
                removed_cap += len(extra)
    db.commit()
    return {"expired": removed_age, "over_cap": removed_cap}


def _delete_events(db: Session, ids: list[str]) -> None:
    # Items first: SQLite does not enforce the cascade unless foreign keys are on.
    db.execute(delete(InboxItem).where(InboxItem.event_id.in_(ids)))
    db.execute(delete(ActivityEvent).where(ActivityEvent.id.in_(ids)))

