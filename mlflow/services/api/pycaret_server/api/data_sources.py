"""Data-source CRUD + file-upload routes.

Mounted under ``/api/v1/workspaces/{workspace_id}/data-sources`` for listing
and creation; ``/api/v1/data-sources/{id}`` for fetch + delete. CSV/Excel/
Parquet uploads go through the configured ``ObjectStore`` under the key
``data-sources/<workspace_id>/<uuid>.<ext>`` — ``file://…`` on the local backend,
``s3://…`` on S3/MinIO — and the resulting ``DataSource`` row carries
``kind="csv_upload"`` / ``"excel_upload"`` / ``"parquet_upload"`` with a
driver-specific ``config`` (path, sha256, size_bytes, columns, …). Every
reader resolves ``config['path']`` through
``pycaret_server/datasources/uploads.py``; see also
``pycaret_server/datasources/{csv,excel,parquet}_driver.py``.

Every other kind with a registered driver (``postgres``, ``mysql``,
``sqlserver``, ``oracle``, ``redshift``, ``bigquery``, ``snowflake``,
``http``) registers a config dict without uploading anything — their data is pulled lazily by
the registered ``DatasourceDriver`` (credentialed ones go through a
``Connection`` + ``Secret`` — see ``api/connections.py``).
"""

from __future__ import annotations

import hashlib
import io
import logging
import tempfile
import threading
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Any

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    UploadFile,
    status,
)
from fastapi.concurrency import run_in_threadpool
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from pycaret_server import body_fields
from pycaret_server.api.project_access import require_workspace_writer
from pycaret_server.api.workspaces import _require_access
from pycaret_server.auth import CurrentUser
from pycaret_server.billing.account_limits import check_dataset_shape
from pycaret_server.billing.plans import check_dataset_count, check_dataset_upload
from pycaret_server.config import get_settings
from pycaret_server.datasources.csv_text import canonicalise_file
from pycaret_server.datasources.csv_text import csv_summary as _csv_summary
from pycaret_server.datasources.normalize import (
    NormalizeError,
    check_excel_container,
    default_sheet,
    excel_to_csv,
    inspect_excel,
    json_to_csv,
    parquet_to_csv,
)
from pycaret_server.datasources.redaction import redact_config
from pycaret_server.datasources.tabular_limits import (
    DecompressedTooLarge,
    TableTooLarge,
    check_decompressed,
    check_table_shape,
    parquet_info,
    zip_uncompressed_size,
)
from pycaret_server.datasources.uploads import (
    CSV_KINDS,
    UPLOAD_KINDS,
    delete_upload,
    read_upload_bytes,
    strip_server_only_keys,
    upload_is_shared,
    upload_key,
    upload_stamp,
    upload_uri,
)
from pycaret_server.db import (
    Analysis,
    DataSource,
    DriverDigest,
    Experiment,
    ScheduledJob,
    Workspace,
    get_db,
)
from pycaret_server.errors import ApiError, from_exception

router = APIRouter(tags=["data-sources"])
_log = logging.getLogger(__name__)

# Hard guardrails. Tests deliberately push small files; production ops can bump
# these via config later. We keep the value in Python so schema changes don't
# force a migration — the cap is policy, not durable state. Shared across every
# file-upload kind (CSV, Excel, Parquet) — same physical risk (disk + memory),
# same knob.
_MAX_UPLOAD_BYTES = 64 * 1024 * 1024  # 64 MB
# Kinds created through ``/upload`` routes, never via the JSON register route.
_UPLOAD_KINDS = set(UPLOAD_KINDS)


def _registrable_kinds() -> set[str]:
    """Kinds ``POST /workspaces/{id}/data-sources`` accepts: every registered
    driver that isn't an upload kind. Derived from the driver registry so a
    kind can never be accepted without a driver able to read it."""
    from pycaret_server.datasources import list_kinds

    # ``images`` is created by its own upload route (api/image_sources.py).
    return set(list_kinds()) - _UPLOAD_KINDS - {"images"}


# Profile cache: ``{data_source_id: (stamp, sample_rows, target, payload)}``.
# Process-local; that's fine for now since the dev server runs in-process and
# the prod deploy is single-worker. When the file's (mtime_ns, size), the
# requested ``sample_rows`` or the resolved target changes we recompute.
# Keeps the EDA dashboard instant on repeat loads of the same dataset.
# ``stamp`` is ``(mtime_ns, size)`` for uploads and the ``"remote"`` sentinel
# for driver-backed sources, which have no file to stat. The target is part of
# the key because it changes the payload — leakage, class balance, the quality
# score and the suggested task are all target-dependent, so a profile computed
# without one must not be served to a caller that supplied one.
_PROFILE_CACHE: dict[str, tuple] = {}
_PROFILE_CACHE_LOCK = threading.Lock()
#: data source id -> monotonic time its profile was cached (see ``shared_cache_ttl_seconds``).
_PROFILE_AT: dict[str, float] = {}


def _profile_hit(data_source_id: str, head: tuple) -> dict | None:
    """The cached profile when its ``(stamp, sample_rows, target)`` matches and it is not too old.

    The TTL (``shared_cache_ttl_seconds``) only applies to entries whose stamp cannot
    detect a change (driver sources and object-store uploads), so another API replica's
    refresh shows up within the TTL.
    """
    import time as _time

    from pycaret_server.config import get_settings

    with _PROFILE_CACHE_LOCK:
        cached = _PROFILE_CACHE.get(data_source_id)
        if cached is None or cached[:3] != head:
            return None
        ttl = get_settings().shared_cache_ttl_seconds
        weak = head[0] == "remote" or (isinstance(head[0], tuple) and head[0][:1] == (0,))
        if ttl and weak and _time.monotonic() - _PROFILE_AT.get(data_source_id, 0.0) > ttl:
            return None
        return cached[3]


def _profile_store(data_source_id: str, entry: tuple) -> None:
    import time as _time

    with _PROFILE_CACHE_LOCK:
        _PROFILE_CACHE[data_source_id] = entry
        _PROFILE_AT[data_source_id] = _time.monotonic()


def invalidate_profile_cache(data_source_id: str) -> None:
    """Drop the cached dataset profile for one data source (Refresh button)."""
    with _PROFILE_CACHE_LOCK:
        _PROFILE_CACHE.pop(data_source_id, None)
        _PROFILE_AT.pop(data_source_id, None)
    from pycaret_server.data_doctor import cache as _doctor_cache

    _doctor_cache.clear(data_source_id)


# ---------------------------------------------------------------- serialise


def _can_edit_config(user, membership) -> bool:
    """True for roles that may edit connectors (they see static header values)."""
    from pycaret_server.api.connections import _can_run_sql

    return _can_run_sql(user, membership)


