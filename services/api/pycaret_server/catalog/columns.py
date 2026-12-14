"""The column index: one ``catalog_columns`` row per column of a dataset's newest active version.

Rows are written when a dataset version is stored (a mapper event, in the same transaction, so a
rolled-back version leaves nothing behind) and rebuilt lazily for datasets that existed before the
catalog. A column that leaves the schema stays as ``present = false`` so its description and
sensitivity are not lost when it comes back. This index is what the entity graph searches, so a
column is found by name and by description from the command palette and the catalog page.
"""

from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import event, func, select, update
from sqlalchemy.engine import Connection
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import get_history

from pycaret_server.catalog.models import CatalogColumn
from pycaret_server.db.models import Dataset, DataSource

_log = logging.getLogger(__name__)
COL_MAX = 256
BACKFILL_PER_CALL = 100


def columns_of(schema_json: dict[str, Any] | None) -> list[dict[str, Any]]:
    """``[{name, dtype}]`` of a stored schema (both ``dtype`` and ``type`` spellings, bare names)."""
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for c in (schema_json or {}).get("columns") or []:
        if isinstance(c, dict) and c.get("name") is not None:
            name, dtype = str(c["name"]), c.get("dtype") or c.get("type")
        elif isinstance(c, str):
            name, dtype = c, None
        else:
            continue
        name = name[:COL_MAX]
        if name and name not in seen:
            seen.add(name)
            out.append({"name": name, "dtype": str(dtype)[:64] if dtype else None})
    return out


def sync_core(
    conn: Connection, *, workspace_id: str, data_source_id: str, asset_name: str, columns: list[dict[str, Any]]
) -> None:
    """Make the index of one dataset match ``columns`` (insert new, update changed, retire gone)."""
    t = CatalogColumn.__table__
    now = datetime.now(UTC)
    rows = {
        r.name: r
        for r in conn.execute(
            select(t.c.id, t.c.name, t.c.dtype, t.c.ordinal, t.c.present, t.c.asset_name).where(
                t.c.data_source_id == data_source_id
            )
        )
    }
    wanted = {c["name"] for c in columns}
    for i, c in enumerate(columns):
        cur = rows.get(c["name"])
        if cur is None:
            conn.execute(
                t.insert().values(
                    id=str(uuid.uuid4()), created_at=now, updated_at=now, workspace_id=workspace_id,
                    data_source_id=data_source_id, asset_name=asset_name[:128], name=c["name"],
                    dtype=c.get("dtype"), ordinal=i, present=True,
                )
            )
        elif (cur.dtype, cur.ordinal, cur.present, cur.asset_name) != (c.get("dtype"), i, True, asset_name[:128]):
            conn.execute(
                update(t).where(t.c.id == cur.id).values(
                    dtype=c.get("dtype"), ordinal=i, present=True, asset_name=asset_name[:128], updated_at=now
                )
            )
    gone = [r.id for n, r in rows.items() if n not in wanted and r.present]
    if gone:
        conn.execute(update(t).where(t.c.id.in_(gone)).values(present=False, updated_at=now))


def _newest_active_version(conn: Connection, data_source_id: str) -> int | None:
    return conn.execute(
        select(func.max(Dataset.version)).where(Dataset.data_source_id == data_source_id, Dataset.status != "held")
    ).scalar()


def _sync_version(conn: Connection, ds: Dataset) -> None:
    if ds.status == "held":
        return
    cols = columns_of(ds.schema_json)
    if not cols:
        return
    newest = _newest_active_version(conn, ds.data_source_id)
    if newest is not None and (ds.version or 1) < newest:
        return
    name = conn.execute(select(DataSource.name).where(DataSource.id == ds.data_source_id)).scalar() or ""
    sync_core(conn, workspace_id=ds.workspace_id, data_source_id=ds.data_source_id, asset_name=name, columns=cols)


@event.listens_for(Dataset, "after_insert")
def _on_insert(mapper: Any, connection: Connection, target: Dataset) -> None:
    try:
        _sync_version(connection, target)
    except Exception:  # noqa: BLE001 - the index never blocks a version from being written
        _log.warning("catalog column index of dataset %s was not updated", target.id, exc_info=True)


@event.listens_for(Dataset, "after_update")
def _on_update(mapper: Any, connection: Connection, target: Dataset) -> None:
    try:
        hist = get_history(target, "status")
        if hist.has_changes() and target.status != "held":
            _sync_version(connection, target)
    except Exception:  # noqa: BLE001
        _log.warning("catalog column index of dataset %s was not updated", target.id, exc_info=True)


def latest_version(db: Session, data_source_id: str) -> Dataset | None:
    return db.scalars(
        select(Dataset)
        .where(Dataset.data_source_id == data_source_id, Dataset.status != "held")
        .order_by(Dataset.version.desc())
        .limit(1)
    ).first()


def ensure_synced(db: Session, workspace_id: str) -> None:
    """Index datasets that predate the catalog and re-label columns of renamed datasets.

    Two indexed queries when nothing is stale. Bounded per call; the rest follows on the next one.
    """
    has_cols = select(CatalogColumn.id).where(CatalogColumn.data_source_id == DataSource.id).exists()
    stale = db.execute(
        select(DataSource.id, DataSource.name)
        .where(DataSource.workspace_id == workspace_id, ~has_cols)
        .limit(BACKFILL_PER_CALL)
    ).all()
    conn = db.connection()
    for ds_id, name in stale:
        snap = latest_version(db, ds_id)
        cols = columns_of(snap.schema_json) if snap is not None else []
        if cols:
            sync_core(conn, workspace_id=workspace_id, data_source_id=ds_id, asset_name=name, columns=cols)
    renamed = db.execute(
        select(DataSource.id, DataSource.name)
        .join(CatalogColumn, CatalogColumn.data_source_id == DataSource.id)
        .where(DataSource.workspace_id == workspace_id, CatalogColumn.asset_name != DataSource.name)
        .distinct()
        .limit(BACKFILL_PER_CALL)
    ).all()
    for ds_id, name in renamed:
        db.execute(update(CatalogColumn).where(CatalogColumn.data_source_id == ds_id).values(asset_name=name[:128]))
    if stale or renamed:
        db.commit()
