"""Guided first run per persona.

  GET    /workspaces/{ws}/onboarding/{persona}              steps (done from real state), next step, tours seen
  PATCH  /workspaces/{ws}/onboarding/{persona}              dismiss the card, skip / unskip steps, mark tours
  POST   /workspaces/{ws}/onboarding/{persona}/sample-pack  load the persona's small sample pack (idempotent)

Reading and the person's own choices are open to every member; the sample pack adds data
and needs a writer. Nothing here changes or deletes anything the person already has.
"""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from pycaret_server.api.project_access import require_workspace_writer
from pycaret_server.api.workspaces import _require_access
from pycaret_server.auth import CurrentUser
from pycaret_server.db import Workspace, get_db
from pycaret_server.errors import ApiError
from pycaret_server.onboarding import packs, service

router = APIRouter(tags=["onboarding"])


class StatePatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    dismissed: bool | None = None
    skip: list[str] = Field(default_factory=list, max_length=20)
    unskip: list[str] = Field(default_factory=list, max_length=20)
    tours: dict[str, Literal["done", "dismissed"]] = Field(default_factory=dict, max_length=20)


class PackRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    #: Language of the sample's descriptive text (names stay the same).
    language: Literal["en", "es"] = "en"


def _workspace(db: Session, user: object, workspace_id: str) -> None:
    if db.get(Workspace, workspace_id) is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "workspace_not_found", "workspace not found")
    _require_access(user, db, workspace_id)


@router.get("/workspaces/{workspace_id}/onboarding/{persona}")
def get_persona_onboarding(
    workspace_id: str, persona: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> dict:
    """Which first steps are done (from the workspace's real data) and what to do next."""
    _workspace(db, user, workspace_id)
    return service.progress(db, user, workspace_id, persona)


@router.patch("/workspaces/{workspace_id}/onboarding/{persona}")
def patch_persona_onboarding(
    workspace_id: str,
    persona: str,
    body: StatePatch,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    """Store the person's own choices: card dismissed, steps skipped, tours seen."""
    _workspace(db, user, workspace_id)
    service.update_state(
        db,
        user.id,
        workspace_id,
        persona,
        dismissed=body.dismissed,
        skip=body.skip,
        unskip=body.unskip,
        tours=dict(body.tours),
    )
    return service.progress(db, user, workspace_id, persona)


@router.post("/workspaces/{workspace_id}/onboarding/{persona}/sample-pack", status_code=status.HTTP_201_CREATED)
def load_sample_pack(
    workspace_id: str,
    persona: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    body: PackRequest | None = None,
) -> dict:
    """Make the persona's sample pack. Safe to repeat: what exists is reused, never duplicated."""
    _workspace(db, user, workspace_id)
    service.check_persona(persona)
    require_workspace_writer(user, db, workspace_id)
    items = packs.build(db, user.id, workspace_id, persona, (body or PackRequest()).language)
    service.remember_pack(db, user.id, workspace_id, persona, items)
    return {"persona": persona, "items": items, "progress": service.progress(db, user, workspace_id, persona)}
