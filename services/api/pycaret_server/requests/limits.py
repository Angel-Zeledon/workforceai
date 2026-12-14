"""Volume caps of requests and materialisations (``max_open_requests``, ``max_materializations``,
``max_materialize_rows``).

All three come from the workspace's limits: present on evaluation accounts, absent
(unlimited) on a licensed install.
"""

from __future__ import annotations

from fastapi import status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from pycaret_server.billing import plans
from pycaret_server.errors import ApiError
from pycaret_server.requests.models import DataRequest, Materialization

OPEN_STATES = ("open", "accepted", "in_progress")


def _cap(db: Session, workspace_id: str, attr: str) -> int | None:
    _plan, limits = plans._workspace_limits(db, workspace_id)  # noqa: SLF001
    return getattr(limits, attr, None) if limits is not None else None


def open_request_count(db: Session, workspace_id: str) -> int:
    return int(
        db.scalar(
            select(func.count())
            .select_from(DataRequest)
            .where(DataRequest.workspace_id == workspace_id, DataRequest.status.in_(OPEN_STATES))
        )
        or 0
    )


def materialization_count(db: Session, workspace_id: str) -> int:
    return int(
        db.scalar(
            select(func.count())
            .select_from(Materialization)
            .where(Materialization.workspace_id == workspace_id)
        )
        or 0
    )


def check_open_request_quota(db: Session, workspace_id: str) -> None:
    """402 when the workspace already has as many open requests as it may."""
    cap = _cap(db, workspace_id, "max_open_requests")
    if cap is None:
        return
    used = open_request_count(db, workspace_id)
    if used >= cap:
        raise ApiError(
            status.HTTP_402_PAYMENT_REQUIRED,
            "request_limit_reached",
            f"This workspace already has {used} of the {cap} open requests the evaluation allows. "
            "Close or decline one you no longer need.",
            used=used,
            max=cap,
        )


def check_materialization_quota(db: Session, workspace_id: str) -> None:
    """402 when the workspace already keeps as many materialised datasets as it may."""
    cap = _cap(db, workspace_id, "max_materializations")
    if cap is None:
        return
    used = materialization_count(db, workspace_id)
    if used >= cap:
        raise ApiError(
            status.HTTP_402_PAYMENT_REQUIRED,
            "materialization_limit_reached",
            f"This workspace already keeps {used} of the {cap} materialised datasets the evaluation "
            "allows. Delete one you no longer use.",
            used=used,
            max=cap,
        )


def row_cap(db: Session, workspace_id: str, requested: int | None) -> int | None:
    """Rows one materialisation may write: the request under the account cap (``None`` = no cap)."""
    cap = _cap(db, workspace_id, "max_materialize_rows")
    if cap is None:
        return int(requested) if requested else None
    return min(int(requested), int(cap)) if requested else int(cap)
