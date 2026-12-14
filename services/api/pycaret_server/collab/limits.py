"""Evaluation caps of live co-editing (``PlanLimits``); absent everywhere else (= unlimited)."""

from __future__ import annotations

from fastapi import status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from pycaret_server.collab.models import CollabComment, CollabDoc
from pycaret_server.config import get_settings
from pycaret_server.errors import ApiError


def cap(db: Session, workspace_id: str, key: str) -> int | None:
    from pycaret_server.billing import plans

    _plan, limits = plans._workspace_limits(db, workspace_id)  # noqa: SLF001
    return getattr(limits, key, None) if limits else None


def usage_counts(db: Session, workspace_id: str) -> dict[str, int]:
    docs = db.scalar(select(func.count()).select_from(CollabDoc).where(CollabDoc.workspace_id == workspace_id))
    comments = db.scalar(
        select(func.count()).select_from(CollabComment).where(CollabComment.workspace_id == workspace_id)
    )
    return {"collab_docs": int(docs or 0), "collab_comments": int(comments or 0)}


def max_editors(db: Session, workspace_id: str) -> int:
    """Most editors in one live notebook: the install's room size, lowered by the evaluation cap."""
    room = get_settings().collab_max_peers_per_room
    plan = cap(db, workspace_id, "max_collab_editors")
    return min(room, plan) if plan is not None else room


def max_doc_bytes(db: Session, workspace_id: str) -> int:
    install = get_settings().collab_max_doc_bytes
    plan = cap(db, workspace_id, "max_collab_doc_bytes")
    return min(install, plan) if plan is not None else install


def check_new_doc(db: Session, workspace_id: str) -> None:
    limit = cap(db, workspace_id, "max_collab_docs")
    if limit is None:
        return
    used = usage_counts(db, workspace_id)["collab_docs"]
    if used >= limit:
        raise ApiError(
            status.HTTP_402_PAYMENT_REQUIRED,
            "collab_docs_limit",
            f"This workspace already has {used} of the {limit} live notebook documents that the evaluation allows. "
            "Close one to open another.",
            used=used,
            cap=limit,
        )


def check_new_comment(db: Session, workspace_id: str) -> None:
    limit = cap(db, workspace_id, "max_collab_comments")
    if limit is None:
        return
    used = usage_counts(db, workspace_id)["collab_comments"]
    if used >= limit:
        raise ApiError(
            status.HTTP_402_PAYMENT_REQUIRED,
            "collab_comments_limit",
            f"This workspace already has {used} of the {limit} cell comments that the evaluation allows. "
            "Delete one to add another.",
            used=used,
            cap=limit,
        )
