"""Superuser-only status page incidents.

  GET  /admin/status/incidents                list every incident (newest first)
  POST /admin/status/incidents                open an incident (title + first message, en and es)
  POST /admin/status/incidents/{id}/updates   add a message; status ``resolved`` closes it

Plain text written by a person; nothing here is generated. Incidents are a public
record, so there is no delete.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server import status_page
from pycaret_server.auth import CurrentUser
from pycaret_server.db import StatusIncident, StatusIncidentUpdate, User, get_db
from pycaret_server.errors import ApiError

router = APIRouter(prefix="/admin/status", tags=["admin"])

IncidentStatus = Literal["investigating", "identified", "monitoring", "resolved"]
Text160 = Annotated[str, Field(min_length=1, max_length=160)]
Text1000 = Annotated[str, Field(min_length=1, max_length=1000)]


def _strip(v: str) -> str:
    v = v.strip()
    if not v:
        raise ValueError("must not be blank")
    return v


class IncidentCreate(BaseModel):
    title_en: Text160
    title_es: Text160
    message_en: Text1000
    message_es: Text1000
    impact: Literal["minor", "major"] = "minor"
    status: IncidentStatus = "investigating"
    components: list[Literal["web", "api", "predictions", "training", "email"]] = Field(
        default_factory=list
    )

    _strip = field_validator("title_en", "title_es", "message_en", "message_es")(_strip)


class IncidentUpdateCreate(BaseModel):
    status: IncidentStatus
    message_en: Text1000
    message_es: Text1000

    _strip = field_validator("message_en", "message_es")(_strip)


def _require_superuser(user: User) -> None:
    if not user.is_superuser:
        raise ApiError(
            status.HTTP_403_FORBIDDEN,
            "this_endpoint_requires_a_platform_superuser",
            "this endpoint requires a platform superuser",
        )


def _add_update(inc: StatusIncident, st: str, en: str, es: str) -> None:
    now = datetime.now(UTC)
    inc.updates.append(StatusIncidentUpdate(status=st, message_en=en, message_es=es, created_at=now))
    inc.status = st
    inc.updated_at = now
    inc.resolved_at = now if st == "resolved" else None


@router.get("/incidents", summary="List status incidents")
def list_incidents(user: CurrentUser, db: Annotated[Session, Depends(get_db)]) -> dict:
    """Every incident with its timeline, newest first. Superuser only."""
    _require_superuser(user)
    rows = db.scalars(select(StatusIncident).order_by(StatusIncident.created_at.desc()).limit(200))
    return {"items": [status_page._incident_doc(i) for i in rows]}  # noqa: SLF001


@router.post(
    "/incidents", status_code=status.HTTP_201_CREATED, summary="Open a status incident"
)
def create_incident(
    payload: IncidentCreate, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> dict:
    """Publish a new incident on the public status page (title and message in en and es)."""
    _require_superuser(user)
    inc = StatusIncident(
        title_en=payload.title_en,
        title_es=payload.title_es,
        impact=payload.impact,
        components=list(payload.components),
        created_by_id=user.id,
        status=payload.status,
        created_at=datetime.now(UTC),
    )
    db.add(inc)
    _add_update(inc, payload.status, payload.message_en, payload.message_es)
    db.commit()
    db.refresh(inc)
    status_page.reset()
    return status_page._incident_doc(inc)  # noqa: SLF001


@router.post("/incidents/{incident_id}/updates", summary="Update or resolve a status incident")
def update_incident(
    incident_id: str,
    payload: IncidentUpdateCreate,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    """Add a timeline message and set the status; ``resolved`` closes the incident."""
    _require_superuser(user)
    inc = db.get(StatusIncident, incident_id)
    if inc is None:
        raise ApiError(
            status.HTTP_404_NOT_FOUND, "status_incident_not_found", "incident not found"
        )
    if inc.status == "resolved":
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "status_incident_already_resolved",
            "this incident is already resolved",
        )
    _add_update(inc, payload.status, payload.message_en, payload.message_es)
    db.commit()
    db.refresh(inc)
    status_page.reset()
    return status_page._incident_doc(inc)  # noqa: SLF001