def _serialise(
    ds: DataSource, *, reveal_headers: bool = False, warnings: list[dict] | None = None
) -> dict:
    return {
        "id": ds.id,
        "workspace_id": ds.workspace_id,
        "name": ds.name,
        "kind": ds.kind,
        "description": ds.description,
        # Inline credentials and URL secrets are masked for everyone; static
        # auth headers are masked for read-only roles (audit DC-6).
        "config": redact_config(ds.config, reveal_headers=reveal_headers),
        "created_at": ds.created_at,
        "created_by": ds.created_by,
        # A working source that cannot see everything (e.g. Shopify without read_all_orders:
        # only the last 60 days of orders), from the last test or refresh of its connection.
        "warnings": warnings or [],
    }


# ------------------------------------------------------------------- list


@router.get("/workspaces/{workspace_id}/data-sources")
def list_data_sources(
    workspace_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> list[dict]:
    ws = db.get(Workspace, workspace_id)
    if ws is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "workspace_not_found", "workspace not found")
    membership = _require_access(user, db, ws.id)
    rows = db.scalars(
        select(DataSource)
        .where(DataSource.workspace_id == workspace_id)
        .order_by(DataSource.created_at.desc())
    ).all()
    from pycaret_server.perms import service as perms

    rows = perms.filter_visible(db, user, workspace_id, "data_source", rows)
    reveal = _can_edit_config(user, membership)
    from pycaret_server.api.connections import connection_warnings_for_sources

    warned = connection_warnings_for_sources(db, list(rows))
    return [_serialise(r, reveal_headers=reveal, warnings=warned.get(r.id)) for r in rows]


# ------------------------------------------------------------------- upload (shared)


@contextmanager
def _staging_dir() -> Iterator[Path]:
    """Yield a private temp dir that is removed however the request exits.

    Uploads are staged on local disk before they reach the object store so
    the size cap, the checksum and the pandas parse all run against bytes
    that never entered the bucket. A rejected upload therefore needs no
    remote cleanup — which matters because deleting from a remote store is
    a network call that can itself fail and leave the orphan behind.
    """
    tmp = tempfile.mkdtemp(prefix="pycaret-upload-")
    try:
        yield Path(tmp)
    finally:
        import shutil

        shutil.rmtree(tmp, ignore_errors=True)


def _table_too_large(exc: DecompressedTooLarge) -> ApiError:
    """413 for a file that expands past a limit; coded when the limit is the shape."""
    if isinstance(exc, TableTooLarge):
        cap = exc.params["cap"]
        if exc.code == "upload_too_many_columns":
            return ApiError(
                413, "upload_too_many_columns", str(exc), columns=exc.params["columns"], cap=cap
            )
        return ApiError(413, "upload_too_many_cells", str(exc), cells=exc.params["cells"], cap=cap)
    return ApiError(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, "payload_too_large", str(exc))


def check_upload_rows(rows: int) -> None:
    """Raise :class:`DecompressedTooLarge` (-> 413) past ``upload_max_rows``."""
    limit = get_settings().upload_max_rows
    if rows > limit:
        raise DecompressedTooLarge(
            f"the file has {rows:,} rows, more than the {limit:,} allowed "
            "(PYCARET_UPLOAD_MAX_ROWS); split it into smaller files"
        )


def _store_upload(key: str, staged: Path) -> str:
    """Stream the staged file into the object store; return its URI.

    The URI (``file://…`` locally, ``s3://…`` on MinIO/S3) is what lands in
    ``config['path']``. Recording the bare local path instead — which is
    what this route used to do — produced a value ``S3ObjectStore`` refuses
    to parse, so every later read of the upload failed on a MinIO deploy.
    """
    from pycaret_server.storage import get_object_store

    with staged.open("rb") as fp:
        return get_object_store().put_file(key, fp)


async def _stream_upload_to_disk(
    file: UploadFile, target: Path, *, max_bytes: int = _MAX_UPLOAD_BYTES
) -> tuple[str, int]:
    """Stream ``file`` to ``target`` in 1 MB chunks, enforcing ``max_bytes``.

    Returns ``(sha256_hex, total_bytes)``. On any failure (including the
    size cap), best-effort deletes the partial file before re-raising so a
    rejected upload doesn't leave orphaned bytes on disk.
    """
    hasher = hashlib.sha256()
    total = 0
    try:
        with target.open("wb") as f:
            while True:
                chunk = await file.read(1024 * 1024)
                if not chunk:
                    break
                total += len(chunk)
                if total > max_bytes:
                    raise ApiError(
                        status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                        "upload_exceeds_value_mb_cap",
                        f"upload exceeds {max_bytes // (1024 * 1024)} MB cap",
                        value=max_bytes // (1024 * 1024),
                    )
                hasher.update(chunk)
                f.write(chunk)
    except Exception:
        # Best-effort cleanup; propagate the original error.
        target.unlink(missing_ok=True)
        raise
    return hasher.hexdigest(), total


#: ``data_sources.name`` is ``String(128)``.
MAX_SOURCE_NAME = 128


def clean_source_name(name: str | None) -> str:
    """The trimmed name, or a coded 4xx when it is blank or too long for the column."""
    cleaned = (name or "").strip()
    if not cleaned:
        raise ApiError(status.HTTP_400_BAD_REQUEST, "name_is_required", "name is required")
    if len(cleaned) > MAX_SOURCE_NAME:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "data_source_name_too_long",
            f"the name is longer than {MAX_SOURCE_NAME} characters; use a shorter one",
            max=MAX_SOURCE_NAME,
        )
    return cleaned


def _check_name_available(db: Session, workspace_id: str, name: str) -> str:
    """Validate ``name`` for a new data source in the workspace; return the trimmed name."""
    name = clean_source_name(name)
    if (
        db.scalar(
            select(DataSource).where(
                DataSource.workspace_id == workspace_id, DataSource.name == name
            )
        )
        is not None
    ):
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "data_source_name_already_exists",
            f"data source {name!r} already exists",
            name=name,
        )
    return name


# ------------------------------------------------------------------- upload CSV


