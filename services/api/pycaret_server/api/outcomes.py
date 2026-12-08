"""Real outcomes by business id, and how each scored list really did.

  POST /deployments/{deployment_id}/outcomes   send what happened to each id (workspace writer)
  GET  /deployments/{deployment_id}/outcomes   per list: real accuracy, acted vs not vs control (viewer)

Batch files (``id_column``) and scheduled lists (``id_columns``) keep the ids
they scored; an outcome sent later for the same id is matched to the first
scoring before it, within ``window_days``. Outcomes for ids never scored are
kept too (a later list may score them) and reported as ``unknown_ids``.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Request, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from pycaret_server import action_monitor as am
from pycaret_server.api.project_access import require_workspace_writer
from pycaret_server.api.workspaces import _require_access
from pycaret_server.auth import CurrentUser
from pycaret_server.db import get_db
from pycaret_server.errors import ApiError
from pycaret_server.ratelimit import enforce_limit

router = APIRouter(tags=["deployments"])


class OutcomeIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str | int = Field(description="The business id (customer id, order id) as in your list.")
    value: str | int | float | bool = Field(
        description="What happened: the real class (`yes`, `1`, `churned`) or number."
    )
    observed_at: datetime | None = Field(
        None, description="When it happened (ISO 8601). Default: now."
    )


class OutcomesIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    outcomes: list[OutcomeIn] = Field(
        description=f"At most {am.OUTCOMES_MAX_PER_CALL:,} per call.",
    )


def _deployment(db: Session, deployment_id: str):
    from pycaret_server.api.deployments import _get_internal_deployment

    return _get_internal_deployment(db, deployment_id)


@router.post(
    "/deployments/{deployment_id}/outcomes",
    summary="Send real outcomes by business id",
)
def post_outcomes(
    deployment_id: str,
    body: OutcomesIn,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Store what really happened to each id, to measure how the lists did.

    Returns ``accepted``, ``matched`` (ids some batch or scheduled list scored)
    and up to 20 ``unknown_ids``. Workspace writers only.
    """
    d = _deployment(db, deployment_id)
    require_workspace_writer(user, db, d.workspace_id)
    enforce_limit(request, "deployment-outcomes", user.id, 60, 60)
    if not body.outcomes:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "outcomes_required",
            "send a non-empty 'outcomes' list of {id, value, observed_at?}",
        )
    if len(body.outcomes) > am.OUTCOMES_MAX_PER_CALL:
        raise ApiError(
            status.HTTP_413_CONTENT_TOO_LARGE,
            "too_many_outcomes",
            f"at most {am.OUTCOMES_MAX_PER_CALL} outcomes per call",
            max=am.OUTCOMES_MAX_PER_CALL,
        )
    now = datetime.now(UTC)
    items: list[tuple[str, Any, datetime]] = []
    for i, o in enumerate(body.outcomes):
        bid = str(o.id).strip()
        value = o.value
        bad_value = isinstance(value, float) and value != value
        if not bid or len(bid) > am.ID_MAX or bad_value or str(value).strip() == "":
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "outcome_invalid",
                f"outcome {i} needs a non-empty id (at most 200 characters) and a value",
                index=i,
            )
        when = o.observed_at or now
        if when.tzinfo is None:
            when = when.replace(tzinfo=UTC)
        if when > now + timedelta(days=1):
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "outcome_in_the_future",
                f"outcome {i} is dated in the future",
                index=i,
            )
        items.append((bid, value, when))
    return am.ingest(db, d, items, getattr(user, "id", None))


@router.get(
    "/deployments/{deployment_id}/outcomes",
    summary="How each scored list really did",
)
def get_outcomes(
    deployment_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    window_days: Annotated[int, Query(ge=1, le=730)] = am.DEFAULT_WINDOW_DAYS,
) -> dict[str, Any]:
    """The latest lists with ``scored`` ids, how many have an outcome and how they did.

    ``accuracy`` (classes) or ``mae`` (numbers) compare the prediction with the
    outcome. When the list had a decision, ``groups`` splits it into ``acted``
    (the rule said yes), ``not_acted`` (no) and ``control`` (yes, held out on
    purpose), each with the ``rate`` of the positive class among its outcomes:
    the gap between ``acted`` and ``control`` is the effect of acting.
    """
    d = _deployment(db, deployment_id)
    _require_access(user, db, d.workspace_id)
    return am.list_results(db, d, window_days)
