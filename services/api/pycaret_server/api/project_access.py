"""Project-level roles layered on workspace membership.

Every route that reads or writes something inside a project (the project
itself, its experiments, pipeline specs, runs, trials, analyses, notebooks
and comments, plus the routes that move a run's model out of the project)
resolves the owning project through one of the ``require_*`` helpers here.

Effective role of a user on a project, first match wins:

1. superuser, or workspace role in ``ADMIN_ROLES`` -> ``owner``;
2. not a member of the project's workspace -> no access;
3. an explicit ``ProjectMember`` row -> its role;
4. otherwise ``Settings.project_default_role`` (``editor`` by default,
   ``none`` makes projects private to explicit members).

Read-only workspace roles (``viewer``, ``service_account``) are capped at
``viewer`` on every project, whatever the grant or the default: a project
owner cannot override a workspace admin's decision to make someone
read-only (the members API refuses such grants with 400).

Reads need ``viewer``, writes ``editor``, role management ``owner``. A
caller with no access gets the same 404 as for a missing resource, so ids
of other people's projects cannot be probed; a caller who can see the
project but lacks the role gets 403.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any, Literal

from fastapi import status
from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server import authz
from pycaret_server.api.workspaces import ADMIN_ROLES, _require_access
from pycaret_server.config import get_settings
from pycaret_server.db import (
    DataSource,
    Deployment,
    Experiment,
    PipelineSpec,
    Project,
    ProjectMember,
    Run,
    Trial,
    User,
    WorkspaceMember,
)
from pycaret_server.errors import ApiError

ProjectRole = Literal["viewer", "editor", "owner"]
PROJECT_ROLES: tuple[str, ...] = ("viewer", "editor", "owner")
_RANK = {"viewer": 1, "editor": 2, "owner": 3}

# Workspace roles that never get more than ``viewer`` on any project, explicit
# grant or not (same read-only set as ``connections.SQL_RUN_ROLES`` and
# ``use_case_templates._WRITE_ROLES`` exclude).
READ_ONLY_WORKSPACE_ROLES = frozenset({"viewer", "service_account", "annotator"})


def require_workspace_writer(user: Any, db: Session, workspace_id: str) -> WorkspaceMember | None:
    """Workspace membership that may write workspace-scoped resources.

    Same 403 as ``_require_access`` for non-members, plus 403 for the
    read-only workspace roles: deployments, registry entries, data sources,
    secrets, alert rules, templates and the like are workspace-scoped, so the
    project-role cap above cannot protect them. Returns the membership row
    (``None`` for a superuser), like ``_require_access``.
    """
    m = _require_access(user, db, workspace_id)
    if m is not None and m.role in READ_ONLY_WORKSPACE_ROLES:
        raise ApiError(
            status.HTTP_403_FORBIDDEN,
            "your_workspace_role_is_read_only",
            "your workspace role is read-only",
        )
    return m


def own_data_source_id(db: Session, workspace_id: str, data_source_id: str | None) -> str | None:
    """``data_source_id`` when it is a data source of ``workspace_id`` (else 404).

    An id from a request body must never attach another workspace's dataset:
    the link is read back (dataset usage, target suggestions) on their side.
    """
    if not data_source_id:
        return None
    ds = db.get(DataSource, data_source_id)
    if ds is None or ds.workspace_id != workspace_id:
        raise ApiError(status.HTTP_404_NOT_FOUND, "data_source_not_found", "data source not found")
    return ds.id


def own_deployment_id(db: Session, workspace_id: str, deployment_id: str | None) -> str | None:
    """``deployment_id`` when it is a deployment of ``workspace_id`` (else 404)."""
    if not deployment_id:
        return None
    d = db.get(Deployment, deployment_id)
    if d is None or d.workspace_id != workspace_id:
        raise ApiError(status.HTTP_404_NOT_FOUND, "deployment_not_found", "deployment not found")
    return d.id


def own_project_id(db: Session, user: Any, workspace_id: str, project_id: str | None) -> str | None:
    """``project_id`` when it is a project of ``workspace_id`` the caller can see (else 404)."""
    if not project_id:
        return None
    p = db.get(Project, project_id)
    if p is None or p.workspace_id != workspace_id:
        raise ApiError(status.HTTP_404_NOT_FOUND, "project_not_found", "project not found")
    require_project_role(db, user, p, "viewer")
    return p.id


def role_at_least(role: str | None, min_role: str) -> bool:
    """True when ``role`` ranks at or above ``min_role``."""
    return role is not None and _RANK.get(role, 0) >= _RANK[min_role]


def cap_for_workspace_role(role: str | None, workspace_role: str) -> str | None:
    """``role`` lowered to ``viewer`` for read-only workspace roles."""
    if role is not None and workspace_role in READ_ONLY_WORKSPACE_ROLES:
        return "viewer"
    return role


def _default_role(workspace_role: str) -> str | None:
    if workspace_role == "annotator":
        return None  # labeling only: no project is visible without an explicit grant
    setting = get_settings().project_default_role
    default = None if setting == "none" else setting
    if default is not None and workspace_role in READ_ONLY_WORKSPACE_ROLES:
        return "viewer"
    return default


def _membership(db: Session, user: Any, workspace_id: str) -> WorkspaceMember | None:
    m = db.scalar(
        select(WorkspaceMember).where(
            WorkspaceMember.workspace_id == workspace_id,
            WorkspaceMember.user_id == user.id,
        )
    )
    # Same funnel as ``_require_access``: route permission + MFA policy.
    authz.enforce_membership(db, m)
    return m


def is_workspace_admin(db: Session, user: Any, workspace_id: str) -> bool:
    """Superuser or an admin-class workspace role."""
    if user.is_superuser:
        return True
    m = _membership(db, user, workspace_id)
    return m is not None and m.role in ADMIN_ROLES


def effective_role(db: Session, user: Any, project: Project) -> str | None:
    """The caller's role on ``project``, or ``None`` when they have no access."""
    if user.is_superuser:
        return "owner"
    m = _membership(db, user, project.workspace_id)
    if m is None or m.role == "annotator":
        return None  # an annotator has no project access, grant or not
    if m.role in ADMIN_ROLES:
        return "owner"
    explicit = db.scalar(
        select(ProjectMember.role).where(
            ProjectMember.project_id == project.id, ProjectMember.user_id == user.id
        )
    )
    if explicit is not None:
        return cap_for_workspace_role(explicit, m.role)
    return _default_role(m.role)