@router.post(
    "/workspaces/{workspace_id}/data-sources/upload",
    status_code=status.HTTP_201_CREATED,
)
async def upload_csv(
    workspace_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    file: Annotated[UploadFile, File()],
    name: Annotated[str, Form()],
    description: Annotated[str | None, Form()] = None,
) -> dict:
    """Upload a CSV and register it as a ``csv_upload`` DataSource.

    The file is read in chunks; we reject anything over `_MAX_UPLOAD_BYTES`
    before it hits disk. A SHA-256 checksum and a quick `pd.read_csv` sample
    are recorded in ``config`` so the UI can preview columns without
    re-uploading.
    """
    ws = db.get(Workspace, workspace_id)
    if ws is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "workspace_not_found", "workspace not found")
    require_workspace_writer(user, db, ws.id)
    name = _check_name_available(db, workspace_id, name)
    check_dataset_count(db, workspace_id)

    file_id = str(uuid.uuid4())
    with _staging_dir() as staging:
        target = staging / f"{file_id}.csv"
        sha256_hex, total = await _stream_upload_to_disk(file, target)
        check_dataset_upload(db, workspace_id, total)

        # Sample the file with pandas so the UI has column metadata immediately.
        # Parsing is blocking work: run it off the event loop.
        try:
            if await run_in_threadpool(canonicalise_file, target):
                # What is stored (and checked on every read) is the rewritten file.
                data = target.read_bytes()
                sha256_hex, total = hashlib.sha256(data).hexdigest(), len(data)
                check_dataset_upload(db, workspace_id, total)
            columns, rows_est = await run_in_threadpool(_csv_summary, target)
            check_upload_rows(rows_est)
        except NormalizeError as exc:
            raise _normalize_error(exc) from exc
        except ApiError:
            raise
        except DecompressedTooLarge as exc:
            raise _table_too_large(exc) from exc
        except Exception as exc:  # noqa: BLE001
            raise ApiError(
                status.HTTP_400_BAD_REQUEST,
                "could_not_parse_csv_exc",
                f"could not parse CSV: {exc}",
                exc=exc,
            ) from exc

        check_dataset_shape(db, workspace_id, rows=rows_est, columns=len(columns))
        uri = _store_upload(upload_key(workspace_id, file_id, ".csv"), target)

    ds = DataSource(
        workspace_id=workspace_id,
        name=name,
        kind="csv_upload",
        description=description,
        config={
            "path": uri,
            "sha256": sha256_hex,
            "size_bytes": total,
            "rows": max(0, rows_est),
            "columns": columns,
            "uploaded_at": datetime.now(UTC).isoformat(),
        },
        created_by=user.id,
    )
    db.add(ds)
    db.commit()
    db.refresh(ds)
    return _serialise(ds)


# ------------------------------------------- upload Excel / Parquet / JSON
#
# Every non-CSV file is normalised to CSV at ingest (see
# ``datasources/normalize.py``) and registered as a ``csv_upload``, so the
# profile, versions, training, batch predictions and drift all read it exactly
# like a CSV. The original format is kept in ``config['source_format']``.


def _normalize_error(exc: NormalizeError) -> ApiError:
    code = exc.code  # one of the NormalizeError codes (see locales errors.json)
    return ApiError(status.HTTP_422_UNPROCESSABLE_ENTITY, code, exc.message, **exc.params)


async def _register_normalized(
    *,
    workspace_id: str,
    user: Any,
    db: Session,
    file: UploadFile,
    name: str,
    description: str | None,
    source_format: str,
    convert: Any,
) -> dict:
    """Stage ``file``, run ``convert(received, csv_path, cap) -> extra config``, store the CSV."""
    ws = db.get(Workspace, workspace_id)
    if ws is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "workspace_not_found", "workspace not found")
    require_workspace_writer(user, db, ws.id)
    name = _check_name_available(db, workspace_id, name)
    check_dataset_count(db, workspace_id)

    file_id = str(uuid.uuid4())
    with _staging_dir() as staging:
        received = staging / f"{file_id}.upload"
        _sha, total = await _stream_upload_to_disk(file, received)
        return await register_received(
            workspace_id=workspace_id,
            user=user,
            db=db,
            staging=staging,
            received=received,
            total=total,
            file_id=file_id,
            name=name,
            description=description,
            source_format=source_format,
            source_filename=file.filename,
            convert=convert,
        )


async def register_received(
    *,
    workspace_id: str,
    user: Any,
    db: Session,
    staging: Path,
    received: Path,
    total: int,
    file_id: str,
    name: str,
    description: str | None,
    source_format: str,
    source_filename: str | None,
    convert: Any,
    extra_config: dict[str, Any] | None = None,
    decompressed_cap: int | None = None,
) -> dict:
    """Convert a staged file to CSV, run every limit and register the data source.

    Shared by the upload routes and the data-import routes (URL, gallery,
    synthetic). ``name`` is already validated; the caller has checked the
    writer role and the dataset count.
    """
    check_dataset_upload(db, workspace_id, total)
    target = staging / f"{file_id}.csv"
    cap = decompressed_cap or get_settings().upload_max_decompressed_bytes
    try:
        extra = await run_in_threadpool(convert, received, target, cap)
        columns, rows = await run_in_threadpool(_csv_summary, target)
        check_upload_rows(rows)
    except NormalizeError as exc:
        raise _normalize_error(exc) from exc
    except ApiError:
        raise
    except DecompressedTooLarge as exc:
        raise _table_too_large(exc) from exc
    except Exception as exc:  # noqa: BLE001
        # Parser messages can quote file content or server paths: log, never echo.
        _log.warning("could not read a %s file for workspace %s: %s", source_format, workspace_id, exc)
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "file_unreadable",
            f"could not read the {source_format} file; check it is a valid file",
        ) from exc
    csv_sha = hashlib.sha256(target.read_bytes()).hexdigest()
    csv_size = target.stat().st_size
    # What is stored and trained on is the CSV, not the compressed upload.
    check_dataset_upload(db, workspace_id, csv_size)
    check_dataset_shape(db, workspace_id, rows=rows, columns=len(columns))
    uri = _store_upload(upload_key(workspace_id, file_id, ".csv"), target)

    ds = DataSource(
        workspace_id=workspace_id,
        name=name,
        kind="csv_upload",
        description=description,
        config={
            "path": uri,
            "sha256": csv_sha,
            "size_bytes": csv_size,
            "rows": rows,
            "columns": columns,
            "source_format": source_format,
            "source_filename": source_filename,
            "source_size_bytes": total,
            "uploaded_at": datetime.now(UTC).isoformat(),
            **extra,
            **(extra_config or {}),
        },
        created_by=user.id,
    )
    db.add(ds)
    db.commit()
    db.refresh(ds)
    return _serialise(ds)


def excel_converter(sheet_name: str | None) -> Any:
    """``convert`` callable for :func:`register_received` (Excel workbook)."""

    def convert(received: Path, target: Path, cap: int) -> dict[str, Any]:
        check_excel_container(received)
        check_decompressed(zip_uncompressed_size(received), cap)
        sheets, sheet, _rows = excel_to_csv(received, target, sheet_name)
        return {"sheet_name": sheet, "sheet_names": [s.name for s in sheets]}

    return convert


def parquet_convert(received: Path, target: Path, cap: int) -> dict[str, Any]:
    """``convert`` callable for :func:`register_received` (Parquet)."""
    try:
        info = parquet_info(received)
    except Exception as exc:  # noqa: BLE001
        raise NormalizeError(
            "parquet_unreadable", "the file is not a readable Parquet file"
        ) from exc
    check_decompressed(info.uncompressed_bytes, cap)
    check_upload_rows(info.rows)
    check_table_shape(info.rows, len(info.columns))
    parquet_to_csv(received, target)
    return {}


