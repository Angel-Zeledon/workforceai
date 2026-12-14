"""Workspace cap of cached gateway answers (``max_gateway_cache_entries``)."""

from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from pycaret_server.billing import plans
from pycaret_server.llm_endpoints.optimizer_models import LlmCacheEntry


def cache_cap(db: Session, workspace_id: str) -> int | None:
    _plan, limits = plans._workspace_limits(db, workspace_id)  # noqa: SLF001
    return getattr(limits, "max_gateway_cache_entries", None) if limits is not None else None


def cache_entry_count(db: Session, workspace_id: str) -> int:
    return int(db.scalar(select(func.count()).select_from(LlmCacheEntry).where(LlmCacheEntry.workspace_id == workspace_id)) or 0)
