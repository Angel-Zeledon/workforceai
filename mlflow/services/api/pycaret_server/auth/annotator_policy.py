"""The workspace role ``annotator`` reaches the labeling queue and nothing else.

An annotator exists to label the items assigned to them. Enforcing that route
by route would leave every future route open by default, so it is enforced
once, in the dependency every protected route already goes through
(:func:`pycaret_server.auth.deps.get_current_user_allow_unverified`): outside
the small allow-list below an annotator gets a 403 before any handler runs.

Who is restricted:

* a user whose every workspace membership is ``annotator`` (a labeling-only
  account), on every route; and
* any user on a route of a workspace (``/workspaces/{workspace_id}/...``) in
  which they are an annotator.

A person who is an annotator in one workspace and a regular member of another
is walled in the first one on routes that do not name a workspace
(``/data-sources/{id}``, ``/runs/{id}``, ``/deployments/{id}``) too: those
resolve the workspace from the resource and go through the shared
per-resource checks (``workspaces._require_access`` and
``project_access._check``), which answer 403 ``annotator_access_only`` for an
annotator. This module is the cheap outer wall; those checks are the inner one.

What stays reachable: the labeling endpoints (each one still checks that the
project is assigned to the caller, see ``labeling.service.access``), the list
of the caller's own labeling projects, the list of their own workspaces and
the account endpoints (``/auth/...``: who am I, refresh, password).
"""

from __future__ import annotations

import re
from typing import Any

from fastapi import Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server.errors import ApiError
from pycaret_server.db import WorkspaceMember

ROLE = "annotator"

#: Route-template prefixes open to an annotator, any method.
ALLOWED_PREFIXES = ("/api/v1/labeling/", "/api/v1/auth/")
#: ``(method, regex over the route template)`` pairs open to an annotator.
ALLOWED_ROUTES = (
    ("GET", re.compile(r"^/api/v1/workspaces$")),
    ("GET", re.compile(r"^/api/v1/workspaces/\{[^}/]+\}/labeling/projects$")),
    # INT22 (central RBAC): the workspace itself and the caller's own permissions,
    # which the app shell reads for every member (role matrix: workspace.read).
    ("GET", re.compile(r"^/api/v1/workspaces/\{[^}/]+\}$")),
    ("GET", re.compile(r"^/api/v1/workspaces/\{[^}/]+\}/my-permissions$")),
)


def is_allowed(method: str, path: str) -> bool:
    """True when an annotator may call the route template ``path``."""
    if path.startswith(ALLOWED_PREFIXES):
        return True
    return any(method.upper() == m and rx.match(path) for m, rx in ALLOWED_ROUTES)


def enforce(request: Request, db: Session, user: Any) -> None:
    """403 when ``user`` is restricted to labeling and the matched route is not."""
    if getattr(user, "is_superuser", False):
        return
    route = request.scope.get("route")
    path = getattr(route, "path", None) or request.url.path
    if is_allowed(request.method, path):
        return
    roles = dict(
        db.execute(
            select(WorkspaceMember.workspace_id, WorkspaceMember.role).where(
                WorkspaceMember.user_id == user.id
            )
        ).all()
    )
    if not roles:
        return
    workspace_id = (request.scope.get("path_params") or {}).get("workspace_id")
    if workspace_id is not None and workspace_id in roles:
        restricted = roles[workspace_id] == ROLE
    else:
        restricted = all(r == ROLE for r in roles.values())
    if restricted:
        raise ApiError(
            status.HTTP_403_FORBIDDEN,
            "annotator_access_only",
            "Your role can only label the items assigned to you.",
        )