def json_convert(received: Path, target: Path, cap: int) -> dict[str, Any]:  # noqa: ARG001
    """``convert`` callable for :func:`register_received` (JSON / JSON Lines)."""
    json_to_csv(received, target)
    return {}


def csv_convert(received: Path, target: Path, cap: int) -> dict[str, Any]:  # noqa: ARG001
    """``convert`` callable for :func:`register_received` (CSV / TSV text)."""
    import shutil

    shutil.copyfile(received, target)
    canonicalise_file(target)
    return {}


@router.post("/workspaces/{workspace_id}/data-sources/inspect-excel")
async def inspect_excel_upload(
    workspace_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    file: Annotated[UploadFile, File()],
) -> dict:
    """List a workbook's sheets (name, rows, columns) without registering it.

    The web app calls this when a workbook is chosen so the user can pick the
    sheet before uploading. Nothing is stored.
    """
    ws = db.get(Workspace, workspace_id)
    if ws is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "workspace_not_found", "workspace not found")
    require_workspace_writer(user, db, ws.id)
    with _staging_dir() as staging:
        received = staging / "inspect.upload"
        await _stream_upload_to_disk(file, received)
        try:
            check_excel_container(received)
            check_decompressed(
                zip_uncompressed_size(received), get_settings().upload_max_decompressed_bytes
            )
            sheets = await run_in_threadpool(inspect_excel, received)
        except NormalizeError as exc:
            raise _normalize_error(exc) from exc
        except DecompressedTooLarge as exc:
            raise ApiError(
                status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, "payload_too_large", str(exc)
            ) from exc
    return {
        "sheets": [{"name": s.name, "rows": s.rows, "columns": s.columns} for s in sheets],
        "default_sheet": default_sheet(sheets),
    }


@router.post(
    "/workspaces/{workspace_id}/data-sources/upload-excel",
    status_code=status.HTTP_201_CREATED,
)
async def upload_excel(
    workspace_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    file: Annotated[UploadFile, File()],
    name: Annotated[str, Form()],
    description: Annotated[str | None, Form()] = None,
    sheet_name: Annotated[str | None, Form()] = None,
) -> dict:
    """Upload an ``.xlsx`` workbook; the chosen sheet becomes a ``csv_upload``.

    ``sheet_name`` defaults to the first non-empty sheet; every sheet name is
    recorded in ``config['sheet_names']``. The first row is the header,
    formulas read as their cached values and dates are parsed. Legacy ``.xls``,
    password-protected, corrupt and empty workbooks are a coded 422.
    """

    convert = excel_converter(sheet_name)

    return await _register_normalized(
        workspace_id=workspace_id,
        user=user,
        db=db,
        file=file,
        name=name,
        description=description,
        source_format="excel",
        convert=convert,
    )


@router.post(
    "/workspaces/{workspace_id}/data-sources/upload-parquet",
    status_code=status.HTTP_201_CREATED,
)
async def upload_parquet(
    workspace_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    file: Annotated[UploadFile, File()],
    name: Annotated[str, Form()],
    description: Annotated[str | None, Form()] = None,
) -> dict:
    """Upload a ``.parquet`` file; it is converted to a ``csv_upload``."""

    convert = parquet_convert

    return await _register_normalized(
        workspace_id=workspace_id,
        user=user,
        db=db,
        file=file,
        name=name,
        description=description,
        source_format="parquet",
        convert=convert,
    )


@router.post(
    "/workspaces/{workspace_id}/data-sources/upload-json",
    status_code=status.HTTP_201_CREATED,
)
async def upload_json(
    workspace_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    file: Annotated[UploadFile, File()],
    name: Annotated[str, Form()],
    description: Annotated[str | None, Form()] = None,
) -> dict:
    """Upload ``.json`` (array of records) or ``.jsonl``; converted to a ``csv_upload``."""

    convert = json_convert

    return await _register_normalized(
        workspace_id=workspace_id,
        user=user,
        db=db,
        file=file,
        name=name,
        description=description,
        source_format="json",
        convert=convert,
    )


# --------------------------------------------------------- register connectors


@router.post(
    "/workspaces/{workspace_id}/data-sources",
    status_code=status.HTTP_201_CREATED,
)
def register_connector(
    workspace_id: str,
    payload: dict,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    """Register a non-upload DataSource (any registered driver kind except uploads).

    Payload shape::

        {"name": "...", "kind": "postgres"|"mysql"|"http"|..., "config": {...},
         "description": "..."}

    No connectivity check is performed — that happens at run dispatch time.
    """
    ws = db.get(Workspace, workspace_id)
    if ws is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "workspace_not_found", "workspace not found")
    require_workspace_writer(user, db, ws.id)

    name = clean_source_name(body_fields.text(payload, "name"))
    kind = body_fields.text(payload, "kind")
    description = body_fields.text(payload, "description")
    allowed = _registrable_kinds()
    if kind not in allowed:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "kind_must_be_one_of_allowed_use",
            f"kind must be one of {sorted(allowed)}; use /upload for file uploads",
            allowed=sorted(allowed),
        )
    if (
        db.scalar(
            select(DataSource).where(
                DataSource.workspace_id == workspace_id, DataSource.name == name
            )
        )
        is not None
    ):
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "data_source_name_already_exists",
            f"data source {name!r} already exists",
            name=name,
        )
    check_dataset_count(db, workspace_id)

    ds = DataSource(
        workspace_id=workspace_id,
        name=str(name),
        kind=str(kind),
        description=description,
        # Location keys, ``connection_id`` and the sample flag are server-only:
        # a caller-chosen ``path`` was read as an upload (DC-1) and a
        # caller-chosen ``connection_id`` borrowed that connection's secret (DC-2).
        config=strip_server_only_keys(
            payload.get("config") if isinstance(payload.get("config"), dict) else None
        ),
        created_by=user.id,
    )
    db.add(ds)
    db.commit()
    db.refresh(ds)
    return _serialise(ds)


# --------------------------------------------------------- get + delete


@router.get("/data-sources/{data_source_id}")
def get_data_source(
    data_source_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    ds = db.get(DataSource, data_source_id)
    if ds is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "data_source_not_found", "data source not found")
    membership = _require_access(user, db, ds.workspace_id)
    from pycaret_server.api.connections import connection_warnings_for_sources

    warned = connection_warnings_for_sources(db, [ds])
    return _serialise(
        ds, reveal_headers=_can_edit_config(user, membership), warnings=warned.get(ds.id)
    )


