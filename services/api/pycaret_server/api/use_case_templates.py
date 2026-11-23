"""Use-case template gallery routes.

- ``GET /use-case-templates`` lists the curated, versioned templates.
- ``POST /workspaces/{ws}/use-case-templates/{id}/use`` creates a project,
  dataset and pipeline from a template's bundled sample in one transaction.

Distinct from ``/workspaces/{ws}/templates`` (saved experiment configs) and
``/workspaces/{ws}/pipeline-templates`` (reusable steps without a dataset).
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, status
from pydantic import BaseModel, Field
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from pycaret_server.api.sample_data import (
    QuickstartSampleResponse,
    _read_catalog,
    _stage_quickstart,
)
from pycaret_server.api.workspaces import ADMIN_ROLES, _require_access
from pycaret_server.auth import CurrentUser
from pycaret_server.db import Workspace, get_db
from pycaret_server.errors import ApiError
from pycaret_server.use_case_templates import TEMPLATES, UseCaseTemplate, get_template

router = APIRouter(tags=["use-case-templates"])

# Roles that may create projects and pipelines; ``viewer`` and
# ``service_account`` stay read-only.
_WRITE_ROLES = ADMIN_ROLES | frozenset({"ml_engineer", "data_scientist", "member"})


class UseCaseTemplateResponse(BaseModel):
    id: str
    version: int
    title: str
    description: str
    task: str
    sample_dataset: str
    target: str | None
    algorithms: list[str]
    preprocessing: list[dict[str, Any]]


def _serialize(t: UseCaseTemplate) -> UseCaseTemplateResponse:
    return UseCaseTemplateResponse(
        id=t.id,
        version=t.version,
        title=t.title,
        description=t.description,
        task=t.task,
        sample_dataset=t.sample_dataset,
        target=t.target,
        algorithms=list(t.algorithms),
        preprocessing=t.steps_list(),
    )


@router.get("/use-case-templates", response_model=list[UseCaseTemplateResponse])
def list_use_case_templates(user: CurrentUser) -> list[UseCaseTemplateResponse]:  # noqa: ARG001
    """Return the curated use-case templates."""
    return [_serialize(t) for t in TEMPLATES]


class UseTemplateBody(BaseModel):
    """Optional display names, so a client can create the project in its own language."""

    project_name: str | None = Field(default=None, max_length=200)
    pipeline_name: str | None = Field(default=None, max_length=200)
    description: str | None = Field(default=None, max_length=2000)


class UseTemplateResponse(QuickstartSampleResponse):
    template_id: str
    template_version: int


@router.post(
    "/workspaces/{workspace_id}/use-case-templates/{template_id}/use",
    response_model=UseTemplateResponse,
    status_code=status.HTTP_201_CREATED,
)
def use_use_case_template(
    workspace_id: str,
    template_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    body: UseTemplateBody | None = None,
) -> UseTemplateResponse:
    """Create project, data source, dataset and pipeline from a template.

    Everything is staged in one transaction (see the sample quickstart); an
    existing data source registered from the same sample is reused. Requires a
    workspace role that can write. Not idempotent: every call creates a new
    project (a repeat gets a numbered name such as "Churn prediction (2)").
    """
    template = get_template(template_id)
    if template is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "template_not_found", "template not found")
    # Membership first, so non-members cannot probe which workspace ids exist.
    member = _require_access(user, db, workspace_id)
    if db.get(Workspace, workspace_id) is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "workspace_not_found", "workspace not found")
    if not user.is_superuser and (member is None or member.role not in _WRITE_ROLES):
        raise ApiError(
            status.HTTP_403_FORBIDDEN,
            "your_workspace_role_cannot_create_projects_or",
            "your workspace role cannot create projects or pipelines",
        )

    sample = {s.name: s for s in _read_catalog()}.get(template.sample_dataset)
    if sample is None or not sample.available:
        raise ApiError(
            status.HTTP_410_GONE,
            "sample_dataset_sample_dataset_for_this_template",
            f"sample dataset {template.sample_dataset!r} for this template is not available",
            sample_dataset=template.sample_dataset,
        )

    for attempt in range(2):
        try:
            res = _stage_quickstart(
                db,
                user.id,
                workspace_id,
                sample,
                template.task,
                target=template.target,
                steps=template.steps_list(),
                model_selection=template.model_selection(),
                project_name=(body and body.project_name and body.project_name.strip())
                or template.title,
                pipeline_name=(body and body.pipeline_name and body.pipeline_name.strip())
                or f"{template.title} v{template.version}",
                description=(body and body.description and body.description.strip())
                or f"Created from the {template.title} template: {template.description}",
            )
            return UseTemplateResponse(
                **res.model_dump(), template_id=template.id, template_version=template.version
            )
        except IntegrityError:
            db.rollback()
            if attempt == 1:
                break
    raise ApiError(
        status.HTTP_409_CONFLICT,
        "another_request_is_creating_this_template_s",
        "another request is creating this template's project right now; try again",
    )
