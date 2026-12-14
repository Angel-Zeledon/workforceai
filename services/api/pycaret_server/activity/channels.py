"""Routes: send a workspace's events to Slack, Teams, PagerDuty, a webhook ... from the inbox.

A route points at an *action destination* of the same workspace (the place that already stores the
address or key encrypted, checks it against the egress guard and knows how to talk to each kind),
and says which categories and from which severity go there. Delivery runs on a small bounded pool,
never in the request or in the thread that emitted the event.
"""

from __future__ import annotations

import logging
import threading
import time
import uuid
from collections import defaultdict, deque
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select

from pycaret_server import mailer
from pycaret_server.actions import destinations, senders, templating
from pycaret_server.actions.errors import ActionError
from pycaret_server.activity import catalog
from pycaret_server.activity.models import ActivityEvent, InboxRoute
from pycaret_server.db import ActionDestination, get_session

_log = logging.getLogger(__name__)

#: Messages one route may send per minute; the rest are dropped (and counted as ``skipped``).
RATE_PER_MINUTE = 30
_SEV_RANK = {"info": 0, "warning": 1, "error": 2}

_pool: ThreadPoolExecutor | None = None
_pool_lock = threading.Lock()
_recent: dict[str, deque[float]] = defaultdict(deque)
_recent_lock = threading.Lock()


def _executor() -> ThreadPoolExecutor:
    global _pool
    with _pool_lock:
        if _pool is None:
            _pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="inbox-route")
        return _pool


def _allowed(route_id: str) -> bool:
    now = time.monotonic()
    with _recent_lock:
        q = _recent[route_id]
        while q and now - q[0] > 60:
            q.popleft()
        if len(q) >= RATE_PER_MINUTE:
            return False
        q.append(now)
        return True


def dispatch_async(event_id: str) -> None:
    """Queue the delivery of one event to the workspace's routes (a no-op when there are none)."""
    _executor().submit(_safe_dispatch, event_id)


def _safe_dispatch(event_id: str) -> None:
    try:
        dispatch(event_id)
    except Exception:  # noqa: BLE001
        _log.exception("inbox routes failed for event %s", event_id)


def message(event: ActivityEvent, *, kind: str) -> tuple[str, str]:
    """``(text, subject)`` of an event for a chat message; values are cleaned for ``kind``."""
    what = templating.clean(event.summary or event.verb)
    entity = templating.clean(event.entity_name or "")
    text = f"[{event.severity}] {what}" + (f" ({entity})" if entity and entity not in what else "")
    base = mailer.web_base_url()
    if base and event.link:
        text += f"\n{base}{event.link}"
    if kind == "slack":
        text = templating.escape_slack(text)
    return text[: templating.MESSAGE_CHARS], what[:200]


def _data(event: ActivityEvent) -> dict[str, Any]:
    base = mailer.web_base_url()
    return {
        "event": event.verb,
        "severity": event.severity,
        "category": event.category,
        "workspace_id": event.workspace_id,
        "entity_kind": event.entity_kind,
        "entity_id": event.entity_id,
        "entity_name": event.entity_name,
        "summary": event.summary,
        "link": f"{base}{event.link}" if base and event.link else None,
    }


def matches(route: InboxRoute, event: ActivityEvent) -> bool:
    if not route.enabled:
        return False
    if _SEV_RANK.get(event.severity, 0) < _SEV_RANK.get(route.min_severity, 1):
        return False
    cats = route.categories or []
    return not cats or event.category in cats


def deliver(route: InboxRoute, dest: ActionDestination, event: ActivityEvent, *, attempts: int = 2) -> tuple[str, str | None]:
    """Send one event through one route; returns ``(status, error_code)`` and does not touch the row."""
    if not dest.enabled:
        return "skipped", None
    try:
        resolved = destinations.resolve(dest)
        text, subject = message(event, kind=dest.kind)
        senders.send(
            resolved,
            event=f"activity.{event.verb}",
            delivery_id=str(uuid.uuid4()),
            fired_at=datetime.now(UTC).isoformat(),
            data=senders.cap_data(_data(event)),
            text=text,
            subject=subject,
            attempts=attempts,
        )
        return "sent", None
    except ActionError as exc:
        return "failed", exc.code
    except Exception:  # noqa: BLE001
        _log.exception("route %s failed", route.id)
        return "failed", None


def dispatch(event_id: str) -> int:
    """Deliver one event to every matching route of its workspace. Returns how many were sent."""
    sent = 0
    with get_session() as db:
        event = db.get(ActivityEvent, event_id)
        if event is None:
            return 0
        for route in db.scalars(
            select(InboxRoute).where(InboxRoute.workspace_id == event.workspace_id, InboxRoute.enabled.is_(True))
        ):
            if not matches(route, event):
                continue
            dest = db.get(ActionDestination, route.destination_id)
            if dest is None or dest.workspace_id != event.workspace_id:
                continue
            if not _allowed(route.id):
                route.last_status = "skipped"
                route.last_error = None
                continue
            status, code = deliver(route, dest, event)
            route.last_status = status
            route.last_error = code
            route.last_sent_at = datetime.now(UTC)
            if status == "sent":
                route.sent_count = (route.sent_count or 0) + 1
                sent += 1
        db.commit()
    return sent


def sample_event(workspace_id: str) -> ActivityEvent:
    """An unsaved event flagged as a test: what "send a test message" delivers."""
    return ActivityEvent(
        id=str(uuid.uuid4()),
        workspace_id=workspace_id,
        verb="test.message",
        category="system",
        severity="info",
        summary="Test message from the inbox. If you can read this, the route works.",
        entity_kind="workspace",
        entity_id=workspace_id,
        entity_name=None,
        link=f"/workspaces/{workspace_id}",
    )


def categories_ok(values: Any) -> list[str]:
    if not isinstance(values, list):
        return []
    return [c for c in dict.fromkeys(values) if c in catalog.CATEGORIES]