@router.get("/data-sources/{data_source_id}/usage")
def get_data_source_usage(
    data_source_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    """Count what still points at this data source.

    Deleting a source detaches its experiments and analyses (the FK is
    ``SET NULL``) and any retrain schedule on those experiments then has no
    data to run on, so the UI warns with these counts before confirming.
    """
    ds = db.get(DataSource, data_source_id)
    if ds is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "data_source_not_found", "data source not found")
    _require_access(user, db, ds.workspace_id)
    experiment_ids = list(
        db.scalars(select(Experiment.id).where(Experiment.data_source_id == ds.id))
    )
    analyses = (
        db.scalar(
            select(func.count()).select_from(Analysis).where(Analysis.data_source_id == ds.id)
        )
        or 0
    )
    schedules = 0
    if experiment_ids:
        schedules = (
            db.scalar(
                select(func.count())
                .select_from(ScheduledJob)
                .where(
                    ScheduledJob.kind == "retrain",
                    ScheduledJob.workspace_id == ds.workspace_id,
                    ScheduledJob.target_id.in_(experiment_ids),
                )
            )
            or 0
        )
    return {
        "experiments": len(experiment_ids),
        "analyses": int(analyses),
        "schedules": int(schedules),
    }


def _require_profile_access(user: Any, db: Session, ds: DataSource, *, raw: bool = True) -> None:
    """Profiling re-runs a database source's SQL, so it needs the same role as
    running SQL (refresh / preview); file sources only need membership.

    ``raw`` (the default) is for paths that return unfiltered data (profile, doctor,
    validation): a viewer under a row-security policy is refused there. Query paths pass
    ``raw=False`` and apply the policy themselves (``bi_security``).
    """
    from pycaret_server.api.connections import SQL_SOURCE_KINDS, _require_sql_role

    if ds.kind in SQL_SOURCE_KINDS:
        _require_sql_role(user, db, ds.workspace_id)
    else:
        _require_access(user, db, ds.workspace_id)
    if raw:
        from pycaret_server import bi_security

        bi_security.guard_raw_access(
            db, bi_security.viewer_for(db, user, ds.workspace_id), "data_source", ds.id
        )


def read_source_frame(db: Session, ds: DataSource):
    """The whole table of a data source as a DataFrame (profile and data doctor).

    Uploads are read from the object store; every other kind goes through its
    registered driver. Errors are coded and never carry paths or credentials.
    """
    cfg = ds.config or {}
    if ds.kind == "csv_upload":
        try:
            import pandas as pd

            return pd.read_csv(io.BytesIO(read_upload_bytes(cfg, workspace_id=ds.workspace_id, db=db)))
        except Exception as exc:  # noqa: BLE001
            # The detail can carry paths or bucket names (DC-7): log it only.
            _log.warning("data source %s could not read CSV: %s", ds.id, exc)
            raise ApiError(
                status.HTTP_400_BAD_REQUEST,
                "could_not_read_the_uploaded_csv_check",
                "could not read the uploaded CSV; check the file or upload it again",
            ) from exc

    # Driver-backed source (postgres, http, ...): the registered DatasourceDriver.read_full.
    from pycaret_server.api.connections import resolve_datasource_read, safe_driver_error
    from pycaret_server.datasources import get_driver
    from pycaret_server.datasources.base import DatasourceDriverError
    from pycaret_server.datasources.sql_guard import QueryRejectedError, RowCapExceededError

    try:
        driver = get_driver(ds.kind)
    except Exception as exc:  # noqa: BLE001
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "no_driver_registered_for_data_source_kind",
            f"no driver registered for data source kind {ds.kind!r}",
            kind=ds.kind,
        ) from exc
    read_config, secret_value = resolve_datasource_read(db, ds)
    from pycaret_server.datasources.sql_guard import row_cap_scope

    try:
        with row_cap_scope(read_config):
            df = driver.read_full(config=read_config, secret_value=secret_value)
    except (QueryRejectedError, RowCapExceededError) as exc:
        raise from_exception(status.HTTP_422_UNPROCESSABLE_ENTITY, exc) from exc
    except DatasourceDriverError as exc:
        raise ApiError(
            status.HTTP_502_BAD_GATEWAY,
            "upstream_error",
            safe_driver_error(exc, f"read the {ds.kind} source"),
        ) from exc
    except Exception as exc:  # noqa: BLE001
        raise ApiError(
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            "internal_error",
            safe_driver_error(exc, "read the data source"),
        ) from exc
    if df is None or getattr(df, "empty", False):
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "data_source_returned_no_rows_nothing_to",
            "data source returned no rows — nothing to profile",
        )
    return df


@router.get("/data-sources/{data_source_id}/profile")
def dataset_profile(
    data_source_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    sample_rows: int = 10,
    target_column: str | None = None,
) -> dict:
    """Profile of the dataset, plus ``target_resolution`` (how the target was chosen).

    See :func:`_dataset_profile_cached` for the profile itself. ``target_resolution``
    is ``{column, source: "request" | "experiment" | "experiment_latest", ...}``
    or ``None``; when several Experiments disagree the most recently updated
    one is used and ``candidates`` lists every label.
    """
    from pycaret_server.api.recommendations import target_resolution_for

    ds = db.get(DataSource, data_source_id)
    if ds is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "data_source_not_found", "data source not found")
    resolution = target_resolution_for(db, user, data_source_id, target_column)
    profile = _dataset_profile_cached(
        data_source_id,
        user,
        db,
        sample_rows=sample_rows,
        target_column=(
            target_column
            if target_column is not None
            else (resolution["column"] if resolution else None)
        ),
    )
    return {**profile, "target_resolution": resolution}


