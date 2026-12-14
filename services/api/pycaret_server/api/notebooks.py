"""Phase 8: notebook CRUD + session lifecycle.

Endpoints:

- ``GET    /projects/{project_id}/notebooks``
- ``POST   /projects/{project_id}/notebooks``
- ``GET    /notebooks/{id}``
- ``PATCH  /notebooks/{id}``                       rename, description, tags
- ``DELETE /notebooks/{id}``
- ``POST   /notebooks/{id}/sessions``              start a session
- ``GET    /notebooks/{id}/sessions``              list this user's sessions
- ``POST   /sessions/{id}/heartbeat``              keep-alive
- ``DELETE /sessions/{id}``                        stop

A "session" is a live JupyterLab container. The platform proxies
``/notebooks/sessions/{id}/iframe`` to the per-session URL exposed by
the manager — that's the URL the frontend embeds.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server import body_fields
from pycaret_server.api.project_access import ProjectRole, require_project_role
from pycaret_server.auth import CurrentUser
from pycaret_server.config import get_settings
from pycaret_server.db import Notebook, NotebookSession, Project, get_db
from pycaret_server.errors import ApiError
from pycaret_server.notebooks import get_notebook_manager

router = APIRouter(tags=["notebooks"])


def _serialise_notebook(n: Notebook) -> dict:
    return {
        "id": n.id,
        "workspace_id": n.workspace_id,
        "project_id": n.project_id,
        "name": n.name,
        "path": n.path,
        "kernel": n.kernel,
        "object_uri": n.object_uri,
        "description": n.description,
        "last_executed_at": (n.last_executed_at.isoformat() if n.last_executed_at else None),
        "last_modified_at": (n.last_modified_at.isoformat() if n.last_modified_at else None),
        "tags": list(n.tags or []),
        "created_at": n.created_at.isoformat() if n.created_at else None,
        "created_by": n.created_by,
        "last_modified_by": n.last_modified_by,
    }


def _serialise_session(s: NotebookSession) -> dict:
    return {
        "id": s.id,
        "workspace_id": s.workspace_id,
        "notebook_id": s.notebook_id,
        "user_id": s.user_id,
        "status": s.status,
        "container_id": s.container_id,
        "port": s.port,
        # NEVER include the token in a list response — only on the
        # POST /sessions response so the iframe URL builder can use it.
        "started_at": s.started_at.isoformat() if s.started_at else None,
        "last_active_at": s.last_active_at.isoformat() if s.last_active_at else None,
        "stopped_at": s.stopped_at.isoformat() if s.stopped_at else None,
        "idle_timeout_seconds": s.idle_timeout_seconds,
        "cpu_limit": s.cpu_limit,
        "memory_mb_limit": s.memory_mb_limit,
        "error": s.error,
    }


def _is_lite() -> bool:
    """``True`` when notebooks run in the user's browser (JupyterLite)."""
    return get_settings().notebook_backend == "lite"


def _no_sessions_in_lite() -> None:
    """Sessions are server-side containers; the browser backend has none."""
    if _is_lite():
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "notebook_sessions_unavailable_in_browser_mode",
            "notebooks run in your browser in this install; there are no server sessions",
        )


def _project_access(project_id: str, user, db: Session, min_role: ProjectRole) -> Project:
    return require_project_role(db, user, project_id, min_role)


def _notebook_access(notebook_id: str, user, db: Session, min_role: ProjectRole) -> Notebook:
    """Notebook by id, checked against its project's role."""
    n = db.get(Notebook, notebook_id)
    if n is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "notebook_not_found", "notebook not found")
    require_project_role(db, user, n.project_id, min_role, not_found="notebook not found")
    return n


def _session_access(session_id: str, user, db: Session, min_role: ProjectRole) -> NotebookSession:
    """Notebook session by id, checked against its notebook's project."""
    s = db.get(NotebookSession, session_id)
    n = db.get(Notebook, s.notebook_id) if s is not None else None
    if s is None or n is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "session_not_found", "session not found")
    require_project_role(db, user, n.project_id, min_role, not_found="session not found")
    return s


