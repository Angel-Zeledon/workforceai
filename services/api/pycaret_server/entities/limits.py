"""Evaluation cap on links added by hand (``PlanLimits.max_manual_links``); automatic edges are not counted."""

from __future__ import annotations

from fastapi import status
from sqlalchemy import String, cast, func, select
from sqlalchemy.orm import Session

from pycaret_server.db import Lineage
from pycaret_server.errors import ApiError

#: How a hand-made link is marked in ``Lineage.metadata_json``.
MANUAL_MARK = '"manual": true'


def manual_link_count(db: Session, workspace_id: str) -> int:
    return int(
        db.scalar(
            select(func.count())
            .select_from(Lineage)
            .where(Lineage.workspace_id == workspace_id, cast(Lineage.metadata_json, String).contains(MANUAL_MARK))
        )
        or 0
    )


def cap(db: Session, workspace_id: str) -> int | None:
    from pycaret_server.billing import plans

    _plan, limits = plans._workspace_limits(db, workspace_id)  # noqa: SLF001
    return getattr(limits, "max_manual_links", None) if limits else None


def check_manual_link_create(db: Session, workspace_id: str) -> None:
    limit = cap(db, workspace_id)
    if limit is None:
        return
    used = manual_link_count(db, workspace_id)
    if used >= limit:
        raise ApiError(
            status.HTTP_402_PAYMENT_REQUIRED,
            "entity_link_limit",
            f"This workspace already has {used} of the {limit} links added by hand that the evaluation allows. "
            "Remove one to add another.",
            used=used,
            cap=limit,
        )
