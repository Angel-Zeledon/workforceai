"""Dataset versions: immutable once written, linked to their parent, comparable.

A ``Dataset`` row is one version of a data source. Mapper events keep that honest:

* on insert, ``parent_id`` (the previous version of the same source) and
  ``source_kind`` are filled in, whoever creates the row;
* on update, the identity of the version (number, source, content hash, schema, row
  and byte counts, parent, trigger) cannot change once set. Housekeeping stays allowed:
  ``status`` (held -> active), the file pointers when old files are pruned, and filling
  a value that was empty.
"""

from __future__ import annotations

import logging
from typing import Any

import pandas as pd
from sqlalchemy import event, select
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import get_history

from pycaret_server.db.models import Dataset, DataSource

_log = logging.getLogger(__name__)

IMMUTABLE = (
    "version",
    "data_source_id",
    "workspace_id",
    "parent_id",
    "content_hash",
    "schema_json",
    "row_count",
    "byte_count",
    "trigger",
    "source_kind",
)
DIFF_ROW_CAP = 500_000
SAMPLE = 20


class DatasetVersionImmutable(RuntimeError):
    """Raised when code tries to rewrite the identity of a stored dataset version."""


@event.listens_for(Dataset, "before_insert")
def _stamp(mapper: Any, connection: Any, target: Dataset) -> None:
    try:
        if target.parent_id is None and (target.version or 1) > 1:
            target.parent_id = connection.execute(
                select(Dataset.id)
                .where(
                    Dataset.data_source_id == target.data_source_id,
                    Dataset.version < target.version,
                )
                .order_by(Dataset.version.desc())
                .limit(1)
            ).scalar()
        if target.source_kind is None:
            target.source_kind = connection.execute(
                select(DataSource.kind).where(DataSource.id == target.data_source_id)
            ).scalar()
    except Exception:  # noqa: BLE001 - stamping never blocks a version from being written
        _log.warning("could not stamp dataset version %s", target.id, exc_info=True)


@event.listens_for(Dataset, "before_update")
def _guard(mapper: Any, connection: Any, target: Dataset) -> None:
    for name in IMMUTABLE:
        hist = get_history(target, name)
        if not hist.has_changes() or not hist.deleted:
            continue
        old = hist.deleted[0]
        if old is None:
            continue  # filling an empty value (a back-fill) is fine
        new = hist.added[0] if hist.added else None
        if new != old:
            raise DatasetVersionImmutable(
                f"dataset version {target.id}: {name} cannot be changed once written"
            )


# ----------------------------------------------------------------------- queries


def list_versions(db: Session, ds: DataSource) -> list[Dataset]:
    return list(
        db.scalars(
            select(Dataset).where(Dataset.data_source_id == ds.id).order_by(Dataset.version.desc())
        ).all()
    )


def serialise(v: Dataset) -> dict[str, Any]:
    cols = (v.schema_json or {}).get("columns") or []
    return {
        "id": v.id,
        "data_source_id": v.data_source_id,
        "version": v.version,
        "parent_id": v.parent_id,
        "status": v.status,
        "content_hash": v.content_hash,
        "row_count": v.row_count,
        "byte_count": v.byte_count,
        "columns": [{"name": c.get("name"), "dtype": c.get("dtype")} for c in cols],
        "column_count": len(cols),
        "schema_changes": v.schema_changes or [],
        "source_kind": v.source_kind,
        "trigger": v.trigger,
        "file_kept": bool(v.snapshot_uri),
        "created_at": v.created_at.isoformat() if v.created_at else None,
        "created_by": v.created_by,
    }


# -------------------------------------------------------------------------- diff


def _key_frame(df: pd.DataFrame, key: list[str]) -> pd.DataFrame:
    out = df.copy()
    out["__key__"] = out[key].astype(str).agg("\x1f".join, axis=1) if len(key) > 1 else out[key[0]].astype(str)
    return out


