"""Use-case template gallery routes.

- ``GET /use-case-templates`` lists the curated, versioned templates, with the
  plain-language text of each in the requested ``lang`` (``en`` / ``es``).
- ``GET /use-case-templates/{id}/data-template`` downloads a CSV or XLSX with
  the columns a user needs to bring their own data.
- ``GET /workspaces/{ws}/use-case-templates/usage`` says which cases already
  have a project in the workspace.
- ``POST /workspaces/{ws}/use-case-templates/{id}/use`` creates a project,
  dataset and pipeline from a template's bundled sample in one transaction.

Distinct from ``/workspaces/{ws}/templates`` (saved experiment configs) and
``/workspaces/{ws}/pipeline-templates`` (reusable steps without a dataset).
"""

from __future__ import annotations

import csv
import io
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from pycaret_server.api.sample_data import (
    QuickstartSampleResponse,
    _datasets_dir,
    _read_catalog,
    _stage_quickstart,
)
from pycaret_server.api.workspaces import ADMIN_ROLES, _require_access
from pycaret_server.auth import CurrentUser
from pycaret_server.db import (
    Dataset,
    DataSource,
    Experiment,
    PipelineSpec,
    Project,
    Workspace,
    get_db,
)
from pycaret_server.errors import ApiError
from pycaret_server.llm.language import request_language
from pycaret_server.use_case_templates import TEMPLATES, UseCaseTemplate, get_template
from pycaret_server.use_case_text import LANGS, case_text

router = APIRouter(tags=["use-case-templates"])

# Roles that may create projects and pipelines; ``viewer`` and
# ``service_account`` stay read-only.
_WRITE_ROLES = ADMIN_ROLES | frozenset({"ml_engineer", "data_scientist", "member"})


class UseCaseColumn(BaseModel):
    name: str
    role: str
    kind: str
    meaning: str


class UseCaseStep(BaseModel):
    id: str
    type: str
    columns: list[str]
    why: str


class UseCaseExpected(BaseModel):
    metric: str
    low: float
    high: float


class UseCaseTemplateResponse(BaseModel):
    id: str
    version: int
    title: str
    description: str
    task: str
    sample_dataset: str
    target: str | None
    algorithms: list[str]
    #: Default control group (percent) for this case's lists; retention cases: 10.
    control_pct: int = 0
    preprocessing: list[dict[str, Any]]
    icon: str
    minutes: int
    problem: str
    who: str
    metric_why: str
    models_why: str
    own_data: str
    result_use: str
    expected: UseCaseExpected
    columns: list[UseCaseColumn]
    steps: list[UseCaseStep]
    forecast: dict[str, Any] | None
    #: The case's default model selection (algorithms, folds, ranking metric, forecast
    #: settings), so a client can build the same pipeline on its own data.
    model_selection: dict[str, Any] = Field(default_factory=dict)


_CREATED_FROM = {
    "en": "Created from the {title} template: {description}",
    "es": "Creado a partir de la plantilla {title}: {description}",
}


def _lang(lang: str) -> str:
    return lang if lang in LANGS else "en"


def _serialize(t: UseCaseTemplate, lang: str = "en") -> UseCaseTemplateResponse:
    text = case_text(t.id, _lang(lang))
    return UseCaseTemplateResponse(
        id=t.id,
        version=t.version,
        title=text["title"],
        description=text["description"],
        task=t.task,
        sample_dataset=t.sample_dataset,
        target=t.target,
        algorithms=list(t.algorithms),
        control_pct=t.control_pct,
        preprocessing=t.steps_list(),
        icon=t.icon,
        minutes=t.minutes,
        problem=text["problem"],
        who=text["who"],
        metric_why=text["metric_why"],
        models_why=text["models_why"],
        own_data=text["own_data"],
        result_use=text["result_use"],
        expected=UseCaseExpected(metric=t.metric, low=t.expected[0], high=t.expected[1]),
        columns=[
            UseCaseColumn(name=c.name, role=c.role, kind=c.kind, meaning=text["columns"][c.name])
            for c in t.columns
        ],
        steps=[
            UseCaseStep(
                id=s["id"], type=s["type"], columns=list(s["columns"]), why=text["steps"][s["id"]]
            )
            for s in t.steps
        ],
        forecast=dict(t.forecast) if t.forecast else None,
        model_selection=t.model_selection(),
    )


@router.get("/use-case-templates", response_model=list[UseCaseTemplateResponse])
def list_use_case_templates(
    user: CurrentUser,  # noqa: ARG001
    lang: Annotated[str, Query(max_length=8)] = "en",
) -> list[UseCaseTemplateResponse]:
    """Return the curated use-case templates, explained in ``lang`` (``en`` or ``es``)."""
    return [_serialize(t, lang) for t in TEMPLATES]


def _example_rows(t: UseCaseTemplate, n: int = 3) -> list[list[str]]:
    """The first ``n`` rows of the case's sample, as examples for the template."""
    path = _datasets_dir() / f"{t.sample_dataset}.csv"
    try:
        with path.open(encoding="utf-8-sig", newline="") as f:
            reader = csv.reader(f)
            next(reader, None)
            return [row for _, row in zip(range(n), reader, strict=False)]
    except OSError:
        return []