def _dataset_profile_cached(
    data_source_id: str,
    user: CurrentUser,
    db: Session,
    sample_rows: int = 10,
    target_column: str | None = None,
) -> dict:
    """Return a rich one-shot profile of the dataset.

    Drives the EDA dashboard. Single endpoint so the dashboard renders
    without a chain of round-trips:

    - shape, memory, duplicate rows *and duplicate columns*, total +
      per-column missing
    - per-column profile: dtype + kind (numeric / categorical / datetime /
      boolean / text), missing %, unique, cardinality, stats (numeric:
      min/max/mean/median/std/skew/kurtosis/q1/q3/zeros%/IQR-outliers),
      30-bin histogram (numeric), top-10 value counts (categorical)
    - Pearson correlation matrix between numeric columns, *thresholded*
      at the engine's ``HIGH_CORRELATION_THRESHOLD``
    - target-aware signals: per-feature leakage scores, class balance
    - a weighted dataset quality score with its own arithmetic attached
    - a deterministic ``suggested_task`` with a stated reason
    - heuristic warnings (constant, ID-like, high cardinality, lots of
      missing, duplicate columns, outliers, leakage, class imbalance)
    - small head sample for the Sample tab

    ``target_column`` names the supervised label. When it is not
    supplied the server resolves it from the Experiments already bound
    to this DataSource (``recommendations._resolve_target_column`` —
    reused rather than re-derived, and deliberately conservative: it
    returns a name only when every supervised Experiment agrees). The
    target is **never** inferred from column names
    (``docs/revamp/DECISIONS.md``:94). Without a target the
    target-dependent signals are omitted rather than guessed.
    """
    ds = db.get(DataSource, data_source_id)
    if ds is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "data_source_not_found", "data source not found")
    _require_profile_access(user, db, ds)
    sample_rows = max(1, min(sample_rows, 50))
    cfg = ds.config or {}

    # Imported here rather than at module scope: recommendations.py
    # imports this module, so a top-level import would be circular.
    from pycaret_server.api.recommendations import _resolve_target_column

    # ``is not None`` (not truthiness), matching the recommendations
    # route: an explicit empty string is a caller-chosen "no target",
    # not a request to go looking for one.
    target = (
        target_column
        if target_column is not None
        else _resolve_target_column(db, user, data_source_id)
    ) or None

    # CSV upload path keeps its fast stat cache; remote drivers
    # fall back to a (data_source_id, sample_rows) cache that the user
    # can bust with the "Refresh" button on the Data screen (it calls
    # POST /data-sources/{id}/refresh which clears this entry).
    if ds.kind in CSV_KINDS:
        stamp = upload_stamp(cfg, workspace_id=ds.workspace_id, db=db)
        if stamp is None:
            raise ApiError(
                status.HTTP_410_GONE,
                "uploaded_file_no_longer_exists_in_storage",
                "uploaded file no longer exists in storage",
            )
        hit = _profile_hit(data_source_id, (stamp, sample_rows, target))
        if hit is not None:
            return hit

        df = read_source_frame(db, ds)

        payload = _compute_dataset_profile(df, sample_rows=sample_rows, name=ds.name, target=target)
        _profile_store(data_source_id, (stamp, sample_rows, target, payload))
        return payload

    # Driver-backed source (postgres, http, …) — go through the
    # registered DatasourceDriver.read_full so the EDA dashboard
    # works for every connection type without per-kind branching.
    hit = _profile_hit(data_source_id, ("remote", sample_rows, target))
    if hit is not None:
        return hit

    df = read_source_frame(db, ds)

    payload = _compute_dataset_profile(df, sample_rows=sample_rows, name=ds.name, target=target)
    # The "remote" sentinel keeps remote entries from being
    # invalidated by a CSV upload's mtime check.
    _profile_store(data_source_id, ("remote", sample_rows, target, payload))
    return payload


