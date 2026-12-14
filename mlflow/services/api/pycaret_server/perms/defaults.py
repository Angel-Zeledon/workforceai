"""Workspace default visibility for new items.

When a workspace's default is ``restricted``, every new dashboard, saved query, pivot, semantic model,
agent, workflow, notebook or dataset starts restricted to its creator (and workspace admins). The
access row is written in the same flush as the item, so there is no moment when it is visible.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import event, insert, select

from pycaret_server.perms import kinds
from pycaret_server.perms.models import PermSettings, ResourceAcl

_registered = False


def _listener(kind: str, owner_attr: str | None):
    def after_insert(_mapper: Any, connection: Any, target: Any) -> None:
        ws = getattr(target, "workspace_id", None)
        if not ws:
            return
        row = connection.execute(
            select(PermSettings.default_visibility).where(PermSettings.workspace_id == ws)
        ).first()
        if row is None or row[0] != "restricted":
            return
        now = datetime.now(UTC)
        connection.execute(
            insert(ResourceAcl).values(
                id=str(uuid.uuid4()),
                created_at=now,
                updated_at=now,
                workspace_id=ws,
                kind=kind,
                resource_id=target.id,
                visibility="restricted",
                owner_id=getattr(target, owner_attr, None) if owner_attr else None,
            )
        )

    return after_insert


def register() -> None:
    """Attach the listeners once (idempotent; a kind whose package is absent is skipped)."""
    global _registered
    if _registered:
        return
    for spec in kinds.KINDS.values():
        cls = spec.cls()
        if cls is not None:
            event.listen(cls, "after_insert", _listener(spec.kind, spec.owner_attr))
    _registered = True
