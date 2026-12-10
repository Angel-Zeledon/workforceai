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

import contextlib
import hashlib
import math
import mimetypes
import pickle
import tempfile
import threading
import uuid
from collections.abc import Iterator
from typing import Annotated, Any, BinaryIO

from fastapi import APIRouter, Depends, Query, Request, status
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from pycaret_server.api.project_access import require_project_role
from pycaret_server.auth import CurrentUser
from pycaret_server.auth.workspace_binding import bind_session, bound_workspace_id
from pycaret_server.billing.plans import check_storage_left
from pycaret_server.config import get_settings
from pycaret_server.db import (
    Experiment,
    Pipeline,
    Run,
    TrackingFile,
    TrackingRun,
    User,
    Workspace,
    get_db,
)
from pycaret_server.db import session as session_mod
from pycaret_server.errors import ApiError
from pycaret_server.model_names import clean_model_name
from pycaret_server.ratelimit import enforce_limit
from pycaret_server.storage import ObjectStoreError, get_object_store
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
    parent_run_id: str | None = Field(
        default=None, max_length=64, description="Run this one is nested under (same workspace)."
    )
    notes: str | None = Field(default=None, description="Markdown notes about the run.")
    repro: dict[str, Any] | None = Field(
        default=None,
        description=(
            "Provenance of the code that runs (git_commit, git_dirty, git_repo, data_hash, packages, "
            "python_version, platform, image_digest, seeds, hardware), recorded once with the run. "
            "A refused value never fails the run; the answer's `repro` says what happened."
        ),
    )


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