def effective_roles(
    db: Session, user: Any, workspace_id: str, projects: Iterable[Project]
) -> dict[str, str | None]:
    """Batch form of :func:`effective_role` for projects of one workspace."""
    projects = list(projects)
    if user.is_superuser:
        return {p.id: "owner" for p in projects}
    m = _membership(db, user, workspace_id)
    if m is None or m.role == "annotator":
        return {p.id: None for p in projects}
    if m.role in ADMIN_ROLES:
        return {p.id: "owner" for p in projects}
    ids = [p.id for p in projects]
    explicit: dict[str, str] = {}
    if ids:
        explicit = dict(
            db.execute(
                select(ProjectMember.project_id, ProjectMember.role).where(
                    ProjectMember.user_id == user.id, ProjectMember.project_id.in_(ids)
                )
            ).all()
        )
    default = _default_role(m.role)
    return {
        p.id: cap_for_workspace_role(explicit[p.id], m.role) if p.id in explicit else default
        for p in projects
    }


def visible_project_ids(db: Session, user: Any, workspace_id: str) -> set[str] | None:
    """Ids of the workspace's projects the caller can read.

    ``None`` means "all of them" (the common case: admins, or a non-``none``
    default role), so callers can skip filtering. Assumes workspace
    membership was already checked.
    """
    if user.is_superuser:
        return None
    m = _membership(db, user, workspace_id)
    if m is None or m.role == "annotator":
        return set()
    if m.role in ADMIN_ROLES or _default_role(m.role) is not None:
        return None
    return set(
        db.scalars(
            select(ProjectMember.project_id)
            .join(Project, Project.id == ProjectMember.project_id)
            .where(ProjectMember.user_id == user.id, Project.workspace_id == workspace_id)
        ).all()
    )


