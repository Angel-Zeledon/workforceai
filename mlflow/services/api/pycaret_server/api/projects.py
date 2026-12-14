"""Project CRUD (nested under a workspace).

Listing shows only the projects the caller can read (see
``pycaret_server.api.project_access``); the creator becomes the project's
owner; deleting a project needs the owner role.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server.api.delete_guard import active_deployment_count
from pycaret_server.api.project_access import (
    READ_ONLY_WORKSPACE_ROLES,
    effective_role,
    effective_roles,
    require_project_role,
)
from pycaret_server.api.schemas import ProjectCreate, ProjectResponse, ProjectUpdate
from pycaret_server.api.workspaces import _require_access
from pycaret_server.auth import CurrentUser
from pycaret_server.db import Project, ProjectMember, Workspace, get_db
from pycaret_server.errors import ApiError

router = APIRouter(prefix="/workspaces/{workspace_id}/projects", tags=["projects"])


def _serialize(p: Project, my_role: str | None = None) -> ProjectResponse:
    return ProjectResponse(
        id=p.id,
        workspace_id=p.workspace_id,
        name=p.name,
        description=p.description,
        tags=list(p.tags or []),
        created_at=p.created_at,
        created_by=p.created_by,
        my_role=my_role,
        client_id=p.client_id,
    )


def _client_for_project(db: Session, workspace_id: str, client_id: str) -> str:
    """``client_id`` when agency mode is on and it is a client of this workspace (else 402/404)."""
    from pycaret_server.agency import core

    core.require_agency(db, workspace_id)
    return core.get_client(db, workspace_id, client_id).id


@router.get("", response_model=list[ProjectResponse])
def list_projects(
    workspace_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    client_id: Annotated[
        str | None,
        Query(description="Only the projects of this client; `none` = projects without a client."),
    ] = None,
) -> list[ProjectResponse]:
    if db.get(Workspace, workspace_id) is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "workspace_not_found", "workspace not found")
    _require_access(user, db, workspace_id)
    stmt = select(Project).where(Project.workspace_id == workspace_id)
    if client_id == "none":
        stmt = stmt.where(Project.client_id.is_(None))
    elif client_id:
        stmt = stmt.where(Project.client_id == client_id)
    projects = db.scalars(stmt.order_by(Project.created_at.desc(), Project.id)).all()
    roles = effective_roles(db, user, workspace_id, projects)
    return [_serialize(p, roles[p.id]) for p in projects if roles[p.id] is not None]


@router.post("", response_model=ProjectResponse, status_code=status.HTTP_201_CREATED)
def create_project(
    workspace_id: str,
    payload: ProjectCreate,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> ProjectResponse:
    if db.get(Workspace, workspace_id) is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "workspace_not_found", "workspace not found")
    member = _require_access(user, db, workspace_id)
    if member is not None and member.role in READ_ONLY_WORKSPACE_ROLES:
        # The creator becomes the project's owner, so a read-only workspace
        # role must not be able to mint projects for itself.
        raise ApiError(
            status.HTTP_403_FORBIDDEN,
            "your_workspace_role_cannot_create_projects",
            "your workspace role cannot create projects",
        )

    if (
        db.scalar(
            select(Project).where(
                Project.workspace_id == workspace_id,
                Project.name == payload.name,
            )
        )
        is not None
    ):
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "project_name_already_exists",
            f"project {payload.name!r} already exists",
            name=payload.name,
        )

    from pycaret_server.billing.account_limits import check_project_create

    check_project_create(db, workspace_id)
    client_id = _client_for_project(db, workspace_id, payload.client_id) if payload.client_id else None
    p = Project(
        workspace_id=workspace_id,
        name=payload.name,
        description=payload.description,
        tags=payload.tags,
        created_by=user.id,
        client_id=client_id,
    )
    db.add(p)
    db.flush()
    db.add(ProjectMember(project_id=p.id, user_id=user.id, role="owner"))
    db.commit()
    db.refresh(p)
    return _serialize(p, effective_role(db, user, p))


@router.get("/{project_id}", response_model=ProjectResponse)
def get_project(
    workspace_id: str,
    project_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> ProjectResponse:
    p = db.get(Project, project_id)
    if p is None or p.workspace_id != workspace_id:
        raise ApiError(status.HTTP_404_NOT_FOUND, "project_not_found", "project not found")
    require_project_role(db, user, p, "viewer")
    return _serialize(p, effective_role(db, user, p))


@router.patch("/{project_id}", response_model=ProjectResponse)
def update_project(
    workspace_id: str,
    project_id: str,
    payload: ProjectUpdate,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> ProjectResponse:
    """Rename a project, change its description and/or its client (project owners)."""
    p = db.get(Project, project_id)
    if p is None or p.workspace_id != workspace_id:
        raise ApiError(status.HTTP_404_NOT_FOUND, "project_not_found", "project not found")
    require_project_role(db, user, p, "owner")
    fields = payload.model_fields_set
    if "name" in fields and payload.name is not None and payload.name != p.name:
        taken = db.scalar(
            select(Project.id).where(
                Project.workspace_id == workspace_id,
                Project.name == payload.name,
                Project.id != p.id,
            )
        )
        if taken is not None:
            raise ApiError(
                status.HTTP_409_CONFLICT,
                "project_name_already_exists",
                f"project {payload.name!r} already exists",
                name=payload.name,
            )
        p.name = payload.name
    if "description" in fields:
        p.description = payload.description
    if "client_id" in fields and payload.client_id != p.client_id:
        # Removing a client is always allowed; attaching one is agency mode (Team).
        p.client_id = (
            _client_for_project(db, workspace_id, payload.client_id) if payload.client_id else None
        )
    db.commit()
    db.refresh(p)
    return _serialize(p, effective_role(db, user, p))


@router.delete("/{project_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_project(
    workspace_id: str,
    project_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> None:
    p = db.get(Project, project_id)
    if p is None or p.workspace_id != workspace_id:
        raise ApiError(status.HTTP_404_NOT_FOUND, "project_not_found", "project not found")
    require_project_role(db, user, p, "owner")
    live = active_deployment_count(db, project_id=p.id)
    if live:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "project_has_live_deployments",
            f"project has {live} live deployment(s); pause or delete them first",
            count=live,
        )
    from pycaret_server.storage.plot_cache import purge_trial_plot_caches, trial_ids_for

    from pycaret_server.db import Experiment, Run
    from pycaret_server.storage.purge import purge_objects
    from pycaret_server.tracking.service import (
        delete_rows_of_experiments,
        delete_rows_of_runs,
        purge_run_files,
    )

    trial_ids = trial_ids_for(db, project_ids=[p.id])
    tracked_files = purge_run_files(db, project_ids=[p.id])
    delete_rows_of_runs(
        db,
        list(
            db.scalars(
                select(Run.id).join(Experiment, Experiment.id == Run.experiment_id).where(
                    Experiment.project_id == p.id
                )
            )
        ),
    )
    delete_rows_of_experiments(
        db, list(db.scalars(select(Experiment.id).where(Experiment.project_id == p.id)))
    )
    from pycaret_server.agents.service import purge_trial_artifacts

    purge_trial_artifacts(db, trial_ids)  # compute agents' files of these trials
    db.delete(p)
    db.commit()
    purge_trial_plot_caches(trial_ids)
    purge_objects(tracked_files)
