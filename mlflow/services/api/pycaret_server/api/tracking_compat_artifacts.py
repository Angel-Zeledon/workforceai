"""Artifact service of the MLflow REST protocol: ``/api/2.0/mlflow-artifacts/artifacts``.

A client that logs files through an ``mlflow-artifacts:/`` URI talks to this API
instead of an object store:

  GET    /artifacts?path=<dir>         list one folder level
  GET    /artifacts/<path>             download a file (a folder path lists it)
  PUT    /artifacts/<path>             upload a file (the raw body is the file)
  DELETE /artifacts/<path>             delete a file, or every file under a folder

Paths: ``<experiment_id>/<run_id>/artifacts/<file>`` for the files of a run and
``<experiment_id>/models/<model_id>/artifacts/<file>`` for those of a logged model.
The experiment id must match the run or model. Files are the same rows the native
``/api/v1/tracking`` routes use, so caps, quotas and the Files tab apply alike.
Multipart upload sessions are not offered (a client falls back to one PUT).
"""

from __future__ import annotations

import json
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Request, status
from fastapi.responses import Response, StreamingResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server.api.tracking import (
    _drop_object,
    _finalise_upload,
    _prepare_upload,
    _reads,
    _writes,
)
from pycaret_server.api.tracking_compat import _ProtocolRoute, file_entries
from pycaret_server.api.tracking_v2 import (
    _finalise_model_upload,
    _prepare_model_upload,
    attachment,
    stream_upload,
)
from pycaret_server.auth.deps import BearerKeyUser
from pycaret_server.db import (
    Run,
    TrackingFile,
    TrackingLoggedModel,
    TrackingModelFile,
    TrackingRun,
    get_db,
)
from pycaret_server.errors import ApiError
from pycaret_server.tracking import service as svc

router = APIRouter(
    prefix="/api/2.0/mlflow-artifacts/artifacts", tags=["tracking-compat"], route_class=_ProtocolRoute
)
Db = Annotated[Session, Depends(get_db)]


def parse_path(path: str) -> tuple[str, str, str, str]:
    """``(kind, experiment_id, run_or_model_id, relative path)`` of an artifact path."""
    segs = path.strip("/").split("/") if path.strip("/") else []
    if len(segs) >= 4 and segs[1] == "traces" and segs[3] == "artifacts":
        return "trace", segs[0], segs[2], "/".join(segs[4:])
    if len(segs) >= 4 and segs[1] == "models" and segs[3] == "artifacts":
        return "model", segs[0], segs[2], "/".join(segs[4:])
    if len(segs) >= 3 and segs[1] not in ("models", "traces") and segs[2] == "artifacts":
        return "run", segs[0], segs[1], "/".join(segs[3:])
    raise ApiError(
        status.HTTP_400_BAD_REQUEST,
        "tracking_artifact_uri_invalid",
        "an artifact path looks like <experiment>/<run>/artifacts/<file> or "
        "<experiment>/models/<model>/artifacts/<file>",
    )


def _run_of(db: Session, user: Any, exp_id: str, run_id: str, role: str) -> tuple[Run, TrackingRun]:
    run, tr, _ws = svc.code_run(db, user, run_id, role)
    if run.experiment_id != exp_id:
        raise ApiError(status.HTTP_404_NOT_FOUND, "run_not_found", "run not found")
    return run, tr


def _model_of(db: Session, user: Any, exp_id: str, model_id: str, role: str) -> TrackingLoggedModel:
    m = svc.logged_model(db, user, model_id, role)
    if m.experiment_id != exp_id or m.deleted_at is not None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "tracking_model_not_found", "model not found")
    return m


def _trace_of(db: Session, user: Any, exp_id: str, client_id: str, role: str) -> tuple[Any, Any]:
    from pycaret_server.genai_compat import traces as tr

    ct, gt = tr.find(db, user, client_id, role)
    if ct.experiment_id != exp_id:
        raise ApiError(status.HTTP_404_NOT_FOUND, "genai_compat_trace_not_found", "trace not found")
    return ct, gt


def _names(db: Session, kind: str, target: str) -> list[tuple[str, int]]:
    if kind == "run":
        return [(f.name, f.size_bytes) for f in svc.files_of(db, target)]
    return [(f.name, f.size_bytes) for f in svc.model_files(db, target)]


def _under(names: list[tuple[str, int]], rel: str) -> list[str]:
    return [n for n, _s in names if n == rel or n.startswith(rel + "/")]


def _list(db: Session, user: Any, path: str) -> dict[str, Any]:
    segs = path.strip("/").split("/") if path.strip("/") else []
    if len(segs) == 2 and segs[1] not in ("models", "traces"):  # <experiment>/<run>: the one folder inside
        _run_of(db, user, segs[0], segs[1], "viewer")
        return {"files": [{"path": "artifacts", "is_dir": True}]}
    kind, exp_id, target, rel = parse_path(path)
    if kind == "trace":
        _trace_of(db, user, exp_id, target, "viewer")
        return {"files": [{"path": rel.rstrip("/") + "/traces.json" if rel else "traces.json", "is_dir": False}] if rel in ("", "traces.json") else []}
    if kind == "run":
        _run_of(db, user, exp_id, target, "viewer")
    else:
        _model_of(db, user, exp_id, target, "viewer")
    items = svc.list_dir(_names(db, kind, target), rel)
    return {"files": file_entries(items, name_only=True)}


