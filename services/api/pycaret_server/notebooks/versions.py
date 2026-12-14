"""Versioned notebook storage: every save appends an immutable version."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

from fastapi import status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from pycaret_server.billing import plans
from pycaret_server.config import get_settings
from pycaret_server.db import Notebook, NotebookVersion
from pycaret_server.errors import ApiError
from pycaret_server.notebooks import content as nbc
from pycaret_server.storage import get_object_store

SOURCES = ("save", "git", "restore", "upload", "collab")


def retention(db: Session, workspace_id: str) -> int:
    cap = get_settings().notebook_versions_max
    lim = plans._workspace_limits(db, workspace_id)[1]
    if lim is not None and lim.max_notebook_versions is not None:
        cap = min(cap, lim.max_notebook_versions)
    return max(1, cap)


def latest(db: Session, notebook_id: str) -> NotebookVersion | None:
    return db.scalar(
        select(NotebookVersion)
        .where(NotebookVersion.notebook_id == notebook_id)
        .order_by(NotebookVersion.version.desc())
        .limit(1)
    )


def latest_or_import(db: Session, nb: Notebook) -> NotebookVersion | None:
    """The newest version; a notebook saved before versions existed is imported as version 1."""
    v = latest(db, nb.id)
    if v is not None or not nb.object_uri:
        return v
    try:
        content = json.loads(get_object_store().get_bytes(nb.object_uri).decode("utf-8"))
        nbc.validate(content)
    except Exception:  # noqa: BLE001
        return None
    return record(db, nb, content, user_id=nb.last_modified_by, source="upload", message="imported")


def record(
    db: Session,
    nb: Notebook,
    content: dict[str, Any],
    *,
    user_id: str | None,
    source: str = "save",
    message: str | None = None,
) -> NotebookVersion | None:
    """Store ``content`` as the notebook's next version (``None`` when it equals the latest one).

    Also points the notebook at the stored bytes (``object_uri``), so reads keep working unchanged.
    """
    blob, digest = nbc.sha256_of(content)
    last = latest(db, nb.id)
    if last is not None and last.sha256 == digest:
        return None
    n = (last.version if last is not None else 0) + 1
    store = get_object_store()
    uri = store.put_bytes(f"notebooks/{nb.id}/v{n}.ipynb", blob)
    row = NotebookVersion(
        notebook_id=nb.id, version=n, object_uri=uri, sha256=digest, size_bytes=len(blob),
        source=source if source in SOURCES else "save", message=(message or None) and message[:300],
        created_by=user_id, created_at=datetime.now(UTC),
    )
    db.add(row)
    nb.object_uri = uri
    nb.last_modified_at = datetime.now(UTC)
    nb.last_modified_by = user_id
    db.flush()
    _prune(db, nb)
    return row


def _prune(db: Session, nb: Notebook) -> None:
    keep = retention(db, nb.workspace_id)
    total = int(
        db.scalar(select(func.count()).select_from(NotebookVersion).where(NotebookVersion.notebook_id == nb.id)) or 0
    )
    if total <= keep:
        return
    old = db.scalars(
        select(NotebookVersion)
        .where(NotebookVersion.notebook_id == nb.id)
        .order_by(NotebookVersion.version)
        .limit(total - keep)
    ).all()
    store = get_object_store()
    for v in old:
        try:
            store.delete(v.object_uri)
        except Exception:  # noqa: BLE001 - an orphan blob is harmless
            pass
        db.delete(v)


def get(db: Session, notebook_id: str, version: int) -> NotebookVersion:
    v = db.scalar(
        select(NotebookVersion).where(NotebookVersion.notebook_id == notebook_id, NotebookVersion.version == version)
    )
    if v is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "notebook_version_not_found", "notebook version not found")
    return v


def load(v: NotebookVersion) -> dict[str, Any]:
    blob = get_object_store().get_bytes(v.object_uri)
    return json.loads(blob.decode("utf-8"))


def view(v: NotebookVersion) -> dict[str, Any]:
    return {
        "notebook_id": v.notebook_id,
        "version": v.version,
        "sha256": v.sha256,
        "size_bytes": v.size_bytes,
        "source": v.source,
        "message": v.message,
        "created_by": v.created_by,
        "created_at": v.created_at.isoformat() if v.created_at else None,
    }
