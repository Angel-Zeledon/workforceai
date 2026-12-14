"""Document sources of RAG pipelines: object storage, web crawl, sitemap, REST; sync and history.

  GET    /workspaces/{ws}/ragops/source-kinds              kinds, REST starting points, limits, caller's connections / secrets
  GET    /ragops/pipelines/{id}/sources                    the sources of a pipeline
  POST   /ragops/pipelines/{id}/sources                    add one (writers)
  GET    /ragops/sources/{id}                              one source with its last runs
  PATCH  /ragops/sources/{id}                              change config, schedule, enabled
  DELETE /ragops/sources/{id}                              remove it (``?documents=true`` also removes what it brought)
  POST   /ragops/sources/{id}/preview                      the first documents a sync would read (stores nothing)
  POST   /ragops/sources/{id}/sync                         start a sync now (runs on a worker thread)
  GET    /ragops/sources/{id}/runs                         history of syncs
  POST   /ragops/pipelines/{id}/rewrite-query              advisory query rewrite

Credentials are never typed here: object storage uses a workspace connection, web / REST use a
workspace secret. The config the API returns holds no secret.
"""

from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from pycaret_server.api.ragops import _pipeline, reader, writer
from pycaret_server.auth import CurrentUser
from pycaret_server.config import get_settings
from pycaret_server.db import Connection, Secret, get_db
from pycaret_server.errors import ApiError
from pycaret_server.ragops import policies, rewrite, service, sources
from pycaret_server.ragops.models import RagPipelineDocument
from pycaret_server.ragops.source_limits import check_source_quota, items_per_sync
from pycaret_server.ragops.sources_models import RagSource, RagSourceItem, RagSourceRun
from pycaret_server.ratelimit import enforce_limit

_log = logging.getLogger(__name__)
router = APIRouter(tags=["rag-sources"])
_POOL: ThreadPoolExecutor | None = None


def _pool() -> ThreadPoolExecutor:
    global _POOL
    if _POOL is None:
        _POOL = ThreadPoolExecutor(max_workers=2, thread_name_prefix="pyc-ragsrc")
    return _POOL


class SourceCreate(BaseModel):
    name: str = Field(min_length=1, max_length=64)
    kind: str
    config: dict[str, Any] | None = None
    connection_id: str | None = Field(default=None, description="Object storage: the workspace connection that holds the bucket and its credentials.")
    secret_id: str | None = Field(default=None, description="Web / REST: a workspace secret sent as the token (see config.auth).")
    schedule_minutes: int | None = Field(default=None, description="Minutes between automatic syncs; empty = manual.")
    enabled: bool = True


class SourcePatch(BaseModel):
    config: dict[str, Any] | None = None
    connection_id: str | None = None
    secret_id: str | None = None
    schedule_minutes: int | None = None
    enabled: bool | None = None


class RewriteBody(BaseModel):
    question: str = Field(min_length=1, max_length=2000)
    history: list[dict[str, str]] | None = Field(default=None, max_length=20)


def _view(s: RagSource, *, runs: list[RagSourceRun] | None = None) -> dict[str, Any]:
    out = {
        "id": s.id, "pipeline_id": s.pipeline_id, "name": s.name, "kind": s.kind, "config": s.config,
        "connection_id": s.connection_id, "secret_id": s.secret_id, "enabled": s.enabled,
        "schedule_minutes": s.schedule_minutes, "status": s.status, "last_error": s.last_error,
        "last_sync_at": s.last_sync_at, "next_sync_at": s.next_sync_at, "created_at": s.created_at,
    }  # fmt: skip
    if runs is not None:
        out["runs"] = [_run_view(r) for r in runs]
    return out


def _run_view(r: RagSourceRun) -> dict[str, Any]:
    return {
        "id": r.id, "trigger": r.trigger, "status": r.status, "seen": r.seen, "added": r.added, "updated": r.updated,
        "unchanged": r.unchanged, "removed": r.removed, "failed": r.failed, "errors": r.errors or [],
        "error_code": r.error_code, "note": r.note, "started_at": r.started_at, "finished_at": r.finished_at,
    }  # fmt: skip


def _source(db: Session, source_id: str, user: Any, *, write: bool = False) -> RagSource:
    s = db.get(RagSource, source_id)
    if s is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "ragops_source_not_found", "source not found")
    (writer if write else reader)(user, db, s.workspace_id)
    return s


