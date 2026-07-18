"""Deterministic recommendation engine route (Sub-project C).

Additive — reads the *existing* dataset profile (``data_sources.py``'s
``dataset_profile`` route function, called directly rather than
duplicated) and feeds it into the engine's pure rule-based
``pycaret.steps.recommender.recommend_steps``. Nothing here touches
``data_sources.py``'s own behavior; this file only imports from it.

See ``docs/superpowers/specs/2026-07-18-recommendation-engine-design.md``
for the full rule table and API contract.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends
from pycaret.steps.recommender import recommend_steps
from sqlalchemy.orm import Session

from pycaret_server.api import data_sources
from pycaret_server.api.schemas import RecommendationResponse
from pycaret_server.auth import CurrentUser
from pycaret_server.db import get_db

router = APIRouter(tags=["recommendations"])


@router.get(
    "/data-sources/{data_source_id}/recommendations",
    response_model=RecommendationResponse,
)
def get_recommendations(
    data_source_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    sample_rows: int = 10,
) -> RecommendationResponse:
    """Recommend Pipeline Studio steps for a dataset, with reasoning.

    Delegates entirely to ``data_sources.dataset_profile`` for the
    profile (same auth check, same CSV/driver reading, same cache — it
    is a plain Python function despite the ``@router.get`` decorator,
    so calling it in-process is safe and avoids duplicating any of its
    I/O logic) and to the engine's deterministic
    ``recommend_steps(profile)`` for the rule evaluation.
    """
    profile = data_sources.dataset_profile(data_source_id, user, db, sample_rows=sample_rows)
    recommendations = recommend_steps(profile)
    return RecommendationResponse(data_source_id=data_source_id, recommendations=recommendations)