def _compute_dataset_profile(
    df,
    *,
    sample_rows: int = 10,
    name: str | None = None,
    target: str | None = None,
) -> dict:
    """Pure pandas profile — no engine deps so unit tests can hit it cheap.

    Kept intentionally JSON-safe; numpy scalars are coerced to floats and
    NaNs are replaced with ``None`` so the response serialises cleanly
    without ``allow_nan`` games.

    ``target`` names the supervised label when one is known. It unlocks
    the signals that are meaningless without it — per-feature leakage,
    class balance, and the classification/regression half of
    ``suggested_task`` — and is the reason this function takes a target
    at all: without one it structurally could not detect leakage, which
    is the single mistake this product's user cannot catch unaided. The
    caller resolves the name; nothing here guesses it.
    """
    import math

    import numpy as np
    import pandas as pd

    n_rows, n_cols = int(df.shape[0]), int(df.shape[1])
    memory_bytes = int(df.memory_usage(deep=True).sum())

    try:
        duplicates = int(df.duplicated().sum())
    except Exception:  # noqa: BLE001
        duplicates = 0
    cells = max(1, n_rows * n_cols)
    total_missing = int(df.isna().sum().sum())

    def _safe(x):
        if x is None:
            return None
        if isinstance(x, float) and (math.isnan(x) or math.isinf(x)):
            return None
        if isinstance(x, np.generic):
            v = x.item()
            if isinstance(v, float) and (math.isnan(v) or math.isinf(v)):
                return None
            return v
        if isinstance(x, (np.datetime64, pd.Timestamp)):
            return str(x)
        if isinstance(x, (str, int, bool)):
            return x
        if isinstance(x, float):
            return x
        return str(x)

    columns: list[dict] = []
    type_counts = {"numeric": 0, "categorical": 0, "datetime": 0, "boolean": 0, "text": 0}
    warnings: list[dict] = []

    for col in df.columns:
        s = df[col]
        missing = int(s.isna().sum())
        non_null = max(0, n_rows - missing)
        unique = int(s.nunique(dropna=True))

        if pd.api.types.is_bool_dtype(s):
            kind = "boolean"
        elif pd.api.types.is_datetime64_any_dtype(s):
            kind = "datetime"
        elif pd.api.types.is_numeric_dtype(s):
            kind = "numeric"
        else:
            # Object columns are resolved by sampling (the engine's own rule, so
            # the steps' dtype check agrees): date strings are "datetime",
            # free-form or near-unique strings "text", the rest "categorical".
            from pycaret.steps.dtypes import infer_kind

            inferred = infer_kind(s)
            kind = inferred if inferred in ("datetime", "text", "boolean") else "categorical"
        type_counts[kind] = type_counts.get(kind, 0) + 1

        col_info: dict = {
            "name": str(col),
            "dtype": str(s.dtype),
            "kind": kind,
            "missing": missing,
            "missing_pct": missing / max(1, n_rows),
            "unique": unique,
            "cardinality_pct": (unique / non_null) if non_null else 0.0,
            "is_constant": unique <= 1,
            # Filled in below once ``integer_valued`` is known: only string or
            # whole-number columns can be identifiers.
            "is_id_like": False,
            # Whole numbers only (an integer column read as float because of a
            # missing value still counts): lets privacy-sensitive consumers
            # treat an all-distinct one as an identifier, not a measurement.
            "integer_valued": False,
            "stats": None,
            "histogram": [],
            "top_values": [],
            "sample_values": [],
        }

        clean = s.dropna()
        if kind == "numeric" and not clean.empty:
            try:
                col_info["integer_valued"] = bool(
                    pd.api.types.is_integer_dtype(s)
                    or (np.isfinite(clean).all() and (clean % 1 == 0).all())
                )
            except Exception:  # noqa: BLE001
                pass
            try:
                q1 = float(clean.quantile(0.25))
                q3 = float(clean.quantile(0.75))
                iqr = q3 - q1
                lo, hi = q1 - 1.5 * iqr, q3 + 1.5 * iqr
                outliers = int(((clean < lo) | (clean > hi)).sum())
                col_info["stats"] = {
                    "min": _safe(clean.min()),
                    "max": _safe(clean.max()),
                    "mean": _safe(clean.mean()),
                    "median": _safe(clean.median()),
                    "std": _safe(clean.std()),
                    "skew": _safe(clean.skew()),
                    "kurtosis": _safe(clean.kurt()),
                    "q1": _safe(q1),
                    "q3": _safe(q3),
                    "zeros_pct": float((clean == 0).mean()),
                    "outliers_iqr": outliers,
                }
                # Use 30 bins; degenerate flat columns get 1 bin and that's fine.
                bins = max(1, min(30, max(1, int(np.sqrt(len(clean)))) + 1))
                if clean.min() == clean.max():
                    col_info["histogram"] = [
                        {
                            "bin_start": _safe(clean.min()),
                            "bin_end": _safe(clean.max()),
                            "count": int(len(clean)),
                        }
                    ]
                else:
                    counts, edges = np.histogram(clean.values, bins=bins)
                    col_info["histogram"] = [
                        {
                            "bin_start": float(edges[i]),
                            "bin_end": float(edges[i + 1]),
                            "count": int(counts[i]),
                        }
                        for i in range(len(counts))
                    ]
            except Exception:  # noqa: BLE001
                pass
        elif kind in ("categorical", "boolean", "text") and not clean.empty:
            try:
                vc = clean.value_counts(dropna=True).head(10)
                col_info["top_values"] = [
                    {
                        "value": str(idx),
                        "count": int(cnt),
                        "pct": float(cnt) / max(1, n_rows),
                    }
                    for idx, cnt in vc.items()
                ]
            except Exception:  # noqa: BLE001
                pass
        elif kind == "datetime" and not clean.empty:
            try:
                col_info["stats"] = {
                    "min": str(clean.min()),
                    "max": str(clean.max()),
                }
            except Exception:  # noqa: BLE001
                pass

        # First five distinct non-null values for the sidebar preview.
        try:
            col_info["sample_values"] = [_safe(v) for v in clean.drop_duplicates().head(5).tolist()]
        except Exception:  # noqa: BLE001
            pass

        # One distinct value per row only reads as an identifier for strings and
        # whole numbers; an all-distinct continuous float (price, temperature)
        # is a measurement. A single row is too little to call anything an ID.
        col_info["is_id_like"] = bool(
            n_rows > 1
            and unique == n_rows
            and (
                kind in ("categorical", "text")
                or (kind == "numeric" and col_info["integer_valued"])
            )
        )

        columns.append(col_info)

        # Heuristic warnings ─────────────────────────────────────────
        if col_info["is_constant"]:
            warnings.append(
                {
                    "kind": "constant",
                    "severity": "warn",
                    "column": col_info["name"],
                    "message": "Column is constant — drop before training.",
                    "params": {},
                }
            )
        if col_info["is_id_like"]:
            warnings.append(
                {
                    "kind": "id_like",
                    "severity": "warn",
                    "column": col_info["name"],
                    "message": "Every row has a unique value — looks like an ID column.",
                    "params": {},
                }
            )
        if kind in ("categorical", "text") and col_info["cardinality_pct"] > 0.5 and unique > 50:
            warnings.append(
                {
                    "kind": "high_cardinality",
                    "severity": "info",
                    "column": col_info["name"],
                    "message": f"High cardinality ({unique} unique values).",
                    "params": {"unique": int(unique)},
                }
            )
        if col_info["missing_pct"] > 0.5:
            warnings.append(
                {
                    "kind": "missing",
                    "severity": "warn",
                    "column": col_info["name"],
                    "message": f"{col_info['missing_pct'] * 100:.1f}% missing.",
                    "params": {"pct": round(col_info["missing_pct"] * 100, 1)},
                }
            )

    # Pearson correlation between numeric columns.
    numeric_names = [c["name"] for c in columns if c["kind"] == "numeric"]
    correlations: dict | None = None
    if len(numeric_names) >= 2:
        try:
            corr = df[numeric_names].corr().fillna(0).round(4)
            correlations = {
                "columns": numeric_names,
                "matrix": [[float(v) for v in row] for row in corr.values.tolist()],
            }
        except Exception:  # noqa: BLE001
            correlations = None

    if duplicates > 0:
        warnings.append(
            {
                "kind": "duplicates",
                "severity": "info",
                "column": None,
                "message": f"{duplicates} duplicate row{'s' if duplicates != 1 else ''}.",
                "params": {"count": int(duplicates)},
            }
        )

    # ── Deterministic quality signals (no LLM, no API key) ──────────
    #
    # Everything below lives in ``profile_signals`` as pure functions so
    # each rule is unit-testable without an upload or a database. See
    # that module for the thresholds and why each one is what it is.
    from pycaret_server.api import profile_signals as sig

    effective_target = target if (target and target in set(map(str, df.columns))) else None

    duplicate_column_sets = sig.duplicate_column_groups(df)
    warnings.extend(sig.duplicate_column_warnings(duplicate_column_sets))

    correlation_warnings = sig.high_correlation_warnings(columns, correlations, effective_target)
    warnings.extend(correlation_warnings)

    outlier_warns = sig.outlier_warnings(columns, n_rows)
    warnings.extend(outlier_warns)

    leakage_scores, leakage_warns, leakage_meta = sig.leakage_signals_with_meta(
        df, columns, effective_target
    )
    warnings.extend(leakage_warns)

    balance, balance_warns = sig.class_balance(df, columns, effective_target)
    warnings.extend(balance_warns)

    suggested_task = sig.suggest_task(df, columns, effective_target)

    quality = sig.quality_score(
        n_rows=n_rows,
        n_cols=n_cols,
        missing_pct=total_missing / cells,
        duplicate_rows=duplicates,
        duplicate_column_count=sum(len(g) - 1 for g in duplicate_column_sets),
        uninformative_columns=sum(1 for c in columns if c["is_constant"] or c["is_id_like"]),
        outlier_column_count=len(outlier_warns),
        numeric_column_count=type_counts.get("numeric", 0),
        high_correlation_pairs=len(correlation_warnings),
        imbalance_ratio=(balance or {}).get("imbalance_ratio"),
        leakage_flagged=len(leakage_warns),
        has_target=effective_target is not None,
    )

    # Head sample for the Sample tab.
    try:
        sample = df.head(sample_rows).copy()
        for c in sample.columns:
            sample[c] = sample[c].map(_safe)
        sample_records = sample.to_dict(orient="records")
    except Exception:  # noqa: BLE001
        sample_records = []

    return {
        "name": name,
        "shape": {"rows": n_rows, "cols": n_cols},
        "memory_bytes": memory_bytes,
        "duplicates": duplicates,
        "missing_total": total_missing,
        "missing_pct": total_missing / cells,
        "type_counts": type_counts,
        "columns": columns,
        "correlations": correlations,
        "warnings": warnings,
        "sample": sample_records,
        # ── target-aware + roll-up signals (additive; every pre-existing
        # key above is untouched, so existing consumers keep working) ──
        "target": effective_target,
        "duplicate_columns": duplicate_column_sets,
        "leakage": {
            "target": effective_target,
            "scores": leakage_scores,
            "suspicious_threshold": sig.LEAKAGE_SUSPICIOUS_THRESHOLD,
            "flagged": [w["column"] for w in leakage_warns],
            "sampling": leakage_meta,
        },
        "class_balance": balance,
        "quality": quality,
        "suggested_task": suggested_task,
    }