def _check_links(db: Session, workspace_id: str, kind: str, connection_id: str | None, secret_id: str | None) -> None:
    if kind in sources.OBJECT_KINDS:
        conn = db.get(Connection, connection_id) if connection_id else None
        if conn is None or conn.workspace_id != workspace_id:
            raise ApiError(status.HTTP_422_UNPROCESSABLE_CONTENT, "ragops_source_connection_required", "choose a storage connection of this workspace", field="connection_id")
        if conn.kind != kind:
            raise ApiError(status.HTTP_422_UNPROCESSABLE_CONTENT, "ragops_source_connection_kind", "the connection is not of this storage kind", field="connection_id")
    elif connection_id:
        raise ApiError(status.HTTP_422_UNPROCESSABLE_CONTENT, "ragops_source_invalid", "only object-storage sources use a connection", field="connection_id")
    if secret_id:
        if kind in sources.OBJECT_KINDS:
            raise ApiError(status.HTTP_422_UNPROCESSABLE_CONTENT, "ragops_source_invalid", "object-storage credentials come from the connection", field="secret_id")
        sec = db.get(Secret, secret_id)
        if sec is None or sec.workspace_id != workspace_id:
            raise ApiError(status.HTTP_422_UNPROCESSABLE_CONTENT, "ragops_source_invalid", "the secret is not in this workspace", field="secret_id")


@router.get("/workspaces/{workspace_id}/ragops/source-kinds", summary="Source kinds and what they need")
def source_kinds(workspace_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]) -> dict[str, Any]:
    reader(user, db, workspace_id)
    s = get_settings()
    conns = db.execute(select(Connection.id, Connection.name, Connection.kind).where(Connection.workspace_id == workspace_id, Connection.kind.in_(sources.OBJECT_KINDS))).all()
    secrets = db.execute(select(Secret.id, Secret.name, Secret.kind).where(Secret.workspace_id == workspace_id)).all()
    return {
        "kinds": list(sources.KINDS),
        "rest_presets": sources.REST_PRESETS,
        "connections": [{"id": c.id, "name": c.name, "kind": c.kind} for c in conns],
        "secrets": [{"id": c.id, "name": c.name, "kind": c.kind} for c in secrets],
        "limits": {
            "items_per_sync": items_per_sync(db, workspace_id), "max_item_mb": s.rag_source_max_item_bytes // (1024 * 1024),
            "max_depth": s.rag_source_max_depth, "min_schedule_minutes": sources.SCHEDULE_MIN_MINUTES,
            "sync_seconds": s.rag_source_sync_seconds,
        },
        "file_extensions": list(sources.FILE_EXTENSIONS),
    }  # fmt: skip


@router.get("/ragops/pipelines/{pipeline_id}/sources", summary="Sources of a pipeline")
def list_sources(pipeline_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]) -> list[dict[str, Any]]:
    p = _pipeline(db, pipeline_id, user)
    return [_view(s) for s in db.scalars(select(RagSource).where(RagSource.pipeline_id == p.id).order_by(RagSource.name))]


@router.post("/ragops/pipelines/{pipeline_id}/sources", status_code=status.HTTP_201_CREATED, summary="Add a source")
def create_source(pipeline_id: str, body: SourceCreate, user: CurrentUser, db: Annotated[Session, Depends(get_db)]) -> dict[str, Any]:
    p = _pipeline(db, pipeline_id, user, write=True)
    name = policies.check_name(body.name)
    cfg = sources.normalize_config(body.kind, body.config)
    _check_links(db, p.workspace_id, body.kind, body.connection_id, body.secret_id)
    minutes = sources.normalize_schedule(db, p.workspace_id, body.schedule_minutes)
    check_source_quota(db, p.workspace_id)
    if db.scalar(select(RagSource.id).where(RagSource.pipeline_id == p.id, RagSource.name == name)):
        raise ApiError(status.HTTP_409_CONFLICT, "ragops_source_exists", "this pipeline already has a source with this name")
    from datetime import UTC, datetime, timedelta

    row = RagSource(
        workspace_id=p.workspace_id, pipeline_id=p.id, name=name, kind=body.kind, config=cfg, connection_id=body.connection_id,
        secret_id=body.secret_id, enabled=body.enabled, schedule_minutes=minutes, status="idle", created_by=user.id,
        next_sync_at=datetime.now(UTC) + timedelta(minutes=minutes) if minutes and body.enabled else None,
    )  # fmt: skip
    db.add(row)
    db.commit()
    db.refresh(row)
    return _view(row)


@router.get("/ragops/sources/{source_id}", summary="One source with its last syncs")
def get_source(source_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]) -> dict[str, Any]:
    s = _source(db, source_id, user)
    runs = db.scalars(select(RagSourceRun).where(RagSourceRun.source_id == s.id).order_by(RagSourceRun.started_at.desc()).limit(10)).all()
    return _view(s, runs=list(runs))


@router.patch("/ragops/sources/{source_id}", summary="Change a source")
def patch_source(source_id: str, body: SourcePatch, user: CurrentUser, db: Annotated[Session, Depends(get_db)]) -> dict[str, Any]:
    from datetime import UTC, datetime, timedelta

    s = _source(db, source_id, user, write=True)
    sent = body.model_fields_set
    if "config" in sent and body.config is not None:
        s.config = sources.normalize_config(s.kind, body.config)
    if "connection_id" in sent:
        s.connection_id = body.connection_id
    if "secret_id" in sent:
        s.secret_id = body.secret_id
    _check_links(db, s.workspace_id, s.kind, s.connection_id, s.secret_id)
    if "schedule_minutes" in sent:
        s.schedule_minutes = sources.normalize_schedule(db, s.workspace_id, body.schedule_minutes)
    if "enabled" in sent and body.enabled is not None:
        s.enabled = body.enabled
    s.next_sync_at = datetime.now(UTC) + timedelta(minutes=s.schedule_minutes) if s.schedule_minutes and s.enabled else None
    db.commit()
    db.refresh(s)
    return _view(s)


