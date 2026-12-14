"""Keep the output file of a ``python`` step as a dataset version (DE-8).

The job logs a file on its tracking run (``.csv`` or ``.parquet``). When the job has
succeeded the step reads it and stores it as the next version of a ``derived`` data
source, with the same rules as a refresh: unchanged content makes no version, a
validation suite that blocks holds the version aside, old snapshots are pruned, and
lineage edges run -> dataset version -> data source are written.
"""

from __future__ import annotations

import io
import logging
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from pycaret_server import data_refresh as dr
from pycaret_server.db import Dataset, DataSource
from pycaret_server.pipedag.steps import StepContext, StepError

_log = logging.getLogger(__name__)
KEEP = 5
#: Hard ceiling on the file read into memory, on top of the account's own dataset size cap.
MAX_FILE_BYTES = 256 * 1024 * 1024


def spec_of(params: dict[str, Any]) -> dict[str, Any] | None:
    """The cleaned ``output_dataset`` param, or ``None`` when the step does not keep a dataset."""
    raw = params.get("output_dataset")
    if not raw:
        return None
    if not isinstance(raw, dict) or not str(raw.get("file") or "").strip():
        raise StepError(
            "pipeline_param_missing", "output_dataset needs a file", retryable=False, param="output_dataset.file"
        )
    return {
        "file": str(raw["file"]).strip().lstrip("/"),
        "name": (str(raw.get("name") or "").strip() or None),
        "data_source_id": (str(raw.get("data_source_id") or "").strip() or None),
    }


def _read_frame(db: Session, tracking_run_id: str, file: str) -> Any:
    import pandas as pd

    from pycaret_server.errors import ApiError
    from pycaret_server.storage import get_object_store
    from pycaret_server.tracking import service as tsvc

    try:
        row = tsvc.run_file(db, tracking_run_id, file)
    except ApiError as exc:
        raise StepError("pipeline_output_file_missing", "the job did not log that file", file=file[:200], retryable=False) from exc
    low = file.lower()
    if not low.endswith((".csv", ".parquet")):
        raise StepError("pipeline_output_format_unsupported", "only .csv and .parquet files can become a dataset", file=file[:200], retryable=False)
    if int(row.size_bytes or 0) > MAX_FILE_BYTES:
        raise StepError("pipeline_output_over_limit", "the file is too large", file=file[:200], retryable=False)
    fp = get_object_store().open(row.uri)
    try:
        data = fp.read()
    finally:
        close = getattr(fp, "close", None)
        if close is not None:
            close()
    try:
        return pd.read_parquet(io.BytesIO(data)) if low.endswith(".parquet") else pd.read_csv(io.BytesIO(data))
    except Exception as exc:  # noqa: BLE001 - any parser error is the file's fault
        raise StepError("pipeline_output_format_unsupported", "the file could not be read", file=file[:200], retryable=False) from exc


def _source(db: Session, ctx: StepContext, spec: dict[str, Any], name: str) -> DataSource:
    if spec["data_source_id"]:
        ds = db.get(DataSource, spec["data_source_id"])
        if ds is None or ds.workspace_id != ctx.workspace_id:
            raise StepError("pipeline_resource_not_found", "data source not found", retryable=False, kind="data source", id=spec["data_source_id"])
        if ds.kind != "derived":
            raise StepError("pipeline_output_target_invalid", "only a derived dataset can receive the output", id=ds.id, retryable=False)
        return ds
    try:
        from pycaret_server.billing.plans import check_dataset_count

        check_dataset_count(db, ctx.workspace_id)
    except Exception as exc:  # noqa: BLE001
        raise StepError("pipeline_output_over_limit", "this workspace reached its limit of datasets", reason=type(exc).__name__, retryable=False) from exc
    taken = {n for (n,) in db.execute(select(DataSource.name).where(DataSource.workspace_id == ctx.workspace_id))}
    final, k = name, 2
    while final in taken:
        final, k = f"{name} {k}", k + 1
    ds = DataSource(
        workspace_id=ctx.workspace_id,
        name=final[:200],
        kind="derived",
        description="Output of a Python step",
        config={"status": "draft", "source": "python_step", "pipeline_id": ctx.pipeline_id},
        created_by=ctx.user_id,
    )
    db.add(ds)
    db.flush()
    return ds