def row_diff(a: pd.DataFrame, b: pd.DataFrame, key: list[str]) -> dict[str, Any]:
    """Rows added / removed / changed going from ``a`` to ``b`` matched on ``key``."""
    ka, kb = _key_frame(a, key), _key_frame(b, key)
    dup_a = int(ka["__key__"].duplicated().sum())
    dup_b = int(kb["__key__"].duplicated().sum())
    ka = ka.drop_duplicates("__key__").set_index("__key__")
    kb = kb.drop_duplicates("__key__").set_index("__key__")
    added = kb.index.difference(ka.index)
    removed = ka.index.difference(kb.index)
    common = ka.index.intersection(kb.index)
    shared = [c for c in kb.columns if c in ka.columns and c not in key]
    changed_keys: list[str] = []
    changed_cols: dict[str, int] = {}
    if len(common) and shared:
        left, right = ka.loc[common, shared], kb.loc[common, shared]
        diff = ~((left == right) | (left.isna() & right.isna()))
        for c in shared:
            n = int(diff[c].sum())
            if n:
                changed_cols[c] = n
        changed_keys = diff.index[diff.any(axis=1)].tolist()

    def rows(frame: pd.DataFrame, keys: Any) -> list[dict[str, Any]]:
        sub = frame.loc[list(keys)[:SAMPLE]].reset_index(drop=True)
        return [{k: (None if pd.isna(v) else (v if isinstance(v, int | float | bool | str) else str(v)))
                 for k, v in r.items()} for r in sub.to_dict("records")]

    changed_sample = []
    for k in changed_keys[:SAMPLE]:
        row = {"key": k, "changes": {}}
        for c in changed_cols:
            va, vb = ka.at[k, c], kb.at[k, c]
            if not (pd.isna(va) and pd.isna(vb)) and va != vb:
                row["changes"][c] = {"from": None if pd.isna(va) else str(va), "to": None if pd.isna(vb) else str(vb)}
        changed_sample.append(row)
    return {
        "available": True,
        "key": key,
        "added": int(len(added)),
        "removed": int(len(removed)),
        "changed": len(changed_keys),
        "unchanged": int(len(common)) - len(changed_keys),
        "changed_columns": changed_cols,
        "duplicate_keys": {"from": dup_a, "to": dup_b},
        "added_sample": rows(kb.drop(columns=[], errors="ignore"), added),
        "removed_sample": rows(ka, removed),
        "changed_sample": changed_sample,
    }


def stat_diff(a: dict[str, dict], b: dict[str, dict]) -> list[dict[str, Any]]:
    out = []
    for col in sorted(set(a) & set(b)):
        sa, sb = a[col], b[col]
        row: dict[str, Any] = {"column": col}
        for k in ("null_pct", "distinct", "min", "max", "mean"):
            if k in sa or k in sb:
                row[k] = {"from": sa.get(k), "to": sb.get(k)}
        changed = any(v["from"] != v["to"] for k, v in row.items() if k != "column")
        if changed:
            out.append(row)
    return out


def diff_versions(
    db: Session, ds: DataSource, a: Dataset, b: Dataset, key: list[str] | None
) -> dict[str, Any]:
    """Schema, statistics and (when a key is given) row-level differences of two versions."""
    from pycaret_server.data_refresh import diff_schemas, is_breaking
    from pycaret_server.dataval import frames
    from pycaret_server.dataval.rules import column_stats

    cols_a = (a.schema_json or {}).get("columns") or []
    cols_b = (b.schema_json or {}).get("columns") or []
    changes = diff_schemas(cols_a, cols_b)
    out: dict[str, Any] = {
        "from": serialise(a),
        "to": serialise(b),
        "identical": bool(a.content_hash and a.content_hash == b.content_hash),
        "rows": {"from": a.row_count, "to": b.row_count,
                 "delta": None if a.row_count is None or b.row_count is None else b.row_count - a.row_count},
        "schema_changes": changes,
        "breaking": is_breaking(changes),
        "stats": {"available": False, "changes": []},
        "row_diff": {"available": False, "reason": "no_key" if not key else "file_gone"},
    }
    ga, gb = frames.read_version(db, ds, a), frames.read_version(db, ds, b)
    if ga is None or gb is None:
        return out
    (da, sa), (dbf, sb) = ga, gb
    out["stats"] = {"available": True, "sampled": sa or sb,
                    "changes": stat_diff(column_stats(da), column_stats(dbf))}
    if key:
        missing = [k for k in key if k not in da.columns or k not in dbf.columns]
        if missing:
            out["row_diff"] = {"available": False, "reason": "key_missing", "columns": missing}
        elif sa or sb:
            out["row_diff"] = {"available": False, "reason": "too_large"}
        else:
            out["row_diff"] = row_diff(da, dbf, key)
    return out
