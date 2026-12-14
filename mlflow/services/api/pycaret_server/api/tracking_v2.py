"""Tracking at parity: experiments lifecycle, nested runs, notes, search, inputs, artifacts, models.

Routes under ``/api/v1/tracking`` (tag ``tracking``), next to the core ones in
``api/tracking.py``:

  GET    /tracking/experiments                     list (workspace or project; active/deleted/all)
  PATCH  /tracking/experiments/{id}                rename, description, tags
  DELETE /tracking/experiments/{id}                soft delete; POST .../restore
  GET    /tracking/experiments/{id}/models         logged models of an experiment
  PATCH  /tracking/runs/{id}                       name, notes, parent
  DELETE /tracking/runs/{id}                       soft delete; POST .../restore
  DELETE /tracking/runs/{id}/tags/{key}
  POST   /tracking/runs/search                     filter language, order by, pages
  POST   /tracking/runs/{id}/inputs                datasets the run used
  GET    /tracking/runs/{id}/artifacts             one folder level of the run's files
  DELETE /tracking/runs/{id}/files/{path}
  GET    /tracking/runs/{id}/files-url/{path}      presigned URL when the store signs
  GET    /tracking/runs/{id}/preview/{path}        image / CSV / JSON / text / HTML / matrix
  GET    /tracking/runs/{id}/raw/{path}            inline raster images and audio only
  GET    /tracking/runs/{id}/table/{path}          logged table: filter, sort, page
  POST   /tracking/models                          log a model (files follow, then finalize)
  ...    /tracking/models/{id}[/files|/artifacts|/finalize|/register]

The server never loads a model file: registering a logged model makes a registry
version marked not deployable.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import mimetypes
import tempfile
import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Request, status
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from pycaret_server.api.project_access import require_project_role
from pycaret_server.api.tracking import (
    _SLOTS,
    _drop_object,
    _reads,
    _stream,
    _too_large,
    _writes,
)
from pycaret_server.auth import CurrentUser
from pycaret_server.auth.workspace_binding import bind_session, bound_workspace_id
from pycaret_server.billing.plans import check_storage_left
from pycaret_server.config import get_settings
from pycaret_server.db import (
    Experiment,
    Project,
    Run,
    TrackingLoggedModel,
    TrackingModelFile,
    TrackingRun,
    User,
    Workspace,
    get_db,
)
from pycaret_server.db import session as session_mod
from pycaret_server.errors import ApiError
from pycaret_server.storage import ObjectStoreError, get_object_store
from pycaret_server.tracking import search as search_mod
from pycaret_server.tracking import service as svc

router = APIRouter(tags=["tracking"])
Db = Annotated[Session, Depends(get_db)]

_RASTER = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".webp": "image/webp",
}
_AUDIO = {
    ".wav": "audio/wav",
    ".mp3": "audio/mpeg",
    ".ogg": "audio/ogg",
    ".opus": "audio/ogg",
    ".flac": "audio/flac",
    ".m4a": "audio/mp4",
}
_TEXT = (
    ".txt", ".log", ".md", ".yaml", ".yml", ".py", ".ini", ".cfg", ".toml", ".xml", ".svg",
    ".sh", ".r", ".sql", ".ipynb", ".jsonl", ".tsv",
)
_MAX_PREVIEW_COLS = 50


# ------------------------------------------------------------------ schemas


class ExperimentPatch(BaseModel):
    name: str | None = Field(default=None, max_length=128)
    description: str | None = Field(default=None, max_length=5000)
    tags: dict[str, Any] | None = Field(default=None, description="Merged; a null value removes a tag.")


class RunPatch(BaseModel):
    name: str | None = Field(default=None, max_length=256)
    notes: str | None = Field(default=None, description="Markdown notes; empty clears them.")
    parent_run_id: str | None = Field(default=None, max_length=64)
    clear_parent: bool = False


class SearchIn(BaseModel):
    experiment_ids: list[str] = Field(default_factory=list, max_length=50)
    project_id: str | None = Field(default=None, max_length=64)
    workspace_id: str | None = Field(default=None, max_length=64)
    filter: str | None = Field(default=None, max_length=4000, description="e.g. metrics.auc > 0.8 AND params.model = 'xgb'")
    order_by: list[str] = Field(default_factory=list, max_length=5)
    max_results: int = Field(default=100, ge=1, le=1000)
    page_token: str | None = Field(default=None, max_length=512)
    view: str = Field(default="active", pattern="^(active|deleted|all)$")
    include: list[str] = Field(default_factory=lambda: ["params", "tags", "metrics"])


class InputsIn(BaseModel):
    datasets: list[dict[str, Any]] = Field(max_length=100)


class ModelIn(BaseModel):
    experiment_id: str | None = Field(default=None, max_length=64)
    run_id: str | None = Field(default=None, max_length=64)
    name: str = Field(min_length=1, max_length=256)
    flavor: str | None = Field(default=None, max_length=64)
    model_type: str | None = Field(default=None, max_length=64)
    signature: dict[str, Any] | None = None
    input_example: Any = None
    params: dict[str, Any] = Field(default_factory=dict)
    tags: dict[str, Any] = Field(default_factory=dict)


class FinalizeIn(BaseModel):
    status: str = Field(default="ready", description="ready | failed")


class RegisterIn(BaseModel):
    registered_model_name: str = Field(min_length=1, max_length=128)
    description: str | None = Field(default=None, max_length=2000)
    tags: dict[str, Any] = Field(default_factory=dict)


# ------------------------------------------------------------- experiments


@router.get("/tracking/experiments", summary="List tracking experiments")
def list_experiments(
    request: Request,
    user: CurrentUser,
    db: Db,
    workspace_id: Annotated[str | None, Query(max_length=64)] = None,
    project_id: Annotated[str | None, Query(max_length=64)] = None,
    view: Annotated[str, Query(pattern="^(active|deleted|all)$")] = "active",
) -> list[dict[str, Any]]:
    """Experiments holding runs logged from code, of one project or a whole workspace."""
    _reads(request, user)
    if project_id:
        require_project_role(db, user, project_id, "viewer")
        project = db.get(Project, project_id)
        assert project is not None
        ids = svc.readable_experiment_ids(db, user, project.workspace_id, project_id)
    elif workspace_id:
        from pycaret_server.api.workspaces import _require_access

        _require_access(user, db, workspace_id)
        ids = svc.readable_experiment_ids(db, user, workspace_id)
    else:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "tracking_scope_required",
            "send a workspace_id or a project_id",
        )
    if not ids:
        return []
    counts = dict(
        db.execute(
            select(Run.experiment_id, func.count(Run.id))
            .join(TrackingRun, TrackingRun.run_id == Run.id)
            .where(Run.experiment_id.in_(ids), TrackingRun.deleted_at.is_(None))
            .group_by(Run.experiment_id)
        ).all()
    )
    out = []
    for exp in db.scalars(select(Experiment).where(Experiment.id.in_(ids)).order_by(Experiment.name)):
        view_ = svc.experiment_view(db, exp, counts.get(exp.id, 0))
        if view == "all" or (view == "deleted") == view_["deleted"]:
            out.append(view_)
    return out


@router.patch("/tracking/experiments/{experiment_id}", summary="Rename or tag an experiment")
def patch_experiment(
    experiment_id: str, payload: ExperimentPatch, request: Request, user: CurrentUser, db: Db
) -> dict[str, Any]:
    _writes(request, user)
    exp = svc.experiment_for_write(db, user, experiment_id)
    if payload.name is not None:
        svc.rename_experiment(db, exp, payload.name)
    if payload.description is not None:
        exp.description = svc.clean_value("description", payload.description, "tag") or None
        db.commit()
    if payload.tags:
        svc.set_experiment_tags(db, exp, payload.tags)
    return svc.experiment_view(db, exp)


@router.delete(
    "/tracking/experiments/{experiment_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete an experiment (it can be restored)",
)
def delete_experiment(experiment_id: str, request: Request, user: CurrentUser, db: Db) -> None:
    _writes(request, user)
    exp = svc.experiment_for_write(db, user, experiment_id)
    svc.set_experiment_deleted(db, exp, True)


@router.post("/tracking/experiments/{experiment_id}/restore", summary="Restore a deleted experiment")
def restore_experiment(experiment_id: str, request: Request, user: CurrentUser, db: Db) -> dict[str, Any]:
    _writes(request, user)
    exp = svc.experiment_for_write(db, user, experiment_id)
    svc.set_experiment_deleted(db, exp, False)
    return svc.experiment_view(db, exp)


@router.get("/tracking/experiments/{experiment_id}/models", summary="Models logged in an experiment")
def experiment_models(experiment_id: str, request: Request, user: CurrentUser, db: Db) -> list[dict[str, Any]]:
    _reads(request, user)
    exp = svc.experiment_for_read(db, user, experiment_id)
    rows = db.scalars(
        select(TrackingLoggedModel)
        .where(TrackingLoggedModel.experiment_id == exp.id, TrackingLoggedModel.deleted_at.is_(None))
        .order_by(TrackingLoggedModel.created_at.desc())
    )
    return [svc.model_view(db, m, files=False) for m in rows]


# -------------------------------------------------------------------- runs


@router.patch("/tracking/runs/{run_id}", summary="Rename a run, edit its notes or parent")
def patch_run(run_id: str, payload: RunPatch, request: Request, user: CurrentUser, db: Db) -> dict[str, Any]:
    _writes(request, user)
    run, tr, _ws = svc.code_run(db, user, run_id, "editor")
    svc.require_live_run(tr)
    if payload.name is not None:
        tr.name = svc.clean_name(payload.name, "run")
    if payload.notes is not None:
        svc.set_notes(tr, payload.notes)
    if payload.clear_parent:
        svc.set_parent(db, user, tr, None)
    elif payload.parent_run_id:
        svc.set_parent(db, user, tr, payload.parent_run_id)
    db.commit()
    return svc.run_view(db, run, tr)


@router.delete(
    "/tracking/runs/{run_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a run (it can be restored)",
)
def delete_run(run_id: str, request: Request, user: CurrentUser, db: Db) -> None:
    _writes(request, user)
    _run, tr, _ws = svc.code_run(db, user, run_id, "editor")
    svc.set_run_deleted(db, tr, True)


@router.post("/tracking/runs/{run_id}/restore", summary="Restore a deleted run")
def restore_run(run_id: str, request: Request, user: CurrentUser, db: Db) -> dict[str, Any]:
    _writes(request, user)
    run, tr, _ws = svc.code_run(db, user, run_id, "editor")
    svc.set_run_deleted(db, tr, False)
    return svc.run_view(db, run, tr)


@router.delete(
    "/tracking/runs/{run_id}/tags/{key:path}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Remove a tag from a run",
)
def delete_run_tag(run_id: str, key: str, request: Request, user: CurrentUser, db: Db) -> None:
    _writes(request, user)
    _run, tr, _ws = svc.code_run(db, user, run_id, "editor")
    svc.require_live_run(tr)
    svc.delete_tag(db, tr, key)


def search_scope(db: Session, user: Any, body: SearchIn) -> list[str]:
    """Experiment ids the search covers, every one readable by the caller."""
    if body.experiment_ids:
        return [svc.experiment_for_read(db, user, e).id for e in dict.fromkeys(body.experiment_ids)]
    if body.project_id:
        require_project_role(db, user, body.project_id, "viewer")
        project = db.get(Project, body.project_id)
        assert project is not None
        return svc.readable_experiment_ids(db, user, project.workspace_id, body.project_id)
    if body.workspace_id:
        from pycaret_server.api.workspaces import _require_access

        _require_access(user, db, body.workspace_id)
        return svc.readable_experiment_ids(db, user, body.workspace_id)
    raise ApiError(
        status.HTTP_422_UNPROCESSABLE_CONTENT,
        "tracking_scope_required",
        "send a workspace_id or a project_id",
    )


def hydrate_runs(db: Session, run_ids: list[str], include: list[str]) -> list[dict[str, Any]]:
    """Search rows for ``run_ids`` in order (a few queries for the whole page)."""
    if not run_ids:
        return []
    runs = {r.id: r for r in db.scalars(select(Run).where(Run.id.in_(run_ids)))}
    trs = {t.run_id: t for t in db.scalars(select(TrackingRun).where(TrackingRun.run_id.in_(run_ids)))}
    params = svc.kv_of_many(db, run_ids, "param") if "params" in include else {}
    tags = svc.kv_of_many(db, run_ids, "tag") if "tags" in include else {}
    metrics = svc.latest_metrics_of(db, run_ids) if "metrics" in include else {}
    children = dict(
        db.execute(
            select(TrackingRun.parent_run_id, func.count())
            .where(TrackingRun.parent_run_id.in_(run_ids), TrackingRun.deleted_at.is_(None))
            .group_by(TrackingRun.parent_run_id)
        ).all()
    )
    out = []
    for rid in run_ids:
        run, tr = runs.get(rid), trs.get(rid)
        if run is None or tr is None:
            continue
        out.append(
            {
                "id": run.id,
                "name": tr.name,
                "experiment_id": run.experiment_id,
                "status": run.status,
                "started_at": run.started_at,
                "finished_at": run.finished_at,
                "duration_ms": run.duration_ms,
                "parent_run_id": tr.parent_run_id,
                "children": int(children.get(rid, 0)),
                "created_by": run.created_by,
                "deleted": tr.deleted_at is not None,
                "params": params.get(rid, {}),
                "tags": tags.get(rid, {}),
                "metrics": metrics.get(rid, {}),
            }
        )
    return out


@router.post("/tracking/runs/search", summary="Search runs logged from code")
def search_runs(payload: SearchIn, request: Request, user: CurrentUser, db: Db) -> dict[str, Any]:
    """Filter (``metrics.auc > 0.8 AND params.model = 'xgb'``), order and page through runs."""
    _reads(request, user)
    ids = search_scope(db, user, payload)
    if not ids:
        return {"runs": [], "next_page_token": None, "total": 0}
    res = search_mod.search_runs(
        db,
        experiment_ids=ids,
        filter_string=payload.filter,
        order_by=payload.order_by or None,
        max_results=min(payload.max_results, get_settings().tracking_max_search_results),
        page_token=payload.page_token,
        view=payload.view,
    )
    return {
        "runs": hydrate_runs(db, res.run_ids, payload.include),
        "next_page_token": res.next_page_token,
        "total": res.total,
    }


@router.post("/tracking/runs/{run_id}/inputs", summary="Record the datasets a run used")
def log_inputs(run_id: str, payload: InputsIn, request: Request, user: CurrentUser, db: Db) -> dict[str, Any]:
    _writes(request, user)
    _run, tr, _ws = svc.code_run(db, user, run_id, "editor")
    svc.require_live_run(tr)
    added = svc.log_inputs(db, tr, payload.datasets)
    return {"added": added, "inputs": svc.inputs_of(db, run_id)}


# --------------------------------------------------------------- artifacts


@router.get("/tracking/runs/{run_id}/artifacts", summary="Browse a run's files one folder at a time")
def browse_artifacts(
    run_id: str,
    request: Request,
    user: CurrentUser,
    db: Db,
    path: Annotated[str | None, Query(max_length=512)] = None,
) -> dict[str, Any]:
    _reads(request, user)
    svc.code_run(db, user, run_id, "viewer")
    names = [(f.name, f.size_bytes) for f in svc.files_of(db, run_id)]
    return {"path": (path or "").strip("/"), "items": svc.list_dir(names, path)}


@router.delete(
    "/tracking/runs/{run_id}/files/{path:path}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a file of a run",
)
def delete_file(run_id: str, path: str, request: Request, user: CurrentUser, db: Db) -> None:
    _writes(request, user)
    _run, tr, _ws = svc.code_run(db, user, run_id, "editor")
    svc.require_live_run(tr)
    uri = svc.delete_run_file(db, tr, path)
    _drop_object(uri)


def file_url(uri: str, api_path: str) -> dict[str, Any]:
    """A presigned object-store URL when the store signs one, else the API download path."""
    seconds = get_settings().tracking_presign_seconds
    try:
        url = get_object_store().presigned_url(uri, expires_in=seconds)
    except Exception:  # noqa: BLE001 - signing is an optimisation; the API path always works
        url = None
    if url:
        return {"url": url, "expires_in": seconds, "direct": True}
    return {"url": api_path, "expires_in": None, "direct": False}


@router.get("/tracking/runs/{run_id}/files-url/{path:path}", summary="Download link of a run file")
def run_file_url(run_id: str, path: str, request: Request, user: CurrentUser, db: Db) -> dict[str, Any]:
    """A presigned link (S3-compatible stores) good for a few minutes, else the API path."""
    _reads(request, user)
    svc.code_run(db, user, run_id, "viewer")
    row = svc.run_file(db, run_id, path)
    quoted = "/".join(_quote(p) for p in path.split("/"))
    return file_url(row.uri, f"/api/v1/tracking/runs/{run_id}/files/{quoted}")


def _quote(part: str) -> str:
    from urllib.parse import quote

    return quote(part, safe="")


def _read_head(uri: str, limit: int) -> tuple[bytes, bool]:
    """The first ``limit`` bytes of an object and whether there was more."""
    try:
        fp = get_object_store().open(uri)
    except (ObjectStoreError, FileNotFoundError, OSError) as exc:
        raise ApiError(status.HTTP_404_NOT_FOUND, "tracking_file_not_found", "file not found") from exc
    try:
        data = fp.read(limit + 1)
    finally:
        close = getattr(fp, "close", None)
        if close is not None:
            close()
    return data[:limit], len(data) > limit


def _decode(data: bytes) -> str | None:
    if b"\x00" in data[:8192]:
        return None
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError as exc:
        if exc.start > len(data) - 4:  # cut in the middle of a character at the limit
            return data[: exc.start].decode("utf-8", errors="replace")
        return None


def preview_of(name: str, size: int, data: bytes, truncated: bool) -> dict[str, Any]:
    """What the browser shows for a file: never HTML to render as the app, never scripts."""
    lower = name.lower()
    ext = "." + lower.rsplit(".", 1)[-1] if "." in lower.split("/")[-1] else ""
    base: dict[str, Any] = {"path": name, "size_bytes": size, "truncated": truncated}
    if ext in _RASTER:
        return {**base, "kind": "image", "content_type": _RASTER[ext], "truncated": False}
    if ext in _AUDIO:
        return {**base, "kind": "audio", "content_type": _AUDIO[ext], "truncated": False}
    text = _decode(data)
    if text is None:
        return {**base, "kind": "binary"}
    if ext in (".csv", ".tsv"):
        return {**base, **_csv_preview(text, "\t" if ext == ".tsv" else ",", truncated), "queryable": True}
    if ext == ".json" and truncated and text.lstrip()[:20].replace(" ", "").startswith('{"columns"'):
        return {**base, "kind": "table", "queryable": True}  # a big logged table: the query route reads it
    if ext in (".jsonl", ".ndjson"):
        return {**base, "kind": "table", "queryable": True}
    if ext == ".json" and not truncated:
        try:
            parsed = json.loads(text)
        except ValueError:
            return {**base, "kind": "text", "text": text}
        if (
            isinstance(parsed, dict)
            and isinstance(parsed.get("labels"), list)
            and isinstance(parsed.get("matrix"), list)
            and all(isinstance(r, list) for r in parsed["matrix"])
        ):
            return {**base, "kind": "confusion_matrix", "labels": parsed["labels"], "matrix": parsed["matrix"]}
        if isinstance(parsed, dict) and isinstance(parsed.get("columns"), list) and isinstance(parsed.get("data"), list):
            return {**base, "kind": "table", "queryable": True}
        return {**base, "kind": "json", "data": parsed}
    if ext in (".html", ".htm"):
        return {**base, "kind": "html", "text": text}
    return {**base, "kind": "text", "text": text}


def _csv_preview(text: str, delimiter: str, truncated: bool) -> dict[str, Any]:
    s = get_settings()
    lines = text.splitlines()
    if truncated and lines:
        lines = lines[:-1]  # the last line may be cut
    reader = csv.reader(io.StringIO("\n".join(lines)), delimiter=delimiter)
    rows: list[list[str]] = []
    columns: list[str] = []
    try:
        for i, row in enumerate(reader):
            if i == 0:
                columns = row[:_MAX_PREVIEW_COLS]
                continue
            if len(rows) >= s.tracking_preview_csv_rows:
                truncated = True
                break
            rows.append(row[:_MAX_PREVIEW_COLS])
    except csv.Error:
        return {"kind": "text", "text": text}
    return {"kind": "csv", "columns": columns, "rows": rows, "truncated": truncated}


@router.get("/tracking/runs/{run_id}/preview/{path:path}", summary="Preview a run file")
def preview_file(run_id: str, path: str, request: Request, user: CurrentUser, db: Db) -> dict[str, Any]:
    """Images, CSV (first rows), JSON, text, HTML (as text, shown sandboxed) and confusion matrices."""
    _reads(request, user)
    svc.code_run(db, user, run_id, "viewer")
    row = svc.run_file(db, run_id, path)
    lower = path.lower()
    if any(lower.endswith(ext) for ext in (*_RASTER, *_AUDIO)):
        out = preview_of(path, row.size_bytes, b"", False)
    else:
        data, more = _read_head(row.uri, get_settings().tracking_preview_max_bytes)
        out = preview_of(path, row.size_bytes, data, more)
    if out["kind"] in ("image", "audio"):
        quoted = "/".join(_quote(p) for p in path.split("/"))
        out["raw_url"] = f"/api/v1/tracking/runs/{run_id}/raw/{quoted}"
    return out


@router.get("/tracking/runs/{run_id}/table/{path:path}", summary="Filter, sort and page a logged table")
def query_table(
    run_id: str,
    path: str,
    request: Request,
    user: CurrentUser,
    db: Db,
    q: Annotated[str | None, Query(max_length=200, description="Text that must appear in a cell.")] = None,
    where: Annotated[
        list[str] | None,
        Query(max_length=10, description="column:op:value; op is eq, ne, gt, ge, lt, le or contains."),
    ] = None,
    sort: Annotated[str | None, Query(max_length=200)] = None,
    desc: bool = False,
    offset: Annotated[int, Query(ge=0, le=1_000_000)] = 0,
    limit: Annotated[int, Query(ge=1, le=500)] = 50,
) -> dict[str, Any]:
    """CSV, TSV, JSON lines, a JSON list of objects or ``{"columns", "data"}`` as a table of the run.

    A cell may point at an image of the same run (``{"type": "image", "filepath": ...}``); the page shows it
    as a thumbnail. Files over ``tracking_max_table_preview_bytes`` are refused.
    """
    from pycaret_server.tracking import tables

    _reads(request, user)
    svc.code_run(db, user, run_id, "viewer")
    row = svc.run_file(db, run_id, path)
    cap = get_settings().tracking_max_table_preview_bytes
    if row.size_bytes > cap:
        raise ApiError(
            status.HTTP_413_CONTENT_TOO_LARGE,
            "tracking_table_too_large",
            "this table is too large to browse here; download it",
            max=cap,
        )
    data, _more = _read_head(row.uri, cap)
    columns, rows = tables.parse_table(path, data)
    return tables.query(
        columns,
        rows,
        q=q or None,
        where=tables.parse_where(where or [], columns),
        sort=sort,
        desc=desc,
        offset=offset,
        limit=min(limit, get_settings().tracking_max_table_preview_rows),
    )


@router.get("/tracking/runs/{run_id}/raw/{path:path}", summary="Show a run image or audio file inline")
def raw_image(run_id: str, path: str, user: CurrentUser, db: Db) -> StreamingResponse:
    """PNG, JPEG, GIF, WebP and common audio only, with a sandbox policy; other files download as attachments."""
    svc.code_run(db, user, run_id, "viewer")
    row = svc.run_file(db, run_id, path)
    ext = "." + path.lower().rsplit(".", 1)[-1] if "." in path else ""
    ctype = _RASTER.get(ext) or _AUDIO.get(ext)
    if ctype is None:
        raise ApiError(
            status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            "tracking_preview_unsupported",
            "only PNG, JPEG, GIF, WebP images and WAV, MP3, OGG, FLAC, M4A audio are shown inline; "
            "download the file instead",
        )
    try:
        fp = get_object_store().open(row.uri)
    except (ObjectStoreError, FileNotFoundError, OSError) as exc:
        raise ApiError(status.HTTP_404_NOT_FOUND, "tracking_file_not_found", "file not found") from exc
    return StreamingResponse(
        _stream(fp),
        media_type=ctype,
        headers={
            "Content-Security-Policy": "sandbox; default-src 'none'",
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, max-age=300",
        },
    )


# ------------------------------------------------------------------ models


def _experiment_for_model(db: Session, user: Any, payload: ModelIn) -> tuple[Experiment, TrackingRun | None]:
    tr: TrackingRun | None = None
    if payload.run_id:
        run, tr, _ws = svc.code_run(db, user, payload.run_id, "editor")
        exp = db.get(Experiment, run.experiment_id)
        assert exp is not None
        if payload.experiment_id and payload.experiment_id != exp.id:
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "tracking_model_run_mismatch",
                "the run does not belong to this experiment",
            )
        return exp, tr
    if not payload.experiment_id:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "tracking_scope_required",
            "send a workspace_id or a project_id",
        )
    return svc.experiment_for_write(db, user, payload.experiment_id), None


@router.post("/tracking/models", status_code=status.HTTP_201_CREATED, summary="Log a model")
def create_model(payload: ModelIn, request: Request, user: CurrentUser, db: Db) -> dict[str, Any]:
    """Start a logged model (status ``pending``); upload its files, then finalize it."""
    _writes(request, user)
    exp, tr = _experiment_for_model(db, user, payload)
    m = svc.create_logged_model(
        db,
        user,
        exp,
        run=tr,
        name=payload.name,
        flavor=payload.flavor,
        model_type=payload.model_type,
        signature=payload.signature,
        input_example=payload.input_example,
        params=payload.params,
        tags=payload.tags,
    )
    return svc.model_view(db, m)


@router.get("/tracking/models/{model_id}", summary="A logged model")
def get_model(model_id: str, request: Request, user: CurrentUser, db: Db) -> dict[str, Any]:
    _reads(request, user)
    return svc.model_view(db, svc.logged_model(db, user, model_id, "viewer"))


@router.post("/tracking/models/{model_id}/finalize", summary="Mark a logged model ready or failed")
def finalize_model(model_id: str, payload: FinalizeIn, request: Request, user: CurrentUser, db: Db) -> dict[str, Any]:
    _writes(request, user)
    m = svc.logged_model(db, user, model_id, "editor")
    svc.finalize_model(db, m, payload.status)
    return svc.model_view(db, m)


@router.delete(
    "/tracking/models/{model_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a logged model",
)
def delete_model(model_id: str, request: Request, user: CurrentUser, db: Db) -> None:
    _writes(request, user)
    m = svc.logged_model(db, user, model_id, "editor")
    from datetime import UTC, datetime

    m.deleted_at = datetime.now(UTC)
    db.commit()


@router.get("/tracking/models/{model_id}/artifacts", summary="Browse a logged model's files")
def model_artifacts(
    model_id: str,
    request: Request,
    user: CurrentUser,
    db: Db,
    path: Annotated[str | None, Query(max_length=512)] = None,
) -> dict[str, Any]:
    _reads(request, user)
    m = svc.logged_model(db, user, model_id, "viewer")
    names = [(f.name, f.size_bytes) for f in svc.model_files(db, m.id)]
    return {"path": (path or "").strip("/"), "items": svc.list_dir(names, path)}


@router.get("/tracking/models/{model_id}/files/{path:path}", summary="Download a logged model's file")
def download_model_file(model_id: str, path: str, user: CurrentUser, db: Db) -> StreamingResponse:
    m = svc.logged_model(db, user, model_id, "viewer")
    row = db.scalar(
        select(TrackingModelFile).where(TrackingModelFile.model_id == m.id, TrackingModelFile.name == path)
    )
    if row is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "tracking_file_not_found", "file not found")
    return attachment(row.uri, path)


def attachment(uri: str, path: str) -> StreamingResponse:
    """A stored object as a download (octet-stream, attachment, nosniff)."""
    try:
        fp = get_object_store().open(uri)
    except (ObjectStoreError, FileNotFoundError, OSError) as exc:
        raise ApiError(status.HTTP_404_NOT_FOUND, "tracking_file_not_found", "file not found") from exc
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


def _prepare_model_upload(
    request: Request, db: Session, user: Any, model_id: str, declared: int | None
) -> dict[str, Any]:
    _writes(request, user)
    m = svc.logged_model(db, user, model_id, "editor")
    if m.deleted_at is not None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "tracking_model_not_found", "model not found")
    cap = svc.file_cap(db, m.workspace_id)
    if declared is not None:
        if declared > cap:
            raise _too_large(cap)
        check_storage_left(db, m.workspace_id, adding=declared)
        svc.check_workspace_bytes(db, m.workspace_id, declared)
    ctx = {
        "model_id": m.id,
        "workspace_id": m.workspace_id,
        "cap": cap,
        "user_id": user.id,
        "bound": bound_workspace_id(db),
        "dropped_superuser": not user.is_superuser,
    }
    db.rollback()
    return ctx


def _finalise_model_upload(ctx: dict[str, Any], path: str, size: int, digest: str, tmp: Any) -> dict[str, Any]:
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
        m = svc.logged_model(db, user, ctx["model_id"], "editor")
        ws = m.workspace_id
        db.execute(select(Workspace.id).where(Workspace.id == ws).with_for_update())
        m = db.scalar(
            select(TrackingLoggedModel)
            .where(TrackingLoggedModel.id == m.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        assert m is not None
        old = db.scalar(
            select(TrackingModelFile).where(TrackingModelFile.model_id == m.id, TrackingModelFile.name == path)
        )
        old_size = old.size_bytes if old else 0
        if old is None and m.file_count >= s.tracking_max_files_per_model:
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "tracking_too_many_files",
                f"a run holds at most {s.tracking_max_files_per_model} files",
                max=s.tracking_max_files_per_model,
            )
        if m.file_bytes - old_size + size > s.tracking_max_file_bytes_per_run:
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
        uri = get_object_store().put_file(f"tracking/{ws}/models/{m.id}/{uuid.uuid4().hex}", tmp)
        ctype = mimetypes.guess_type(path)[0] or "application/octet-stream"
        old_uri: str | None = None
        try:
            if old is None:
                row = TrackingModelFile(
                    model_id=m.id, name=path, uri=uri, size_bytes=size, sha256=digest, content_type=ctype
                )
                db.add(row)
                m.file_count += 1
            else:
                row, old_uri = old, old.uri
                row.uri, row.size_bytes, row.sha256, row.content_type = uri, size, digest, ctype
            m.file_bytes += size - old_size
            db.commit()
        except BaseException:
            db.rollback()
            _drop_object(uri)
            raise
        if old_uri:
            _drop_object(old_uri)
        db.refresh(row)
        return svc.file_view(row)  # type: ignore[arg-type]


async def stream_upload(
    request: Request,
    prepare: Any,
    finalise: Any,
    db: Session,
    user: Any,
    target_id: str,
    path: str,
    *,
    chunks: Any = None,
    declared_size: int | None = None,
) -> dict[str, Any]:
    """Shared upload loop: authorise from Content-Length, stream to a temp file, record.

    ``chunks`` (an async iterator of bytes) replaces the request body: a multipart upload that
    was put together from its parts goes through the very same caps, quotas and recording.
    """
    s = get_settings()
    declared_raw = request.headers.get("content-length", "")
    declared = int(declared_raw) if declared_raw.isascii() and declared_raw.isdigit() else None
    if chunks is not None:
        declared = declared_size
    uid = str(user.id)
    with (
        _SLOTS.take(("upload", "all"), s.tracking_max_concurrent_uploads, "uploads"),
        _SLOTS.take(("upload", uid), s.tracking_max_concurrent_uploads_per_user, "uploads"),
    ):
        ctx = await run_in_threadpool(prepare, request, db, user, target_id, declared)
        cap = ctx["cap"]
        sha = hashlib.sha256()
        size = 0
        with tempfile.TemporaryFile() as tmp:
            pending: list[bytes] = []
            pending_bytes = 0
            async for chunk in (chunks if chunks is not None else request.stream()):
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
            return await run_in_threadpool(finalise, ctx, path, size, sha.hexdigest(), tmp)


def _spool(tmp: Any, sha: Any, blocks: list[bytes]) -> None:
    for blk in blocks:
        sha.update(blk)
        tmp.write(blk)


@router.put(
    "/tracking/models/{model_id}/files/{path:path}",
    status_code=status.HTTP_201_CREATED,
    summary="Upload a file of a logged model",
)
async def upload_model_file(model_id: str, path: str, request: Request, user: CurrentUser, db: Db) -> dict[str, Any]:
    """The raw request body is the file; the same path replaces the earlier file."""
    path = svc.clean_path(path)
    return await stream_upload(
        request, _prepare_model_upload, _finalise_model_upload, db, user, model_id, path
    )


@router.post(
    "/tracking/models/{model_id}/register",
    status_code=status.HTTP_201_CREATED,
    summary="Register a logged model in the model registry",
)
def register_model(model_id: str, payload: RegisterIn, request: Request, user: CurrentUser, db: Db) -> dict[str, Any]:
    """A new version of a registered model (created when the name is new). The version is
    marked not deployable: the server never loads model files logged from code."""
    _writes(request, user)
    m = svc.logged_model(db, user, model_id, "editor")
    from pycaret_server.api.registry import _serialise_version

    v = svc.register_logged_model(
        db, user, m, payload.registered_model_name, description=payload.description, tags=payload.tags
    )
    return {
        **_serialise_version(v),
        "registered_model_name": payload.registered_model_name,
        "deployable": bool(v.deployable),
        "logged_model_id": v.logged_model_id,
    }


__all__ = ["attachment", "file_url", "hydrate_runs", "preview_of", "router", "search_scope", "stream_upload"]
