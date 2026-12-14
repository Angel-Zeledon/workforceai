"""Live co-editing of a notebook: status, ticket, socket, snapshots, restore, cell comments.

  GET    /notebooks/{id}/collab/status               is it on, who is here, my role, limits
  POST   /notebooks/{id}/collab/ticket               short-lived ticket to open the socket
  WS     /notebooks/{id}/collab/ws                   the relay (first frame: hello + ticket)
  POST   /notebooks/{id}/collab/snapshot             save the live document as a notebook version
  POST   /notebooks/{id}/collab/restore              start the live document over from a saved version
  GET    /notebooks/{id}/collab/comments             cell comments (threads via parent_id)
  POST   /notebooks/{id}/collab/comments             comment on a cell, or reply
  PATCH  /notebooks/{id}/collab/comments/{cid}       edit (author) or resolve / reopen a thread
  DELETE /notebooks/{id}/collab/comments/{cid}

The socket is off unless ``PYCARET_COLLAB_ENABLED`` is set; everything else answers either way so
the app can tell people why live editing is not offered. Reading needs access to the notebook,
changing anything needs edit access (resource access when ``perm-coherence`` is installed, project
role otherwise).
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Request, WebSocket, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from pycaret_server import audit
from pycaret_server.api.notebooks import _notebook_access
from pycaret_server.auth import CurrentUser
from pycaret_server.collab import access, comments, limits, store
from pycaret_server.collab.hub import PURPOSE, hub
from pycaret_server.config import get_settings
from pycaret_server.db import Notebook, get_db
from pycaret_server.errors import ApiError
from pycaret_server.notebooks import content as nbc
from pycaret_server.notebooks import tickets, versions

router = APIRouter(tags=["notebook-collab"])
DbDep = Annotated[Session, Depends(get_db)]


class SnapshotBody(BaseModel):
    content: dict[str, Any]
    message: str | None = Field(default=None, max_length=300)


class RestoreBody(BaseModel):
    version: int = Field(ge=1)


class CommentBody(BaseModel):
    cell_id: str = Field(min_length=1, max_length=64)
    body: str = Field(min_length=1, max_length=comments.MAX_BODY_CHARS * 2)
    parent_id: str | None = Field(default=None, max_length=36)
    quote: str | None = Field(default=None, max_length=2000)


class CommentPatch(BaseModel):
    body: str | None = Field(default=None, max_length=comments.MAX_BODY_CHARS * 2)
    resolved: bool | None = None


def _enabled() -> None:
    if not get_settings().collab_enabled:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "collab_disabled",
            "Live co-editing is switched off on this install. Ask an administrator to turn it on.",
        )


def _notebook(db: Session, user: Any, notebook_id: str, need: str) -> tuple[Notebook, str]:
    """Notebook plus the caller's level; 404 without access, 403 when ``need`` is edit and they only read."""
    nb = _notebook_access(notebook_id, user, db, "viewer")
    level = access.level(db, user, nb)
    if level is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "notebook_not_found", "notebook not found")
    if need == access.EDITOR and level != access.EDITOR:
        raise ApiError(
            status.HTTP_403_FORBIDDEN, "collab_read_only", "you can read this notebook but not edit it"
        )
    return nb, level


# ------------------------------------------------------------------ status, ticket, socket


@router.get("/notebooks/{notebook_id}/collab/status", summary="Live co-editing status of a notebook")
def collab_status(notebook_id: str, user: CurrentUser, db: DbDep) -> dict[str, Any]:
    nb, level = _notebook(db, user, notebook_id, access.VIEWER)
    s = get_settings()
    doc = store.get_doc(db, nb.id)
    return {
        "enabled": s.collab_enabled,
        "role": level,
        "peers": hub.peers_of(nb.id),
        "epoch": doc.epoch if doc else 1,
        "head": store.head(doc) if doc else 0,
        "limits": {
            "max_editors": limits.max_editors(db, nb.workspace_id),
            "max_peers": s.collab_max_peers_per_room,
            "max_doc_bytes": limits.max_doc_bytes(db, nb.workspace_id),
            "autosave_seconds": s.collab_autosave_seconds,
        },
        "server": hub.stats(),
    }


@router.post("/notebooks/{notebook_id}/collab/ticket", summary="Ticket to open the co-editing socket")
def collab_ticket(notebook_id: str, user: CurrentUser, db: DbDep) -> dict[str, Any]:
    _enabled()
    nb, level = _notebook(db, user, notebook_id, access.VIEWER)
    ttl = get_settings().collab_ticket_ttl_seconds
    doc = store.get_doc(db, nb.id)
    if doc is None and level == access.EDITOR:
        store.open_doc(db, nb)  # the evaluation cap on live documents answers here, before a socket opens
        db.commit()
    return {
        "ticket": tickets.make_ticket(nb.id, user.id, PURPOSE, ttl),
        "expires_in": ttl,
        "ws_path": f"/api/v1/notebooks/{nb.id}/collab/ws",
        "role": level,
    }


@router.websocket("/notebooks/{notebook_id}/collab/ws")
async def collab_ws(websocket: WebSocket, notebook_id: str) -> None:
    await hub.serve(websocket, notebook_id)


