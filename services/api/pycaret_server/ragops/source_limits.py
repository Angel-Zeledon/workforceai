"""Volume caps of the RAG document sources (``max_rag_sources``, ``max_rag_source_items``).

Present on evaluation accounts, absent (unlimited) on a licensed install; the server settings
still bound a sync either way.
"""

from __future__ import annotations

from fastapi import status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from pycaret_server.billing import plans
from pycaret_server.config import get_settings
from pycaret_server.errors import ApiError
from pycaret_server.ragops.sources_models import RagSource


def _cap(db: Session, workspace_id: str, attr: str) -> int | None:
    _plan, limits = plans._workspace_limits(db, workspace_id)  # noqa: SLF001
    return getattr(limits, attr, None) if limits is not None else None


def source_count(db: Session, workspace_id: str) -> int:
    return int(db.scalar(select(func.count()).select_from(RagSource).where(RagSource.workspace_id == workspace_id)) or 0)


def check_source_quota(db: Session, workspace_id: str) -> None:
    cap = _cap(db, workspace_id, "max_rag_sources")
    if cap is None:
        return
    used = source_count(db, workspace_id)
    if used >= cap:
        raise ApiError(
            status.HTTP_402_PAYMENT_REQUIRED,
            "ragops_source_limit_reached",
            f"This workspace already has {used} of the {cap} document sources the evaluation allows. "
            "Delete one you no longer sync.",
            used=used,
            max=cap,
        )


def items_per_sync(db: Session, workspace_id: str) -> int:
    """Documents (objects, pages, records) one sync may read: the stricter of the plan and the server."""
    server = get_settings().rag_source_max_items
    cap = _cap(db, workspace_id, "max_rag_source_items")
    return server if cap is None else min(server, cap)
