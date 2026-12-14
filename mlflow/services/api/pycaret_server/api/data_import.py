"""Ways to get data without a file at hand (Studio v2, DPLAY).

- ``POST /workspaces/{id}/data-sources/from-url``: download a public CSV, TSV,
  JSON, Excel or Parquet file. The fetch is the guarded one in
  :mod:`pycaret_server.datasources.url_fetch`; after it the file goes through
  exactly the same register code as an upload (parsers, row / size / shape
  limits, plan limits).
- ``GET /dataset-gallery`` and ``POST /workspaces/{id}/data-sources/from-gallery``:
  the curated sample datasets that ship with the product (public domain or
  generated here; see ``datasources/samples.py``).
- ``POST /data-sources/{id}/synthetic``: a synthetic copy of an uploaded
  dataset (see ``datasources/synthetic.py``).
"""

from __future__ import annotations

import io
import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request, status
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server.api.data_sources import (
    MAX_SOURCE_NAME,
    _check_name_available,
    _serialise,
    _staging_dir,
    csv_convert,
    excel_converter,
    file_converter,
    json_convert,
    parquet_convert,
    register_received,
)
from pycaret_server.api.project_access import require_workspace_writer
from pycaret_server.api.workspaces import _require_access
from pycaret_server.auth import CurrentUser
from pycaret_server.billing.plans import check_dataset_count, check_storage_left, download_byte_cap
from pycaret_server.config import get_settings
from pycaret_server.crypto import encrypt
from pycaret_server.datasources import samples, synthetic
from pycaret_server.datasources.uploads import read_upload_bytes
from pycaret_server.datasources.url_fetch import UrlImportError, display_url, fetch_to_file
from pycaret_server.db import DataSource, Workspace, get_db
from pycaret_server.errors import ApiError
from pycaret_server.ratelimit import enforce_limit, limit_by_ip

router = APIRouter(tags=["data-import"])


def _writable_workspace(user: Any, db: Session, workspace_id: str) -> Workspace:
    ws = db.get(Workspace, workspace_id)
    if ws is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "workspace_not_found", "workspace not found")
    require_workspace_writer(user, db, ws.id)
    return ws


def _free_name(db: Session, workspace_id: str, base: str) -> str:
    """``base`` or ``base 2``, ``base 3`` ... whichever is not taken yet (fits the column)."""
    taken = set(
        db.scalars(select(DataSource.name).where(DataSource.workspace_id == workspace_id))
    )
    base = base.strip()[:MAX_SOURCE_NAME] or "dataset"
    if base not in taken:
        return base
    n = 2
    while True:
        suffix = f" {n}"
        cand = base[: MAX_SOURCE_NAME - len(suffix)] + suffix
        if cand not in taken:
            return cand
        n += 1


def _url_error(exc: UrlImportError) -> ApiError:
    code = exc.code
    return ApiError(exc.status, code, exc.message, **exc.params)


# ----------------------------------------------------------------- from URL


class FromUrlRequest(BaseModel):
    url: str = Field(description="Public http(s) link to a CSV, TSV, JSON, Excel or Parquet file.")
    name: str | None = Field(default=None, max_length=MAX_SOURCE_NAME)
    description: str | None = Field(default=None, max_length=2000)
    sheet_name: str | None = Field(
        default=None, max_length=200, description="Excel only; default is the first sheet."
    )


