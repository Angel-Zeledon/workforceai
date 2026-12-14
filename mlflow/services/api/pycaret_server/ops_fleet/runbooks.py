"""On-call runbooks: what to do when an alert fires, linked from the alert itself.

A runbook has a ``match``: ``slo_breach``, ``monitor:<metric>`` (for example
``monitor:feature_psi_max``), ``monitor:*`` or ``*``. It belongs to the workspace (every endpoint) or
to one deployment; the deployment's own runbooks come first. The links ride in the alert's webhook
payload (``runbooks``) and the fleet table shows the count, so the person paged one step from the
checklist.
"""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import urlparse

from fastapi import status
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from pycaret_server.db import Deployment
from pycaret_server.errors import ApiError
from pycaret_server.ops_fleet import limits
from pycaret_server.ops_fleet.models import FleetRunbook

MATCH_RE = re.compile(r"^(\*|slo_breach|monitor:\*|monitor:[a-z0-9_:.\-]{1,64})$", re.IGNORECASE)
MAX_STEPS = 30
MAX_STEP_CHARS = 400


def _invalid(field: str, message: str) -> ApiError:
    return ApiError(
        status.HTTP_422_UNPROCESSABLE_CONTENT,
        "runbook_invalid",
        f"the runbook is not valid: {message}",
        field=field,
    )


def clean(
    db: Session, workspace_id: str, body: dict[str, Any], *, partial: bool = False
) -> dict[str, Any]:
    out: dict[str, Any] = {}
    if "title" in body or not partial:
        title = str(body.get("title") or "").strip()
        if not 1 <= len(title) <= 160:
            raise _invalid("title", "title must have 1 to 160 characters")
        out["title"] = title
    if "match" in body or not partial:
        match = str(body.get("match") or "*").strip()
        if not MATCH_RE.match(match):
            raise _invalid("match", "match must be slo_breach, monitor:<metric>, monitor:* or *")
        out["match"] = match
    if "steps" in body or not partial:
        steps = body.get("steps") or []
        if (
            not isinstance(steps, list)
            or len(steps) > MAX_STEPS
            or not all(isinstance(x, str) and x.strip() for x in steps)
        ):
            raise _invalid("steps", f"steps must be a list of up to {MAX_STEPS} texts")
        out["steps"] = [x.strip()[:MAX_STEP_CHARS] for x in steps]
    if "url" in body:
        url = (body.get("url") or "").strip()
        if url:
            u = urlparse(url)
            if u.scheme not in ("http", "https") or not u.netloc or len(url) > 500:
                raise _invalid("url", "url must be an http or https link of up to 500 characters")
        out["url"] = url or None
    if "owner" in body:
        out["owner"] = (str(body.get("owner") or "").strip()[:160]) or None
    if "deployment_id" in body:
        dep_id = body.get("deployment_id")
        if dep_id:
            d = db.get(Deployment, str(dep_id))
            if d is None or d.workspace_id != workspace_id:
                raise ApiError(
                    status.HTTP_404_NOT_FOUND, "deployment_not_found", "deployment not found"
                )
        out["deployment_id"] = str(dep_id) if dep_id else None
    return out


def create(
    db: Session, workspace_id: str, user_id: str | None, body: dict[str, Any]
) -> FleetRunbook:
    limits.check_runbook_quota(db, workspace_id)
    row = FleetRunbook(
        workspace_id=workspace_id, created_by=user_id, **clean(db, workspace_id, body)
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def update(db: Session, row: FleetRunbook, body: dict[str, Any]) -> FleetRunbook:
    for k, v in clean(db, row.workspace_id, body, partial=True).items():
        setattr(row, k, v)
    db.commit()
    db.refresh(row)
    return row


def serialise(r: FleetRunbook) -> dict[str, Any]:
    return {
        "id": r.id,
        "workspace_id": r.workspace_id,
        "deployment_id": r.deployment_id,
        "match": r.match,
        "title": r.title,
        "steps": list(r.steps or []),
        "url": r.url,
        "owner": r.owner,
        "created_at": r.created_at.isoformat() if r.created_at else None,
    }


def _matches(rb_match: str, event: str) -> bool:
    rb = rb_match.lower()
    ev = event.lower()
    if rb in ("*", ev):
        return True
    return rb == "monitor:*" and ev.startswith("monitor:")


def for_event(
    db: Session, workspace_id: str, deployment_id: str | None, event: str
) -> list[FleetRunbook]:
    """Runbooks that apply to ``event`` on ``deployment_id``: the deployment's own first."""
    rows = db.scalars(
        select(FleetRunbook)
        .where(
            FleetRunbook.workspace_id == workspace_id,
            or_(FleetRunbook.deployment_id.is_(None), FleetRunbook.deployment_id == deployment_id),
        )
        .order_by(FleetRunbook.created_at.asc())
    ).all()
    hits = [r for r in rows if _matches(r.match, event)]
    hits.sort(key=lambda r: 0 if r.deployment_id else 1)
    return hits


def links_for(
    db: Session, workspace_id: str, deployment_id: str | None, event: str
) -> list[dict[str, Any]]:
    """The small shape that rides in alert payloads."""
    return [
        {
            "id": r.id,
            "title": r.title,
            "url": r.url,
            "owner": r.owner,
            "steps": list(r.steps or [])[:10],
        }
        for r in for_event(db, workspace_id, deployment_id, event)[:5]
    ]
