"""Email for the inbox: one message per event (instant) or one per day (daily digest).

Both go through :func:`pycaret_server.notifications.send_inbox_email`, so SMTP, the public base URL
and the address rules are the ones every other notification already uses.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server import notifications
from pycaret_server.activity import catalog
from pycaret_server.activity.models import ActivityEvent, InboxItem, InboxPreference
from pycaret_server.db import User, get_session

_log = logging.getLogger(__name__)


def _line(event: ActivityEvent) -> str:
    what = event.summary or event.verb
    who = event.entity_name or ""
    return f"{what}" + (f" ({who})" if who and who not in what else "")


def send_one(user: User, event: ActivityEvent, category: str) -> bool:
    """The instant email of one event."""
    subject = _line(event)[:120]
    lines = [_line(event)]
    if event.severity != "info":
        lines.append(f"Severity: {event.severity}.")
    return notifications.send_inbox_email(user, subject, lines, event.link or "/")


def run_daily(db: Session | None = None, *, now: datetime | None = None) -> int:
    """Send the daily digests that are due. Returns how many emails were queued."""
    own = db is None
    db = db or get_session()
    now = now or datetime.now(UTC)
    sent = 0
    try:
        due = timedelta(hours=catalog.DIGEST_MIN_HOURS)
        for pref in db.scalars(select(InboxPreference).where(InboxPreference.digest == "daily")):
            last = pref.last_digest_at
            if last is not None and last.tzinfo is None:
                last = last.replace(tzinfo=UTC)
            if last is not None and now - last < due:
                continue
            user = db.get(User, pref.user_id)
            if user is None:
                continue
            rows = db.execute(
                select(InboxItem, ActivityEvent)
                .join(ActivityEvent, ActivityEvent.id == InboxItem.event_id)
                .where(InboxItem.user_id == user.id, InboxItem.email_pending.is_(True))
                .order_by(InboxItem.created_at.desc())
                .limit(catalog.DIGEST_MAX_ITEMS + 1)
            ).all()
            if not rows:
                continue
            more = len(rows) > catalog.DIGEST_MAX_ITEMS
            rows = rows[: catalog.DIGEST_MAX_ITEMS]
            lines = [f"[{it.category}] {_line(ev)}" for it, ev in rows]
            if more:
                lines.append("... and more in your inbox.")
            ok = notifications.send_inbox_email(user, f"Your daily summary: {len(rows)} item(s)", lines, "/")
            for it, _ev in rows:
                it.email_pending = False
                if ok:
                    it.emailed_at = now
            pref.last_digest_at = now
            db.commit()
            sent += 1 if ok else 0
    except Exception:  # noqa: BLE001 - the next tick retries
        _log.exception("inbox digests failed")
        db.rollback()
    finally:
        if own:
            db.close()
    return sent