def _refuse_annotator(db: Session, user: Any, workspace_id: str) -> None:
    """403 when the caller is an annotator of the workspace (labeling only)."""
    if user.is_superuser:
        return
    m = _membership(db, user, workspace_id)
    if m is not None and m.role == "annotator":
        raise ApiError(
            status.HTTP_403_FORBIDDEN,
            "annotator_access_only",
            "Your role can only label the items assigned to you.",
        )


def _check(db: Session, user: Any, project: Project, min_role: str, not_found: str) -> str:
    _refuse_annotator(db, user, project.workspace_id)
    role = effective_role(db, user, project)
    if role is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "not_found", not_found)
    if not role_at_least(role, min_role):
        raise ApiError(
            status.HTTP_403_FORBIDDEN,
            "min_role_role_on_this_project_required",
            f"{min_role} role on this project required",
            min_role=min_role,
        )
    return role


def require_project_role(
    db: Session,
    user: Any,
    project: Project | str | None,
    min_role: ProjectRole,
    *,
    not_found: str = "project not found",
) -> Project:
    """Resolve a project (row or id) and enforce ``min_role`` on it.

    Raises 404 (``not_found``) when the project is missing or the caller has
    no access, 403 when the caller's role is too low.
    """
    p = db.get(Project, project) if isinstance(project, str) else project
    if p is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "not_found", not_found)
    _check(db, user, p, min_role, not_found)
    return p


def require_experiment_role(
    db: Session, user: Any, experiment_id: str, min_role: ProjectRole
) -> tuple[Experiment, Project]:
    """Experiment by id, checked against its project."""
    e = db.get(Experiment, experiment_id)
    p = db.get(Project, e.project_id) if e is not None else None
    if e is None or p is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "experiment_not_found", "experiment not found")
    _check(db, user, p, min_role, "experiment not found")
    return e, p


def require_run_role(
    db: Session, user: Any, run_id: str, min_role: ProjectRole
) -> tuple[Run, Experiment, Project]:
    """Run by id, checked against the project of its experiment."""
    r = db.get(Run, run_id)
    e = db.get(Experiment, r.experiment_id) if r is not None else None
    p = db.get(Project, e.project_id) if e is not None else None
    if r is None or e is None or p is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "run_not_found", "run not found")
    _check(db, user, p, min_role, "run not found")
    return r, e, p


def require_trial_role(db: Session, user: Any, trial_id: str, min_role: ProjectRole) -> Trial:
    """Trial by id, checked against its run's (or experiment's) project.

    A trial with neither (never produced by the current code) falls back to
    the workspace-wide default role so it is still not open to non-members.
    """
    t = db.get(Trial, trial_id)
    if t is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "trial_not_found", "trial not found")
    experiment_id = t.experiment_id
    if t.run_id:
        r = db.get(Run, t.run_id)
        experiment_id = r.experiment_id if r is not None else experiment_id
    e = db.get(Experiment, experiment_id) if experiment_id else None
    p = db.get(Project, e.project_id) if e is not None else None
    if p is not None:
        _check(db, user, p, min_role, "trial not found")
        return t
    _refuse_annotator(db, user, t.workspace_id)
    m = None if user.is_superuser else _membership(db, user, t.workspace_id)
    if user.is_superuser or (m is not None and m.role in ADMIN_ROLES):
        return t
    role = _default_role(m.role) if m is not None else None
    if role is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "trial_not_found", "trial not found")
    if not role_at_least(role, min_role):
        raise ApiError(
            status.HTTP_403_FORBIDDEN,
            "min_role_role_on_this_project_required",
            f"{min_role} role on this project required",
            min_role=min_role,
        )
    return t


