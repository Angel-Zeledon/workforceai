"""Pipeline templates: reusable steps + model selection, no dataset.

Distinct from ``ExperimentTemplate`` (``api/templates.py``), which stores
experiment setup params. A template is workspace-scoped; creating a pipeline
from one re-validates its column references against the chosen dataset.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, status
from pycaret.core.tasks import TaskType
from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server.api.model_selection import validate_model_selection
from pycaret_server.api.pipeline_specs import (
    _live_spec,
    _serialize_one,
    clean_pipeline_name,
    create_spec_family,
)
from pycaret_server.api.project_access import require_project_role, require_workspace_writer
from pycaret_server.api.schemas import (
    PipelineFromTemplateRequest,
    PipelineSpecResponse,
    PipelineTemplateCreate,
    PipelineTemplateFromSpec,
    PipelineTemplateResponse,
)
from pycaret_server.api.workspaces import _require_access
from pycaret_server.auth import CurrentUser
from pycaret_server.db import PipelineTemplate, Project, Workspace, get_db
from pycaret_server.errors import ApiError

router = APIRouter(tags=["pipeline-templates"])


def _serialize(t: PipelineTemplate) -> PipelineTemplateResponse:
    return PipelineTemplateResponse(
        id=t.id,
        workspace_id=t.workspace_id,
        name=t.name,
        description=t.description,
        task=t.task,
        steps=list(t.steps_json or []),
        model_selection=dict(t.model_selection_json or {}),
        created_at=t.created_at,
        created_by=t.created_by,
    )


def _workspace(
    db: Session, workspace_id: str, user: CurrentUser, *, write: bool = False
) -> Workspace:
    ws = db.get(Workspace, workspace_id)
    if ws is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "workspace_not_found", "workspace not found")
    if write:
        require_workspace_writer(user, db, ws.id)
    else:
        _require_access(user, db, ws.id)
    return ws


def _check_supported_task(task: str) -> None:
    try:
        TaskType(task)
    except ValueError as e:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "invalid_task_task_must_be_one_of",
            f"invalid task {task!r}; must be one of {[t.value for t in TaskType]}",
            task=task,
            value=[t.value for t in TaskType],
        ) from e


def _template(
    db: Session, template_id: str, user: CurrentUser, *, write: bool = False
) -> PipelineTemplate:
    t = db.get(PipelineTemplate, template_id)
    if t is None:
        raise ApiError(
            status.HTTP_404_NOT_FOUND, "pipeline_template_not_found", "pipeline template not found"
        )
    if write:
        require_workspace_writer(user, db, t.workspace_id)
    else:
        _require_access(user, db, t.workspace_id)
    return t


@router.get(
    "/workspaces/{workspace_id}/pipeline-templates",
    response_model=list[PipelineTemplateResponse],
)
def list_pipeline_templates(
    workspace_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> list[PipelineTemplateResponse]:
    _workspace(db, workspace_id, user)
    rows = db.scalars(
        select(PipelineTemplate)
        .where(PipelineTemplate.workspace_id == workspace_id)
        .order_by(PipelineTemplate.created_at.desc())
    ).all()
    return [_serialize(t) for t in rows]


@router.post(
    "/workspaces/{workspace_id}/pipeline-templates",
    response_model=PipelineTemplateResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_pipeline_template(
    workspace_id: str,
    payload: PipelineTemplateCreate,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> PipelineTemplateResponse:
    _workspace(db, workspace_id, user, write=True)
    _check_supported_task(payload.task)
    validate_model_selection(payload.task, payload.model_selection)
    t = PipelineTemplate(
        workspace_id=workspace_id,
        name=clean_pipeline_name(payload.name),
        description=payload.description,
        task=payload.task,
        steps_json=list(payload.steps),
        model_selection_json=dict(payload.model_selection),
        created_by=user.id,
    )
    db.add(t)
    db.commit()
    db.refresh(t)
    return _serialize(t)


@router.post(
    "/pipeline-specs/{spec_id}/save-as-template",
    response_model=PipelineTemplateResponse,
    status_code=status.HTTP_201_CREATED,
)
def save_pipeline_as_template(
    spec_id: str,
    payload: PipelineTemplateFromSpec,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> PipelineTemplateResponse:
    """Snapshot a pipeline's steps + model selection (no dataset) as a template.

    Needs editor on the source project: publishing a template is a write,
    and it copies the pipeline out of the project to the whole workspace
    (a viewer of a private project must not be able to republish it).
    """
    spec, exp, proj = _live_spec(db, spec_id, user, "editor")
    t = PipelineTemplate(
        workspace_id=proj.workspace_id,
        name=clean_pipeline_name((payload.name or "").strip() or spec.name),
        description=payload.description,
        task=exp.task,
        steps_json=list(spec.steps_json or []),
        model_selection_json=dict(spec.model_selection_json or {}),
        created_by=user.id,
    )
    db.add(t)
    db.commit()
    db.refresh(t)
    return _serialize(t)


@router.delete("/pipeline-templates/{template_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_pipeline_template(
    template_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> None:
    t = _template(db, template_id, user, write=True)
    db.delete(t)
    db.commit()


@router.post(
    "/pipeline-templates/{template_id}/create-pipeline",
    response_model=PipelineSpecResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_pipeline_from_template(
    template_id: str,
    payload: PipelineFromTemplateRequest,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> PipelineSpecResponse:
    """Create a pipeline from a template, optionally bound to a dataset.

    ``task`` defaults to the template's; overriding it re-validates the
    model selection against the catalogue for that task (422 if a model is
    not available there). With ``dataset_id`` the steps' column references
    and ``target_column`` are validated against the dataset's schema.
    """
    t = _template(db, template_id, user)
    project = db.get(Project, payload.project_id)
    if project is None or project.workspace_id != t.workspace_id:
        raise ApiError(status.HTTP_404_NOT_FOUND, "project_not_found", "project not found")
    # Creates a pipeline (and its backing experiment) inside the project.
    require_project_role(db, user, project, "editor")
    task = payload.task or t.task
    if (
        payload.dataset_id is not None
        and task in (TaskType.CLASSIFICATION.value, TaskType.REGRESSION.value)
        and not (payload.target_column or "").strip()
    ):
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "target_column_is_required_for_task_when",
            f"target_column is required for {task} when a dataset is given",
            task=task,
        )
    spec = create_spec_family(
        db,
        user,
        project,
        name=payload.name.strip() or t.name,
        task=task,
        target_column=payload.target_column,
        dataset_id=payload.dataset_id,
        steps=list(t.steps_json or []),
        model_selection=dict(t.model_selection_json or {}),
    )
    return _serialize_one(db, spec)
