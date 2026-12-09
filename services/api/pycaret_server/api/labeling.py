"""Data labeling: people label the rows, texts or images of a dataset version.

  GET    /workspaces/{id}/labeling/options                   kinds of data, tasks, limits
  GET    /workspaces/{id}/labeling/projects                  the projects you can see
  POST   /workspaces/{id}/labeling/projects                  create one over a dataset version (editor)
  GET    /labeling/projects/{id}                             one project: schema, instructions, settings
  PATCH  /labeling/projects/{id}                             rename, pause, close, change instructions (manager)
  DELETE /labeling/projects/{id}                             delete the project and its answers (manager)
  GET    /labeling/projects/{id}/members                     annotators and reviewers
  PUT    /labeling/projects/{id}/members/{user_id}           add or change a person (manager)
  DELETE /labeling/projects/{id}/members/{user_id}           remove a person (manager)
  GET    /labeling/projects/{id}/next                        the next item to label (annotators)
  GET    /labeling/projects/{id}/items/{item_id}             one item (annotators: only their own)
  GET    /labeling/projects/{id}/items/{item_id}/image       the image of an image item
  POST   /labeling/projects/{id}/items/{item_id}/answer      answer or skip an item
  GET    /labeling/projects/{id}/review                      items with every answer (reviewers)
  POST   /labeling/projects/{id}/items/{item_id}/adjudicate  a reviewer decides the final label
  PUT    /labeling/projects/{id}/prelabels                   suggestions from a model, an AI job or a list
  DELETE /labeling/projects/{id}/prelabels                   remove the suggestions
  POST   /labeling/projects/{id}/prelabels/accept            accept confident suggestions as labels (manager)
  GET    /labeling/projects/{id}/progress                    progress, agreement, per-person numbers
  GET    /labeling/projects/{id}/active-learning             queue ranking state
  PUT    /labeling/projects/{id}/active-learning             switch the retrain loop on or off
  POST   /labeling/projects/{id}/active-learning/run         rank the open items by uncertainty now
  POST   /labeling/projects/{id}/export                      write the labels as a new dataset version

Suggestions (pre-labels) are only suggestions: a person (or a reviewer) decides the label, and
the export records who decided and which pre-label was shown. Annotators only ever see items
handed to them by the queue.
"""

from __future__ import annotations

from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query, Request, Response, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server.api.project_access import require_workspace_writer
from pycaret_server.api.workspaces import _require_access
from pycaret_server.auth import CurrentUser
from pycaret_server.config import get_settings
from pycaret_server.db import (
    DataSource,
    Workspace,
    LabelingAnnotation,
    LabelingItem,
    LabelingProject,
    get_db,
)
from pycaret_server.errors import ApiError
from pycaret_server.labeling import activelearn, core, service
from pycaret_server.ratelimit import enforce_limit

router = APIRouter(tags=["labeling"])


class LabelBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=60)
    color: str | None = Field(None, max_length=7, description="Hex color such as #2563eb.")
    key: str | None = Field(None, max_length=1, description="Keyboard shortcut (one letter or digit).")


class SchemaBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    labels: list[LabelBody | str] = Field(max_length=core.MAX_LABELS)
    instructions: str = Field("", max_length=core.MAX_INSTRUCTION_CHARS)


class ProjectCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=128)
    description: str | None = Field(None, max_length=2000)
    data_source_id: str = Field(max_length=64)
    dataset_id: str | None = Field(None, max_length=64, description="A dataset version; default: the newest.")
    modality: Literal["tabular", "text", "image"]
    task: Literal["classification", "multilabel", "spans", "boxes"]
    schema_: SchemaBody = Field(alias="schema")
    text_column: str | None = Field(None, max_length=256)
    display_columns: list[str] | None = Field(None, max_length=core.MAX_DISPLAY_COLUMNS)
    annotators_per_item: int = Field(1, ge=1, le=core.MAX_ANNOTATORS_PER_ITEM)
    consensus: Literal["unanimous", "majority"] = "unanimous"
    show_suggestions: bool = True
    max_items: int | None = Field(None, ge=1, description="Label only the first N rows.")


class ProjectPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(None, min_length=1, max_length=128)
    description: str | None = Field(None, max_length=2000)
    status: Literal["active", "paused", "closed"] | None = None
    instructions: str | None = Field(None, max_length=core.MAX_INSTRUCTION_CHARS)
    show_suggestions: bool | None = None
    consensus: Literal["unanimous", "majority"] | None = None


class MemberBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: Literal["annotator", "reviewer"]


class AnswerBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    label: Any = None
    skip: bool = False
    seconds: float | None = Field(None, ge=0, le=3600)


class AdjudicateBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    label: Any
    note: str | None = Field(None, max_length=500)


class PrelabelRow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ordinal: int | None = Field(None, ge=0)
    name: str | None = Field(None, max_length=200)
    label: Any
    confidence: float | None = Field(None, ge=0, le=1)


class PrelabelBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["model", "llm", "import"]
    deployment_id: str | None = Field(None, max_length=64, description="kind=model: a deployment of this workspace.")
    extract_job_id: str | None = Field(None, max_length=64, description="kind=llm: a finished AI labeling job.")
    rows: list[PrelabelRow] | None = Field(None, max_length=50_000, description="kind=import: suggestions.")


class AcceptBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    min_confidence: float = Field(0.9, ge=0, le=1)


class AlConfigBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: bool
    every: int = Field(25, ge=1, le=10_000, description="Re-rank after this many new labels.")
    measure: Literal["least_confidence", "margin", "entropy"] = "least_confidence"
    strategy: Literal["model", "prelabel_confidence"] | None = None


class AlRunBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    measure: Literal["least_confidence", "margin", "entropy"] = "least_confidence"
    strategy: Literal["model", "prelabel_confidence"] | None = None


class ExportBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    column: str | None = Field(None, max_length=40, description="Name of the label column (default: label).")
    only_labeled: bool = Field(True, description="Keep only the rows that have a label.")
    name: str | None = Field(None, max_length=120, description="Image projects: name of the new dataset.")


# ------------------------------------------------------------------ helpers


def _manage_limit(request: Request, user: Any) -> None:
    s = get_settings()
    enforce_limit(request, "labeling_manage", user.id, s.labeling_rate_manage_per_minute, 60)


def _work_limit(request: Request, user: Any) -> None:
    s = get_settings()
    enforce_limit(request, "labeling_work", user.id, s.labeling_rate_work_per_minute, 60)


def _serialise(db: Session, p: LabelingProject, role: str) -> dict[str, Any]:
    cfg = p.settings or {}
    out: dict[str, Any] = {
        "id": p.id,
        "workspace_id": p.workspace_id,
        "name": p.name,
        "description": p.description,
        "data_source_id": p.data_source_id,
        "dataset_id": p.dataset_id,
        "modality": p.modality,
        "task": p.task,
        "schema": p.schema,
        "text_column": p.text_column,
        "display_columns": p.display_columns,
        "annotators_per_item": p.annotators_per_item,
        "consensus": p.consensus,
        "show_suggestions": p.show_suggestions,
        "status": p.status,
        "item_count": p.item_count,
        "created_at": p.created_at,
        "my_role": role,
        "prelabel": cfg.get("prelabel") if role in ("manager", "reviewer") else None,
        "exports": cfg.get("exports", []) if role in ("manager", "reviewer") else [],
    }
    if role in ("manager", "reviewer", "viewer"):
        out["labeled"] = service._labeled_count(db, p)  # noqa: SLF001
    return out


def _workspace_or_404(db: Session, workspace_id: str) -> Workspace:
    ws = db.get(Workspace, workspace_id)
    if ws is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "workspace_not_found", "workspace not found")
    return ws


def _require_writer(user: Any, db: Session, workspace_id: str) -> None:
    m = require_workspace_writer(user, db, workspace_id)
    if m is not None and m.role == "annotator":
        raise ApiError(
            status.HTTP_403_FORBIDDEN, "labeling_manager_only", "only people who manage labeling can do this"
        )


# ------------------------------------------------------------------- routes


