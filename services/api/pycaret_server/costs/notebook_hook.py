"""Thin seam between cost management and notebooks (the notebooks branch plugs in here).

Two hooks, both usable without the notebook runtime being present:

* :func:`check_notebook_start` -- call it before a notebook session starts: refuses (402) when a
  budget that blocks new jobs is used up for the workspace or the user.
* :func:`stop_idle_sessions` -- stops sessions idle longer than ``cost_notebook_idle_stop_hours``.
  The stop itself goes through a replaceable function (:func:`set_session_stopper`) so a runtime
  with its own session manager can supply the real stop; the default stops the container through
  the notebook manager and marks the row stopped, as the manager's own idle reaper does.

Notebook *servers* (the notebooks feature: per-user JupyterLab on a compute agent) have their
own stop path; :func:`set_server_idle_stopper` plugs it in (``seams.install`` registers
``notebooks.servers.stop_idle_notebooks``), so the same idle limit stops both kinds.

Both are called by the platform (the 15 minute cost job; ``api/notebooks.py`` may call the first),
never by the user, and neither changes how a session is billed: usage is priced by
``costs.usage.accrue_always_on`` from the session's own timestamps.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server.costs.budgets import check_new_job
from pycaret_server.db import NotebookSession

_log = logging.getLogger(__name__)

SessionStopper = Callable[[Session, NotebookSession], None]
#: ``(db, older_than, workspace_id=None, now=None) -> stopped server ids`` (commits itself).
ServerIdleStopper = Callable[..., list[str]]


def _default_stopper(db: Session, sess: NotebookSession) -> None:
    if sess.container_id:
        try:
            from pycaret_server.notebooks import get_notebook_manager

            get_notebook_manager().stop(sess.container_id)
        except Exception:  # noqa: BLE001 - the row is marked stopped either way
            _log.info("could not stop container of notebook session %s", sess.id, exc_info=True)
    sess.status = "stopped"
    sess.stopped_at = datetime.now(UTC)


_stopper: SessionStopper = _default_stopper


def set_session_stopper(fn: SessionStopper | None) -> None:
    """Replace how an idle session is stopped (``None`` restores the default)."""
    global _stopper
    _stopper = fn or _default_stopper


_server_stopper: ServerIdleStopper | None = None


def set_server_idle_stopper(fn: ServerIdleStopper | None) -> None:
    """Register how idle notebook servers are stopped (``None``: only sessions are stopped)."""
    global _server_stopper
    _server_stopper = fn


def check_notebook_start(db: Session, workspace_id: str, user_id: str | None) -> None:
    """402 ``cost_budget_blocks_new_jobs`` when a blocking budget is used up (workspace / user scope)."""
    check_new_job(db, workspace_id, user_id=user_id)


def _aware(dt: datetime | None) -> datetime | None:
    return None if dt is None else (dt if dt.tzinfo else dt.replace(tzinfo=UTC))


def stop_idle_sessions(
    db: Session,
    *,
    hours: float | None = None,
    workspace_id: str | None = None,
    now: datetime | None = None,
) -> list[dict[str, Any]]:
    """Stop running sessions idle for ``hours`` (default: the ``cost_notebook_idle_stop_hours`` setting).

    Returns what was stopped. ``0`` hours means off.
    """
    from pycaret_server.config import get_settings

    limit = get_settings().cost_notebook_idle_stop_hours if hours is None else hours
    if not limit or limit <= 0:
        return []
    now = _aware(now) or datetime.now(UTC)
    cut = now - timedelta(hours=limit)
    q = select(NotebookSession).where(NotebookSession.status.in_(("starting", "running")))
    if workspace_id:
        q = q.where(NotebookSession.workspace_id == workspace_id)
    stopped: list[dict[str, Any]] = []
    for sess in db.scalars(q):
        active = _aware(sess.last_active_at) or _aware(sess.started_at) or _aware(sess.created_at)
        if active is None or active > cut:
            continue
        _stopper(db, sess)
        stopped.append(
            {
                "session_id": sess.id,
                "workspace_id": sess.workspace_id,
                "idle_hours": round((now - active).total_seconds() / 3600, 2),
            }
        )
    if stopped:
        db.commit()
    if _server_stopper is not None:
        try:
            ids = _server_stopper(db, timedelta(hours=limit), workspace_id=workspace_id, now=now)
        except Exception:  # noqa: BLE001 - sessions were stopped; servers retry next tick
            _log.warning("idle notebook server stop failed", exc_info=True)
            db.rollback()
            ids = []
        stopped.extend({"server_id": sid, "workspace_id": workspace_id} for sid in ids)
    return stopped