def require_spec_role(
    db: Session,
    user: Any,
    spec_id: str,
    min_role: ProjectRole,
    *,
    include_deleted: bool = False,
) -> tuple[PipelineSpec, Experiment, Project]:
    """Pipeline spec by id (live unless ``include_deleted``), checked on its project."""
    spec = db.get(PipelineSpec, spec_id)
    if spec is None or (spec.deleted_at is not None and not include_deleted):
        raise ApiError(
            status.HTTP_404_NOT_FOUND, "pipeline_spec_not_found", "pipeline spec not found"
        )
    e = db.get(Experiment, spec.experiment_id)
    p = db.get(Project, e.project_id) if e is not None else None
    if e is None or p is None:
        raise ApiError(
            status.HTTP_404_NOT_FOUND, "pipeline_spec_not_found", "pipeline spec not found"
        )
    _check(db, user, p, min_role, "pipeline spec not found")
    return spec, e, p


def default_role_for(workspace_role: str) -> str | None:
    """Project role a member with ``workspace_role`` gets without a grant."""
    return _default_role(workspace_role)


def default_role_label() -> str:
    """The configured default role, ``none`` included (for the UI)."""
    return get_settings().project_default_role


def member_roles(
    db: Session, project: Project
) -> list[tuple[User, WorkspaceMember, str | None, str | None, str]]:
    """Every member of the project's workspace with their project role.

    Returns ``(user, workspace_member, explicit_role, effective_role, source)``
    tuples, ``source`` being ``workspace_admin`` | ``explicit`` | ``default``.
    ``effective_role`` is ``None`` for members without access.
    """
    explicit = dict(
        db.execute(
            select(ProjectMember.user_id, ProjectMember.role).where(
                ProjectMember.project_id == project.id
            )
        ).all()
    )
    rows = db.execute(
        select(User, WorkspaceMember)
        .join(WorkspaceMember, WorkspaceMember.user_id == User.id)
        .where(WorkspaceMember.workspace_id == project.workspace_id)
        .order_by(WorkspaceMember.created_at.asc())
    ).all()
    out: list[tuple[User, WorkspaceMember, str | None, str | None, str]] = []
    for u, m in rows:
        own = explicit.get(u.id)
        if u.is_superuser or m.role in ADMIN_ROLES:
            out.append((u, m, own, "owner", "workspace_admin"))
        elif own is not None:
            out.append((u, m, own, cap_for_workspace_role(own, m.role), "explicit"))
        else:
            out.append((u, m, None, _default_role(m.role), "default"))
    return out


def drop_project_roles(db: Session, workspace_id: str, user_id: str) -> None:
    """Delete a user's explicit roles on every project of a workspace.

    Called when they leave the workspace, so a later re-invite starts from
    the default role instead of resurrecting stale grants. Does not commit.
    """
    project_ids = select(Project.id).where(Project.workspace_id == workspace_id)
    for row in db.scalars(
        select(ProjectMember).where(
            ProjectMember.user_id == user_id, ProjectMember.project_id.in_(project_ids)
        )
    ).all():
        db.delete(row)


__all__ = [
    "PROJECT_ROLES",
    "READ_ONLY_WORKSPACE_ROLES",
    "ProjectRole",
    "cap_for_workspace_role",
    "default_role_for",
    "default_role_label",
    "drop_project_roles",
    "effective_role",
    "effective_roles",
    "is_workspace_admin",
    "member_roles",
    "require_experiment_role",
    "require_project_role",
    "require_run_role",
    "require_spec_role",
    "require_trial_role",
    "require_workspace_writer",
    "role_at_least",
    "visible_project_ids",
]
