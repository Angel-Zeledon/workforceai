"""Evaluation caps of the catalog (glossary terms, advisory LLM suggestions per day)."""

from __future__ import annotations

from datetime import UTC, datetime

from fastapi import status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from pycaret_server.catalog.models import GlossaryTerm
from pycaret_server.errors import ApiError

LLM_CONSULTATION = "catalog_sensitivity"


def cap(db: Session, workspace_id: str, name: str) -> int | None:
    from pycaret_server.billing import plans

    _plan, lim = plans._workspace_limits(db, workspace_id)  # noqa: SLF001
    return getattr(lim, name, None) if lim is not None else None


def term_count(db: Session, workspace_id: str) -> int:
    return int(
        db.scalar(select(func.count()).select_from(GlossaryTerm).where(GlossaryTerm.workspace_id == workspace_id))
        or 0
    )


def llm_today(db: Session, workspace_id: str) -> int:
    """LLM suggestions asked since 00:00 UTC (the consultation rows are the counter)."""
    from pycaret_server.db import LLMConsultation

    now = datetime.now(UTC)
    start = datetime(now.year, now.month, now.day, tzinfo=UTC)
    return int(
        db.scalar(
            select(func.count())
            .select_from(LLMConsultation)
            .where(
                LLMConsultation.workspace_id == workspace_id,
                LLMConsultation.type == LLM_CONSULTATION,
                LLMConsultation.created_at >= start,
            )
        )
        or 0
    )


def check_term_quota(db: Session, workspace_id: str) -> None:
    limit = cap(db, workspace_id, "max_glossary_terms")
    if limit is None:
        return
    used = term_count(db, workspace_id)
    if used >= limit:
        raise ApiError(
            status.HTTP_402_PAYMENT_REQUIRED,
            "catalog_term_limit_reached",
            f"This workspace already has {used} of the {limit} glossary terms the evaluation allows.",
            used=used,
            limit=limit,
        )


def check_llm_quota(db: Session, workspace_id: str) -> None:
    limit = cap(db, workspace_id, "max_catalog_llm_per_day")
    if limit is None:
        return
    used = llm_today(db, workspace_id)
    if used >= limit:
        raise ApiError(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "catalog_llm_per_day_reached",
            f"This workspace asked for {used} of the {limit} catalog suggestions the evaluation allows per day.",
            used=used,
            limit=limit,
        )


def usage(db: Session, workspace_id: str) -> dict[str, int | None]:
    return {
        "terms": term_count(db, workspace_id),
        "terms_max": cap(db, workspace_id, "max_glossary_terms"),
        "llm_today": llm_today(db, workspace_id),
        "llm_per_day_max": cap(db, workspace_id, "max_catalog_llm_per_day"),
    }
