"""Volume caps of the SQL editor (``max_saved_queries``, ``max_query_rows``).

Both come from the workspace's limits: present on evaluation accounts, absent (unlimited)
on a licensed install.
"""

from __future__ import annotations

from fastapi import status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from pycaret_server.billing import plans
from pycaret_server.db import SavedQuery
from pycaret_server.errors import ApiError

DEFAULT_ROWS = 1000


def _cap(db: Session, workspace_id: str, attr: str) -> int | None:
    _plan, limits = plans._workspace_limits(db, workspace_id)  # noqa: SLF001
    return getattr(limits, attr, None) if limits is not None else None


def saved_query_count(db: Session, workspace_id: str) -> int:
    return int(
        db.scalar(
            select(func.count()).select_from(SavedQuery).where(SavedQuery.workspace_id == workspace_id)
        )
        or 0
    )


def check_saved_query_quota(db: Session, workspace_id: str) -> None:
    """402 when the workspace already keeps as many saved queries as it may."""
    cap = _cap(db, workspace_id, "max_saved_queries")
    if cap is None:
        return
    used = saved_query_count(db, workspace_id)
    if used >= cap:
        raise ApiError(
            status.HTTP_402_PAYMENT_REQUIRED,
            "saved_query_limit",
            f"This workspace already keeps {used} of the {cap} saved queries the evaluation allows. "
            "Delete one you no longer use.",
            used=used,
            max=cap,
        )


def row_limit(db: Session, workspace_id: str, requested: int | None) -> int:
    """Rows one run may return: the request (default 1,000) under the account and server caps."""
    from pycaret_server.datasources import sql_guard

    n = int(requested) if requested else DEFAULT_ROWS
    cap = _cap(db, workspace_id, "max_query_rows")
    if cap is not None:
        n = min(n, int(cap))
    return max(1, min(n, sql_guard.max_rows()))