@router.delete("/ragops/sources/{source_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Remove a source")
def delete_source(source_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)], documents: Annotated[bool, Query()] = False) -> None:
    s = _source(db, source_id, user, write=True)
    if documents:
        p = _pipeline(db, s.pipeline_id, user, write=True)
        ids = [i for i in db.scalars(select(RagSourceItem.document_id).where(RagSourceItem.source_id == s.id)) if i]
        for did in ids:
            if db.get(RagPipelineDocument, did) is not None:
                service.remove_document(db, p, did, reindex_now=False)
        if ids:
            service.reindex(db, p)
    db.execute(delete(RagSourceRun).where(RagSourceRun.source_id == s.id))
    db.execute(delete(RagSourceItem).where(RagSourceItem.source_id == s.id))
    db.delete(s)
    db.commit()


@router.post("/ragops/sources/{source_id}/preview", summary="List what a sync would read")
def preview_source(source_id: str, request: Request, user: CurrentUser, db: Annotated[Session, Depends(get_db)]) -> dict[str, Any]:
    """Reads at most 10 entries and stores nothing: use it to check the address, the prefix and the credentials."""
    s = _source(db, source_id, user, write=True)
    st = get_settings()
    enforce_limit(request, "rag_source_preview", user.id, 30, 300) if st.rate_limit_rag_ask_user else None
    return sources.preview(db, s)


def _run_in_background(source_id: str, user_id: str) -> None:
    try:
        sources.sync_source(source_id, trigger="manual", user_id=user_id)
    except ApiError:
        pass
    except Exception:  # noqa: BLE001
        _log.exception("rag source sync crashed (%s)", source_id)


@router.post("/ragops/sources/{source_id}/sync", status_code=status.HTTP_202_ACCEPTED, summary="Sync now")
def sync_now(source_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]) -> dict[str, Any]:
    """Queues a sync on a worker thread and returns at once; poll the source (`status`, `runs`) for the result."""
    s = _source(db, source_id, user, write=True)
    if s.status in ("running", "queued"):
        raise ApiError(status.HTTP_409_CONFLICT, "ragops_source_running", "this source is already syncing")
    s.status = "queued"
    db.commit()
    _pool().submit(_run_in_background, s.id, user.id)
    return {"status": "queued", "source_id": s.id}


@router.get("/ragops/sources/{source_id}/runs", summary="Sync history")
def source_runs(source_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)], limit: Annotated[int, Query(ge=1, le=100)] = 30) -> list[dict[str, Any]]:
    s = _source(db, source_id, user)
    rows = db.scalars(select(RagSourceRun).where(RagSourceRun.source_id == s.id).order_by(RagSourceRun.started_at.desc()).limit(limit)).all()
    return [_run_view(r) for r in rows]


@router.post("/ragops/pipelines/{pipeline_id}/rewrite-query", summary="Propose a better search query (advisory)")
def rewrite_query(pipeline_id: str, body: RewriteBody, request: Request, user: CurrentUser, db: Annotated[Session, Depends(get_db)]) -> dict[str, Any]:
    """A model suggests a standalone query; nothing is applied: send the one you prefer to `query` or `ask`."""
    from pycaret_server import demo

    p = _pipeline(db, pipeline_id, user)
    if demo.is_demo(user):
        raise ApiError(status.HTTP_403_FORBIDDEN, "ragops_demo_blocked", "demo accounts cannot change RAG pipelines")
    st = get_settings()
    enforce_limit(request, "rag_ask", user.id, st.rate_limit_rag_ask_user, st.rate_limit_rag_ask_window_seconds)
    uid = user.id
    db.close()
    return rewrite.propose(request.app, uid, p, body.question, body.history)


@router.post("/workspaces/{workspace_id}/ragops/knowledge-pipeline", summary="Make the knowledge base the default pipeline")
def knowledge_pipeline(workspace_id: str, request: Request, user: CurrentUser, db: Annotated[Session, Depends(get_db)]) -> dict[str, Any]:
    """Creates the `knowledge` pipeline when missing and copies every knowledge document it does not hold yet."""
    writer(user, db, workspace_id)
    from pycaret_server.ragops import knowledge_bridge

    out = knowledge_bridge.backfill(db, workspace_id, app=request.app, user_id=user.id)
    p = knowledge_bridge.default_pipeline(db, workspace_id)
    return {**out, "view": service.view(db, p) if p is not None else None}
