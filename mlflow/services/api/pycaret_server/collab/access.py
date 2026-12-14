"""Who may read or edit a notebook's live document.

Resource access (``perm-coherence``: groups, grants, restricted notebooks) when that package is
installed, project roles otherwise. Either way the answer is the *lower* of the two: a project
viewer never edits, whatever a grant says, and nobody reaches a notebook their project hides.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from pycaret_server.api.project_access import effective_role, role_at_least
from pycaret_server.db import Notebook, Project

EDITOR = "editor"
VIEWER = "viewer"


def project_level(db: Session, user: Any, nb: Notebook) -> str | None:
    project = db.get(Project, nb.project_id)
    if project is None:
        return None
    role = effective_role(db, user, project)
    if role_at_least(role, "editor"):
        return EDITOR
    if role_at_least(role, "viewer"):
        return VIEWER
    return None


def resource_level(db: Session, user: Any, nb: Notebook) -> str | None:
    """Access list of the notebook itself, or ``None`` when the package that holds it is absent."""
    try:
        from pycaret_server.perms import service as perms  # type: ignore[import-not-found]
    except Exception:  # noqa: BLE001  perm-coherence not merged into this build
        return None
    try:
        level = perms.level_of(db, user, "notebook", nb)
    except Exception:  # noqa: BLE001  never let an access-list glitch open a document
        return VIEWER
    if level >= perms.EDITOR:
        return EDITOR
    if level >= perms.VIEWER:
        return VIEWER
    return None


def level(db: Session, user: Any, nb: Notebook) -> str | None:
    """``editor`` | ``viewer`` | ``None`` (no access)."""
    if not getattr(user, "is_active", True):
        return None
    base = project_level(db, user, nb)
    if base is None:
        return None
    res = resource_level(db, user, nb)
    if res is None:
        return base
    return EDITOR if base == EDITOR and res == EDITOR else VIEWER