@router.get("/workspaces/{workspace_id}/labeling/options", summary="Labeling options and limits")
def labeling_options(
    workspace_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> dict[str, Any]:
    """Kinds of data, the tasks each supports, the limits and the agreement rules."""
    _workspace_or_404(db, workspace_id)
    _require_access(user, db, workspace_id)
    return {
        "modalities": {k: list(v) for k, v in core.TASKS_BY_MODALITY.items()},
        "consensus_rules": list(core.CONSENSUS_RULES),
        "limits": service.limits_info(db, workspace_id),
        "active_learning": {"measures": list(activelearn.MEASURES), "strategies": list(activelearn.STRATEGIES)},
    }


@router.get("/workspaces/{workspace_id}/labeling/projects", summary="List labeling projects")
def list_projects(
    workspace_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> list[dict[str, Any]]:
    """The projects you manage, review or annotate (annotators see only theirs)."""
    _workspace_or_404(db, workspace_id)
    _require_access(user, db, workspace_id, allow_annotator=True)
    return [_serialise(db, p, role) for p, role in service.visible_projects(db, user, workspace_id)]


@router.post(
    "/workspaces/{workspace_id}/labeling/projects",
    status_code=status.HTTP_201_CREATED,
    summary="Create a labeling project",
)
def create_project(
    workspace_id: str,
    body: ProjectCreate,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Copy what annotators will see from a dataset version into a new labeling project."""
    _workspace_or_404(db, workspace_id)
    _require_writer(user, db, workspace_id)
    _manage_limit(request, user)
    ds = db.get(DataSource, body.data_source_id)
    if ds is None or ds.workspace_id != workspace_id:
        raise ApiError(status.HTTP_404_NOT_FOUND, "data_source_not_found", "data source not found")
    raw = body.model_dump(by_alias=True)
    p = service.create_project(db, user, ds, raw)
    return _serialise(db, p, "manager")


@router.get("/labeling/projects/{project_id}", summary="Get a labeling project")
def get_project(
    project_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> dict[str, Any]:
    p = service.project_or_404(db, project_id)
    return _serialise(db, p, service.access(db, user, p))


@router.patch("/labeling/projects/{project_id}", summary="Update a labeling project")
def patch_project(
    project_id: str,
    body: ProjectPatch,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    p = service.project_or_404(db, project_id)
    service.require_manager(db, user, p)
    _manage_limit(request, user)
    if body.name is not None and body.name.strip() != p.name:
        taken = db.scalar(
            select(LabelingProject.id).where(
                LabelingProject.workspace_id == p.workspace_id, LabelingProject.name == body.name.strip()
            )
        )
        if taken:
            raise ApiError(
                status.HTTP_409_CONFLICT,
                "labeling_name_taken",
                "a labeling project with this name exists",
                name=body.name.strip(),
            )
        p.name = body.name.strip()
    if body.description is not None:
        p.description = body.description or None
    if body.status is not None:
        p.status = body.status
    if body.instructions is not None:
        p.schema = {**p.schema, "instructions": body.instructions.strip()}
    if body.show_suggestions is not None:
        p.show_suggestions = body.show_suggestions
    if body.consensus is not None:
        p.consensus = body.consensus
    db.commit()
    db.refresh(p)
    return _serialise(db, p, "manager")


@router.delete(
    "/labeling/projects/{project_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Delete a labeling project"
)
def delete_project(
    project_id: str, request: Request, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> Response:
    """Removes the project, its items and every answer. Exported dataset versions stay."""
    p = service.project_or_404(db, project_id)
    service.require_manager(db, user, p)
    _manage_limit(request, user)
    from sqlalchemy import delete

    from pycaret_server.db import LabelingAssignment, LabelingMember

    for model in (LabelingAnnotation, LabelingAssignment, LabelingItem, LabelingMember):
        db.execute(delete(model).where(model.project_id == p.id))
    db.delete(p)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/labeling/projects/{project_id}/members", summary="List annotators and reviewers")
def list_members(
    project_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> list[dict[str, Any]]:
    p = service.project_or_404(db, project_id)
    role = service.access(db, user, p)
    if role == "annotator":
        raise ApiError(
            status.HTTP_403_FORBIDDEN, "labeling_reviewer_only", "only reviewers and managers can do this"
        )
    return service.members_view(db, p, with_email=role in ("manager", "reviewer"))


@router.put("/labeling/projects/{project_id}/members/{user_id}", summary="Add or change a person")
def put_member(
    project_id: str,
    user_id: str,
    body: MemberBody,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Make a workspace member an annotator or reviewer of this project."""
    p = service.project_or_404(db, project_id)
    service.require_manager(db, user, p)
    _manage_limit(request, user)
    m = service.add_member(db, p, user_id, body.role)
    return {"user_id": m.user_id, "role": m.role}


@router.delete(
    "/labeling/projects/{project_id}/members/{user_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Remove a person",
)
def delete_member(
    project_id: str, user_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> Response:
    p = service.project_or_404(db, project_id)
    service.require_manager(db, user, p)
    service.remove_member(db, p, user_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/labeling/projects/{project_id}/next", summary="Next item to label")
def next_item(
    project_id: str, request: Request, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> dict[str, Any]:
    """Hands you the next item (most uncertain first when active learning ranked the queue)."""
    p = service.project_or_404(db, project_id)
    service.access(db, user, p)
    _work_limit(request, user)
    return service.next_for(db, p, user)


@router.get("/labeling/projects/{project_id}/items/{item_id}", summary="Get one item")
def get_item(
    project_id: str, item_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> dict[str, Any]:
    """Annotators can open only the items the queue handed to them."""
    p = service.project_or_404(db, project_id)
    item, role = service.item_for_user(db, p, user, item_id)
    mine = db.scalar(
        select(LabelingAnnotation).where(
            LabelingAnnotation.item_id == item.id, LabelingAnnotation.user_id == user.id
        )
    )
    return service.item_view(p, item, suggestion=True, final=role in ("manager", "reviewer"), mine=mine)


@router.get(
    "/labeling/projects/{project_id}/items/{item_id}/image",
    response_class=Response,
    summary="The image of an item",
)
def item_image(
    project_id: str, item_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> Response:
    p = service.project_or_404(db, project_id)
    item, _role = service.item_for_user(db, p, user, item_id)
    sha = item.payload.get("sha256")
    if p.modality != "image" or not sha:
        raise ApiError(status.HTTP_404_NOT_FOUND, "image_not_found", "image not found")
    from pycaret_server.api.image_sources import _image_response, api_error
    from pycaret_server.images import store
    from pycaret_server.images.errors import ImageError

    ds = db.get(DataSource, p.data_source_id)
    if ds is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "image_not_found", "image not found")
    try:
        base = store.base_uri(ds.config or {}, ds.workspace_id, ds.id)
        return _image_response(store.read_image(base, sha))
    except ImageError as exc:
        raise api_error(exc) from exc


@router.post("/labeling/projects/{project_id}/items/{item_id}/answer", summary="Answer or skip an item")
def answer_item(
    project_id: str,
    item_id: str,
    body: AnswerBody,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Save your label (or skip). When enough people agree the item gets its final label;
    when they disagree it goes to a reviewer."""
    p = service.project_or_404(db, project_id)
    service.access(db, user, p)
    _work_limit(request, user)
    return service.submit(db, p, user, item_id, label=body.label, skip=body.skip, seconds=body.seconds)


@router.get("/labeling/projects/{project_id}/review", summary="Review items with every answer")
def review(
    project_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    item_status: Annotated[
        Literal["conflict", "agreed", "adjudicated", "open", "all"], Query(alias="status")
    ] = "conflict",
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> dict[str, Any]:
    p = service.project_or_404(db, project_id)
    service.require_reviewer(db, user, p)
    return service.review_items(db, p, status_filter=item_status, offset=offset, limit=limit)


@router.post(
    "/labeling/projects/{project_id}/items/{item_id}/adjudicate", summary="Decide the final label of an item"
)
def adjudicate(
    project_id: str,
    item_id: str,
    body: AdjudicateBody,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """A reviewer settles an item the annotators disagreed on (or corrects an agreed one)."""
    p = service.project_or_404(db, project_id)
    _work_limit(request, user)
    item = service.adjudicate(db, p, user, item_id, body.label, body.note)
    return service.item_view(p, item, suggestion=True, final=True)


@router.put("/labeling/projects/{project_id}/prelabels", summary="Add pre-labels (suggestions)")
def put_prelabels(
    project_id: str,
    body: PrelabelBody,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Suggestions from a deployed model, a finished AI labeling job or a list you send.
    They are shown to annotators as suggestions; nobody's answer is replaced."""
    p = service.project_or_404(db, project_id)
    service.require_manager(db, user, p)
    _manage_limit(request, user)
    if body.kind == "model":
        if not body.deployment_id:
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_CONTENT, "labeling_prelabel_source_needed", "say which model or job to use"
            )
        return service.prelabel_from_model(db, p, user, body.deployment_id)
    if body.kind == "llm":
        if not body.extract_job_id:
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_CONTENT, "labeling_prelabel_source_needed", "say which model or job to use"
            )
        return service.prelabel_from_llm(db, p, body.extract_job_id)
    if not body.rows:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "labeling_prelabel_source_needed", "say which model or job to use"
        )
    return service.prelabel_import(db, p, [r.model_dump() for r in body.rows])


@router.delete(
    "/labeling/projects/{project_id}/prelabels",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Remove the pre-labels",
)
def delete_prelabels(
    project_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> Response:
    p = service.project_or_404(db, project_id)
    service.require_manager(db, user, p)
    service.clear_prelabels(db, p)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/labeling/projects/{project_id}/prelabels/accept", summary="Accept confident pre-labels")
def accept_prelabels(
    project_id: str,
    body: AcceptBody,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Turn suggestions at or above a confidence into labels for items nobody has answered.
    The export marks them as accepted pre-labels and records who accepted."""
    p = service.project_or_404(db, project_id)
    service.require_manager(db, user, p)
    _manage_limit(request, user)
    return {"accepted": service.accept_suggestions(db, p, user, body.min_confidence)}


@router.get("/labeling/projects/{project_id}/progress", summary="Progress and agreement")
def get_progress(
    project_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> dict[str, Any]:
    """Counts by state, Cohen and Fleiss kappa, percent agreement, per-person numbers."""
    p = service.project_or_404(db, project_id)
    role = service.access(db, user, p)
    if role == "annotator":
        raise ApiError(
            status.HTTP_403_FORBIDDEN, "labeling_reviewer_only", "only reviewers and managers can do this"
        )
    return service.progress(db, p)


@router.get("/labeling/projects/{project_id}/active-learning", summary="Active learning state")
def get_active_learning(
    project_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> dict[str, Any]:
    p = service.project_or_404(db, project_id)
    service.require_reviewer(db, user, p)
    return service.al_state(db, p)


@router.put("/labeling/projects/{project_id}/active-learning", summary="Configure the retrain loop")
def put_active_learning(
    project_id: str,
    body: AlConfigBody,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """When on, the queue is re-ranked by model uncertainty after every N new labels."""
    p = service.project_or_404(db, project_id)
    service.require_manager(db, user, p)
    _manage_limit(request, user)
    return service.configure_active_learning(
        db, p, enabled=body.enabled, every=body.every, measure=body.measure, strategy=body.strategy
    )


@router.post("/labeling/projects/{project_id}/active-learning/run", summary="Rank the queue now")
def run_active_learning(
    project_id: str,
    body: AlRunBody,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Train a small model on the labels so far and put the items it is least sure about first."""
    p = service.project_or_404(db, project_id)
    service.require_manager(db, user, p)
    _manage_limit(request, user)
    return service.run_active_learning(db, p, measure=body.measure, strategy=body.strategy)


@router.post("/labeling/projects/{project_id}/export", summary="Export labels as a new dataset version")
def export_labels(
    project_id: str,
    body: ExportBody,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Writes the labels, who decided each one, when, and which pre-label was shown, as a new
    immutable dataset version (image projects: a new dataset)."""
    p = service.project_or_404(db, project_id)
    service.require_manager(db, user, p)
    _manage_limit(request, user)
    _require_writer(user, db, p.workspace_id)
    return service.export(db, p, user, prefix=body.column, only_labeled=body.only_labeled, name=body.name)

