"""Tracking: log runs from your own code and see them next to the AutoML runs.

Routes under ``/api/v1/tracking`` (API key scope ``track``, or a session):

  POST /tracking/experiments                 get-or-create an experiment of a project
  GET  /tracking/projects/{id}/experiments   list them
  POST /tracking/runs                        create a run (status ``running``)
  GET  /tracking/runs/{id}                   params, tags, final metrics, files
  POST /tracking/runs/{id}/log-batch         params + tags + metric points in one call
  POST /tracking/runs/{id}/{params|tags|metrics}
  GET  /tracking/runs/{id}/metrics           metric history over steps
  POST /tracking/runs/{id}/finish            set the final status
  PUT  /tracking/runs/{id}/files/{path}      upload a file (raw request body)
  GET  /tracking/runs/{id}/files[/{path}]    list / download
  POST /tracking/runs/{id}/models            register an ONNX file as a deployable model
  GET  /tracking/compare                     params diff + final metrics of several runs

Caps and rate limits come from the ``tracking_*`` settings; see
``tracking/service.py``. Pickles are stored and downloadable but never loaded
or deployed (the server does not unpickle what users send): only ONNX files can
become a model.
"""

from __future__ import annotations

import hashlib
import mimetypes
import pickle
import tempfile
import uuid
from collections.abc import Iterator
from typing import Annotated, Any, BinaryIO

from fastapi import APIRouter, Depends, Query, Request, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server.api.project_access import require_project_role
from pycaret_server.auth import CurrentUser
from pycaret_server.billing.plans import check_storage_left
from pycaret_server.config import get_settings
from pycaret_server.db import Experiment, Pipeline, Run, TrackingFile, TrackingRun, get_db
from pycaret_server.errors import ApiError
from pycaret_server.model_names import clean_model_name
from pycaret_server.ratelimit import enforce_limit
from pycaret_server.storage import get_object_store
from pycaret_server.tracking import service as svc

router = APIRouter(tags=["tracking"])

_CHUNK = 1024 * 1024
_PICKLE_SUFFIXES = (".pkl", ".pickle", ".joblib", ".sav", ".cloudpickle")


# ------------------------------------------------------------------ schemas


class ExperimentIn(BaseModel):
    project_id: str = Field(max_length=64, description="Project that holds the experiment.")
    name: str = Field(min_length=1, max_length=128)


class RunIn(BaseModel):
    experiment_id: str = Field(max_length=64)
    name: str | None = Field(default=None, max_length=256, description="Shown in the runs list.")
    start_time: int | None = Field(default=None, ge=0, description="Unix time in milliseconds.")
    params: dict[str, Any] = Field(default_factory=dict)
    tags: dict[str, Any] = Field(default_factory=dict)


class BatchIn(BaseModel):
    params: dict[str, Any] = Field(default_factory=dict)
    tags: dict[str, Any] = Field(default_factory=dict)
    metrics: list[dict[str, Any]] = Field(default_factory=list)


class ParamsIn(BaseModel):
    params: dict[str, Any]


class TagsIn(BaseModel):
    tags: dict[str, Any]


class MetricsIn(BaseModel):
    metrics: list[dict[str, Any]]


class FinishIn(BaseModel):
    status: str = Field(default="succeeded", description="succeeded | failed | cancelled")
    end_time: int | None = Field(default=None, ge=0, description="Unix time in milliseconds.")


class ModelIn(BaseModel):
    file: str = Field(min_length=1, max_length=512, description="Path of an uploaded .onnx file.")
    name: str = Field(min_length=1, max_length=128)
    description: str | None = Field(default=None, max_length=2000)
    input_columns: list[str] | None = Field(
        default=None,
        description="Column names, in order, when the model has one input tensor.",
    )
    classes: list[Any] | None = Field(default=None, description="Class labels, in output order.")
    task: str | None = Field(default=None, pattern="^(classification|regression)$")


# ------------------------------------------------------------------ helpers


def _writes(request: Request, user: Any) -> None:
    s = get_settings()
    enforce_limit(
        request,
        "tracking:write",
        str(user.id),
        s.rate_limit_tracking_writes,
        s.rate_limit_tracking_writes_window_seconds,
    )


def _new_run_limit(request: Request, user: Any) -> None:
    s = get_settings()
    enforce_limit(
        request,
        "tracking:run",
        str(user.id),
        s.rate_limit_tracking_runs,
        s.rate_limit_tracking_runs_window_seconds,
    )


