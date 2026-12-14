"""Batch predictions: upload a file, get it back with predictions appended.

Route surface (all under ``/api/v1``):

- ``POST /deployments/{id_or_slug}/batch``      - upload CSV / Excel / Parquet; returns 202 + job.
- ``GET  /deployments/{id_or_slug}/batch-jobs`` - list a deployment's batch jobs.
- ``GET  /batch-jobs/{id}``                     - status (and validation errors).
- ``GET  /batch-jobs/{id}/download``            - the result file once succeeded.

The work itself (validate, predict, store) runs in the background; see
``pycaret_server/batch_predictions.py``.
"""

from __future__ import annotations

import hashlib
import tempfile
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Annotated
from urllib.parse import quote

from fastapi import (
    APIRouter,
    Depends,
    File,
    Header,
    Query,
    Request,
    Response,
    UploadFile,
    status,
)
from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server import batch_predictions as svc
from pycaret_server import idempotency
from pycaret_server.api.project_access import require_workspace_writer
from pycaret_server.api.workspaces import _require_access
from pycaret_server.auth import CurrentUser
from pycaret_server.billing.plans import check_batch_upload
from pycaret_server.config import get_settings
from pycaret_server.db import BatchPrediction, Deployment, Job, User, get_db
from pycaret_server.errors import ApiError

router = APIRouter(tags=["batch-predictions"])


def _serialise(b: BatchPrediction) -> dict:
    return {
        "id": b.id,
        "workspace_id": b.workspace_id,
        "deployment_id": b.deployment_id,
        "job_id": b.job_id,
        "status": b.status,
        "input_format": b.input_format,
        "input_filename": b.input_filename,
        "input_bytes": b.input_bytes,
        "output_filename": b.output_filename,
        "n_rows": b.n_rows,
        "options": dict(b.options or {}),
        # Columns of the upload the model does not use (dropped from its input,
        # kept in the output); same name as the online endpoint's field.
        "ignored_columns": list((b.options or {}).get("ignored_columns") or []),
        "error": b.error,
        "error_details": b.error_details,
        "warnings": list(b.warnings or []),
        "started_at": b.started_at,
        "finished_at": b.finished_at,
        "created_at": b.created_at,
        "created_by": b.created_by,
        "download_url": (
            f"/api/v1/batch-jobs/{b.id}/download" if b.status == "succeeded" else None
        ),
    }


def _content_disposition(filename: str | None) -> str:
    """Build an RFC 6266 header: ASCII ``filename=`` plus ``filename*=UTF-8''...``.

    Control characters, quotes and path separators are stripped so a hostile
    upload name cannot inject header content; non-latin-1 names survive via
    the percent-encoded ``filename*`` form.
    """
    cleaned = "".join(ch for ch in (filename or "") if ch.isprintable() and ch not in '"\\/')
    cleaned = cleaned.strip() or "predictions.csv"
    ascii_name = cleaned.encode("ascii", "ignore").decode().strip() or "predictions"
    return f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(cleaned, safe='')}"


def _get_deployment(db: Session, ref: str) -> Deployment:
    d = db.get(Deployment, ref) or db.scalar(
        select(Deployment).where(Deployment.endpoint_slug == ref)
    )
    if d is None or d.status == "external":
        raise ApiError(status.HTTP_404_NOT_FOUND, "deployment_not_found", "deployment not found")
    return d


async def _stage_upload(file: UploadFile, target: Path, max_bytes: int) -> int:
    """Stream the upload to ``target`` in 1 MB chunks, enforcing ``max_bytes``."""
    total = 0
    with target.open("wb") as f:
        while chunk := await file.read(1024 * 1024):
            total += len(chunk)
            if total > max_bytes:
                raise ApiError(
                    status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                    "upload_exceeds_value_mb_cap",
                    f"upload exceeds {max_bytes // (1024 * 1024)} MB cap",
                    value=max_bytes // (1024 * 1024),
                )
            f.write(chunk)
    return total


