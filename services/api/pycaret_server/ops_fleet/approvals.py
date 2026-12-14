"""Pending fleet batches in the unified approvals inbox (``activity.approvals`` reads this module)."""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server.activity.approvals import PER_KIND_LIMIT, _act, _item, _person
from pycaret_server.ops_fleet import actions as A
from pycaret_server.ops_fleet.models import FleetAction


def inbox_approvals(db: Session, user: Any, workspace_id: str) -> list[dict[str, Any]]:
    rows = db.scalars(
        select(FleetAction)
        .where(FleetAction.workspace_id == workspace_id, FleetAction.state == "pending_approval")
        .order_by(FleetAction.created_at.desc())
        .limit(PER_KIND_LIMIT)
    ).all()
    out = []
    for r in rows:
        n = len(r.targets or [])
        labels = ", ".join(str(t.get("label")) for t in (r.targets or [])[:3])
        out.append(
            _item(
                "fleet_action",
                r.id,
                title=f"Fleet {r.action} on {n} target{'s' if n != 1 else ''}: {labels}{'...' if n > 3 else ''}",
                detail=r.reason,
                severity="warning" if r.action in ("rollback", "pause") else "info",
                requested_by=_person(db, r.requested_by),
                requested_at=r.created_at,
                entity_kind="fleet_action",
                entity_id=r.id,
                link=f"/deployments?tab=fleet&action={r.id}",
                can_decide=A.can_decide(db, user, r),
                mine=r.requested_by == user.id,
                actions=[
                    _act("approve", f"/fleet/actions/{r.id}/approve"),
                    _act("reject", f"/fleet/actions/{r.id}/reject", needs_reason=True),
                ],
            )
        )
    return out