def _cell(value: str) -> str | float | int | None:
    """Spreadsheet cell for a CSV text value: numbers stay numbers, blanks stay empty."""
    if value == "":
        return None
    for cast in (int, float):
        try:
            return cast(value)
        except ValueError:
            continue
    return value


@router.get("/use-case-templates/{template_id}/data-template")
def download_data_template(
    template_id: str,
    user: CurrentUser,  # noqa: ARG001
    fmt: Annotated[Literal["csv", "xlsx"], Query(alias="format")] = "csv",
    lang: Annotated[str, Query(max_length=8)] = "en",
) -> Response:
    """A file with this case's columns and three example rows, to fill with your own data.

    The XLSX also has a second sheet saying what each column means and which
    one is the target.
    """
    t = get_template(template_id)
    if t is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "template_not_found", "template not found")
    text = case_text(t.id, _lang(lang))
    header = [c.name for c in t.columns]
    rows = _example_rows(t)
    if fmt == "csv":
        buf = io.StringIO(newline="")
        w = csv.writer(buf, lineterminator="\n")
        w.writerow(header)
        w.writerows(rows)
        body = buf.getvalue().encode("utf-8-sig")
        media = "text/csv; charset=utf-8"
    else:
        from openpyxl import Workbook

        wb = Workbook()
        sheet = wb.active
        sheet.title = "data"
        sheet.append(header)
        for row in rows:
            sheet.append([_cell(v) for v in row])
        guide = wb.create_sheet("columns")
        guide.append(["column", "role", "type", "meaning"])
        for c in t.columns:
            guide.append([c.name, c.role, c.kind, text["columns"][c.name]])
        out = io.BytesIO()
        wb.save(out)
        body = out.getvalue()
        media = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    return Response(
        content=body,
        media_type=media,
        headers={
            "Content-Disposition": f'attachment; filename="{t.id}-template.{fmt}"',
            "Cache-Control": "no-store",
        },
    )


class UseCaseUsage(BaseModel):
    project_id: str
    project_name: str
    pipeline_spec_id: str


@router.get(
    "/workspaces/{workspace_id}/use-case-templates/usage",
    response_model=dict[str, UseCaseUsage],
)
def use_case_usage(
    workspace_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, UseCaseUsage]:
    """Cases that already have a project here: ``{template_id: where to open it}``.

    A case counts as used when a live pipeline exists on a dataset registered
    from its sample (each case has its own sample); the newest one wins.
    """
    _require_access(user, db, workspace_id)
    samples = {t.sample_dataset: t.id for t in TEMPLATES}
    rows = db.execute(
        select(DataSource.config, PipelineSpec, Project)
        .join(Dataset, Dataset.data_source_id == DataSource.id)
        .join(PipelineSpec, PipelineSpec.dataset_id == Dataset.id)
        .join(Experiment, Experiment.id == PipelineSpec.experiment_id)
        .join(Project, Project.id == Experiment.project_id)
        .where(DataSource.workspace_id == workspace_id, PipelineSpec.deleted_at.is_(None))
        .order_by(PipelineSpec.created_at.desc())
    ).all()
    out: dict[str, UseCaseUsage] = {}
    for config, spec, project in rows:
        tid = samples.get((config or {}).get("sample_name"))
        if tid and tid not in out:
            out[tid] = UseCaseUsage(
                project_id=project.id, project_name=project.name, pipeline_spec_id=spec.id
            )
    return out


class UseTemplateBody(BaseModel):
    """Optional display names, so a client can create the project in its own language."""

    project_name: str | None = Field(default=None, max_length=200)
    pipeline_name: str | None = Field(default=None, max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    #: Agency mode: the client the new project belongs to (same rules as creating a project).
    client_id: str | None = Field(default=None, max_length=36)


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
    request: Request,
    body: UseTemplateBody | None = None,
    lang: Annotated[str | None, Query(max_length=8)] = None,
) -> UseTemplateResponse:
    """Create project, data source, dataset and pipeline from a template.

    Everything is staged in one transaction (see the sample quickstart); an
    existing data source registered from the same sample is reused. Requires a
    workspace role that can write. Not idempotent: every call creates a new
    project (a repeat gets a numbered name such as "Churn prediction (2)").
    Default names and description use ``lang`` (``en`` / ``es``), else the
    request's ``Accept-Language``, else English; names in the body win.
    With ``client_id`` (agency mode) the project belongs to that client of the
    workspace: 404 ``client_not_found`` for another workspace's client, and the
    shared agency check (``agency.core.require_agency``) refuses it when agency
    mode is off; both before anything is created.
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

    client_id = None
    if body and body.client_id:
        # The same checks as creating a project for a client: the shared agency
        # gate (whatever decides agency mode) and "a client of this workspace".
        from pycaret_server.agency import core as agency

        agency.require_agency(db, workspace_id)
        client_id = agency.get_client(db, workspace_id, body.client_id).id

    lang_code = _lang(lang) if lang else request_language(request)
    text = case_text(template.id, lang_code)
    created = _CREATED_FROM[lang_code].format(title=text["title"], description=text["description"])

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
                or text["title"],
                pipeline_name=(body and body.pipeline_name and body.pipeline_name.strip())
                or text["title"],
                description=(body and body.description and body.description.strip()) or created,
                client_id=client_id,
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
