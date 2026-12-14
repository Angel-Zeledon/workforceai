"""The bell and the inbox: your notifications, what you follow, and the feeds of what changed.

  GET    /me/inbox                           your items, newest first (``?workspace_id=&unread=&category=&before=``)
  GET    /me/inbox/unread-count              the number on the bell
  POST   /me/inbox/read                      mark items read / unread, or all of them
  GET    /me/inbox/preferences               which categories reach the bell and the email, and how often
  PUT    /me/inbox/preferences
  GET    /me/watches                         what you follow
  PUT    /me/watches                         follow something (or change the level)
  DELETE /me/watches/{kind}/{id}             stop following
  GET    /workspaces/{ws}/activity           what changed in the workspace
  GET    /projects/{id}/activity             ... in one project
  GET    /activity/entities/{kind}/{id}      ... around one thing, with your follow state
  GET/POST /workspaces/{ws}/inbox-routes     send events to Slack, Teams, PagerDuty ... (admins)
  PATCH/DELETE /inbox-routes/{id}, POST /inbox-routes/{id}/test

Feeds only show what the caller can read: events of projects they cannot see are left out.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server.activity import catalog, channels, limits, prefs, service
from pycaret_server.activity.models import ActivityEvent, ActivityWatch, InboxRoute
from pycaret_server.api.project_access import require_project_role, visible_project_ids
from pycaret_server.api.workspaces import _require_access, _require_admin
from pycaret_server.auth import CurrentUser
from pycaret_server.db import ActionDestination, User, Workspace, WorkspaceMember, get_db
from pycaret_server.errors import ApiError

router = APIRouter(tags=["inbox"])
activity_router = APIRouter(tags=["activity"])

Db = Annotated[Session, Depends(get_db)]
Limit = Annotated[int, Query(ge=1, le=catalog.MAX_FEED_PAGE)]


# ----------------------------------------------------------------- helpers


def _iso(v: datetime | None) -> str | None:
    if v is None:
        return None
    if v.tzinfo is None:
        v = v.replace(tzinfo=UTC)
    return v.isoformat()


def _parse_before(raw: str | None) -> datetime | None:
    if not raw:
        return None
    try:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_ENTITY, "inbox_cursor_invalid", "the page marker is not a date"
        ) from exc
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def _actors(db: Session, events: list[ActivityEvent]) -> dict[str, dict[str, str]]:
    ids = {e.actor_id for e in events if e.actor_id}
    if not ids:
        return {}
    return {
        u.id: {"id": u.id, "name": u.display_name or u.email}
        for u in db.scalars(select(User).where(User.id.in_(ids)))
    }


def _event_out(e: ActivityEvent, actors: dict[str, dict[str, str]]) -> dict[str, Any]:
    return {
        "id": e.id,
        "workspace_id": e.workspace_id,
        "project_id": e.project_id,
        "verb": e.verb,
        "category": e.category,
        "severity": e.severity,
        "summary": e.summary,
        "entity_kind": e.entity_kind,
        "entity_id": e.entity_id,
        "entity_name": e.entity_name,
        "link": e.link,
        "actor": actors.get(e.actor_id or "") if e.actor_id else None,
        "actor_label": e.actor_label,
        "created_at": _iso(e.created_at),
    }


def _member_workspaces(db: Session, user: Any) -> set[str]:
    return set(db.scalars(select(WorkspaceMember.workspace_id).where(WorkspaceMember.user_id == user.id)))


def _workspace_or_404(db: Session, workspace_id: str) -> Workspace:
    ws = db.get(Workspace, workspace_id)
    if ws is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "workspace_not_found", "workspace not found")
    return ws


# ------------------------------------------------------------------- inbox


@router.get("/me/inbox", summary="Your inbox")
def my_inbox(
    user: CurrentUser,
    db: Db,
    workspace_id: str | None = None,
    unread: bool = False,
    category: str | None = None,
    before: str | None = None,
    limit: Limit = 30,
) -> dict[str, Any]:
    cursor = _parse_before(before)
    pairs = service.inbox(
        db, user, workspace_id=workspace_id, unread_only=unread, category=category, before=cursor, limit=limit
    )
    mine = _member_workspaces(db, user)
    pairs = [(i, e) for i, e in pairs if i.workspace_id in mine]
    actors = _actors(db, [e for _i, e in pairs])
    items = [
        {
            **_event_out(e, actors),
            "id": i.id,
            "event_id": e.id,
            "category": i.category,
            "reason": i.reason,
            "read": i.read_at is not None,
            "created_at": _iso(i.created_at),
        }
        for i, e in pairs
    ]
    return {
        "items": items,
        "unread": service.unread_count(db, user, workspace_id),
        "next_before": items[-1]["created_at"] if len(items) == limit else None,
    }


@router.get("/me/inbox/unread-count", summary="Unread items")
def unread_count(user: CurrentUser, db: Db, workspace_id: str | None = None) -> dict[str, int]:
    return {"unread": service.unread_count(db, user, workspace_id)}


class ReadBody(BaseModel):
    ids: list[str] | None = Field(default=None, max_length=500, description="Items to change; leave out with all=true.")
    all: bool = Field(default=False, description="Every item (of the workspace, when given).")
    workspace_id: str | None = None
    read: bool = True


@router.post("/me/inbox/read", summary="Mark items read or unread")
def mark_read(body: ReadBody, user: CurrentUser, db: Db) -> dict[str, int]:
    if not body.all and not body.ids:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_ENTITY, "inbox_nothing_selected", "choose the items to change, or all of them"
        )
    n = service.mark_read(db, user, None if body.all else body.ids, workspace_id=body.workspace_id, read=body.read)
    return {"changed": n, "unread": service.unread_count(db, user, body.workspace_id)}


class ChannelSwitch(BaseModel):
    in_app: bool | None = None
    email: bool | None = None


class PreferencesBody(BaseModel):
    digest: Literal["off", "instant", "daily"] | None = Field(
        default=None, description="How email is sent: never, one per event, or one summary a day."
    )
    channels: dict[str, ChannelSwitch] | None = Field(default=None, description="Per category: bell and email.")


def _prefs_out(db: Session, user: Any) -> dict[str, Any]:
    from pycaret_server import mailer

    return {**prefs.get(db, user.id), "categories": list(catalog.CATEGORIES), "email_enabled": mailer.email_enabled()}


@router.get("/me/inbox/preferences", summary="Your inbox settings")
def get_preferences(user: CurrentUser, db: Db) -> dict[str, Any]:
    return _prefs_out(db, user)


@router.put("/me/inbox/preferences", summary="Change your inbox settings")
def put_preferences(body: PreferencesBody, user: CurrentUser, db: Db) -> dict[str, Any]:
    bad = [c for c in (body.channels or {}) if c not in catalog.CATEGORIES]
    if bad:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "inbox_category_unknown",
            "that kind of notification does not exist",
            category=str(bad[0])[:40],
        )
    prefs.put(
        db,
        user.id,
        digest=body.digest,
        channels={k: v.model_dump(exclude_none=True) for k, v in (body.channels or {}).items()},
    )
    return _prefs_out(db, user)


# ------------------------------------------------------------------ watches


class WatchBody(BaseModel):
    workspace_id: str
    entity_kind: str = Field(min_length=2, max_length=48)
    entity_id: str = Field(min_length=1, max_length=64)
    entity_name: str | None = Field(default=None, max_length=200)
    level: Literal["all", "failures", "mute"] = Field(
        default="all", description="all events, only failures and warnings, or mute (silences the owner default)."
    )


def _watch_out(w: ActivityWatch) -> dict[str, Any]:
    return {
        "id": w.id,
        "workspace_id": w.workspace_id,
        "entity_kind": w.entity_kind,
        "entity_id": w.entity_id,
        "entity_name": w.entity_name,
        "level": w.level,
        "created_at": _iso(w.created_at),
    }


def _check_entity(db: Session, user: Any, workspace_id: str, kind: str, entity_id: str) -> service.EntityInfo | None:
    """The caller must be able to read the entity (workspace member, project visible)."""
    _require_access(user, db, workspace_id)
    info = service.resolve_entity(db, kind, entity_id)
    if info is not None:
        if info.workspace_id != workspace_id:
            raise ApiError(status.HTTP_404_NOT_FOUND, "watch_entity_not_found", "that item was not found")
        if info.project_id:
            vis = visible_project_ids(db, user, workspace_id)
            if vis is not None and info.project_id not in vis:
                raise ApiError(status.HTTP_404_NOT_FOUND, "watch_entity_not_found", "that item was not found")
    return info


@router.get("/me/watches", summary="What you follow")
def my_watches(user: CurrentUser, db: Db, workspace_id: str | None = None) -> list[dict[str, Any]]:
    q = select(ActivityWatch).where(ActivityWatch.user_id == user.id)
    if workspace_id:
        q = q.where(ActivityWatch.workspace_id == workspace_id)
    mine = _member_workspaces(db, user)
    rows = db.scalars(q.order_by(ActivityWatch.created_at.desc()).limit(500)).all()
    return [_watch_out(w) for w in rows if w.workspace_id in mine]


@router.put("/me/watches", summary="Follow something")
def put_watch(body: WatchBody, user: CurrentUser, db: Db) -> dict[str, Any]:
    if not catalog.KIND_RE.match(body.entity_kind):
        raise ApiError(status.HTTP_422_UNPROCESSABLE_ENTITY, "watch_kind_invalid", "that kind of item cannot be followed")
    info = _check_entity(db, user, body.workspace_id, body.entity_kind, body.entity_id)
    row = service.watch(
        db,
        user,
        workspace_id=body.workspace_id,
        entity_kind=body.entity_kind,
        entity_id=body.entity_id,
        entity_name=body.entity_name or (info.name if info else None),
        level=body.level,
    )
    return _watch_out(row)


@router.delete("/me/watches/{entity_kind}/{entity_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Stop following")
def delete_watch(entity_kind: str, entity_id: str, user: CurrentUser, db: Db) -> None:
    service.unwatch(db, user, entity_kind, entity_id)


# ---------------------------------------------------------------- the feeds


def _page(db: Session, rows: list[ActivityEvent], limit: int, **extra: Any) -> dict[str, Any]:
    actors = _actors(db, rows)
    items = [_event_out(e, actors) for e in rows]
    return {"items": items, "next_before": items[-1]["created_at"] if len(items) == limit else None, **extra}


@activity_router.get("/workspaces/{workspace_id}/activity", summary="What changed in the workspace")
def workspace_activity(
    workspace_id: str,
    user: CurrentUser,
    db: Db,
    project_id: str | None = None,
    category: str | None = None,
    before: str | None = None,
    limit: Limit = 50,
) -> dict[str, Any]:
    _workspace_or_404(db, workspace_id)
    _require_access(user, db, workspace_id)
    if project_id:
        require_project_role(db, user, project_id, "viewer", not_found="project not found")
    rows = service.feed(
        db, user, workspace_id=workspace_id, project_id=project_id, category=category, before=_parse_before(before), limit=limit
    )
    return _page(db, rows, limit)


@activity_router.get("/projects/{project_id}/activity", summary="What changed in a project")
def project_activity(
    project_id: str,
    user: CurrentUser,
    db: Db,
    category: str | None = None,
    before: str | None = None,
    limit: Limit = 50,
) -> dict[str, Any]:
    p = require_project_role(db, user, project_id, "viewer", not_found="project not found")
    rows = service.feed(
        db, user, workspace_id=p.workspace_id, project_id=p.id, category=category, before=_parse_before(before), limit=limit
    )
    return _page(db, rows, limit)


@activity_router.get("/activity/entities/{entity_kind}/{entity_id}", summary="What changed around one item")
def entity_activity(
    entity_kind: str,
    entity_id: str,
    user: CurrentUser,
    db: Db,
    workspace_id: str | None = None,
    before: str | None = None,
    limit: Limit = 30,
) -> dict[str, Any]:
    info = service.resolve_entity(db, entity_kind, entity_id)
    ws_id = info.workspace_id if info is not None else workspace_id
    if not ws_id:
        raise ApiError(status.HTTP_404_NOT_FOUND, "watch_entity_not_found", "that item was not found")
    _check_entity(db, user, ws_id, entity_kind, entity_id)
    rows = service.feed(
        db, user, workspace_id=ws_id, entity_kind=entity_kind, entity_id=entity_id, before=_parse_before(before), limit=limit
    )
    return _page(db, rows, limit, watch=service.watch_state(db, user, entity_kind, entity_id), workspace_id=ws_id)


# ------------------------------------------------------------------- routes


class RouteBody(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    destination_id: str = Field(description="A destination of this workspace (Slack, Teams, PagerDuty, webhook ...).")
    categories: list[str] = Field(default_factory=list, description="Empty: every kind of event.")
    min_severity: Literal["info", "warning", "error"] = "warning"
    enabled: bool = True


class RoutePatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    destination_id: str | None = None
    categories: list[str] | None = None
    min_severity: Literal["info", "warning", "error"] | None = None
    enabled: bool | None = None


def _route_out(db: Session, r: InboxRoute) -> dict[str, Any]:
    d = db.get(ActionDestination, r.destination_id)
    return {
        "id": r.id,
        "workspace_id": r.workspace_id,
        "name": r.name,
        "destination": {"id": d.id, "name": d.name, "kind": d.kind, "enabled": d.enabled} if d else None,
        "categories": list(r.categories or []),
        "min_severity": r.min_severity,
        "enabled": r.enabled,
        "sent_count": r.sent_count or 0,
        "last_sent_at": _iso(r.last_sent_at),
        "last_status": r.last_status,
        "last_error": r.last_error,
        "created_at": _iso(r.created_at),
    }


def _destination(db: Session, workspace_id: str, destination_id: str) -> ActionDestination:
    d = db.get(ActionDestination, destination_id)
    if d is None or d.workspace_id != workspace_id:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "inbox_route_destination_invalid",
            "that destination is not in this workspace",
        )
    return d


def _route(db: Session, route_id: str) -> InboxRoute:
    r = db.get(InboxRoute, route_id)
    if r is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "inbox_route_not_found", "route not found")
    return r


@router.get("/workspaces/{workspace_id}/inbox-routes", summary="Chat and paging routes of the workspace")
def list_routes(workspace_id: str, user: CurrentUser, db: Db) -> list[dict[str, Any]]:
    _workspace_or_404(db, workspace_id)
    _require_admin(user, db, workspace_id)
    rows = db.scalars(
        select(InboxRoute).where(InboxRoute.workspace_id == workspace_id).order_by(InboxRoute.created_at.desc())
    ).all()
    return [_route_out(db, r) for r in rows]


@router.post(
    "/workspaces/{workspace_id}/inbox-routes",
    status_code=status.HTTP_201_CREATED,
    summary="Send the workspace's events to a chat or paging destination",
)
def create_route(workspace_id: str, body: RouteBody, user: CurrentUser, db: Db) -> dict[str, Any]:
    _workspace_or_404(db, workspace_id)
    _require_admin(user, db, workspace_id)
    limits.check_routes(db, workspace_id)
    _destination(db, workspace_id, body.destination_id)
    row = InboxRoute(
        workspace_id=workspace_id,
        destination_id=body.destination_id,
        name=body.name.strip(),
        categories=channels.categories_ok(body.categories),
        min_severity=body.min_severity,
        enabled=body.enabled,
        created_by=user.id,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return _route_out(db, row)


@router.patch("/inbox-routes/{route_id}", summary="Change a route")
def patch_route(route_id: str, body: RoutePatch, user: CurrentUser, db: Db) -> dict[str, Any]:
    r = _route(db, route_id)
    _require_admin(user, db, r.workspace_id)
    if body.destination_id is not None:
        _destination(db, r.workspace_id, body.destination_id)
        r.destination_id = body.destination_id
    if body.name is not None:
        r.name = body.name.strip()
    if body.categories is not None:
        r.categories = channels.categories_ok(body.categories)
    if body.min_severity is not None:
        r.min_severity = body.min_severity
    if body.enabled is not None:
        r.enabled = body.enabled
    db.commit()
    db.refresh(r)
    return _route_out(db, r)


@router.delete("/inbox-routes/{route_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Delete a route")
def delete_route(route_id: str, user: CurrentUser, db: Db) -> None:
    r = _route(db, route_id)
    _require_admin(user, db, r.workspace_id)
    db.delete(r)
    db.commit()


@router.post("/inbox-routes/{route_id}/test", summary="Send a test message through a route")
def test_route(route_id: str, user: CurrentUser, db: Db) -> dict[str, Any]:
    r = _route(db, route_id)
    _require_admin(user, db, r.workspace_id)
    dest = _destination(db, r.workspace_id, r.destination_id)
    status_, code = channels.deliver(r, dest, channels.sample_event(r.workspace_id), attempts=1)
    r.last_status, r.last_error, r.last_sent_at = status_, code, datetime.now(UTC)
    if status_ == "sent":
        r.sent_count = (r.sent_count or 0) + 1
    db.commit()
    return {"status": status_, "error_code": code}