async def _hash_upload(file: UploadFile, max_bytes: int) -> str:
    """SHA-256 of the upload (capped like staging), rewound for staging."""
    digest = hashlib.sha256()
    total = 0
    while chunk := await file.read(1024 * 1024):
        total += len(chunk)
        if total > max_bytes:
            raise ApiError(
                status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                "upload_exceeds_value_mb_cap",
                f"upload exceeds {max_bytes // (1024 * 1024)} MB cap",
                value=max_bytes // (1024 * 1024),
            )
        digest.update(chunk)
    await file.seek(0)
    return digest.hexdigest()


def _find_batch(db: Session, batch_id: str) -> BatchPrediction | None:
    return db.get(BatchPrediction, batch_id)


@router.post("/deployments/{deployment_ref}/batch", status_code=status.HTTP_202_ACCEPTED)
async def create_batch_job(
    deployment_ref: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    file: Annotated[UploadFile, File(...)],
    request: Request,
    response: Response,
    ignore_extra_columns: bool | None = None,
    id_column: Annotated[str | None, Query(max_length=200)] = None,
    control_pct: Annotated[int | None, Query(ge=0, le=50)] = None,
    idempotency_key: Annotated[str | None, Header(alias=idempotency.HEADER)] = None,
) -> dict:
    """Upload a CSV / Excel / Parquet file and queue a batch prediction.

    The job validates the file's columns against the model's input schema:
    missing columns always fail it. Unexpected columns are ignored by default,
    as the online endpoint does: they are not fed to the model, stay in the
    output file untouched and are named in the job's ``ignored_columns``.
    Send ``ignore_extra_columns=false`` explicitly to make them fail the job
    instead (strict mode). Poll ``GET /batch-jobs/{id}``.

    When the deployment's action rule is on, the result has ``decision``
    (yes/no, the same cut-off as the online endpoint) and ``rank`` (1 = most
    likely). ``id_column`` names the column that identifies each row (a
    customer id): the scored ids are kept so real outcomes sent later to
    ``POST /deployments/{id}/outcomes`` are matched to this batch.
    ``control_pct`` (0-50) holds that percent of the rows the rule says yes to
    out on purpose: they get ``control`` = 1 (do not act on them), so the
    effect of acting can be measured.

    An ``Idempotency-Key`` header makes retries safe: a repeat with the same
    key, deployment, file (name and SHA-256 of its contents) and options
    returns the job the first call queued (``Idempotent-Replayed: true``).
    """
    d = _get_deployment(db, deployment_ref)
    require_workspace_writer(user, db, d.workspace_id)
    ignore_extra_columns = True if ignore_extra_columns is None else ignore_extra_columns
    content_hash = (
        await _hash_upload(file, get_settings().batch_max_upload_bytes)
        if idempotency_key is not None
        else None
    )
    idem = idempotency.begin(
        request,
        user_id=user.id,
        route=f"batch:{d.id}",
        key=idempotency_key,
        fingerprint=[file.filename, content_hash, ignore_extra_columns, id_column, control_pct],
    )
    if idem.replay_id is not None:
        replayed = _find_batch(db, idem.replay_id)
        if replayed is not None:
            response.headers[idempotency.REPLAYED_HEADER] = "true"
            return _serialise(replayed)
        idem.reclaim()  # the job it created was deleted: queue a new one
    try:
        b = await _queue_batch_job(
            db,
            d,
            user,
            file,
            ignore_extra_columns,
            on_staged=idem.touch,
            extra={
                **({"id_column": id_column.strip()} if id_column and id_column.strip() else {}),
                **({"control_pct": int(control_pct)} if control_pct else {}),
            },
        )
    except BaseException:
        idem.release()
        raise
    idem.complete(b.id)
    return _serialise(b)