def register(ctx: StepContext, tracking_run_id: str | None, spec: dict[str, Any]) -> dict[str, Any]:
    """Store the file as a dataset version and describe it for the step output."""
    from pycaret_server.api.data_sources import _staging_dir, _store_upload, invalidate_profile_cache
    from pycaret_server.datasources.csv_text import csv_summary
    from pycaret_server.datasources.uploads import upload_key

    db = ctx.db
    if not tracking_run_id:
        raise StepError("pipeline_output_file_missing", "the job has no tracking run to read the file from", file=spec["file"][:200], retryable=False)
    frame = _read_frame(db, tracking_run_id, spec["file"])
    names = [str(c) for c in frame.columns]
    if not names or len(frame) == 0:
        raise StepError("pipeline_output_columns_invalid", "the file has no rows or no columns", file=spec["file"][:200], retryable=False)
    if len(set(names)) != len(names):
        dup = next(n for n in names if names.count(n) > 1)
        raise StepError("pipeline_output_columns_invalid", "the file has the same column twice", file=spec["file"][:200], column=dup[:80], retryable=False)
    frame = frame.copy()
    frame.columns = names

    stem = spec["file"].rsplit("/", 1)[-1].rsplit(".", 1)[0] or "output"
    ds = _source(db, ctx, spec, spec["name"] or stem)
    prior = dr.active_snapshot(db, ds)
    content_hash = dr._row_multiset_hash(frame)  # noqa: SLF001
    now = datetime.now(UTC)
    if prior is not None and prior.content_hash and prior.content_hash == content_hash:
        ds.last_checked_at = now
        ds.last_refresh_status = "ok"
        db.commit()
        return _describe(ds, prior, "unchanged")

    last = db.scalar(select(func.max(Dataset.version)).where(Dataset.data_source_id == ds.id)) or 0
    with _staging_dir() as staging:
        target = staging / f"{uuid.uuid4()}.csv"
        frame.to_csv(target, index=False, encoding="utf-8")
        size = target.stat().st_size
        cols_names, rows = csv_summary(target)
        try:
            dr._check_limits(db, ds, size=size, rows=rows, columns=len(cols_names))  # noqa: SLF001
        except Exception as exc:  # noqa: BLE001
            db.rollback()
            raise StepError("pipeline_output_over_limit", "the result is over a limit of this account", reason=type(exc).__name__, retryable=False) from exc
        columns, sample = dr._describe(target, rows)  # noqa: SLF001
        uri = _store_upload(upload_key(ds.workspace_id, str(uuid.uuid4()), ".csv"), target)
    changes = dr.diff_schemas((prior.schema_json or {}).get("columns") if prior else None, columns)
    snap = Dataset(
        workspace_id=ds.workspace_id,
        data_source_id=ds.id,
        version=int(last) + 1,
        name=ds.name,
        schema_json={"columns": columns, "sample_rows": sample},
        row_count=rows,
        byte_count=size,
        snapshot_uri=uri,
        content_hash=content_hash,
        schema_changes=changes or None,
        trigger="python_step",
        status="active",
        created_by=ctx.user_id or ds.created_by,
    )
    db.add(snap)
    db.flush()
    held = False
    from pycaret_server.dataval import service as dataval

    if dataval.hold_new_version(db, ds, snap, stage="refresh", has_prior=prior is not None):
        snap.status = "held"
        held = True
    cfg = dict(ds.config or {})
    cfg.update(status="ready", source="python_step", pipeline_id=ctx.pipeline_id, error=None)
    ds.config = cfg
    if not held:
        dr._activate(ds, snap, size=size)  # noqa: SLF001
    ds.last_checked_at = ds.last_refresh_at = now
    ds.last_refresh_status = "ok"
    ds.last_refresh_error = None
    db.flush()
    dr.prune_snapshots(db, ds, KEEP)
    _lineage(db, ds, snap, tracking_run_id)
    db.commit()
    db.refresh(snap)
    invalidate_profile_cache(ds.id)
    return _describe(ds, snap, "held" if held else "updated")


def _describe(ds: DataSource, snap: Dataset, status: str) -> dict[str, Any]:
    return {
        "data_source_id": ds.id,
        "dataset_id": snap.id,
        "version": snap.version,
        "rows": snap.row_count,
        "status": status,
    }


def _lineage(db: Session, ds: DataSource, snap: Dataset, tracking_run_id: str) -> None:
    try:
        from pycaret_server.requests import seams

        seams.link(db, ("run", tracking_run_id), ("dataset_version", snap.id), "produced", workspace_id=ds.workspace_id)
        seams.link(db, ("data_source", ds.id), ("dataset_version", snap.id), "has_version", workspace_id=ds.workspace_id)
    except Exception:  # noqa: BLE001 - lineage never fails a run
        _log.warning("could not record lineage for the output of run %s", tracking_run_id, exc_info=True)
