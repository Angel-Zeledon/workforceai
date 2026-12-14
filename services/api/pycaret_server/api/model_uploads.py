"""Import models trained elsewhere (ONNX, scikit-learn pickle / joblib, XGBoost, LightGBM, CatBoost).

  GET    /workspaces/{ws}/model-uploads/options   formats, caps, whether you may upload pickles
  POST   /workspaces/{ws}/model-uploads           multipart: file (+ sample, task, columns, classes)
  GET    /workspaces/{ws}/model-uploads           recent uploads (``?registered=true``: registered ones)
  GET    /model-uploads/{id}                      one upload and its check report
  POST   /model-uploads/{id}/check                check again with other task / columns / classes
  POST   /model-uploads/{id}/register             make it a registry version (then deploy as usual)
  DELETE /model-uploads/{id}                      drop an upload that was not registered

Viewers read, members write; pickle-based files need ``models.upload_executable``
(workspace admins, plus the roles an operator lists). See :mod:`pycaret_server.model_upload`.
"""

from __future__ import annotations

import json
from typing import Annotated, Any

from fastapi import APIRouter, Depends, File, Form, Request, UploadFile, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server.api.project_access import own_project_id, require_workspace_writer
from pycaret_server.api.workspaces import _require_access
from pycaret_server.auth import CurrentUser
from pycaret_server.config import get_settings
from pycaret_server.db import ModelUpload, get_db
from pycaret_server.errors import ApiError
from pycaret_server.model_names import clean_model_name
from pycaret_server.model_upload import formats, service
from pycaret_server.ratelimit import enforce_limit

router = APIRouter(tags=["model-uploads"])
Db = Annotated[Session, Depends(get_db)]
_CHUNK = 1024 * 1024


class CheckIn(BaseModel):
    task: str | None = Field(default=None, pattern="^(classification|regression)$")
    columns: list[str] | None = Field(default=None, max_length=2000)
    classes: list[Any] | None = Field(default=None, max_length=1000)


class RegisterIn(CheckIn):
    name: str = Field(min_length=1, max_length=128)
    description: str | None = Field(default=None, max_length=2000)
    project_id: str | None = Field(default=None, max_length=64)


def _view(row: ModelUpload) -> dict[str, Any]:
    return {
        "id": row.id,
        "workspace_id": row.workspace_id,
        "filename": row.filename,
        "format": row.format,
        "executable": formats.FORMATS[row.format].executable if row.format in formats.FORMATS else True,
        "size_bytes": row.size_bytes,
        "sha256": row.sha256,
        "status": row.status,
        "error_code": row.error_code,
        "report": row.report or {},
        "has_sample": bool(row.sample and row.sample.get("rows")),
        "pipeline_id": row.pipeline_id,
        "registered_model_version_id": row.registered_model_version_id,
        "created_by": row.created_by,
        "created_at": row.created_at.isoformat() if row.created_at else None,
    }


def _get(db: Session, upload_id: str) -> ModelUpload:
    row = db.get(ModelUpload, upload_id)
    if row is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "model_upload_not_found", "That model upload does not exist.")
    return row


def _read(upload: UploadFile, cap: int, *, sample: bool) -> bytes:
    chunks: list[bytes] = []
    size = 0
    while True:
        block = upload.file.read(_CHUNK)
        if not block:
            break
        size += len(block)
        if size > cap:
            if sample:
                mb = max(1, cap // (1024 * 1024))
                raise ApiError(
                    status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                    "model_upload_sample_too_large",
                    f"The sample data is larger than {mb} MB.",
                    mb=mb,
                )
            raise service.too_large(cap)
        chunks.append(block)
    return b"".join(chunks)


def _json_list(raw: str | None, field: str) -> list[Any] | None:
    if raw is None or not raw.strip():
        return None
    try:
        value = json.loads(raw)
    except ValueError:
        value = [p.strip() for p in raw.split(",") if p.strip()]
    if not isinstance(value, list):
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "model_upload_field_invalid",
            f"{field} must be a list.",
            field=field,
        )
    return value


@router.get("/workspaces/{workspace_id}/model-uploads/options", summary="What can be imported here")
def upload_options(workspace_id: str, user: CurrentUser, db: Db) -> dict[str, Any]:
    _require_access(user, db, workspace_id)
    pickle_on = service.pickle_mode() != "off"
    may_exec = pickle_on and service.can_upload_executable(db, user, workspace_id)
    return {
        "formats": [
            {
                "key": f.key,
                "extensions": list(f.extensions),
                "executable": f.executable,
                "installed": formats.library_installed(f),
                "allowed": formats.library_installed(f) and (not f.executable or may_exec),
            }
            for f in formats.FORMATS.values()
        ],
        "pickle_mode": service.pickle_mode(),
        "can_upload_executable": may_exec,
        "max_bytes": service.max_bytes(db, workspace_id),
        "max_sample_bytes": get_settings().model_upload_max_sample_bytes,
        "per_day": service.per_day(db, workspace_id),
        "used_today": service.uploads_today(db, workspace_id),
    }


