"""Per-person inbox settings: which categories reach the bell and the email, and how often to email."""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server.activity import catalog
from pycaret_server.activity.models import InboxPreference


def _row(db: Session, user_id: str) -> InboxPreference | None:
    return db.scalar(select(InboxPreference).where(InboxPreference.user_id == user_id))


def get(db: Session, user_id: str) -> dict[str, Any]:
    """``{"digest": ..., "channels": {category: {"in_app", "email"}}}`` with defaults filled in."""
    row = _row(db, user_id)
    stored = (row.channels if row is not None else None) or {}
    channels: dict[str, dict[str, bool]] = {}
    for cat, default in catalog.DEFAULT_CHANNELS.items():
        mine = stored.get(cat) if isinstance(stored.get(cat), dict) else {}
        channels[cat] = {
            "in_app": bool(mine.get("in_app", default["in_app"])),
            "email": bool(mine.get("email", default["email"])),
        }
    return {"digest": row.digest if row is not None else "off", "channels": channels}


def put(db: Session, user_id: str, *, digest: str | None, channels: dict[str, Any] | None) -> dict[str, Any]:
    """Merge the given switches into the stored ones and commit. Unknown keys are ignored (the route validates)."""
    row = _row(db, user_id)
    if row is None:
        row = InboxPreference(user_id=user_id, digest="off", channels={})
        db.add(row)
    if digest is not None and digest in catalog.DIGESTS:
        row.digest = digest
    if channels:
        merged = {k: dict(v) for k, v in (row.channels or {}).items() if isinstance(v, dict)}
        for cat, sw in channels.items():
            if cat not in catalog.DEFAULT_CHANNELS or not isinstance(sw, dict):
                continue
            cur = merged.setdefault(cat, {})
            for ch in ("in_app", "email"):
                if ch in sw and sw[ch] is not None:
                    cur[ch] = bool(sw[ch])
        row.channels = merged
    db.commit()
    return get(db, user_id)
