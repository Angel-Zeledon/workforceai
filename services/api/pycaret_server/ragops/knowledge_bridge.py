"""Knowledge (Settings > Knowledge) feeds the workspace's default RAG pipeline, ``knowledge``.

Documents uploaded to the knowledge base are mirrored into a pipeline of the same workspace named
``knowledge`` (created on first use with the default policies), so everything the pipeline offers
(hybrid retrieval, reranking, metadata filters, evaluation, deployment on the gateway) works on the
documents people already uploaded. The knowledge base keeps answering its own questions as before;
mirroring never blocks or fails an upload.
"""

from __future__ import annotations

import logging
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server.config import get_settings
from pycaret_server.db import RagDocument
from pycaret_server.errors import ApiError
from pycaret_server.ragops import service
from pycaret_server.ragops.models import RagPipeline, RagPipelineDocument

_log = logging.getLogger(__name__)
DEFAULT_NAME = "knowledge"
DESCRIPTION = "The workspace knowledge base (Settings > Knowledge) as a RAG pipeline."


def default_pipeline(db: Session, workspace_id: str) -> RagPipeline | None:
    return db.scalar(select(RagPipeline).where(RagPipeline.workspace_id == workspace_id, RagPipeline.name == DEFAULT_NAME))


def ensure_default(db: Session, workspace_id: str, user_id: str | None) -> RagPipeline | None:
    if not get_settings().ragops_enabled:
        return None
    p = default_pipeline(db, workspace_id)
    if p is None:
        p = service.create_pipeline(db, workspace_id, user_id, DEFAULT_NAME, DESCRIPTION, None)
    return p


def backfill(db: Session, workspace_id: str, *, app: Any, user_id: str | None) -> dict[str, Any]:
    """Mirror every knowledge document the pipeline does not hold yet; returns counts."""
    p = ensure_default(db, workspace_id, user_id)
    if p is None:
        return {"pipeline": None, "added": 0}
    have = set(db.scalars(select(RagPipelineDocument.sha256).where(RagPipelineDocument.pipeline_id == p.id)))
    todo = [d.id for d in db.scalars(select(RagDocument).where(RagDocument.workspace_id == workspace_id)) if d.sha256 not in have]
    added = 0
    for did in todo:
        try:
            added += len(service.add_from_knowledge(db, p, user_id=user_id, app=app, document_ids=[did]))
        except ApiError as exc:
            _log.info("knowledge document not mirrored (%s)", exc.code)
            db.rollback()
    return {"pipeline": p.id, "added": added, "pending": len(todo) - added}


def mirror(db: Session, workspace_id: str, doc_id: str, *, app: Any, user_id: str | None) -> None:
    """Best effort: a failure is logged and never reaches the uploader."""
    try:
        p = ensure_default(db, workspace_id, user_id)
        if p is not None:
            service.add_from_knowledge(db, p, user_id=user_id, app=app, document_ids=[doc_id])
    except Exception:  # noqa: BLE001
        db.rollback()
        _log.warning("knowledge document %s was not mirrored into the default pipeline", doc_id, exc_info=True)


def unmirror(db: Session, workspace_id: str, sha256: str) -> None:
    try:
        p = default_pipeline(db, workspace_id)
        if p is None:
            return
        for d in db.scalars(select(RagPipelineDocument).where(RagPipelineDocument.pipeline_id == p.id, RagPipelineDocument.sha256 == sha256, RagPipelineDocument.source == "knowledge")):
            service.remove_document(db, p, d.id)
    except Exception:  # noqa: BLE001
        db.rollback()
        _log.warning("knowledge document was not removed from the default pipeline", exc_info=True)
