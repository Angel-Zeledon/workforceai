"""Fine-tuned image classification and object detection on compute agents.

  GET  /workspaces/{ws}/vision-finetune/models      base models with their licences (checked), tasks, memory
  GET  /workspaces/{ws}/vision-finetunes            list
  POST /workspaces/{ws}/vision-finetunes            start (project editor): runs as a training job on an agent
  GET  /vision-finetunes/{id}                       progress, metrics, result
  POST /vision-finetunes/{id}/cancel                stop (editor)

The dataset is an uploaded archive (the training code upload): `train/<class>/*.jpg` for classification, or
`images/` + `annotations.json` (COCO) for detection. Only models with a permissive licence are offered
without a confirmation; weights that come with no licence of their own need `accept_weights_terms`.
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server.api.project_access import require_project_role, require_workspace_writer
from pycaret_server.api.workspaces import _require_access
from pycaret_server.auth import CurrentUser
from pycaret_server.db import TrainingJob, get_db
from pycaret_server.dltrain import jobs
from pycaret_server.modelmetrics.models import VisionFinetune
from pycaret_server.visionft import catalog
from pycaret_server.visionft import service as svc

router = APIRouter(tags=["vision-finetuning"])
Db = Annotated[Session, Depends(get_db)]


class VisionFinetuneCreate(BaseModel):
    project_id: str
    name: str = Field(min_length=1, max_length=128)
    task: str = Field(description="`classification` or `detection`.")
    base_model: str = Field(description="A slug from the models list.")
    dataset_bundle_id: str = Field(description="An uploaded archive of the workspace holding the images.")
    config: dict[str, Any] | None = Field(default=None, description="epochs, batch_size, learning_rate, image_size, val_fraction, seed.")
    accept_weights_terms: bool = Field(default=False, description="Needed for pre-trained weights that have no licence of their own.")
    agent_id: str | None = None
    environment_id: str | None = None
    use_gpu: bool = True
    register_name: str | None = Field(default=None, max_length=128, description="Register the trained model under this name.")
    timeout_minutes: int | None = Field(default=None, ge=1, le=1440)


def _row(db: Session, user: Any, fid: str, *, write: bool = False) -> VisionFinetune:
    row = db.get(VisionFinetune, fid)
    if row is None:
        raise svc.not_found()
    if write:
        require_project_role(db, user, row.project_id, "editor")
    else:
        _require_access(user, db, row.workspace_id)
    return row


@router.get("/workspaces/{workspace_id}/vision-finetune/models", summary="Base models for vision fine-tuning")
def list_models(workspace_id: str, user: CurrentUser, db: Db, task: str | None = None) -> dict[str, Any]:
    _require_access(user, db, workspace_id)
    return {
        "items": [m.to_dict() for m in catalog.models(task)],
        "checked_at": catalog.CHECKED_AT,
        "hyperparameters": {
            t: {k: {"default": v[0], "min": v[1], "max": v[2]} for k, v in h.items()} for t, h in svc.HYPER.items()
        },
        "max_active": svc.MAX_ACTIVE,
    }


@router.get("/workspaces/{workspace_id}/vision-finetunes", summary="List vision fine-tunings")
def list_finetunes(workspace_id: str, user: CurrentUser, db: Db) -> dict[str, Any]:
    _require_access(user, db, workspace_id)
    rows = db.scalars(
        select(VisionFinetune).where(VisionFinetune.workspace_id == workspace_id).order_by(VisionFinetune.created_at.desc()).limit(100)
    )
    return {"items": [svc.serialise(r) for r in rows]}


@router.post("/workspaces/{workspace_id}/vision-finetunes", status_code=status.HTTP_201_CREATED, summary="Start a vision fine-tuning")
def create_finetune(workspace_id: str, body: VisionFinetuneCreate, user: CurrentUser, db: Db) -> dict[str, Any]:
    """Starts a training job on a compute agent of the workspace (GPU by default)."""
    require_workspace_writer(user, db, workspace_id)
    return svc.serialise(svc.create(db, user, workspace_id, body.model_dump(exclude_none=True)), detail=True)


@router.get("/vision-finetunes/{finetune_id}", summary="One vision fine-tuning")
def get_finetune(finetune_id: str, user: CurrentUser, db: Db) -> dict[str, Any]:
    return svc.serialise(_row(db, user, finetune_id), detail=True)


@router.post("/vision-finetunes/{finetune_id}/cancel", summary="Cancel a vision fine-tuning")
def cancel_finetune(finetune_id: str, user: CurrentUser, db: Db) -> dict[str, Any]:
    row = _row(db, user, finetune_id, write=True)
    job = db.get(TrainingJob, row.training_job_id) if row.training_job_id else None
    if job is not None and job.status not in jobs.TERMINAL:
        jobs.cancel(db, job, getattr(user, "id", None))
    db.refresh(row)
    return svc.serialise(row, detail=True)