def _experiment_view(e: Experiment, runs: int | None = None) -> dict[str, Any]:
    out: dict[str, Any] = {
        "id": e.id,
        "project_id": e.project_id,
        "name": e.name,
        "created_at": e.created_at,
    }
    if runs is not None:
        out["runs"] = runs
    return out


# ------------------------------------------------------------- experiments


@router.post("/tracking/experiments", status_code=status.HTTP_201_CREATED)
def create_experiment(
    payload: ExperimentIn,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Get or create the experiment ``name`` of a project (an existing one is returned as is)."""
    _writes(request, user)
    exp, created = svc.get_or_create_experiment(db, user, payload.project_id, payload.name)
    return {**_experiment_view(exp), "created": created}


@router.get("/tracking/projects/{project_id}/experiments")
def list_experiments(
    project_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> list[dict[str, Any]]:
    """Experiments of a project that hold runs logged from code."""
    require_project_role(db, user, project_id, "viewer")
    from sqlalchemy import func

    rows = db.execute(
        select(Experiment, func.count(Run.id))
        .outerjoin(Run, Run.experiment_id == Experiment.id)
        .where(Experiment.project_id == project_id, Experiment.task == svc.TASK)
        .group_by(Experiment.id)
        .order_by(Experiment.name)
    ).all()
    return [_experiment_view(e, n) for e, n in rows]


# -------------------------------------------------------------------- runs


@router.post("/tracking/runs", status_code=status.HTTP_201_CREATED)
def create_run(
    payload: RunIn,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Start a run (status ``running``); optional params and tags are logged with it."""
    _writes(request, user)
    _new_run_limit(request, user)
    exp = svc.experiment_for_write(db, user, payload.experiment_id)
    run, tr = svc.create_run(db, user, exp, name=payload.name, start_ms=payload.start_time)
    if payload.params or payload.tags:
        try:
            svc.log_batch(
                db, run.id, params=payload.params.items(), tags=payload.tags.items()
            )
        except ApiError:
            # No half-created run when the first params are refused.
            svc.delete_rows_of_runs(db, [run.id])
            db.delete(db.get(Run, run.id))
            db.commit()
            raise
    db.refresh(tr)
    return svc.run_view(db, run, tr)


@router.get("/tracking/runs/{run_id}")
def get_run(
    run_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """A run logged from code: params, tags, last value of each metric, files."""
    run, tr, _ws = svc.code_run(db, user, run_id, "viewer")
    return svc.run_view(db, run, tr)


@router.post("/tracking/runs/{run_id}/log-batch")
def log_batch(
    run_id: str,
    payload: BatchIn,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, int]:
    """Log params, tags and metric points together; all or nothing."""
    _writes(request, user)
    svc.code_run(db, user, run_id, "editor")
    return svc.log_batch(
        db,
        run_id,
        params=payload.params.items(),
        tags=payload.tags.items(),
        metrics=payload.metrics,
    )


@router.post("/tracking/runs/{run_id}/params")
def log_params(
    run_id: str,
    payload: ParamsIn,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, int]:
    """Log params (name -> value). A param cannot change once logged."""
    _writes(request, user)
    svc.code_run(db, user, run_id, "editor")
    return svc.log_batch(db, run_id, params=payload.params.items())


@router.post("/tracking/runs/{run_id}/tags")
def set_tags(
    run_id: str,
    payload: TagsIn,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, int]:
    """Set tags (name -> value); a tag can be overwritten."""
    _writes(request, user)
    svc.code_run(db, user, run_id, "editor")
    return svc.log_batch(db, run_id, tags=payload.tags.items())


@router.post("/tracking/runs/{run_id}/metrics")
def log_metrics(
    run_id: str,
    payload: MetricsIn,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, int]:
    """Log metric points: ``[{"key": "loss", "value": 0.4, "step": 3}]``."""
    _writes(request, user)
    svc.code_run(db, user, run_id, "editor")
    return svc.log_batch(db, run_id, metrics=payload.metrics)


@router.get("/tracking/runs/{run_id}/metrics")
def metric_history(
    run_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    key: Annotated[str | None, Query(max_length=250, description="One metric; default all.")] = None,
    max_points: Annotated[int, Query(ge=2, le=5000)] = 1000,
) -> dict[str, Any]:
    """Points of each metric ordered by step (thinned to ``max_points`` per metric)."""
    svc.code_run(db, user, run_id, "viewer")
    return {"metrics": svc.metric_history(db, run_id, key, max_points)}


@router.post("/tracking/runs/{run_id}/finish")
def finish_run(
    run_id: str,
    payload: FinishIn,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Set the final status (``succeeded``, ``failed`` or ``cancelled``)."""
    _writes(request, user)
    run, tr, _ws = svc.code_run(db, user, run_id, "editor")
    svc.finish_run(db, run, payload.status, payload.end_time)
    return svc.run_view(db, run, tr)


# ------------------------------------------------------------------- files


@router.put("/tracking/runs/{run_id}/files/{path:path}", status_code=status.HTTP_201_CREATED)
async def upload_file(
    run_id: str,
    path: str,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Upload a file as the raw request body; the same path replaces the earlier file."""
    _writes(request, user)
    path = svc.clean_path(path)
    run, _tr, ws = svc.code_run(db, user, run_id, "editor")
    s = get_settings()
    cap = svc.file_cap(db, ws)
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > cap:
        raise _too_large(cap)
    sha = hashlib.sha256()
    size = 0
    with tempfile.SpooledTemporaryFile(max_size=8 * 1024 * 1024) as buf:
        async for chunk in request.stream():
            size += len(chunk)
            if size > cap:
                raise _too_large(cap)
            sha.update(chunk)
            buf.write(chunk)
        if size == 0:
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "tracking_file_empty",
                "the request body is empty; send the file's bytes as the body",
            )
        tr = svc.lock_tracking_run(db, run.id)
        old = db.scalar(
            select(TrackingFile).where(TrackingFile.run_id == run.id, TrackingFile.name == path)
        )
        old_size = old.size_bytes if old else 0
        if old is None and tr.file_count >= s.tracking_max_files_per_run:
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "tracking_too_many_files",
                f"a run holds at most {s.tracking_max_files_per_run} files",
                max=s.tracking_max_files_per_run,
            )
        if tr.file_bytes - old_size + size > s.tracking_max_file_bytes_per_run:
            raise ApiError(
                status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                "tracking_run_files_too_large",
                f"the files of a run take at most {s.tracking_max_file_bytes_per_run // (1024 * 1024)} MB",
                max_mb=s.tracking_max_file_bytes_per_run // (1024 * 1024),
            )
        check_storage_left(db, ws, adding=max(0, size - old_size))
        buf.seek(0)
        store = get_object_store()
        uri = store.put_file(f"tracking/{ws}/{run.id}/{uuid.uuid4().hex}", _as_binary(buf))
        ctype = mimetypes.guess_type(path)[0] or "application/octet-stream"
        if old is None:
            row = TrackingFile(
                run_id=run.id,
                name=path,
                uri=uri,
                size_bytes=size,
                sha256=sha.hexdigest(),
                content_type=ctype,
            )
            db.add(row)
            tr.file_count += 1
        else:
            row, old_uri = old, old.uri
            row.uri, row.size_bytes, row.sha256, row.content_type = (
                uri,
                size,
                sha.hexdigest(),
                ctype,
            )
            _drop_object(old_uri)
        tr.file_bytes += size - old_size
        db.commit()
        db.refresh(row)
    return svc.file_view(row)


def _as_binary(buf: Any) -> BinaryIO:
    return buf  # SpooledTemporaryFile exposes read()


def _too_large(cap: int) -> ApiError:
    mb = max(1, cap // (1024 * 1024))
    return ApiError(
        status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
        "tracking_file_too_large",
        f"the file is larger than the {mb} MB allowed for one file",
        max_mb=mb,
    )


def _drop_object(uri: str) -> None:
    try:
        get_object_store().delete(uri)
    except Exception:  # noqa: BLE001 - an orphan object never fails the upload
        pass


@router.get("/tracking/runs/{run_id}/files")
def list_files(
    run_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> list[dict[str, Any]]:
    svc.code_run(db, user, run_id, "viewer")
    return [svc.file_view(f) for f in svc.files_of(db, run_id)]


def _stream(fp: Any) -> Iterator[bytes]:
    try:
        while chunk := fp.read(_CHUNK):
            yield chunk
    finally:
        close = getattr(fp, "close", None)
        if close is not None:
            close()


@router.get("/tracking/runs/{run_id}/files/{path:path}")
def download_file(
    run_id: str,
    path: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> StreamingResponse:
    """Download a file. Always an attachment of type ``application/octet-stream``."""
    svc.code_run(db, user, run_id, "viewer")
    row = db.scalar(
        select(TrackingFile).where(TrackingFile.run_id == run_id, TrackingFile.name == path)
    )
    if row is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "tracking_file_not_found", "file not found")
    safe = "".join(c if c.isascii() and (c.isalnum() or c in "-_.") else "_" for c in path.split("/")[-1])
    return StreamingResponse(
        _stream(get_object_store().open(row.uri)),
        media_type="application/octet-stream",
        headers={
            "Content-Disposition": f'attachment; filename="{safe or "file"}"',
            "Content-Length": str(row.size_bytes),
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, no-store",
        },
    )


# ------------------------------------------------------------------ models


@router.post("/tracking/runs/{run_id}/models", status_code=status.HTTP_201_CREATED)
def register_model(
    run_id: str,
    payload: ModelIn,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Turn an uploaded ONNX file into a workspace model, deployable like any other.

    Pickle and joblib files are refused: the server never loads files users
    send (a pickle runs code when loaded). Export the model to ONNX instead.
    """
    from pycaret_server.tracking import onnx_model

    _writes(request, user)
    run, _tr, ws = svc.code_run(db, user, run_id, "editor")
    from pycaret_server.api.project_access import require_workspace_writer

    require_workspace_writer(user, db, ws)
    name = clean_model_name(payload.name)
    row = db.scalar(
        select(TrackingFile).where(TrackingFile.run_id == run_id, TrackingFile.name == payload.file)
    )
    if row is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "tracking_file_not_found", "file not found")
    lower = row.name.lower()
    if lower.endswith(_PICKLE_SUFFIXES):
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "tracking_pickle_not_deployable",
            "pickle files are kept as downloads but cannot be deployed: export the model to ONNX",
        )
    if not lower.endswith(".onnx"):
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "tracking_model_format_unsupported",
            "only .onnx files can be registered as a model",
        )
    s = get_settings()
    if row.size_bytes > s.tracking_max_model_bytes:
        raise _too_large(s.tracking_max_model_bytes)
    data = get_object_store().get_bytes(row.uri)
    if data[:1] == b"\x80":  # a pickle with a misleading name: still never loaded
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "tracking_pickle_not_deployable",
            "pickle files are kept as downloads but cannot be deployed: export the model to ONNX",
        )
    try:
        info = onnx_model.inspect_onnx(data)
    except onnx_model.OnnxUnavailable as exc:
        raise ApiError(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "tracking_onnx_unavailable",
            "ONNX models cannot be registered on this server",
        ) from exc
    except onnx_model.OnnxRejected as exc:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "tracking_model_invalid",
            f"the ONNX file cannot be used as a model: {exc}",
            reason=str(exc),
        ) from exc
    columns = [c for c in (payload.input_columns or []) if isinstance(c, str) and c]
    if info.single_tensor and (
        not columns or (info.n_features is not None and len(columns) != info.n_features)
    ):
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "tracking_model_columns_required",
            "this model has one input tensor: send input_columns with one name per feature",
            n_features=info.n_features,
        )
    model = onnx_model.build(data, info, columns or None, payload.classes, payload.task)
    blob = pickle.dumps(model)
    store = get_object_store()
    uri = store.put_bytes(f"tracking/{ws}/{run.id}/model-{uuid.uuid4().hex}.pkl", blob)
    prior = db.scalar(
        select(Pipeline)
        .where(Pipeline.workspace_id == ws, Pipeline.name == name)
        .order_by(Pipeline.version.desc())
        .limit(1)
    )
    pipe = Pipeline(
        workspace_id=ws,
        name=name,
        description=payload.description,
        tags=["from-code", "onnx"],
        model_id="onnx",
        origin_run_id=run.id,
        stored_path=uri,
        sha256=svc.sha_of(blob),
        params={},
        family_id=(prior.family_id or prior.id) if prior else str(uuid.uuid4()),
        version=((prior.version or 1) + 1) if prior else 1,
        created_by=user.id,
    )
    db.add(pipe)
    db.commit()
    db.refresh(pipe)
    from pycaret_server.api.deployments import _serialise_pipeline

    return _serialise_pipeline(pipe, db)


# ----------------------------------------------------------------- compare


@router.get("/tracking/compare")
def compare_runs(
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    run_id: Annotated[list[str], Query(max_length=64)],
) -> dict[str, Any]:
    """Params diff, final metrics and metric series of 2 to 6 runs logged from code."""
    ids = list(dict.fromkeys(run_id))
    if not 2 <= len(ids) <= 6:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "tracking_compare_needs_runs",
            "pick between 2 and 6 runs to compare",
            min=2,
            max=6,
        )
    pairs: list[tuple[Run, TrackingRun]] = []
    for rid in ids:
        run, tr, _ws = svc.code_run(db, user, rid, "viewer")
        pairs.append((run, tr))
    return svc.compare(db, pairs)
