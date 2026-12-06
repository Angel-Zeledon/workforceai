"""Image sources: upload a labelled ZIP, preview it, prepare features, train.

Vision phase 1 (``docs/superpowers/specs/2026-11-29-vision-design.md``). An
image source is a ``DataSource`` of kind ``images``; its pixels live in the
object store (``images/store.py``) and its feature table, once prepared, is an
ordinary ``csv_upload`` source, so everything downstream is the existing flow.
"""

from __future__ import annotations

import io
import logging
import uuid
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Request, Response, status
from fastapi.concurrency import run_in_threadpool
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from pycaret_server.api.data_sources import (
    _check_name_available,
    _staging_dir,
    invalidate_profile_cache,
)
from pycaret_server.api.project_access import require_workspace_writer
from pycaret_server.api.workspaces import _require_access
from pycaret_server.auth import CurrentUser
from pycaret_server.billing.plans import check_dataset_count, check_storage_left
from pycaret_server.config import get_settings
from pycaret_server.db import (
    Dataset,
    DataSource,
    Experiment,
    Job,
    PipelineSpec,
    Project,
    ProjectMember,
    Workspace,
    get_db,
)
from pycaret_server.errors import ApiError
from pycaret_server.images import store
from pycaret_server.images.embedder import model_available
from pycaret_server.images.errors import ImageError
from pycaret_server.images.ingest_child import run_ingest
from pycaret_server.images.limits import ingest_limits, ingest_slot, workspace_caps
from pycaret_server.images.upload import check_declared_size, read_upload
from pycaret_server.ratelimit import enforce_limit

_log = logging.getLogger(__name__)

router = APIRouter(tags=["images"])

PREVIEW_PER_CLASS = 8
JOB_KIND = "image_embed"
#: Algorithms suited to dense embeddings: linear models, kNN, a small MLP, boosting.
IMAGE_ALGORITHMS = ("lr", "svm", "knn", "mlp", "lightgbm")


def api_error(exc: ImageError) -> ApiError:
    code = exc.code
    return ApiError(exc.status, code, exc.message, **exc.params)


def _not_found() -> ApiError:
    return ApiError(status.HTTP_404_NOT_FOUND, "image_source_not_found", "image source not found")


def source_for(db: Session, user: Any, source_id: str, *, write: bool = False) -> DataSource:
    """The image source ``source_id`` as seen by ``user``.

    A source of another workspace answers the same 404 as a missing one, so an
    id cannot be probed across tenants.
    """
    ds = db.get(DataSource, source_id)
    if ds is None or ds.kind != "images":
        raise _not_found()
    try:
        if write:
            require_workspace_writer(user, db, ds.workspace_id)
        else:
            _require_access(user, db, ds.workspace_id)
    except ApiError as exc:
        if exc.status_code == status.HTTP_403_FORBIDDEN and not write:
            raise _not_found() from exc
        raise
    return ds


def _features(cfg: dict[str, Any]) -> dict[str, Any] | None:
    f = cfg.get("features")
    return dict(f) if isinstance(f, dict) else None


def serialise_source(ds: DataSource) -> dict[str, Any]:
    cfg = ds.config or {}
    return {
        "id": ds.id,
        "workspace_id": ds.workspace_id,
        "name": ds.name,
        "description": ds.description,
        "kind": ds.kind,
        "created_at": ds.created_at,
        "n_images": cfg.get("n_images", 0),
        "classes": [
            {"label": k, "count": v, "preview": (cfg.get("previews") or {}).get(k, [])}
            for k, v in (cfg.get("classes") or {}).items()
        ],
        "warnings": cfg.get("warnings", []),
        "ignored_entries": cfg.get("ignored", 0),
        "size_bytes": cfg.get("size_bytes", 0),
        "features": _features(cfg),
    }


# ----------------------------------------------------------- capabilities