# ------------------------------------------------------------------ versions


@router.post("/notebooks/{notebook_id}/collab/snapshot", summary="Save the live document as a notebook version")
def collab_snapshot(notebook_id: str, body: SnapshotBody, request: Request, user: CurrentUser, db: DbDep) -> dict[str, Any]:
    nb, _ = _notebook(db, user, notebook_id, access.EDITOR)
    try:
        content = nbc.validate(body.content)
    except nbc.NotebookContentError as exc:
        raise ApiError(status.HTTP_422_UNPROCESSABLE_ENTITY, "collab_notebook_invalid", str(exc)) from exc
    row = versions.record(db, nb, content, user_id=user.id, source="collab", message=body.message or "live co-editing")
    if row is not None:
        audit.record_event(
            db, "notebook.collab.snapshot", request=request, user_id=user.id, workspace_id=nb.workspace_id,
            target_type="notebook", target_id=nb.id, payload={"version": row.version},
        )
    db.commit()
    latest = versions.latest(db, nb.id)
    version = row.version if row is not None else (latest.version if latest else None)
    if row is not None:
        hub.notify(nb.id, {"t": "saved", "version": version, "by": user.id})
    return {"version": version, "changed": row is not None}


@router.post("/notebooks/{notebook_id}/collab/restore", summary="Start the live document over from a version")
def collab_restore(notebook_id: str, body: RestoreBody, request: Request, user: CurrentUser, db: DbDep) -> dict[str, Any]:
    nb, _ = _notebook(db, user, notebook_id, access.EDITOR)
    src = versions.get(db, nb.id, body.version)
    new = versions.record(
        db, nb, versions.load(src), user_id=user.id, source="restore", message=f"restored version {body.version}"
    )
    doc = store.get_doc(db, nb.id)
    epoch = store.reset(db, doc) if doc is not None else 1
    audit.record_event(
        db, "notebook.collab.restore", request=request, user_id=user.id, workspace_id=nb.workspace_id,
        target_type="notebook", target_id=nb.id, payload={"from": body.version, "epoch": epoch},
    )
    db.commit()
    hub.kick_all(nb.id)
    latest = versions.latest(db, nb.id)
    return {"restored_from": body.version, "epoch": epoch, "version": new.version if new else (latest.version if latest else None)}


# ------------------------------------------------------------------ comments


@router.get("/notebooks/{notebook_id}/collab/comments", summary="List the comments on a notebook's cells")
def list_comments(
    notebook_id: str,
    user: CurrentUser,
    db: DbDep,
    cell_id: Annotated[str | None, Query(max_length=64)] = None,
    resolved: bool | None = None,
) -> dict[str, Any]:
    nb, level = _notebook(db, user, notebook_id, access.VIEWER)
    items = comments.list_threads(db, user, nb, can_write=level == access.EDITOR, cell_id=cell_id, resolved=resolved)
    return {"items": items, "total": len(items)}


@router.post("/notebooks/{notebook_id}/collab/comments", status_code=status.HTTP_201_CREATED, summary="Comment on a cell")
def create_comment(notebook_id: str, body: CommentBody, request: Request, user: CurrentUser, db: DbDep) -> dict[str, Any]:
    nb, _ = _notebook(db, user, notebook_id, access.EDITOR)
    out = comments.create(db, user, nb, cell_id=body.cell_id, body=body.body, parent_id=body.parent_id, quote=body.quote)
    audit.record_event(
        db, "notebook.comment.create", request=request, user_id=user.id, workspace_id=nb.workspace_id,
        target_type="notebook", target_id=nb.id, payload={"comment_id": out["id"], "cell_id": out["cell_id"]},
    )
    db.commit()
    hub.notify(nb.id, {"t": "comments", "cell": out["cell_id"]})
    return out


@router.patch("/notebooks/{notebook_id}/collab/comments/{comment_id}", summary="Edit, resolve or reopen a comment")
def patch_comment(notebook_id: str, comment_id: str, body: CommentPatch, user: CurrentUser, db: DbDep) -> dict[str, Any]:
    nb, _ = _notebook(db, user, notebook_id, access.EDITOR)
    out: dict[str, Any] | None = None
    if body.body is not None:
        out = comments.edit(db, user, nb, comment_id, body.body)
    if body.resolved is not None:
        out = comments.set_resolved(db, user, nb, comment_id, body.resolved)
    if out is None:
        raise ApiError(status.HTTP_422_UNPROCESSABLE_ENTITY, "collab_nothing_to_change", "send a new text or a resolved flag")
    hub.notify(nb.id, {"t": "comments", "cell": out["cell_id"]})
    return out


@router.delete(
    "/notebooks/{notebook_id}/collab/comments/{comment_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Delete a comment"
)
def delete_comment(notebook_id: str, comment_id: str, user: CurrentUser, db: DbDep) -> None:
    nb, _ = _notebook(db, user, notebook_id, access.VIEWER)
    comments.delete(db, user, nb, comment_id)
    hub.notify(nb.id, {"t": "comments"})