def _writes(request: Request, user: Any, points: int = 0) -> None:
    """Rate limit one tracking write; metric points are charged by the point, not by request."""
    s = get_settings()
    enforce_limit(
        request,
        "tracking:write",
        str(user.id),
        s.rate_limit_tracking_writes,
        s.rate_limit_tracking_writes_window_seconds,
    )
    if points > 0 and s.rate_limit_tracking_points > 0:
        # Blocks of 100 points; the subject is the API key when one is used.
        subject = str(getattr(request.state, "api_key_id", None) or user.id)
        per_window = max(1, s.rate_limit_tracking_points // 100)
        for _ in range(math.ceil(points / 100)):
            enforce_limit(request, "tracking:points", subject, per_window, 60)


def _reads(request: Request, user: Any) -> None:
    s = get_settings()
    enforce_limit(request, "tracking:read", str(user.id), s.rate_limit_tracking_reads, 60)


class _Slots:
    """Counts of work in flight in this process, with a coded 429 when a ceiling is reached."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._n: dict[Any, int] = {}

    @contextlib.contextmanager
    def take(self, key: Any, limit: int, what: str):  # noqa: ANN201
        with self._lock:
            if self._n.get(key, 0) >= limit:
                raise ApiError(
                    status.HTTP_429_TOO_MANY_REQUESTS,
                    "tracking_too_many_uploads",
                    f"too many {what} in progress, try again in a moment",
                    headers={"Retry-After": "5"},
                    what=what,
                )
            self._n[key] = self._n.get(key, 0) + 1
        try:
            yield
        finally:
            with self._lock:
                self._n[key] -= 1
                if self._n[key] <= 0:
                    del self._n[key]


_SLOTS = _Slots()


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
    if payload.params or payload.tags or payload.parent_run_id or payload.notes:
        try:
            if payload.parent_run_id or payload.notes:
                svc.set_parent(db, user, tr, payload.parent_run_id)
                if payload.notes:
                    svc.set_notes(tr, payload.notes)
                db.commit()
            svc.log_batch(
                db, run.id, params=payload.params.items(), tags=payload.tags.items()
            )
        except ApiError:
            # No half-created run when the first params are refused.
            svc.delete_rows_of_runs(db, [run.id])
            db.delete(db.get(Run, run.id))
            db.commit()
            raise
    repro_state = None
    if payload.repro:
        from pycaret_server.tracking.repro_hook import record_on_create

        repro_state = record_on_create(db, run, user.id, tr.workspace_id, payload.repro)
    db.refresh(tr)
    view = svc.run_view(db, run, tr)
    if repro_state is not None:
        view["repro"] = repro_state
    return view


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
    _writes(request, user, len(payload.metrics))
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
    _writes(request, user, len(payload.metrics))
    svc.code_run(db, user, run_id, "editor")
    return svc.log_batch(db, run_id, metrics=payload.metrics)


@router.get("/tracking/runs/{run_id}/metrics")
def metric_history(
    run_id: str,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    key: Annotated[str | None, Query(max_length=250, description="One metric; default all.")] = None,
    max_points: Annotated[int, Query(ge=2, le=5000)] = 1000,
) -> dict[str, Any]:
    """Points of each metric ordered by step (thinned to ``max_points`` per metric)."""
    _reads(request, user)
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
    svc.require_live_run(tr)
    svc.finish_run(db, run, payload.status, payload.end_time)
    return svc.run_view(db, run, tr)


# ------------------------------------------------------------------- files


def _prepare_upload(
    request: Request, db: Session, user: Any, run_id: str, declared: int | None
) -> dict[str, Any]:
    """Authorise and check the ceilings BEFORE the body is read; then give the session back."""
    _writes(request, user)
    run, _tr, ws = svc.code_run(db, user, run_id, "editor")
    svc.require_live_run(_tr)
    cap = svc.file_cap(db, ws)
    if declared is not None:
        if declared > cap:
            raise _too_large(cap)
        check_storage_left(db, ws, adding=declared)
        svc.check_workspace_bytes(db, ws, declared)
    ctx = {
        "run_id": run.id,
        "workspace_id": ws,
        "cap": cap,
        "user_id": user.id,
        "bound": bound_workspace_id(db),
        "dropped_superuser": not user.is_superuser,
    }
    db.rollback()  # no database connection is held while the body streams
    return ctx


def _spool(tmp: Any, sha: Any, blocks: list[bytes]) -> None:
    for blk in blocks:
        sha.update(blk)
        tmp.write(blk)


def _finalise_upload(ctx: dict[str, Any], path: str, size: int, digest: str, tmp: Any) -> dict[str, Any]:
    """Record the spooled file in a NEW short session, re-checking access and ceilings."""
    from pycaret_server.auth.scopes import drop_superuser_bypass

    s = get_settings()
    with session_mod.session_factory() as db:
        if ctx["bound"] is not None:
            bind_session(db, ctx["bound"])
        user = db.get(User, ctx["user_id"])
        if user is None or not user.is_active:
            raise ApiError(status.HTTP_401_UNAUTHORIZED, "user_inactive", "user not found or inactive")
        if ctx["dropped_superuser"]:
            drop_superuser_bypass(user)
        run, _tr, ws = svc.code_run(db, user, ctx["run_id"], "editor")
        svc.require_live_run(_tr)
        # One upload at a time per workspace decides the ceilings (no race between runs).
        db.execute(select(Workspace.id).where(Workspace.id == ws).with_for_update())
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
        extra = max(0, size - old_size)
        check_storage_left(db, ws, adding=extra)
        svc.check_workspace_bytes(db, ws, extra)
        tmp.seek(0)
        store = get_object_store()
        uri = store.put_file(f"tracking/{ws}/{run.id}/{uuid.uuid4().hex}", tmp)
        ctype = mimetypes.guess_type(path)[0] or "application/octet-stream"
        old_uri: str | None = None
        try:
            if old is None:
                row = TrackingFile(
                    run_id=run.id, name=path, uri=uri, size_bytes=size, sha256=digest, content_type=ctype
                )
                db.add(row)
                tr.file_count += 1
            else:
                row, old_uri = old, old.uri
                row.uri, row.size_bytes, row.sha256, row.content_type = uri, size, digest, ctype
            tr.file_bytes += size - old_size
            db.commit()
        except BaseException:
            db.rollback()
            _drop_object(uri)
            raise
        if old_uri:
            _drop_object(old_uri)  # only after the new row is committed
        db.refresh(row)
        return svc.file_view(row)


@router.put("/tracking/runs/{run_id}/files/{path:path}", status_code=status.HTTP_201_CREATED)
async def upload_file(
    run_id: str,
    path: str,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Upload a file as the raw request body; the same path replaces the earlier file.

    Access and ceilings are checked first (from ``Content-Length``), the body is then
    streamed to disk without holding a database connection, and the result is recorded
    in a new short transaction.
    """
    path = svc.clean_path(path)
    s = get_settings()
    declared_raw = request.headers.get("content-length", "")
    declared = int(declared_raw) if declared_raw.isascii() and declared_raw.isdigit() else None
    uid = str(user.id)
    with (
        _SLOTS.take(("upload", "all"), s.tracking_max_concurrent_uploads, "uploads"),
        _SLOTS.take(("upload", uid), s.tracking_max_concurrent_uploads_per_user, "uploads"),
    ):
        ctx = await run_in_threadpool(_prepare_upload, request, db, user, run_id, declared)
        cap = ctx["cap"]
        sha = hashlib.sha256()
        size = 0
        pending: list[bytes] = []
        pending_bytes = 0
        with tempfile.TemporaryFile() as tmp:
            async for chunk in request.stream():
                size += len(chunk)
                if size > cap:
                    raise _too_large(cap)
                pending.append(chunk)
                pending_bytes += len(chunk)
                if pending_bytes >= 1024 * 1024:
                    await run_in_threadpool(_spool, tmp, sha, pending)
                    pending, pending_bytes = [], 0
            if pending:
                await run_in_threadpool(_spool, tmp, sha, pending)
            if size == 0:
                raise ApiError(
                    status.HTTP_422_UNPROCESSABLE_CONTENT,
                    "tracking_file_empty",
                    "the request body is empty; send the file's bytes as the body",
                )
            return await run_in_threadpool(_finalise_upload, ctx, path, size, sha.hexdigest(), tmp)


def cfg_versions() -> int:
    return get_settings().tracking_max_model_versions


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
    try:
        fp = get_object_store().open(row.uri)
    except (ObjectStoreError, FileNotFoundError, OSError) as exc:
        raise ApiError(
            status.HTTP_404_NOT_FOUND, "tracking_file_not_found", "file not found"
        ) from exc
    safe = "".join(c if c.isascii() and (c.isalnum() or c in "-_.") else "_" for c in path.split("/")[-1])
    return StreamingResponse(
        _stream(fp),
        media_type="application/octet-stream",
        headers={
            "Content-Disposition": f'attachment; filename="{safe or "file"}"',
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
    _writes(request, user)
    from pycaret_server.tracking import onnx_check

    onnx_check.require_enabled()
    run, _tr, ws = svc.code_run(db, user, run_id, "editor")
    from pycaret_server.api.project_access import require_workspace_writer

    require_workspace_writer(user, db, ws)
    cfg = get_settings()
    enforce_limit(request, "tracking:models", ws, cfg.rate_limit_tracking_models, 3600)
    with _SLOTS.take(("register",), cfg.tracking_max_concurrent_registrations, "registrations"):
        return _register(db, user, run, ws, payload)


def _register(db: Session, user: Any, run: Run, ws: str, payload: ModelIn) -> dict[str, Any]:
    from pycaret_server.tracking import onnx_model

    run_id = run.id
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
    try:
        data = get_object_store().get_bytes(row.uri)
    except (ObjectStoreError, FileNotFoundError, OSError) as exc:
        raise ApiError(
            status.HTTP_404_NOT_FOUND, "tracking_file_not_found", "file not found"
        ) from exc
    if data[:1] == b"\x80":  # a pickle with a misleading name: still never loaded
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "tracking_pickle_not_deployable",
            "pickle files are kept as downloads but cannot be deployed: export the model to ONNX",
        )
    try:
        kept = int(
            db.scalar(
                select(func.count())
                .select_from(Pipeline)
                .where(Pipeline.workspace_id == ws, Pipeline.model_id == "onnx")
            )
            or 0
        )
        info = onnx_model.inspect_onnx(data, user_key=str(user.id), kept_models=kept)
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
    digest = svc.sha_of(blob)
    # One registration at a time per workspace decides the ceilings.
    db.execute(select(Workspace.id).where(Workspace.id == ws).with_for_update())
    prior = db.scalar(
        select(Pipeline)
        .where(Pipeline.workspace_id == ws, Pipeline.name == name)
        .order_by(Pipeline.version.desc())
        .limit(1)
    )
    if prior is not None and prior.sha256 == digest:
        from pycaret_server.api.deployments import _serialise_pipeline

        return _serialise_pipeline(prior, db)  # the same model again: no new blob, no new version
    versions = int(
        db.scalar(
            select(func.count())
            .select_from(Pipeline)
            .where(Pipeline.workspace_id == ws, Pipeline.name == name)
        )
        or 0
    )
    if versions >= cfg_versions():
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "tracking_workspace_limit",
            f"this model already has {versions} versions, the limit for models logged from code",
            what="model versions",
            max=cfg_versions(),
        )
    check_storage_left(db, ws, adding=len(blob))
    svc.check_workspace_bytes(db, ws, len(blob))
    store = get_object_store()
    uri = store.put_bytes(f"tracking/{ws}/{run.id}/model-{uuid.uuid4().hex}.pkl", blob)
    tr = svc.lock_tracking_run(db, run.id)
    tr.file_bytes += len(blob)  # counted like any file of the run
    pipe = Pipeline(
        workspace_id=ws,
        name=name,
        description=payload.description,
        tags=["from-code", "onnx"],
        model_id="onnx",
        origin_run_id=run.id,
        stored_path=uri,
        sha256=digest,
        params={},
        family_id=(prior.family_id or prior.id) if prior else str(uuid.uuid4()),
        version=((prior.version or 1) + 1) if prior else 1,
        created_by=user.id,
    )
    db.add(pipe)
    try:
        db.commit()
    except BaseException:
        db.rollback()
        _drop_object(uri)
        raise
    db.refresh(pipe)
    from pycaret_server.api.deployments import _serialise_pipeline

    return _serialise_pipeline(pipe, db)


# ----------------------------------------------------------------- compare


@router.get("/tracking/compare")
def compare_runs(
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    run_id: Annotated[list[str], Query(max_length=64)],
) -> dict[str, Any]:
    """Params diff, final metrics and metric series of 2 to 20 runs logged from code."""
    _reads(request, user)
    ids = list(dict.fromkeys(run_id))
    top = get_settings().tracking_max_compare_runs
    if not 2 <= len(ids) <= top:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "tracking_compare_needs_runs",
            f"pick between 2 and {top} runs to compare",
            min=2,
            max=top,
        )
    pairs: list[tuple[Run, TrackingRun]] = []
    for rid in ids:
        run, tr, _ws = svc.code_run(db, user, rid, "viewer")
        pairs.append((run, tr))
    max_points = 500 if len(pairs) <= 6 else 200
    return svc.compare(db, pairs, max_points=max_points)