@router.get("/workspaces/{workspace_id}/image-sources/capabilities")
def image_capabilities(
    workspace_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Whether images work on this server and the caps that apply to this workspace."""
    _require_access(user, db, workspace_id)
    s = get_settings()
    caps = workspace_caps(db, workspace_id)
    out: dict[str, Any] = {
        "enabled": bool(s.images_enabled),
        "model_available": model_available(),
        "formats": ["jpg", "png", "webp"],
        "max_images": caps["max_images"],
        "max_zip_mb": caps["max_zip_bytes"] // (1024 * 1024),
        "max_image_mb": s.images_max_image_bytes // (1024 * 1024),
        "max_megapixels": s.images_max_pixels // 1_000_000,
        "embed_minutes": max(1, caps["embed_seconds"] // 60),
        "algorithms": list(IMAGE_ALGORITHMS),
        "predict": {
            "max_images": s.images_predict_max_images,
            "max_image_mb": s.images_max_image_bytes // (1024 * 1024),
        },
        "model": None,
    }
    if out["model_available"]:
        try:
            from pycaret_server.images.embedder import get_embedder

            i = get_embedder().info
            out["model"] = {"id": i.model_id, "name": i.name, "licence": i.licence, "dim": i.dim}
        except ImageError:
            out["model_available"] = False
    return out


# ----------------------------------------------------------- upload


def _check_storage(db: Session, workspace_id: str, size: int) -> None:
    from pycaret_server import demo

    demo.check_dataset_quota(db, workspace_id, size)
    check_dataset_count(db, workspace_id)
    check_storage_left(db, workspace_id, size)


def _manifest_of(res: Any) -> tuple[dict[str, Any], dict[str, list[Any]]]:
    by_class: dict[str, list[Any]] = defaultdict(list)
    for img in res.images:
        by_class[img.label].append(img)
    ordered = sorted(res.images, key=lambda i: (i.label, i.name))
    manifest = {
        "version": store.MANIFEST_VERSION,
        "created_at": datetime.now(UTC).isoformat(),
        "classes": res.classes,
        "images": [
            {
                "sha256": i.sha256,
                "label": i.label,
                "name": i.name,
                "w": i.width,
                "h": i.height,
                "bytes": i.bytes,
                "fmt": i.orig_format,
            }
            for i in ordered
        ],
    }
    return manifest, by_class


async def _ingest_and_register(
    *,
    db: Session,
    user: Any,
    workspace_id: str,
    staging: Path,
    zip_path: Path,
    total: int,
    labels: bytes | None,
    name: str | None,
    description: str | None,
    filename: str | None,
) -> DataSource:
    """Check the ZIP in a killable child process, store it, register the source."""
    s = get_settings()
    name = _check_name_available(db, workspace_id, name or "")
    limits = ingest_limits(db, workspace_id)
    source_id = str(uuid.uuid4())
    try:
        res = await run_in_threadpool(
            run_ingest,
            zip_path,
            staging / "files",
            limits,
            labels,
            hard_seconds=s.images_ingest_seconds + 30,
            memory_bytes=s.images_ingest_memory_mb * 1024 * 1024,
            cpu_seconds=s.images_ingest_seconds + 30,
        )
        # The quota counts what is stored (re-encoded photos), not the ZIP.
        check_storage_left(db, workspace_id, sum(i.bytes for i in res.images))
        manifest, by_class = _manifest_of(res)
        uri = await run_in_threadpool(
            store.write_source, workspace_id, source_id, staging / "files", manifest
        )
    except ImageError as exc:
        raise api_error(exc) from exc
    config = {
        "manifest_uri": uri,
        "n_images": len(res.images),
        "classes": res.classes,
        "previews": {k: [i.sha256 for i in v[:PREVIEW_PER_CLASS]] for k, v in by_class.items()},
        "warnings": res.warnings,
        "ignored": res.ignored,
        "size_bytes": sum(i.bytes for i in res.images),
        "zip_bytes": total,
        "source_filename": (filename or "")[:200] or None,
        "uploaded_at": datetime.now(UTC).isoformat(),
    }
    ds = DataSource(
        id=source_id,
        workspace_id=workspace_id,
        name=name,
        kind="images",
        description=description,
        config=config,
        created_by=user.id,
    )
    db.add(ds)
    try:
        db.commit()
    except Exception:
        db.rollback()
        _drop_objects(config, workspace_id, source_id)
        raise
    db.refresh(ds)
    return ds


def _admit(db: Session, user: Any, request: Request | None, workspace_id: str) -> dict[str, int]:
    """Who may upload, how often, how much: everything checked before a byte is read."""
    ws = db.get(Workspace, workspace_id)
    if ws is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "workspace_not_found", "workspace not found")
    require_workspace_writer(user, db, ws.id)
    s = get_settings()
    if request is not None:
        enforce_limit(
            request,
            "image-ingest",
            user.id,
            s.rate_limit_image_ingest_user,
            s.rate_limit_image_ingest_window_seconds,
        )
    if not s.images_enabled:
        raise ApiError(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "image_model_unavailable",
            "images are turned off on this server",
        )
    return workspace_caps(db, workspace_id)


def _drop_objects(config: dict[str, Any], workspace_id: str, source_id: str) -> None:
    try:
        base = store.base_uri(config, workspace_id, source_id)
        manifest = store.read_manifest(config, workspace_id, source_id)
        shas = [i["sha256"] for i in manifest["images"]]
        store.delete_source(base, shas)
    except Exception:  # noqa: BLE001
        _log.warning("could not clean the objects of image source %s", source_id, exc_info=True)


_UPLOAD_OPENAPI: dict[str, Any] = {
    "requestBody": {
        "required": True,
        "content": {
            "multipart/form-data": {
                "schema": {
                    "type": "object",
                    "required": ["file", "name"],
                    "properties": {
                        "file": {
                            "type": "string",
                            "format": "binary",
                            "description": "A ZIP with one folder per class.",
                        },
                        "name": {"type": "string"},
                        "description": {"type": "string"},
                        "labels": {
                            "type": "string",
                            "format": "binary",
                            "description": "Optional CSV (file, label) naming each image class.",
                        },
                    },
                }
            }
        },
    }
}


@router.post(
    "/workspaces/{workspace_id}/image-sources",
    status_code=status.HTTP_201_CREATED,
    summary="Upload a ZIP of labelled images",
    openapi_extra=_UPLOAD_OPENAPI,
)
async def upload_image_source(
    workspace_id: str,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Upload a ZIP of photos, one folder per class, and register it as an image source.

    Multipart fields: `file` (the ZIP), `name`, optional `description` and
    `labels` (a CSV that maps each file name to its class; then the folders do
    not matter). jpg, png and webp only, checked by content, not by name.
    Photos are cleaned (metadata removed, large ones scaled down to 1024 px).
    The response carries class counts and warnings (too few per class,
    imbalance, duplicates, unreadable files). The caller is authenticated and
    the size and plan limits are checked before the body is read; the ZIP is
    streamed to disk with its cap enforced while it arrives.
    """
    caps = _admit(db, user, request, workspace_id)
    declared = check_declared_size(request, caps["max_zip_bytes"])
    _check_storage(db, workspace_id, declared)
    try:
        with ingest_slot(workspace_id, user.id), _staging_dir() as staging:
            zip_path = staging / "upload.zip"
            form = await read_upload(request, zip_path, max_file_bytes=caps["max_zip_bytes"])
            return serialise_source(
                await _ingest_and_register(
                    db=db,
                    user=user,
                    workspace_id=workspace_id,
                    staging=staging,
                    zip_path=zip_path,
                    total=form.file_size,
                    labels=form.labels,
                    name=form.fields.get("name"),
                    description=form.fields.get("description") or None,
                    filename=form.filename,
                )
            )
    except ImageError as exc:
        raise api_error(exc) from exc


@router.get("/workspaces/{workspace_id}/image-sources")
def list_image_sources(
    workspace_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> list[dict[str, Any]]:
    _require_access(user, db, workspace_id)
    rows = db.scalars(
        select(DataSource)
        .where(DataSource.workspace_id == workspace_id, DataSource.kind == "images")
        .order_by(DataSource.created_at.desc())
    ).all()
    return [serialise_source(r) for r in rows]


@router.get("/image-sources/{source_id}")
def get_image_source(
    source_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    ds = source_for(db, user, source_id)
    out = serialise_source(ds)
    _sync_job_state(db, ds)
    out["features"] = _features(ds.config or {})
    return out


STALE_AFTER_SECONDS = 180


def _stalled(f: dict[str, Any]) -> bool:
    """No heartbeat for a few minutes: the process that ran the job is gone."""
    raw = f.get("updated_at")
    if not raw or f.get("status") != "running":  # a queued job may just be waiting its turn
        return False
    try:
        beat = datetime.fromisoformat(str(raw))
    except ValueError:
        return False
    return (datetime.now(UTC) - beat).total_seconds() > STALE_AFTER_SECONDS


def _sync_job_state(db: Session, ds: DataSource) -> None:
    """A queued/running state whose job is gone, dead or silent is reported as failed."""
    f = _features(ds.config or {})
    if not f or f.get("status") not in ("queued", "running"):
        return
    job = db.get(Job, f.get("job_id")) if f.get("job_id") else None
    if (job is not None and job.status in ("failed", "cancelled")) or (
        job is not None and job.status in ("queued", "running") and _stalled(f)
    ):
        cfg = dict(ds.config)
        cfg["features"] = {
            **f,
            "status": "failed",
            "error": f.get("error")
            or {"code": "image_embed_failed", "message": "the photos could not be prepared"},
        }
        ds.config = cfg
        db.commit()


# ----------------------------------------------------------- listing and files

_INDEX_CACHE: dict[str, tuple[str, dict[str, Any]]] = {}


def _index(ds: DataSource) -> dict[str, Any]:
    """Manifest of the source plus a sha set (cached by manifest URI)."""
    cfg = ds.config or {}
    uri = str(cfg.get("manifest_uri"))
    hit = _INDEX_CACHE.get(ds.id)
    if hit is not None and hit[0] == uri:
        return hit[1]
    manifest = store.read_manifest(cfg, ds.workspace_id, ds.id)
    manifest["_shas"] = {i["sha256"] for i in manifest["images"]}
    if len(_INDEX_CACHE) >= 8:
        _INDEX_CACHE.pop(next(iter(_INDEX_CACHE)))
    _INDEX_CACHE[ds.id] = (uri, manifest)
    return manifest


@router.get("/image-sources/{source_id}/images")
def list_images(
    source_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    label: Annotated[str | None, Query(max_length=64)] = None,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=200)] = 48,
) -> dict[str, Any]:
    """Images of the source (optionally one class), a page at a time."""
    ds = source_for(db, user, source_id)
    try:
        manifest = _index(ds)
    except ImageError as exc:
        raise api_error(exc) from exc
    items = [i for i in manifest["images"] if label is None or i["label"] == label]
    page = items[offset : offset + limit]
    return {
        "total": len(items),
        "offset": offset,
        "items": [
            {
                "sha256": i["sha256"],
                "label": i["label"],
                "name": i["name"],
                "w": i["w"],
                "h": i["h"],
            }
            for i in page
        ],
    }


def _image_response(blob: bytes) -> Response:
    return Response(
        content=blob,
        media_type="image/jpeg",
        headers={
            "Cache-Control": "private, max-age=3600",
            "X-Content-Type-Options": "nosniff",
            "Content-Disposition": "inline",
        },
    )


def _listed(ds: DataSource, sha: str) -> str:
    """Folder of the source if ``sha`` is one of its images, else a 404."""
    if not store.is_sha256(sha):
        raise ApiError(status.HTTP_404_NOT_FOUND, "image_not_found", "image not found")
    try:
        manifest = _index(ds)
        base = store.base_uri(ds.config or {}, ds.workspace_id, ds.id)
    except ImageError as exc:
        raise api_error(exc) from exc
    if sha not in manifest["_shas"]:
        raise ApiError(status.HTTP_404_NOT_FOUND, "image_not_found", "image not found")
    return base


@router.get("/image-sources/{source_id}/images/{sha256}/thumb", response_class=Response)
def image_thumbnail(
    source_id: str,
    sha256: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    size: Annotated[int, Query()] = 160,
) -> Response:
    """A thumbnail, for workspace members only (never a public path)."""
    ds = source_for(db, user, source_id)
    base = _listed(ds, sha256)
    try:
        return _image_response(store.thumbnail(base, sha256, size))
    except ImageError as exc:
        raise api_error(exc) from exc


@router.get("/image-sources/{source_id}/images/{sha256}", response_class=Response)
def image_file(
    source_id: str,
    sha256: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> Response:
    """The cleaned image (at most 1024 px), for workspace members only."""
    ds = source_for(db, user, source_id)
    base = _listed(ds, sha256)
    try:
        return _image_response(store.read_image(base, sha256))
    except ImageError as exc:
        raise api_error(exc) from exc


# ----------------------------------------------------------- features


def _check_embed_capacity(db: Session, ds: DataSource) -> None:
    """Per-workspace and global caps on image sets being prepared (queued or running)."""
    s = get_settings()
    busy = ("queued", "running")
    mine = 0
    for other in db.scalars(
        select(DataSource).where(
            DataSource.workspace_id == ds.workspace_id,
            DataSource.kind == "images",
            DataSource.id != ds.id,
        )
    ):
        f = _features(other.config or {}) or {}
        if f.get("status") in busy and not _stalled(f):
            mine += 1
    # A job whose process died stays "running" in the table: only recent ones count.
    cutoff = datetime.now(UTC) - timedelta(seconds=s.images_max_embed_seconds * 2 + 600)
    total = db.scalar(
        select(func.count())
        .select_from(Job)
        .where(Job.kind == JOB_KIND, Job.status.in_(busy), Job.created_at > cutoff)
    )
    if mine >= s.images_embed_per_workspace or int(total or 0) >= s.images_embed_global:
        raise ApiError(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "image_embed_busy",
            "other image sets are being prepared; try again when one has finished",
            headers={"Retry-After": "60"},
        )


@router.post(
    "/image-sources/{source_id}/features",
    status_code=status.HTTP_202_ACCEPTED,
    summary="Prepare the features of an image source",
)
def start_features(
    source_id: str,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Queue the job that turns every image into a vector (see ``features.status``)."""
    ds = source_for(db, user, source_id, write=True)
    if not model_available():
        raise ApiError(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "image_model_unavailable",
            "the image model is not installed on this server",
        )
    s = get_settings()
    enforce_limit(
        request,
        "image-features",
        user.id,
        s.rate_limit_image_ingest_user,
        s.rate_limit_image_ingest_window_seconds,
    )
    _check_embed_capacity(db, ds)
    cfg = dict(ds.config or {})
    cur = _features(cfg) or {}
    if cur.get("status") in ("queued", "running"):
        job = db.get(Job, cur.get("job_id")) if cur.get("job_id") else None
        if job is not None and job.status in ("queued", "running") and not _stalled(cur):
            raise ApiError(
                status.HTTP_409_CONFLICT,
                "image_features_already_running",
                "the features of this image source are already being prepared",
            )
    job = Job(kind=JOB_KIND, status="queued", payload={"data_source_id": ds.id}, max_attempts=1)
    db.add(job)
    db.flush()
    cfg["features"] = {
        **{k: v for k, v in cur.items() if k in ("data_source_id",)},
        "status": "queued",
        "job_id": job.id,
        "done": 0,
        "total": cfg.get("n_images", 0),
        "error": None,
        "updated_at": datetime.now(UTC).isoformat(),
    }
    ds.config = cfg
    db.commit()
    from pycaret_server.images.jobs import submit

    submit(job.id)
    return {"job_id": job.id, "features": cfg["features"]}


# ----------------------------------------------------------- train


def _unique_project_name(db: Session, workspace_id: str, base: str) -> str:
    taken = set(db.scalars(select(Project.name).where(Project.workspace_id == workspace_id)))
    if base[:128] not in taken:
        return base[:128]
    for n in range(2, 500):
        cand = f"{base[:118]} ({n})"
        if cand not in taken:
            return cand
    return f"{base[:100]}-{uuid.uuid4().hex[:8]}"


@router.post(
    "/image-sources/{source_id}/train",
    status_code=status.HTTP_201_CREATED,
    summary="Train an image classifier",
)
def train_image_classifier(
    source_id: str,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Create a project and pipeline on the prepared features and start the ranking run.

    Everything after this is the normal flow: results, charts, report, deploy.
    The features must be ready (``features.status == "ready"``).
    """
    from pycaret_server.api.pipeline_specs import execute_pipeline_spec
    from pycaret_server.api.schemas import PipelineSpecExecuteRequest
    from pycaret_server.billing.account_limits import check_project_create

    ds = source_for(db, user, source_id, write=True)
    f = _features(ds.config or {}) or {}
    feat = db.get(DataSource, f.get("data_source_id")) if f.get("data_source_id") else None
    if f.get("status") != "ready" or feat is None or feat.workspace_id != ds.workspace_id:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "image_features_not_ready",
            "prepare the features of this image source first",
        )
    check_project_create(db, ds.workspace_id)
    cols = list((feat.config or {}).get("columns") or [])
    prior = db.scalar(
        select(Dataset.version)
        .where(Dataset.data_source_id == feat.id)
        .order_by(Dataset.version.desc())
        .limit(1)
    )
    dataset = Dataset(
        workspace_id=ds.workspace_id,
        data_source_id=feat.id,
        version=(prior or 0) + 1,
        name=feat.name,
        schema_json={"columns": [{"name": c} for c in cols], "sample_rows": []},
        row_count=(feat.config or {}).get("rows"),
        byte_count=(feat.config or {}).get("size_bytes"),
        created_by=user.id,
    )
    db.add(dataset)
    project = Project(
        workspace_id=ds.workspace_id,
        name=_unique_project_name(db, ds.workspace_id, ds.name),
        description=f"Image classifier from {ds.name}",
        created_by=user.id,
    )
    db.add(project)
    db.flush()
    db.add(ProjectMember(project_id=project.id, user_id=user.id, role="owner"))
    pipeline_name = f"{ds.name} classifier"[:200]
    experiment = Experiment(
        project_id=project.id,
        name=f"pipeline-studio:{pipeline_name}",
        task="classification",
        target="label",
        setup_params={},
        created_by=user.id,
    )
    db.add(experiment)
    db.flush()
    spec = PipelineSpec(
        experiment_id=experiment.id,
        dataset_id=dataset.id,
        name=pipeline_name,
        family_id=str(uuid.uuid4()),
        version=1,
        steps_json=[
            {
                "id": "drop-sha",
                "type": "drop_columns",
                "columns": ["image_sha256"],
                "params": {},
                "enabled": True,
            }
        ],
        model_selection_json={
            "models": [{"id": m, "mode": "auto", "params": {}} for m in IMAGE_ALGORITHMS],
            "validation": {"fold": 5},
            "sort": "Accuracy",
        },
        created_by=user.id,
    )
    db.add(spec)
    db.commit()
    run = execute_pipeline_spec(
        spec.id, PipelineSpecExecuteRequest(data_source_id=feat.id), user, db, request
    )
    return {
        "project_id": project.id,
        "pipeline_spec_id": spec.id,
        "experiment_id": experiment.id,
        "run_id": run.id,
        "features_data_source_id": feat.id,
    }


# ----------------------------------------------------------- sample


@router.post(
    "/workspaces/{workspace_id}/image-sources/sample",
    status_code=status.HTTP_201_CREATED,
    summary="Create the sample image set (synthetic patterns)",
)
async def create_sample_image_source(
    workspace_id: str,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    name: Annotated[str | None, Query(max_length=128)] = None,
) -> dict[str, Any]:
    """A small generated image set (three fabric patterns) to try the flow in a minute."""
    from pycaret_server.images.sample import sample_zip_bytes

    _admit(db, user, request, workspace_id)
    base_name = (name or "Fabric patterns (sample)").strip()
    taken = set(db.scalars(select(DataSource.name).where(DataSource.workspace_id == workspace_id)))
    final, n = base_name, 2
    while final in taken:
        final = f"{base_name} ({n})"
        n += 1
    blob = await run_in_threadpool(sample_zip_bytes)  # 120 JPEGs: not on the event loop
    _check_storage(db, workspace_id, len(blob))
    try:
        with ingest_slot(workspace_id, user.id), _staging_dir() as staging:
            zip_path = staging / "sample.zip"
            zip_path.write_bytes(blob)
            ds = await _ingest_and_register(
                db=db,
                user=user,
                workspace_id=workspace_id,
                staging=staging,
                zip_path=zip_path,
                total=len(blob),
                labels=None,
                name=final,
                description="Synthetic patterns generated on the server, for trying the flow.",
                filename=None,
            )
    except ImageError as exc:
        raise api_error(exc) from exc
    invalidate_profile_cache(ds.id)
    return serialise_source(ds)


def source_objects(ds: DataSource) -> list[str]:
    """Every stored object of an image source (best effort; for delete and purge)."""
    try:
        cfg = ds.config or {}
        base = store.base_uri(cfg, ds.workspace_id, ds.id)
        shas = [i["sha256"] for i in store.read_manifest(cfg, ds.workspace_id, ds.id)["images"]]
    except Exception:  # noqa: BLE001
        return []
    extra = [f"{base}/emb-{m}.npz" for m in _model_suffixes(cfg)]
    return [*store.object_uris(base, shas), *extra]


def _model_suffixes(cfg: dict[str, Any]) -> list[str]:
    mid = (cfg.get("features") or {}).get("model_id")
    return [str(mid)[-8:]] if mid else []


def delete_source_files(ds: DataSource) -> None:
    from pycaret_server.storage import get_object_store

    st = get_object_store()
    for uri in source_objects(ds):
        try:
            st.delete(uri)
        except Exception:  # noqa: BLE001
            _log.warning("could not delete %s", uri, exc_info=True)
    _INDEX_CACHE.pop(ds.id, None)


# keep the io import used by type checkers of the module's public helpers
_ = io
