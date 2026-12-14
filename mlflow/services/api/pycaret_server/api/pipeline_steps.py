"""Read-only introspection of the engine's Pipeline Studio step catalog."""

from __future__ import annotations

from fastapi import APIRouter
from pycaret.api.describe import list_steps

router = APIRouter(prefix="/pipeline-steps", tags=["pipeline-steps"])


@router.get("/catalog")
def get_step_catalog() -> list[dict]:
    return [card.to_dict() for card in list_steps()]
