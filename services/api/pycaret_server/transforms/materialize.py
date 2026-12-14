"""Keep the output of a model as a dataset: a ``derived`` data source with one version per change.

Same rules as a refresh: unchanged content creates no version, a validation suite that blocks
holds the new version aside, old snapshot files are pruned. Lineage edges are written from the
inputs to the output.
"""

from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime
from typing import Any

import pandas as pd
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from pycaret_server import data_refresh as dr
from pycaret_server.db import Dataset, DataSource, Lineage
from pycaret_server.transforms.errors import TransformError
from pycaret_server.transforms.models import TransformModel

_log = logging.getLogger(__name__)
KEEP = 5


def _unique_name(db: Session, workspace_id: str, wanted: str) -> str:
    taken = {n for (n,) in db.execute(select(DataSource.name).where(DataSource.workspace_id == workspace_id))}
    if wanted not in taken:
        return wanted
    base = f"{wanted} (model)"
    name, k = base, 2
    while name in taken:
        name, k = f"{base} {k}", k + 1
    return name


def ensure_source(db: Session, model: TransformModel, user_id: str | None) -> DataSource:
    """The data source that holds this model's output (made on the first run)."""
    ds = db.get(DataSource, model.data_source_id) if model.data_source_id else None
    if ds is not None:
        return ds
    try:
        from pycaret_server.billing.plans import check_dataset_count

        check_dataset_count(db, model.workspace_id)
    except Exception as exc:  # noqa: BLE001
        raise TransformError(
            "transform_dataset_limit", "this workspace reached its limit of datasets", reason=type(exc).__name__
        ) from exc
    ds = DataSource(
        workspace_id=model.workspace_id,
        name=_unique_name(db, model.workspace_id, model.name),
        kind="derived",
        description=(model.description or f"Output of the SQL model {model.name}")[:1000],
        config={"status": "draft", "source": "transform", "model_id": model.id, "model_name": model.name},
        created_by=user_id or model.created_by,
    )
    db.add(ds)
    db.flush()
    model.data_source_id = ds.id
    return ds


def active_frame(db: Session, model: TransformModel) -> pd.DataFrame | None:
    """The stored output of a table / incremental model, or ``None`` before its first run."""
    if not model.data_source_id:
        return None
    ds = db.get(DataSource, model.data_source_id)
    if ds is None or dr.active_snapshot(db, ds) is None or not (ds.config or {}).get("path"):
        return None
    from pycaret_server.api.data_sources import read_source_frame

    try:
        return read_source_frame(db, ds)
    except Exception:  # noqa: BLE001 - a lost file: the next run rebuilds
        _log.warning("could not read the output of model %s", model.name, exc_info=True)
        return None


def merge_incremental(prior: pd.DataFrame | None, new: pd.DataFrame, keys: list[str] | None) -> pd.DataFrame:
    """Merge new rows into the stored table: rows with a known key replace theirs, the rest are added."""
    if prior is None or prior.empty:
        return new.reset_index(drop=True)
    if new.empty:
        return prior
    if keys and all(k in prior.columns and k in new.columns for k in keys):
        new_keys = pd.MultiIndex.from_frame(new[keys].astype(str))
        old_keys = pd.MultiIndex.from_frame(prior[keys].astype(str))
        kept = prior[~old_keys.isin(new_keys)]
        return pd.concat([kept, new], ignore_index=True)
    return pd.concat([prior, new], ignore_index=True)


def publish(
    db: Session,
    model: TransformModel,
    frame: pd.DataFrame,
    *,
    user_id: str | None,
    inputs: list[DataSource],
) -> dict[str, Any]:
    """Store ``frame`` as the next version. Returns ``{status, dataset, data_source}``.

    ``status``: ``updated`` | ``unchanged`` | ``held``.
    """
    from pycaret_server.api.data_sources import _staging_dir, _store_upload, invalidate_profile_cache
    from pycaret_server.datasources.csv_text import csv_summary
    from pycaret_server.datasources.uploads import upload_key

    names = [str(c) for c in frame.columns]
    if not names:
        raise TransformError("transform_empty_result", "the model returned no columns")
    if len(set(names)) != len(names):
        dup = next(n for n in names if names.count(n) > 1)
        raise TransformError("transform_duplicate_column", "the result has the same column twice", column=dup[:80])
    if len(frame) == 0:
        raise TransformError("transform_empty_result", "the model returned no rows")
    frame = frame.copy()
    frame.columns = names

    ds = ensure_source(db, model, user_id)
    prior = dr.active_snapshot(db, ds)
    content_hash = dr._row_multiset_hash(frame)  # noqa: SLF001
    now = datetime.now(UTC)
    if prior is not None and prior.content_hash and prior.content_hash == content_hash:
        ds.last_checked_at = now
        ds.last_refresh_status = "ok"
        db.commit()
        return {"status": "unchanged", "dataset": prior, "data_source": ds}

    last = db.scalar(select(func.max(Dataset.version)).where(Dataset.data_source_id == ds.id)) or 0
    with _staging_dir() as staging:
        target = staging / f"{uuid.uuid4()}.csv"
        frame.to_csv(target, index=False, encoding="utf-8")
        size = target.stat().st_size
        columns_names, rows = csv_summary(target)
        try:
            dr._check_limits(db, ds, size=size, rows=rows, columns=len(columns_names))  # noqa: SLF001
        except Exception as exc:  # noqa: BLE001
            raise TransformError(
                "transform_dataset_limit", "the result is over a limit of this account", reason=type(exc).__name__
            ) from exc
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
        trigger="transform",
        status="active",
        created_by=user_id or model.created_by,
    )
    db.add(snap)
    db.flush()
    held = False
    from pycaret_server.dataval import service as dataval

    if dataval.hold_new_version(db, ds, snap, stage="refresh", has_prior=prior is not None):
        snap.status = "held"
        held = True
    cfg = dict(ds.config or {})
    cfg.update(status="ready", source="transform", model_id=model.id, model_name=model.name, error=None)
    ds.config = cfg
    if not held:
        dr._activate(ds, snap, size=size)  # noqa: SLF001
    ds.last_checked_at = ds.last_refresh_at = now
    ds.last_refresh_status = "ok"
    ds.last_refresh_error = None
    db.flush()
    dr.prune_snapshots(db, ds, KEEP)
    record_lineage(db, ds, model, inputs)
    db.commit()
    db.refresh(snap)
    invalidate_profile_cache(ds.id)
    return {"status": "held" if held else "updated", "dataset": snap, "data_source": ds}


def record_lineage(db: Session, out: DataSource, model: TransformModel, inputs: list[DataSource]) -> None:
    """Edges input data source -> output data source (``derived_into``), the same table the recipes use."""
    try:
        have = {
            (e.source_id)
            for e in db.scalars(
                select(Lineage).where(
                    Lineage.target_kind == "data_source",
                    Lineage.target_id == out.id,
                    Lineage.relation == "derived_into",
                )
            )
        }
        for src in inputs:
            if src.id == out.id or src.id in have:
                continue
            db.add(
                Lineage(
                    workspace_id=out.workspace_id,
                    source_kind="data_source",
                    source_id=src.id,
                    target_kind="data_source",
                    target_id=out.id,
                    relation="derived_into",
                    metadata_json={"transform_model": model.name},
                )
            )
    except Exception:  # noqa: BLE001 - lineage never fails a run
        _log.warning("could not record lineage for model %s", model.name, exc_info=True)