@router.delete("/data-sources/{data_source_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_data_source(
    data_source_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> None:
    ds = db.get(DataSource, data_source_id)
    if ds is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "data_source_not_found", "data source not found")
    require_workspace_writer(user, db, ds.workspace_id)

    # Clean up the uploaded object if any — every upload kind stashes its
    # object-store URI under ``config['path']``. ``delete_upload`` declines
    # to unlink anything outside the artifact root, which is what keeps a
    # sample-derived row (it points at the shared, bundled CSV) from taking
    # the whole deployment's copy of the dataset with it. The row below goes
    # either way: removing a sample from your workspace must always work.
    # Only an upload of this row's own workspace is ever removed (sdc2), and
    # it is kept while another row of that workspace still names it. A row of
    # another workspace naming it was forged before the location checks
    # (DC-5): it can neither delete the object nor keep it alive.
    if ds.kind in _UPLOAD_KINDS and not upload_is_shared(
        db, upload_uri(ds.config), workspace_id=ds.workspace_id, exclude_data_source_ids=[ds.id]
    ):
        delete_upload(ds.config, workspace_id=ds.workspace_id, db=db)

    if ds.kind == "images":
        from pycaret_server.api.image_sources import delete_source_files

        delete_source_files(ds)

    invalidate_profile_cache(data_source_id)
    from pycaret_server.drivers import digest as _digests
    from pycaret_server.scale import service as _scale

    _scale.purge_source(db, data_source_id)  # partitioned copies: rows and Parquet parts
    _digests.unschedule_where(db, DriverDigest.data_source_id == data_source_id)
    db.delete(ds)
    db.commit()


# ------------------------------------------------------------- w1-connectors: any file
#
# One pair of routes for every file format (CSV / TSV with explicit delimiter, encoding and
# decimal, Excel .xlsx / .xlsm / .xls with sheet and header row, ODS, JSON / JSON Lines, Parquet,
# Avro, ORC, XML, and a .gz / .zip around any of them). The file is normalised to CSV at ingest
# like the Excel / Parquet / JSON routes above; see ``connectors/formats.py``.

_FILE_OPTION_KEYS = (
    "sheet_name",
    "header_row",
    "skip_rows",
    "delimiter",
    "encoding",
    "decimal",
    "member",
    "record_path",
)


def _file_options(**raw: Any) -> Any:
    from pycaret_server.connectors.formats import FileOptions

    return FileOptions.from_mapping(raw)


def file_converter(fmt: str | None, options: Any, filename: str | None) -> Any:
    """``convert`` callable for :func:`register_received` (any supported file format)."""
    from pycaret_server.datasources.normalize import file_to_csv

    def convert(received: Path, target: Path, cap: int) -> dict[str, Any]:  # noqa: ARG001
        file_to_csv(received, target, fmt, options, filename=filename)
        return {}

    return convert


@router.post("/workspaces/{workspace_id}/data-sources/inspect-file")
async def inspect_file_upload(
    workspace_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    file: Annotated[UploadFile, File()],
    format: Annotated[str | None, Form()] = None,  # noqa: A002
    sheet_name: Annotated[str | None, Form()] = None,
    header_row: Annotated[str | None, Form()] = None,
    skip_rows: Annotated[str | None, Form()] = None,
    delimiter: Annotated[str | None, Form()] = None,
    encoding: Annotated[str | None, Form()] = None,
    decimal: Annotated[str | None, Form()] = None,
    member: Annotated[str | None, Form()] = None,
    record_path: Annotated[str | None, Form()] = None,
) -> dict:
    """What a file holds, without storing it: format, sheets, detected CSV settings, a sample.

    The web app calls this when a file is chosen so the person can fix the delimiter, the
    sheet or the header row before uploading.
    """
    from pycaret_server.connectors import formats

    ws = db.get(Workspace, workspace_id)
    if ws is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "workspace_not_found", "workspace not found")
    require_workspace_writer(user, db, ws.id)
    try:
        opts = _file_options(
            sheet_name=sheet_name, header_row=header_row, skip_rows=skip_rows,
            delimiter=delimiter, encoding=encoding, decimal=decimal, member=member,
            record_path=record_path,
        )
    except NormalizeError as exc:
        raise _normalize_error(exc) from exc
    with _staging_dir() as staging:
        received = staging / "inspect.upload"
        await _stream_upload_to_disk(file, received)
        try:
            return await run_in_threadpool(
                formats.inspect, received, file.filename, opts, fmt=format
            )
        except NormalizeError as exc:
            raise _normalize_error(exc) from exc
        except DecompressedTooLarge as exc:
            raise _table_too_large(exc) from exc


@router.post(
    "/workspaces/{workspace_id}/data-sources/upload-file",
    status_code=status.HTTP_201_CREATED,
)
async def upload_file(
    workspace_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    file: Annotated[UploadFile, File()],
    name: Annotated[str, Form()],
    description: Annotated[str | None, Form()] = None,
    format: Annotated[str | None, Form()] = None,  # noqa: A002
    sheet_name: Annotated[str | None, Form()] = None,
    header_row: Annotated[str | None, Form()] = None,
    skip_rows: Annotated[str | None, Form()] = None,
    delimiter: Annotated[str | None, Form()] = None,
    encoding: Annotated[str | None, Form()] = None,
    decimal: Annotated[str | None, Form()] = None,
    member: Annotated[str | None, Form()] = None,
    record_path: Annotated[str | None, Form()] = None,
) -> dict:
    """Upload a file in any supported format; it is stored as a ``csv_upload``.

    ``format`` is detected from the bytes and the name when blank. The chosen options are kept
    in the data source's config (``source_format``, ``sheet_name``, ``header_row``, ...).
    """
    raw = {
        "sheet_name": sheet_name, "header_row": header_row, "skip_rows": skip_rows,
        "delimiter": delimiter, "encoding": encoding, "decimal": decimal, "member": member,
        "record_path": record_path,
    }
    try:
        opts = _file_options(**raw)
    except NormalizeError as exc:
        raise _normalize_error(exc) from exc
    fmt = None if not format or format == "auto" else format
    kept = {k: v for k, v in raw.items() if v not in (None, "")}
    return await _register_normalized(
        workspace_id=workspace_id,
        user=user,
        db=db,
        file=file,
        name=name,
        description=description,
        source_format=fmt or "file",
        convert=_with_config(file_converter(fmt, opts, file.filename), kept),
    )


def _with_config(convert: Any, kept: dict[str, Any]) -> Any:
    def wrapped(received: Path, target: Path, cap: int) -> dict[str, Any]:
        extra = convert(received, target, cap) or {}
        return {**kept, **extra}

    return wrapped