@router.post(
    "/workspaces/{workspace_id}/model-uploads",
    status_code=status.HTTP_201_CREATED,
    summary="Upload and check a model trained elsewhere",
)
def create_upload(
    workspace_id: str,
    request: Request,
    user: CurrentUser,
    db: Db,
    file: Annotated[UploadFile, File(description="The model file (.onnx, .pkl, .joblib, .json, .ubj, .txt, .cbm).")],
    sample: Annotated[UploadFile | None, File(description="Optional sample rows: CSV with a header, or JSON.")] = None,
    task: Annotated[str | None, Form()] = None,
    columns: Annotated[str | None, Form(description="JSON list (or comma list) of input column names.")] = None,
    classes: Annotated[str | None, Form(description="JSON list of class labels, in output order.")] = None,
) -> dict[str, Any]:
    require_workspace_writer(user, db, workspace_id)
    enforce_limit(request, "model-upload", str(user.id), 30, 3600)
    service.check_caps(db, workspace_id, None)
    data = _read(file, service.max_bytes(db, workspace_id), sample=False)
    if not data:
        raise ApiError(status.HTTP_422_UNPROCESSABLE_CONTENT, "model_upload_empty", "The model file is empty.")
    parsed = None
    if sample is not None and sample.filename:
        raw = _read(sample, get_settings().model_upload_max_sample_bytes, sample=True)
        if raw.strip():
            parsed = service.parse_sample(sample.filename or "", raw)
    row = service.validate(
        db,
        user,
        workspace_id,
        filename=file.filename or "model",
        data=data,
        sample=parsed,
        task=task or None,
        columns=_json_list(columns, "columns"),
        classes=_json_list(classes, "classes"),
    )
    return _view(row)


@router.get("/workspaces/{workspace_id}/model-uploads", summary="Recent model uploads")
def list_uploads(workspace_id: str, user: CurrentUser, db: Db, registered: bool | None = None) -> list[dict[str, Any]]:
    _require_access(user, db, workspace_id)
    q = select(ModelUpload).where(ModelUpload.workspace_id == workspace_id)
    if registered is True:
        q = q.where(ModelUpload.status == "registered")
    rows = db.scalars(q.order_by(ModelUpload.created_at.desc()).limit(200)).all()
    return [_view(r) for r in rows]


@router.get("/model-uploads/{upload_id}", summary="One model upload and its check report")
def get_upload(upload_id: str, user: CurrentUser, db: Db) -> dict[str, Any]:
    row = _get(db, upload_id)
    _require_access(user, db, row.workspace_id)
    return _view(row)


@router.post("/model-uploads/{upload_id}/check", summary="Check an upload again with other details")
def recheck_upload(upload_id: str, payload: CheckIn, request: Request, user: CurrentUser, db: Db) -> dict[str, Any]:
    row = _get(db, upload_id)
    require_workspace_writer(user, db, row.workspace_id)
    if row.status == "registered":
        raise ApiError(status.HTTP_409_CONFLICT, "model_upload_already_registered", "This upload is already registered.")
    enforce_limit(request, "model-upload", str(user.id), 30, 3600)
    declared = service._declared(payload.task, payload.columns, payload.classes)
    try:
        service.recheck(db, user, row, declared)
    except ApiError as exc:
        row.status, row.error_code = "failed", exc.code
        db.commit()
        raise
    db.commit()
    db.refresh(row)
    return _view(row)


@router.post(
    "/model-uploads/{upload_id}/register",
    status_code=status.HTTP_201_CREATED,
    summary="Register a checked upload as a deployable model version",
)
def register_upload(upload_id: str, payload: RegisterIn, user: CurrentUser, db: Db) -> dict[str, Any]:
    row = _get(db, upload_id)
    require_workspace_writer(user, db, row.workspace_id)
    name = clean_model_name(payload.name)
    project_id = own_project_id(db, user, row.workspace_id, payload.project_id)
    declared = service._declared(payload.task, payload.columns, payload.classes)
    current = (row.report or {}).get("declared") or {}
    if declared and declared != current and row.status != "registered":
        service.recheck(db, user, row, declared)
        db.flush()
    pipe, rm, rmv = service.register(db, user, row, name=name, description=payload.description, project_id=project_id)
    db.refresh(row)
    return {
        "upload": _view(row),
        "pipeline_id": pipe.id,
        "registered_model_id": rm.id,
        "registered_model_version_id": rmv.id,
        "version": rmv.version,
    }


@router.delete("/model-uploads/{upload_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Delete an upload")
def delete_upload(upload_id: str, user: CurrentUser, db: Db) -> None:
    row = _get(db, upload_id)
    require_workspace_writer(user, db, row.workspace_id)
    service.delete(db, row)