async def _queue_batch_job(
    db: Session,
    d: Deployment,
    user: User,
    file: UploadFile,
    ignore_extra_columns: bool,
    *,
    on_staged: Callable[[], None] | None = None,
    extra: dict | None = None,
) -> BatchPrediction:
    """Stage the upload, create the Job + BatchPrediction rows and submit.

    ``on_staged`` runs once the (possibly slow) upload is stored, e.g. to
    extend an idempotency claim.
    """
    if d.status != "active":
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "deployment_status_is_status_cannot_serve",
            f"deployment status is {d.status!r}; cannot serve",
            status_=d.status,
        )
    fmt = svc.detect_format(file.filename)
    if fmt is None:
        raise ApiError(
            status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            "unsupported_file_type_upload_a_csv_xlsx",
            "unsupported file type; upload a .csv, .xlsx or .parquet file",
        )

    from pycaret_server.storage import get_object_store

    batch_id = str(uuid.uuid4())
    suffix = Path(file.filename or "").suffix.lower()
    with tempfile.TemporaryDirectory(prefix="pycaret-batch-") as tmp:
        staged = Path(tmp) / f"input{suffix}"
        size = await _stage_upload(file, staged, get_settings().batch_max_upload_bytes)
        if size == 0:
            raise ApiError(
                status.HTTP_400_BAD_REQUEST, "uploaded_file_is_empty", "uploaded file is empty"
            )
        check_batch_upload(db, d.workspace_id, size)
        with staged.open("rb") as fp:
            input_uri = get_object_store().put_file(
                f"batch-predictions/{batch_id}/input{suffix}", fp
            )
    if on_staged is not None:
        on_staged()

    job = Job(
        kind=svc.JOB_KIND,
        status="queued",
        payload={"batch_prediction_id": batch_id, "deployment_id": d.id},
        max_attempts=1,
    )
    db.add(job)
    db.flush()
    b = BatchPrediction(
        id=batch_id,
        workspace_id=d.workspace_id,
        deployment_id=d.id,
        job_id=job.id,
        status="queued",
        input_format=fmt[0],
        input_filename=(file.filename or "")[:255] or None,
        input_uri=input_uri,
        input_bytes=size,
        options={"ignore_extra_columns": ignore_extra_columns, **(extra or {})},
        created_by=user.id,
    )
    db.add(b)
    db.commit()
    db.refresh(b)
    svc.submit(b.id, job.id)
    return b


@router.get("/deployments/{deployment_ref}/batch-jobs")
def list_batch_jobs(
    deployment_ref: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    limit: int = 50,
) -> list[dict]:
    d = _get_deployment(db, deployment_ref)
    _require_access(user, db, d.workspace_id)
    rows = db.scalars(
        select(BatchPrediction)
        .where(BatchPrediction.deployment_id == d.id)
        .order_by(BatchPrediction.created_at.desc())
        .limit(max(1, min(limit, 200)))
    ).all()
    return [_serialise(b) for b in rows]


def _get_batch(db: Session, user, batch_id: str) -> BatchPrediction:
    b = db.get(BatchPrediction, batch_id)
    if b is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "batch_job_not_found", "batch job not found")
    _require_access(user, db, b.workspace_id)
    return b


@router.get("/batch-jobs/{batch_id}")
def get_batch_job(
    batch_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    return _serialise(_get_batch(db, user, batch_id))


@router.get("/batch-jobs/{batch_id}/download")
def download_batch_result(
    batch_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> Response:
    b = _get_batch(db, user, batch_id)
    if b.status != "succeeded" or not b.output_uri:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "batch_job_is_status_no_result_file",
            f"batch job is {b.status!r}; no result file available",
            status_=b.status,
        )
    from pycaret_server.storage import get_object_store

    try:
        blob = get_object_store().get_bytes(b.output_uri)
    except Exception as exc:  # noqa: BLE001
        raise ApiError(
            status.HTTP_404_NOT_FOUND, "result_file_is_missing", "result file is missing"
        ) from exc
    return Response(
        content=blob,
        media_type=svc.media_type_for(b.input_format),
        headers={"Content-Disposition": _content_disposition(b.output_filename)},
    )
