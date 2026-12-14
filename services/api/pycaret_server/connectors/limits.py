"""Evaluation caps of the connectors (connections per workspace, rows per import).

Both come from the workspace's plan limits (``max_connections``,
``max_connector_import_rows``). They are present on evaluation accounts and absent (unlimited)
on a licensed install; the Usage page shows the connection count next to its cap.
"""

from __future__ import annotations

from typing import Any

from fastapi import status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from pycaret_server.billing import plans
from pycaret_server.errors import ApiError


def _cap(db: Session, workspace_id: str, attr: str) -> int | None:
    _plan, limits = plans._workspace_limits(db, workspace_id)  # noqa: SLF001
    return getattr(limits, attr, None) if limits is not None else None


def connection_count(db: Session, workspace_id: str) -> int:
    from pycaret_server.db import Connection

    return int(
        db.scalar(
            select(func.count()).select_from(Connection).where(Connection.workspace_id == workspace_id)
        )
        or 0
    )


def check_connection_quota(db: Session, workspace_id: str) -> None:
    """402 when the workspace already keeps as many connections as the evaluation allows."""
    cap = _cap(db, workspace_id, "max_connections")
    if cap is None:
        return
    used = connection_count(db, workspace_id)
    if used >= cap:
        raise ApiError(
            status.HTTP_402_PAYMENT_REQUIRED,
            "connection_limit",
            f"This workspace already has {used} of the {cap} connections the evaluation allows. "
            "Delete one you no longer use.",
            used=used,
            cap=cap,
        )


def stamp_row_cap(db: Session, workspace_id: str, config: dict[str, Any]) -> dict[str, Any]:
    """``config`` with the server-only ``_row_cap`` set from the plan (nothing when unlimited)."""
    config.pop("_row_cap", None)
    cap = _cap(db, workspace_id, "max_connector_import_rows")
    if cap:
        config["_row_cap"] = int(cap)
    return config