@router.get("", summary="List one folder of the artifact store")
def list_artifacts(
    request: Request,
    user: BearerKeyUser,
    db: Db,
    path: Annotated[str | None, Query(max_length=1024)] = None,
) -> dict[str, Any]:
    """The folder ``path`` (``<experiment>/<run>/artifacts/<folder>``); no path lists nothing."""
    _reads(request, user)
    if not path or not path.strip("/"):
        return {"files": []}
    return _list(db, user, path)


@router.get("/{path:path}", summary="Download an artifact (or list a folder)")
def get_artifact(path: str, request: Request, user: BearerKeyUser, db: Db) -> Any:
    """The file as an attachment of type ``application/octet-stream``; a folder path lists it."""
    _reads(request, user)
    if not path.strip("/"):
        return {"files": []}
    kind, exp_id, target, rel = parse_path(path)
    if kind == "trace":
        from pycaret_server.genai_compat import traces as tr

        ct, gt = _trace_of(db, user, exp_id, target, "viewer")
        if rel != "traces.json":
            return _list(db, user, path)
        data = json.dumps(tr.spans_to_json(db, ct, gt)).encode()
        return Response(data, media_type="application/octet-stream",
                        headers={"Content-Disposition": 'attachment; filename="traces.json"'})
    if kind == "run":
        _run_of(db, user, exp_id, target, "viewer")
    else:
        _model_of(db, user, exp_id, target, "viewer")
    if not rel:
        return _list(db, user, path)
    names = _names(db, kind, target)
    if kind == "run":
        row: Any = db.scalar(
            select(TrackingFile).where(TrackingFile.run_id == target, TrackingFile.name == rel)
        )
    else:
        row = db.scalar(
            select(TrackingModelFile).where(TrackingModelFile.model_id == target, TrackingModelFile.name == rel)
        )
    if row is None:
        if _under(names, rel):
            return _list(db, user, path)
        raise ApiError(status.HTTP_404_NOT_FOUND, "tracking_file_not_found", "file not found")
    resp: StreamingResponse = attachment(row.uri, rel)
    return resp


async def _put_trace(
    path: str, request: Request, user: Any, db: Session, exp_id: str, client_id: str, rel: str
) -> dict[str, Any]:
    """``traces.json`` of a trace: its spans are stored as GenAI spans (the only file kept)."""
    from fastapi.concurrency import run_in_threadpool

    from pycaret_server.api.genai_compat import store_trace_data
    from pycaret_server.api.genai_traces import _read_body

    _writes(request, user)
    if rel != "traces.json":
        raise ApiError(status.HTTP_400_BAD_REQUEST, "genai_compat_invalid", "only traces.json is kept for a trace")
    ct, gt = _trace_of(db, user, exp_id, client_id, "editor")
    body = await _read_body(request)
    await run_in_threadpool(store_trace_data, db, user, ct, gt, body)
    return {}


@router.put("/{path:path}", summary="Upload an artifact (the raw body is the file)")
async def put_artifact(path: str, request: Request, user: BearerKeyUser, db: Db) -> dict[str, Any]:
    """The same path replaces the earlier file. Caps and quotas are those of the native upload."""
    kind, exp_id, target, rel = parse_path(path)
    if kind == "trace":
        return await _put_trace(path, request, user, db, exp_id, target, rel)
    rel = svc.clean_path(rel)

    def prepare(req: Request, session: Session, who: Any, target_id: str, declared: int | None) -> dict[str, Any]:
        if kind == "run":
            _run_of(session, who, exp_id, target_id, "editor")
            return _prepare_upload(req, session, who, target_id, declared)
        _model_of(session, who, exp_id, target_id, "editor")
        return _prepare_model_upload(req, session, who, target_id, declared)

    finalise = _finalise_upload if kind == "run" else _finalise_model_upload
    await stream_upload(request, prepare, finalise, db, user, target, rel)
    return {}


@router.delete("/{path:path}", summary="Delete an artifact (or every file under a folder)")
def delete_artifact(path: str, request: Request, user: BearerKeyUser, db: Db) -> dict[str, Any]:
    _writes(request, user)
    kind, exp_id, target, rel = parse_path(path)
    if kind == "trace":
        _trace_of(db, user, exp_id, target, "editor")
        raise ApiError(status.HTTP_400_BAD_REQUEST, "genai_compat_invalid", "delete a trace with delete-traces")
    rel = svc.clean_path(rel)
    if kind == "run":
        _run, tr = _run_of(db, user, exp_id, target, "editor")
        svc.require_live_run(tr)
        doomed = _under(_names(db, kind, target), rel)
        if not doomed:
            raise ApiError(status.HTTP_404_NOT_FOUND, "tracking_file_not_found", "file not found")
        for name in doomed:
            _drop_object(svc.delete_run_file(db, tr, name))
    else:
        m = _model_of(db, user, exp_id, target, "editor")
        doomed = _under(_names(db, kind, target), rel)
        if not doomed:
            raise ApiError(status.HTTP_404_NOT_FOUND, "tracking_file_not_found", "file not found")
        for name in doomed:
            _drop_object(svc.delete_model_file(db, m, name))
    return {}