# ─────────────────────────────────────────────── notebook CRUD


@router.get("/projects/{project_id}/notebooks")
def list_notebooks(
    project_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> list[dict]:
    proj = _project_access(project_id, user, db, "viewer")
    rows = db.scalars(
        select(Notebook)
        .where(Notebook.project_id == project_id)
        .order_by(Notebook.created_at.desc())
    ).all()
    from pycaret_server.perms import service as perms

    return [_serialise_notebook(n) for n in perms.filter_visible(db, user, proj.workspace_id, "notebook", rows)]


@router.post(
    "/projects/{project_id}/notebooks",
    status_code=status.HTTP_201_CREATED,
)
def create_notebook(
    project_id: str,
    payload: dict[str, Any],
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    """Body: ``{name, kernel?, path?, description?, tags?}``."""
    p = _project_access(project_id, user, db, "editor")
    name = body_fields.text(payload, "name", max_length=256)
    if not name:
        raise ApiError(status.HTTP_400_BAD_REQUEST, "name_required", "name required")
    n = Notebook(
        workspace_id=p.workspace_id,
        project_id=project_id,
        name=name,
        kernel=body_fields.text(payload, "kernel", max_length=64) or "python3",
        path=body_fields.text(payload, "path", max_length=512) or f"notebooks/{name}.ipynb",
        description=body_fields.text(payload, "description"),
        tags=body_fields.text_list(payload, "tags"),
        last_modified_at=datetime.now(UTC),
        created_by=user.id,
    )
    db.add(n)
    db.commit()
    db.refresh(n)
    return _serialise_notebook(n)


@router.get("/notebooks/{notebook_id}")
def get_notebook(
    notebook_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    n = _notebook_access(notebook_id, user, db, "viewer")
    return _serialise_notebook(n)


@router.patch("/notebooks/{notebook_id}")
def patch_notebook(
    notebook_id: str,
    payload: dict[str, Any],
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    n = _notebook_access(notebook_id, user, db, "editor")
    for key, limit, required in (
        ("name", 256, True),
        ("description", None, False),
        ("kernel", 64, True),
        ("path", 512, False),
    ):
        if key in payload:
            value = body_fields.text(payload, key, max_length=limit)
            if value or not required:
                setattr(n, key, value)
    if "tags" in payload and isinstance(payload["tags"], list):
        n.tags = [str(t) for t in payload["tags"]]
    db.commit()
    db.refresh(n)
    return _serialise_notebook(n)


@router.delete("/notebooks/{notebook_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_notebook(
    notebook_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> None:
    n = _notebook_access(notebook_id, user, db, "editor")
    # Stop any live session attached to it first.
    sessions = db.scalars(
        select(NotebookSession).where(
            NotebookSession.notebook_id == notebook_id,
            NotebookSession.status.in_(("starting", "running")),
        )
    ).all()
    manager = get_notebook_manager()
    for s in sessions:
        if s.container_id:
            try:
                manager.stop(s.container_id)
            except Exception:  # noqa: BLE001
                pass
        s.status = "stopped"
        s.stopped_at = datetime.now(UTC)
    db.delete(n)
    db.commit()
    return None


# ─────────────────────────────────────────────── session lifecycle


@router.post(
    "/notebooks/{notebook_id}/sessions",
    status_code=status.HTTP_201_CREATED,
)
def start_session(
    notebook_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    payload: dict[str, Any] | None = None,
) -> dict:
    """Start (or reuse) a JupyterLab session for this notebook.

    Body knobs (all optional):
      * ``cpu_limit`` — float, e.g. 2.0
      * ``memory_mb_limit`` — int, e.g. 4096
      * ``idle_timeout_seconds`` — int, default 1800
      * ``env`` — extra env vars passed into the container

    Response includes the iframe URL (with token) — this is the ONE
    response that surfaces the JupyterLab token; subsequent reads omit
    it for security.
    """
    _no_sessions_in_lite()
    n = _notebook_access(notebook_id, user, db, "editor")
    body = payload or {}
    env = {
        str(k): body_fields.text({"env": v}, "env") or ""
        for k, v in body_fields.mapping(body, "env").items()
    }

    # Reuse a live session if one exists for this (user, notebook).
    live = db.scalar(
        select(NotebookSession).where(
            NotebookSession.notebook_id == notebook_id,
            NotebookSession.user_id == user.id,
            NotebookSession.status.in_(("starting", "running")),
        )
    )
    manager = get_notebook_manager()
    if live is not None and live.container_id and manager.is_alive(live.container_id):
        live.last_active_at = datetime.now(UTC)
        live.status = "running"
        db.commit()
        url = manager.proxy_url(
            type(  # build a fake descriptor for the URL helper
                "D",
                (),
                {
                    "container_id": live.container_id,
                    "port": live.port or 0,
                    "token": live.token or "",
                    "image": None,
                },
            )()
        )
        out = _serialise_session(live)
        out["url"] = url
        out["token"] = live.token
        return out

    # A new session spends compute: refused (402) while a blocking cost budget is used up.
    from pycaret_server.costs.notebook_hook import check_notebook_start

    check_notebook_start(db, n.workspace_id, user.id)
    s = NotebookSession(
        workspace_id=n.workspace_id,
        notebook_id=notebook_id,
        user_id=user.id,
        status="starting",
        idle_timeout_seconds=body_fields.integer(body, "idle_timeout_seconds", ge=0) or 1800,
        cpu_limit=body_fields.number(body, "cpu_limit", ge=0, le=1024),
        memory_mb_limit=body_fields.integer(body, "memory_mb_limit", ge=0),
    )
    db.add(s)
    db.commit()
    db.refresh(s)

    try:
        descriptor = manager.start(
            session_id=s.id,
            notebook_id=notebook_id,
            workspace_id=n.workspace_id,
            user_id=user.id,
            kernel=n.kernel,
            cpu_limit=s.cpu_limit,
            memory_mb_limit=s.memory_mb_limit,
            env=env,
        )
    except Exception as exc:  # noqa: BLE001
        s.status = "failed"
        s.error = f"{type(exc).__name__}: {exc}"
        db.commit()
        raise ApiError(
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            "failed_to_start_session_error",
            f"failed to start session: {s.error}",
            error=s.error,
        ) from exc

    now = datetime.now(UTC)
    s.container_id = descriptor.container_id
    s.port = descriptor.port
    s.token = descriptor.token
    s.status = "running"
    s.started_at = now
    s.last_active_at = now
    db.commit()
    db.refresh(s)

    out = _serialise_session(s)
    out["url"] = manager.proxy_url(descriptor)
    # First-response only — token comes back so the iframe URL has it.
    out["token"] = descriptor.token
    return out


@router.get("/notebooks/{notebook_id}/sessions")
def list_sessions(
    notebook_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> list[dict]:
    _notebook_access(notebook_id, user, db, "viewer")
    rows = db.scalars(
        select(NotebookSession)
        .where(NotebookSession.notebook_id == notebook_id)
        .order_by(NotebookSession.started_at.desc())
    ).all()
    return [_serialise_session(s) for s in rows]


@router.post("/sessions/{session_id}/heartbeat")
def heartbeat(
    session_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    _no_sessions_in_lite()
    s = db.get(NotebookSession, session_id)
    if s is None or s.user_id != user.id:
        raise ApiError(status.HTTP_404_NOT_FOUND, "session_not_found", "session not found")
    s.last_active_at = datetime.now(UTC)
    db.commit()
    return {"ok": True, "last_active_at": s.last_active_at.isoformat()}


@router.delete("/sessions/{session_id}", status_code=status.HTTP_204_NO_CONTENT)
def stop_session(
    session_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> None:
    _no_sessions_in_lite()
    s = _session_access(session_id, user, db, "editor")
    if s.container_id:
        try:
            get_notebook_manager().stop(s.container_id)
        except Exception:  # noqa: BLE001
            pass
    s.status = "stopped"
    s.stopped_at = datetime.now(UTC)
    db.commit()
    return None


# ─────────────────────────────────────────────── content + health


_DEFAULT_NB_BYTES = (
    b'{\n "cells": [\n  {\n   "cell_type": "code",\n   "execution_count": null,\n'
    b'   "metadata": {},\n   "outputs": [],\n   "source": [\n'
    b'    "# pycaret-server scratch\\n",\n'
    b'    "from pycaret_client import client\\n",\n'
    b'    "client.ping()\\n"\n'
    b"   ]\n  }\n ],\n"
    b' "metadata": {\n  "kernelspec": {\n   "name": "python3",\n'
    b'   "display_name": "Python 3"\n  }\n },\n'
    b' "nbformat": 4,\n "nbformat_minor": 5\n}\n'
)


# Starter for the in-browser backend: a blank notebook on the Pyodide kernel.
_LITE_NB = {
    "cells": [],
    "metadata": {
        "kernelspec": {
            "name": "python",
            "display_name": "Python (Pyodide)",
            "language": "python",
        },
        "language_info": {"name": "python"},
    },
    "nbformat": 4,
    "nbformat_minor": 5,
}


@router.get("/notebooks/{notebook_id}/content")
def get_notebook_content(
    notebook_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Return the persisted ``.ipynb`` JSON (or a starter notebook).

    ``sha256`` is the digest of the stored bytes (``None`` before the first
    save); send it back as ``base_sha256`` on ``PUT`` to detect a newer save.

    Phase 8.1 hardening: lets clients (JupyterLab plugin, custom
    runners, the future in-browser editor) round-trip notebook contents
    through the platform without depending on a per-session live
    container. The bytes live in object storage at the URI on
    ``notebooks.object_uri``; if the row has never been saved, we
    return a canonical empty-notebook so the editor can boot cleanly.
    """
    import hashlib
    import json

    n = _notebook_access(notebook_id, user, db, "viewer")
    if not n.object_uri:
        return {
            "notebook_id": notebook_id,
            "object_uri": None,
            "content": (
                json.loads(json.dumps(_LITE_NB))
                if _is_lite()
                else json.loads(_DEFAULT_NB_BYTES.decode("utf-8"))
            ),
            "sha256": None,
            "last_modified_at": (n.last_modified_at.isoformat() if n.last_modified_at else None),
            "created_by": n.created_by,
            "last_modified_by": n.last_modified_by,
        }
    from pycaret_server.storage import get_object_store

    store = get_object_store()
    try:
        blob = store.get_bytes(n.object_uri)
    except Exception as exc:  # noqa: BLE001
        raise ApiError(
            status.HTTP_502_BAD_GATEWAY,
            "could_not_fetch_notebook_bytes_exc",
            f"could not fetch notebook bytes: {exc}",
            exc=exc,
        ) from exc
    try:
        content = json.loads(blob.decode("utf-8"))
    except Exception as exc:  # noqa: BLE001
        raise ApiError(
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            "notebook_bytes_are_not_valid_json_exc",
            f"notebook bytes are not valid JSON: {exc}",
            exc=exc,
        ) from exc
    return {
        "notebook_id": notebook_id,
        "object_uri": n.object_uri,
        "content": content,
        "sha256": hashlib.sha256(blob).hexdigest(),
        "last_modified_at": (n.last_modified_at.isoformat() if n.last_modified_at else None),
        "created_by": n.created_by,
        "last_modified_by": n.last_modified_by,
    }


@router.put("/notebooks/{notebook_id}/content")
def save_notebook_content(
    notebook_id: str,
    payload: dict[str, Any],
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Persist ``.ipynb`` content to object storage.

    Body: ``{content: <ipynb-json>, base_sha256?: str | null}`` — must be a JSON object with at
    least ``nbformat`` + ``cells``. Returns the new ``object_uri`` plus
    a ``size_bytes``/``sha256`` digest so a stale-tab detector can
    refuse a clobbering save. When ``base_sha256`` is present (``null`` for a
    never-saved notebook) it must match the stored digest, else 409
    ``notebook_version_conflict`` with ``current_sha256``; a notebook larger
    than ``PYCARET_NOTEBOOK_MAX_BYTES`` is refused with 413.

    The bytes land at ``notebooks/<notebook_id>.ipynb`` on whichever
    object store ``get_object_store()`` resolves to — same backend as
    Run artifacts.
    """
    import hashlib
    import json

    n = _notebook_access(notebook_id, user, db, "editor")
    content = payload.get("content")
    if not isinstance(content, dict):
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "content_must_be_a_json_object",
            "content must be a JSON object",
        )
    # Light-weight ipynb shape check: nbformat + cells.
    if "nbformat" not in content or "cells" not in content:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "content_must_be_an_ipynb_nbformat_cells",
            "content must be an .ipynb (nbformat + cells required)",
        )
    try:
        # UTF-8 as is (not ``\uXXXX`` escapes): the size checked here is then the
        # same one the browser counts, and it is what lands in the object store.
        blob = json.dumps(content, ensure_ascii=False).encode("utf-8")
    except Exception as exc:  # noqa: BLE001
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "content_not_json_serialisable_exc",
            f"content not JSON-serialisable: {exc}",
            exc=exc,
        ) from exc

    max_bytes = get_settings().notebook_max_bytes
    if len(blob) > max_bytes:
        raise ApiError(
            413,
            "notebook_too_large",
            f"notebook is {len(blob)} bytes; the limit is {max_bytes}",
            size_bytes=len(blob),
            max_bytes=max_bytes,
        )

    from pycaret_server.storage import get_object_store

    store = get_object_store()
    if "base_sha256" in payload:
        base = payload["base_sha256"]
        if base is not None and not isinstance(base, str):
            raise ApiError(
                status.HTTP_400_BAD_REQUEST,
                "base_sha256_must_be_a_string_or_null",
                "base_sha256 must be a string or null",
            )
        current: str | None = None
        if n.object_uri:
            try:
                current = hashlib.sha256(store.get_bytes(n.object_uri)).hexdigest()
            except Exception:  # noqa: BLE001
                current = None
        if current != base:
            raise ApiError(
                status.HTTP_409_CONFLICT,
                "notebook_version_conflict",
                "the notebook was saved elsewhere since you opened it",
                current_sha256=current,
            )
    try:
        # Every save is an immutable version (identical content adds none); the notebook points at the newest.
        from pycaret_server.notebooks import versions as _versions

        msg = payload.get("message")
        _versions.record(
            db, n, content, user_id=user.id, source="save", message=msg if isinstance(msg, str) else None
        )
        uri = n.object_uri or store.put_bytes(f"notebooks/{notebook_id}.ipynb", blob)
    except Exception as exc:  # noqa: BLE001
        raise ApiError(
            status.HTTP_502_BAD_GATEWAY,
            "could_not_write_notebook_exc",
            f"could not write notebook: {exc}",
            exc=exc,
        ) from exc
    n.object_uri = uri
    n.last_modified_at = datetime.now(UTC)
    n.last_modified_by = user.id
    db.commit()
    return {
        "notebook_id": notebook_id,
        "object_uri": uri,
        "size_bytes": len(blob),
        "sha256": hashlib.sha256(blob).hexdigest(),
        "last_modified_at": n.last_modified_at.isoformat(),
        "last_modified_by": n.last_modified_by,
    }


@router.get("/sessions/{session_id}/health")
def session_health(
    session_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Cheap reachability probe for a live notebook session.

    Returns ``{alive, status, last_active_at, idle_seconds, reap_in_seconds}``.
    Frontend uses it to flash "session expiring in 3m" before the
    reaper sweeps. ``alive`` is the container's actual liveness as the
    manager reports it, not just the DB status — a container that
    crashed out-of-band shows ``alive=False`` even if the row is still
    ``running``.
    """
    s = _session_access(session_id, user, db, "viewer")
    manager = get_notebook_manager()
    alive = False
    if s.container_id and s.status == "running":
        try:
            alive = bool(manager.is_alive(s.container_id))
        except Exception:  # noqa: BLE001
            alive = False
    last = s.last_active_at or s.started_at
    now = datetime.now(UTC)
    # SQLite drops tzinfo on round-trip — coerce to UTC before
    # subtracting so we never trip on naive/aware mismatch.
    if last is not None and last.tzinfo is None:
        last = last.replace(tzinfo=UTC)
    idle = (now - last).total_seconds() if last else None
    reap_in = (
        max(0.0, float(s.idle_timeout_seconds) - idle)
        if (idle is not None and s.idle_timeout_seconds is not None)
        else None
    )
    return {
        "session_id": session_id,
        "status": s.status,
        "alive": alive,
        "last_active_at": last.isoformat() if last else None,
        "idle_seconds": idle,
        "reap_in_seconds": reap_in,
        "idle_timeout_seconds": s.idle_timeout_seconds,
    }


# ─────────────────────────────────────────────── reaper helper


def reap_idle_sessions(db: Session) -> int:
    """Stop sessions whose last activity is older than their timeout.

    Called from the scheduler / a worker job. Returns the count of
    sessions actually stopped.
    """
    now = datetime.now(UTC)
    rows = db.scalars(
        select(NotebookSession).where(
            NotebookSession.status == "running",
        )
    ).all()
    manager = get_notebook_manager()
    stopped = 0
    for s in rows:
        last = s.last_active_at or s.started_at
        if last is None:
            continue
        if last.tzinfo is None:
            last = last.replace(tzinfo=UTC)
        age = (now - last).total_seconds()
        if age <= (s.idle_timeout_seconds or 1800):
            continue
        if s.container_id:
            try:
                manager.stop(s.container_id)
            except Exception:  # noqa: BLE001
                pass
        s.status = "stopped"
        s.stopped_at = now
        stopped += 1
    if stopped:
        db.commit()
    return stopped


# ─────────────────────────────────────────────── dataset sample for "Add data"


def _frame_to_csv_within(df: Any, max_bytes: int) -> tuple[bytes, int, bool]:
    """CSV of the leading rows of ``df`` that fits ``max_bytes``.

    Returns ``(csv_bytes, rows_included, truncated)``. Each shrink step keeps
    a deterministic prefix (no random sampling), so the user sees "first N rows".
    """
    total = len(df)
    blob = df.to_csv(index=False).encode("utf-8")
    if len(blob) <= max_bytes:
        return blob, total, False
    rows = max(1, int(total * (max_bytes / len(blob)) * 0.9))
    while True:
        blob = df.head(rows).to_csv(index=False).encode("utf-8")
        if len(blob) <= max_bytes or rows <= 1:
            return blob, min(rows, total), True
        rows = max(1, int(rows * 0.7))


# Rows handed over from a database / remote source: the driver reads only
# these (``introspect`` runs a LIMIT), never the whole table.
_NOTEBOOK_SAMPLE_REMOTE_ROWS = 5000


def _limit_notebook_sample(request: Request, user: Any) -> None:
    from pycaret_server.ratelimit import enforce_limit

    settings = get_settings()
    enforce_limit(
        request,
        "notebook-sample",
        str(user.id),
        settings.rate_limit_notebook_sample,
        settings.rate_limit_notebook_sample_window_seconds,
    )


@router.get("/data-sources/{data_source_id}/notebook-sample")
def notebook_data_sample(
    data_source_id: str,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    max_bytes: int | None = None,
):
    """CSV of a dataset (or its first rows) for a browser notebook's "Add data".

    The web app fetches this with the user's session after the user picks the
    dataset, then hands the bytes to the sandboxed notebook origin. The body is
    capped at ``min(max_bytes, PYCARET_NOTEBOOK_SAMPLE_MAX_BYTES)``; the headers
    ``X-Sample-Rows`` and ``X-Sample-Truncated`` say what was sent.

    Access is the same as the dataset profile (workspace membership for files,
    a SQL role for database sources): whoever can already read the dataset
    through the existing endpoints can read this. Per-user rate limited
    (``rate_limit_notebook_sample``). Uploaded CSVs bigger than the cap are cut
    by rows before pandas parses them; other sources are asked for at most
    ``_NOTEBOOK_SAMPLE_REMOTE_ROWS`` rows, never read whole.
    """
    import io

    from fastapi.responses import Response

    from pycaret_server.api.data_sources import _require_profile_access
    from pycaret_server.datasources.uploads import CSV_KINDS, read_upload_bytes
    from pycaret_server.db import DataSource

    ds = db.get(DataSource, data_source_id)
    if ds is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "data_source_not_found", "data source not found")
    _require_profile_access(user, db, ds)
    _limit_notebook_sample(request, user)
    cap = get_settings().notebook_sample_max_bytes
    limit = cap if max_bytes is None else max(1024, min(max_bytes, cap))
    cut_at_source = False  # the source had more rows than were read

    import pandas as pd

    if ds.kind in CSV_KINDS:
        try:
            raw = read_upload_bytes(ds.config or {}, workspace_id=ds.workspace_id, db=db)
            if len(raw) <= limit:
                rows = max(0, raw.count(b"\n") - 1)
                return Response(
                    raw,
                    media_type="text/csv; charset=utf-8",
                    headers={"X-Sample-Rows": str(rows), "X-Sample-Truncated": "0"},
                )
            # Over the cap: parse only the leading rows that can fit (a little
            # slack for rows of uneven width), not the whole file.
            lines = max(1, raw.count(b"\n"))
            nrows = max(1, int(lines * (limit / len(raw)) * 1.1))
            df = pd.read_csv(io.BytesIO(raw), nrows=nrows)
            cut_at_source = True
            del raw
        except Exception as exc:  # noqa: BLE001
            raise ApiError(
                status.HTTP_400_BAD_REQUEST,
                "could_not_read_the_uploaded_csv_check",
                "could not read the uploaded CSV; check the file or upload it again",
            ) from exc
    else:
        from pycaret_server.api.connections import resolve_datasource_read, safe_driver_error
        from pycaret_server.datasources import get_driver

        try:
            driver = get_driver(ds.kind)
            read_config, secret_value = resolve_datasource_read(db, ds)
            described = driver.introspect(
                config=read_config,
                secret_value=secret_value,
                sample_rows=_NOTEBOOK_SAMPLE_REMOTE_ROWS,
            )
            df = pd.DataFrame(described.sample_rows or [])
            total = described.row_count
        except Exception as exc:  # noqa: BLE001
            raise ApiError(
                status.HTTP_502_BAD_GATEWAY,
                "upstream_error",
                safe_driver_error(exc, "read the data source"),
            ) from exc
        cut_at_source = (total is not None and total > len(df)) or (
            len(df) >= _NOTEBOOK_SAMPLE_REMOTE_ROWS
        )
    if df is None or getattr(df, "empty", False):
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "data_source_returned_no_rows_nothing_to",
            "data source returned no rows — nothing to profile",
        )
    blob, rows, truncated = _frame_to_csv_within(df, limit)
    truncated = truncated or cut_at_source
    return Response(
        blob,
        media_type="text/csv; charset=utf-8",
        headers={"X-Sample-Rows": str(rows), "X-Sample-Truncated": "1" if truncated else "0"},
    )