@router.post(
    "/workspaces/{workspace_id}/data-sources/from-url",
    status_code=status.HTTP_201_CREATED,
    dependencies=[
        Depends(
            limit_by_ip(
                "url-import:ip", "rate_limit_url_import_ip", "rate_limit_url_import_window_seconds"
            )
        )
    ],
)
async def import_from_url(
    workspace_id: str,
    payload: FromUrlRequest,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    """Download a public file and register it as a ``csv_upload`` data source.

    The server fetches the link itself, so it is restricted: ``http`` / ``https``
    on ports 80 / 443 only, no credentials in the link, public addresses only
    (checked again on every redirect, at most 3, and on every connection),
    a hard size cap and time limits. GitHub ``blob`` links and Google Sheets
    "publish to web" links are turned into their file links. Errors are coded
    (``url_*``). Editor role or above, verified email; demo accounts cannot use
    it. Rate limited per IP, per person and per workspace; one download per person at a
    time. The size cap is the smaller of the server's and the account's.
    """
    s = get_settings()
    _writable_workspace(user, db, workspace_id)
    if not s.url_import_enabled:
        raise _url_error(
            UrlImportError(
                "url_import_disabled",
                "Import from a link is turned off on this server. Upload the file instead.",
            )
        )
    window = s.rate_limit_url_import_window_seconds
    enforce_limit(request, "url-import:user", str(user.id), s.rate_limit_url_import_user, window)
    enforce_limit(
        request, "url-import:ws", workspace_id, s.rate_limit_url_import_workspace, window
    )

    from pycaret_server.datasources.url_fetch import normalise_url, validate_url

    try:
        link = normalise_url(validate_url(payload.url))
    except UrlImportError as exc:
        raise _url_error(exc) from exc
    check_dataset_count(db, workspace_id)
    check_storage_left(db, workspace_id)
    plan_cap = download_byte_cap(db, workspace_id)

    file_id = str(uuid.uuid4())
    with _staging_dir() as staging:
        received = staging / f"{file_id}.download"
        try:
            fetched = await run_in_threadpool(
                lambda: fetch_to_file(link, received, cap=plan_cap, owner=str(user.id))
            )
            if fetched.format == "json" and fetched.size_bytes > s.url_import_max_json_bytes:
                # JSON is held as Python objects while it is flattened.
                raise UrlImportError(
                    "url_too_large",
                    "The JSON file is too large to import from a link. Use a smaller file, or upload it instead.",
                    cap_mb=max(1, s.url_import_max_json_bytes // (1024 * 1024)),
                )
        except UrlImportError as exc:
            raise _url_error(exc) from exc
        base = (payload.name or "").strip() or fetched.filename
        name = (
            _check_name_available(db, workspace_id, base)
            if payload.name and payload.name.strip()
            else _free_name(db, workspace_id, base)
        )
        convert = {
            "csv": csv_convert,
            "excel": excel_converter(payload.sheet_name),
            "parquet": parquet_convert,
            "json": json_convert,
            # w1-connectors
            "avro": file_converter("avro", None, None),
            "orc": file_converter("orc", None, None),
        }[fetched.format]
        return await register_received(
            workspace_id=workspace_id,
            user=user,
            db=db,
            staging=staging,
            received=received,
            total=fetched.size_bytes,
            file_id=file_id,
            name=name,
            description=payload.description,
            source_format=fetched.format,
            source_filename=fetched.filename,
            convert=convert,
            extra_config={
                "source": "url",
                "source_url": display_url(fetched.final_url),
                # The link itself (it can carry a share token) stays encrypted so the
                # data can be fetched again; every response masks it ("secret" in the key).
                "refresh_url_secret": encrypt(link),
            },
            decompressed_cap=s.url_import_max_decompressed_bytes,
        )


# ------------------------------------------------------------------ gallery


def _public_entry(e: dict[str, Any]) -> dict[str, Any]:
    return {k: e[k] for k in e}


@router.get("/dataset-gallery")
def list_gallery(user: CurrentUser) -> dict:  # noqa: ARG001 - sign-in is the gate
    """The curated sample datasets: title, description (en / es), task, suggested target,
    size, source and licence. Nothing is downloaded; they ship with the product."""
    return {"datasets": [_public_entry(e) for e in samples.manifest()]}


class FromGalleryRequest(BaseModel):
    sample_id: str = Field(max_length=100)
    name: str | None = Field(default=None, max_length=MAX_SOURCE_NAME)


@router.post(
    "/workspaces/{workspace_id}/data-sources/from-gallery",
    status_code=status.HTTP_201_CREATED,
)
async def create_from_gallery(
    workspace_id: str,
    payload: FromGalleryRequest,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    """Create a data source from a gallery dataset (same register path as an upload).

    Returns the data source plus ``suggested_task`` and ``suggested_target`` so the
    client can offer to create a pipeline with them.
    """
    s = get_settings()
    _writable_workspace(user, db, workspace_id)
    entry = samples.get_entry(payload.sample_id)
    if entry is None:
        raise ApiError(
            status.HTTP_404_NOT_FOUND,
            "gallery_dataset_not_found",
            "that sample dataset does not exist",
            sample_id=payload.sample_id[:100],
        )
    enforce_limit(
        request,
        "data-create",
        str(user.id),
        s.rate_limit_data_create_user,
        s.rate_limit_data_create_window_seconds,
    )
    if payload.name and payload.name.strip():
        name = _check_name_available(db, workspace_id, payload.name)
    else:
        name = _free_name(db, workspace_id, entry["title"]["en"])
    check_dataset_count(db, workspace_id)

    file_id = str(uuid.uuid4())
    with _staging_dir() as staging:
        received = staging / f"{file_id}.source.csv"

        def write() -> int:
            df = samples.build(entry["id"])
            df.to_csv(received, index=False, encoding="utf-8")
            return received.stat().st_size

        total = await run_in_threadpool(write)
        created = await register_received(
            workspace_id=workspace_id,
            user=user,
            db=db,
            staging=staging,
            received=received,
            total=total,
            file_id=file_id,
            name=name,
            description=entry["description"]["en"],
            source_format="sample",
            source_filename=f"{entry['id']}.csv",
            convert=csv_convert,
            extra_config={
                "source": "gallery",
                "gallery_id": entry["id"],
                "licence": entry["licence"],
                "suggested_task": samples.pipeline_task(entry),
                "suggested_target": entry["target"],
            },
        )
    return {
        **created,
        "suggested_task": samples.pipeline_task(entry),
        "suggested_target": entry["target"],
    }


# ---------------------------------------------------------------- synthetic


class SyntheticRequest(BaseModel):
    rows: int | None = Field(
        default=None, ge=1, description="Rows to generate; default the source's row count (capped)."
    )
    name: str | None = Field(default=None, max_length=MAX_SOURCE_NAME)
    seed: int | None = Field(default=None, ge=0, le=2**31 - 1)


def _synthetic_name(requested: str | None, source_name: str) -> str:
    base = (requested or "").strip() or source_name
    if "synthetic" not in base.lower() and "sint" not in base.lower():
        base = f"{base} (synthetic)"
    if len(base) > MAX_SOURCE_NAME:
        suffix = " (synthetic)"
        base = base[: MAX_SOURCE_NAME - len(suffix)].rstrip() + suffix
    return base


@router.post(
    "/data-sources/{data_source_id}/synthetic",
    status_code=status.HTTP_201_CREATED,
)
async def create_synthetic_copy(
    data_source_id: str,
    payload: SyntheticRequest,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    """Generate a synthetic copy of an uploaded dataset: same columns and types, new rows.

    Numbers keep their distributions and correlations (Gaussian copula),
    categories their frequencies, dates their range; ids, emails, names and free
    text are replaced by fake values. The copy is named "... (synthetic)" and is
    marked in ``config.synthetic``. This hides the real rows; it is not a formal
    privacy guarantee.
    """
    import pandas as pd

    s = get_settings()
    ds = db.get(DataSource, data_source_id)
    if ds is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "data_source_not_found", "data source not found")
    _require_access(user, db, ds.workspace_id)
    _writable_workspace(user, db, ds.workspace_id)
    if ds.kind not in ("csv_upload", "derived"):
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "synthetic_source_unsupported",
            "Only uploaded or imported files can be copied. Import this data as a file first.",
        )
    cap = s.synthetic_max_rows
    cfg = ds.config or {}
    n_cols = len(cfg.get("columns") or [])
    source_rows = int(cfg.get("rows") or 0)
    rows = payload.rows or max(1, min(source_rows or 1000, cap))
    if rows > cap:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "synthetic_rows_over_cap",
            f"A synthetic copy can have at most {cap:,} rows. Choose a smaller number.",
            cap=cap,
        )
    try:
        synthetic.check_limits(n_cols, rows)
    except synthetic.SyntheticError as exc:
        code = exc.code
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_ENTITY, code, exc.message, **exc.params
        ) from exc
    enforce_limit(
        request,
        "data-create",
        str(user.id),
        s.rate_limit_data_create_user,
        s.rate_limit_data_create_window_seconds,
    )
    if payload.name and payload.name.strip():
        name = _check_name_available(db, ds.workspace_id, _synthetic_name(payload.name, ds.name))
    else:
        name = _free_name(db, ds.workspace_id, _synthetic_name(None, ds.name))
    check_dataset_count(db, ds.workspace_id)

    blob = await run_in_threadpool(
        read_upload_bytes, cfg, workspace_id=ds.workspace_id, db=db
    )
    seed = payload.seed
    file_id = str(uuid.uuid4())
    with _staging_dir() as staging:
        received = staging / f"{file_id}.source.csv"

        def build() -> dict[str, str]:
            # Rows read are bounded by the cell budget too (a wide file has few rows).
            nrows = max(100, min(s.synthetic_source_max_rows, s.synthetic_max_cells // max(1, n_cols)))
            df = pd.read_csv(io.BytesIO(blob), nrows=nrows)
            try:
                result = synthetic.synthesize(df, rows, seed=seed)
            except synthetic.SyntheticError as exc:
                code = exc.code
                raise ApiError(
                    status.HTTP_422_UNPROCESSABLE_ENTITY, code, exc.message, **exc.params
                ) from exc
            result.frame.to_csv(received, index=False, encoding="utf-8")
            return result.kinds

        kinds = await run_in_threadpool(build)
        return await register_received(
            workspace_id=ds.workspace_id,
            user=user,
            db=db,
            staging=staging,
            received=received,
            total=received.stat().st_size,
            file_id=file_id,
            name=name,
            description=f"Synthetic copy of {ds.name}. Not real data.",
            source_format="synthetic",
            source_filename=None,
            convert=csv_convert,
            extra_config={
                "source": "synthetic",
                "synthetic": {
                    "source_data_source_id": ds.id,
                    "source_name": ds.name,
                    "rows": rows,
                    "seed": seed,
                    "columns": kinds,
                },
            },
        )
