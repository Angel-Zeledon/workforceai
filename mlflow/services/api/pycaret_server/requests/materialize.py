"""Keep a saved query or pivot as an immutable, versioned dataset.

A :class:`~pycaret_server.requests.models.Materialization` is the recipe. Each run executes the
source as the recipe's **owner** (an editor-level member: the roles that read everything are never
row-restricted, and a read-only role cannot own a recipe), turns the result into a table and writes
it as the next :class:`~pycaret_server.db.Dataset` version of one data source:

* versions are immutable (``dataval.versions`` guards them) and linked to their parent; a run that
  returns exactly the rows of the last version writes nothing (``unchanged``);
* a scheduled run whose columns changed in a breaking way is *held* until a person accepts it,
  like any scheduled refresh (``data_refresh.accept_snapshot``);
* lineage: ``query|pivot --materialized_as--> dataset_version`` (and the source dataset the query
  or pivot reads ``--derived_into--> dataset_version``);
* row security: the row-security policies of the dataset a query or pivot reads are copied onto the
  new dataset, so nobody can read through the copy what they could not read at the source. If the
  policy's column is not in the result, the run is refused (closed, never open).
"""

from __future__ import annotations

import hashlib
import logging
import re
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import pandas as pd
from fastapi import status
from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server.errors import ApiError
from pycaret_server.requests import limits, seams
from pycaret_server.requests.models import Materialization

_log = logging.getLogger(__name__)

MAX_COLUMNS = 200
MAX_NAME = 120
_FORBIDDEN = re.compile(r"[\x00-\x1f\x7f]")


@dataclass
class Outcome:
    status: str  # ok | unchanged | held
    data_source_id: str
    dataset_id: str | None
    version: int | None
    rows: int
    truncated: bool
    held_reason: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "data_source_id": self.data_source_id,
            "dataset_id": self.dataset_id,
            "version": self.version,
            "rows": self.rows,
            "truncated": self.truncated,
            "held_reason": self.held_reason,
        }


def _now() -> datetime:
    return datetime.now(UTC)


# ---------------------------------------------------------------- the source -> a table


def pivot_frame(result: dict[str, Any]) -> pd.DataFrame:
    """A pivot result (any kind: pivot, segments, cohort, funnel) as a flat table.

    One row per ``data`` row of the grid: the row dimensions first, then one column per leaf of
    the header (column dimension values and the measure joined with `` / ``). Subtotal, total rows
    and total columns are left out: they are derivable and would double count downstream.
    """
    row_labels = [
        str(d.get("label") or d.get("column") or f"dim{i}")
        for i, d in enumerate(result.get("row_dims") or [])
    ]
    leaves = list(result.get("leaves") or [])
    levels = list(result.get("header_levels") or [])
    # Expand each header level to one label per leaf.
    expanded: list[list[str]] = []
    for lv in levels:
        labels: list[str] = []
        for node in lv:
            labels += [str(node.get("label") or "")] * int(node.get("span") or 1)
        expanded.append(labels)
    names: list[str] = []
    keep: list[int] = []
    for i, leaf in enumerate(leaves):
        if leaf.get("total"):
            continue
        parts: list[str] = []
        for lab in expanded:
            if i < len(lab) and lab[i] and (not parts or parts[-1] != lab[i]):
                parts.append(lab[i])
        measure = str(leaf.get("measure") or "")
        if measure and (not parts or parts[-1] != measure):
            parts.append(measure)
        names.append(" / ".join(parts) or f"value{i}")
        keep.append(i)
    data = [r for r in result.get("rows") or [] if r.get("type") == "data"]
    records: list[list[Any]] = []
    for r in data:
        keys = list(r.get("keys") or [])
        keys += [None] * (len(row_labels) - len(keys))
        cells = list(r.get("cells") or [])
        records.append(
            keys[: len(row_labels)] + [cells[i] if i < len(cells) else None for i in keep]
        )
    return pd.DataFrame(records, columns=_unique(row_labels + names))


def _unique(names: list[str]) -> list[str]:
    seen: dict[str, int] = {}
    out: list[str] = []
    for n in names:
        base = _FORBIDDEN.sub("", str(n)).strip()[:120] or "column"
        k = seen.get(base, 0)
        seen[base] = k + 1
        out.append(base if k == 0 else f"{base}_{k + 1}")
    return out


def _run_source(
    db: Session, user: Any, mat: Materialization, request: Any, cap: int | None
) -> tuple[pd.DataFrame, bool, str | None]:
    """``(frame, truncated, upstream data source id)`` of the recipe's source, run as ``user``."""
    if mat.source_kind == "query":
        from pycaret_server.api import queries as qapi
        from pycaret_server.db import SavedQuery

        q = db.get(SavedQuery, mat.source_id)
        if q is None or q.workspace_id != mat.workspace_id:
            raise ApiError(
                status.HTTP_404_NOT_FOUND,
                "saved_query_not_found",
                "that saved query does not exist",
            )
        out = qapi.run_saved_query(
            db, user, request, mat.workspace_id, mat.source_id, mat.params or {}, limit=cap or None
        )
        cols = [c["name"] for c in out["columns"]]
        frame = pd.DataFrame(out["rows"], columns=_unique(cols))
        return frame, bool(out.get("truncated")), q.data_source_id
    if mat.source_kind == "pivot":
        from pycaret_server.api import pivot as papi
        from pycaret_server.db import DataSource
        from pycaret_server.pivot.models import SavedPivot

        p = db.get(SavedPivot, mat.source_id)
        if p is None or p.workspace_id != mat.workspace_id:
            raise ApiError(status.HTTP_404_NOT_FOUND, "pivot_not_found", "pivot not found")
        ds = db.get(DataSource, p.data_source_id)
        if ds is None:
            raise ApiError(
                status.HTTP_404_NOT_FOUND, "data_source_not_found", "data source not found"
            )
        out = papi._run(db, ds, user, p.spec)  # noqa: SLF001 - the same runner the pivot page uses
        meta = (out.get("result") or {}).get("meta") or {}
        return pivot_frame(out["result"]), bool(meta.get("truncated_input")), p.data_source_id
    raise ApiError(
        status.HTTP_422_UNPROCESSABLE_CONTENT,
        "materialize_source_invalid",
        "a query or a pivot can be materialised",
    )


# ---------------------------------------------------------------- permissions


def check_owner(db: Session, mat: Materialization, user: Any) -> None:
    """The recipe runs as its owner, who must still be able to write datasets here."""
    from pycaret_server import authz
    from pycaret_server.db import WorkspaceMember

    if getattr(user, "is_superuser", False):
        return
    role = db.scalar(
        select(WorkspaceMember.role).where(
            WorkspaceMember.workspace_id == mat.workspace_id, WorkspaceMember.user_id == user.id
        )
    )
    if role is None or "data.write" not in authz.role_permissions(role):
        raise ApiError(
            status.HTTP_403_FORBIDDEN,
            "materialize_owner_not_allowed",
            "the owner of this dataset recipe can no longer write datasets in this workspace; hand it to another member",
        )


# ---------------------------------------------------------------- row security


def check_policy_columns(
    db: Session, mat: Materialization, upstream_id: str | None, frame: pd.DataFrame
) -> None:
    """Refuse (closed) when a policy's column is not in the table.

    Otherwise the copy would be readable by people the source hides rows from. Runs before anything
    is written, so a refusal leaves no file behind.
    """
    if not upstream_id:
        return
    missing = sorted(
        {
            p.column
            for p in seams.policies_on(db, mat.workspace_id, upstream_id)
            if p.column not in frame.columns
        }
    )
    if missing:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "materialize_rls_column_missing",
            f"the source is row-protected by {missing[0]!r} and the result has no such column: add it to the query or pivot",
            column=missing[0],
        )


def inherit_policies(
    db: Session, mat: Materialization, upstream_id: str | None, ds_id: str, frame: pd.DataFrame
) -> int:
    """Copy the upstream dataset's row-security policies to the new one; returns how many exist after."""
    if not upstream_id:
        return 0
    from pycaret_server.db import RlsPolicy

    check_policy_columns(db, mat, upstream_id, frame)
    upstream = seams.policies_on(db, mat.workspace_id, upstream_id)
    if not upstream:
        return 0
    have = {
        (p.column, p.op, repr(p.value_source), repr(p.subjects))
        for p in seams.policies_on(db, mat.workspace_id, ds_id)
    }
    for p in upstream:
        key = (p.column, p.op, repr(p.value_source), repr(p.subjects))
        if key in have:
            continue
        db.add(
            RlsPolicy(
                workspace_id=mat.workspace_id,
                name=f"{p.name} (copy)"[:120],
                target_kind="data_source",
                target_id=ds_id,
                column=p.column,
                op=p.op,
                value_source=p.value_source,
                subjects=list(p.subjects or []),
                enabled=p.enabled,
                created_by=p.created_by,
            )
        )
    return len(upstream)


# ---------------------------------------------------------------- writing a version


def _row_hash(frame: pd.DataFrame) -> str:
    from pycaret_server.data_refresh import _row_multiset_hash  # noqa: SLF001

    return _row_multiset_hash(frame)


def _dataset_name(db: Session, workspace_id: str, name: str) -> str:
    from pycaret_server.images.features import _free_name

    return _free_name(db, workspace_id, name)


def write_version(
    db: Session,
    mat: Materialization,
    frame: pd.DataFrame,
    *,
    user: Any,
    trigger: str,
    truncated: bool,
    upstream_id: str | None,
) -> Outcome:
    """Write ``frame`` as the next version of the recipe's dataset (flushed; the caller commits)."""
    from pycaret_server import data_refresh
    from pycaret_server.billing.account_limits import check_dataset_shape
    from pycaret_server.billing.plans import check_dataset_count, check_dataset_upload
    from pycaret_server.datasources._sql_common import (
        columns_from_dataframe,
        sample_rows_from_dataframe,
    )
    from pycaret_server.datasources.uploads import upload_key
    from pycaret_server.db import Dataset, DataSource
    from pycaret_server.storage import get_object_store

    if len(frame.columns) == 0:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "materialize_empty",
            "the result has no columns, so there is nothing to keep",
        )
    if len(frame.columns) > MAX_COLUMNS:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "materialize_too_wide",
            f"the result has {len(frame.columns)} columns; a dataset can have at most {MAX_COLUMNS}",
            columns=len(frame.columns),
            max=MAX_COLUMNS,
        )
    ws = mat.workspace_id
    check_policy_columns(db, mat, upstream_id, frame)
    ds = db.get(DataSource, mat.data_source_id) if mat.data_source_id else None
    first = ds is None
    check_dataset_shape(db, ws, rows=len(frame), columns=len(frame.columns))
    row_hash = _row_hash(frame)
    prior = None
    if ds is not None:
        prior = db.scalars(
            select(Dataset).where(Dataset.data_source_id == ds.id).order_by(Dataset.version.desc())
        ).first()
        marker = ((prior.schema_json or {}).get("materialized") or {}) if prior else {}
        if (
            prior is not None
            and marker.get("row_hash") == row_hash
            and marker.get("columns") == list(frame.columns)
        ):
            inherit_policies(db, mat, upstream_id, ds.id, frame)
            return Outcome("unchanged", ds.id, prior.id, prior.version, len(frame), truncated)
    blob = frame.to_csv(index=False).encode("utf-8")
    sha = hashlib.sha256(blob).hexdigest()
    if first:
        check_dataset_count(db, ws)
    check_dataset_upload(db, ws, len(blob))
    uri = get_object_store().put_bytes(upload_key(ws, str(uuid.uuid4()), ".csv"), blob)
    columns = columns_from_dataframe(frame, nullable=False)
    sample = sample_rows_from_dataframe(frame.head(20))
    if ds is None:
        ds = DataSource(
            workspace_id=ws,
            name=_dataset_name(db, ws, mat.name),
            kind="csv_upload",
            description=f"Materialised from a saved {mat.source_kind}.",
            config={
                "path": uri,
                "sha256": sha,
                "size_bytes": len(blob),
                "rows": int(len(frame)),
                "columns": [str(c) for c in frame.columns],
                "source_format": "materialized",
                "uploaded_at": _now().isoformat(),
                "materialization_id": mat.id,
            },
            created_by=user.id,
        )
        db.add(ds)
        db.flush()
        mat.data_source_id = ds.id
    changes = data_refresh.diff_schemas(
        (prior.schema_json or {}).get("columns") if prior else None, columns
    )
    breaking = data_refresh.is_breaking(changes)
    held = bool(prior and breaking and trigger == "schedule")
    snap = Dataset(
        workspace_id=ws,
        data_source_id=ds.id,
        version=(prior.version + 1) if prior else 1,
        name=ds.name,
        schema_json={
            "columns": columns,
            "sample_rows": sample,
            "materialized": {
                "source_kind": mat.source_kind,
                "source_id": mat.source_id,
                "materialization_id": mat.id,
                "row_hash": row_hash,
                "columns": [str(c) for c in frame.columns],
                "truncated": truncated,
                "params": mat.params or None,
            },
        },
        row_count=int(len(frame)),
        byte_count=len(blob),
        snapshot_uri=uri,
        content_hash=sha,
        schema_changes=changes or None,
        trigger="schedule" if trigger == "schedule" else "materialize",
        status="held" if held else "active",
        created_by=user.id,
    )
    db.add(snap)
    db.flush()
    inherit_policies(db, mat, upstream_id, ds.id, frame)
    if not held:
        from pycaret_server.dataval import service as dataval

        if dataval.hold_new_version(db, ds, snap, stage="refresh", has_prior=prior is not None):
            snap.status = "held"
            held = True
    if not held:
        data_refresh._activate(ds, snap, size=len(blob))  # noqa: SLF001
    ds.last_refresh_at = ds.last_checked_at = _now()
    ds.last_refresh_status = "ok"
    db.flush()
    try:
        data_refresh.prune_snapshots(db, ds, data_refresh.DEFAULT_KEEP)
    except Exception:  # noqa: BLE001 - pruning old files never fails a run
        _log.warning("could not prune snapshots of %s", ds.id, exc_info=True)
    _lineage(db, mat, snap, upstream_id)
    return Outcome(
        "held" if held else "ok",
        ds.id,
        snap.id,
        snap.version,
        len(frame),
        truncated,
        "breaking_schema_change" if held and breaking else ("validation" if held else None),
    )


def _lineage(db: Session, mat: Materialization, snap: Any, upstream_id: str | None) -> None:
    meta = {"version": snap.version, "materialization_id": mat.id}
    seams.link(
        db,
        (mat.source_kind, mat.source_id),
        ("dataset_version", snap.id),
        "materialized_as",
        workspace_id=mat.workspace_id,
        meta=meta,
    )
    if upstream_id:
        seams.link(
            db,
            ("data_source", upstream_id),
            ("dataset_version", snap.id),
            "derived_into",
            workspace_id=mat.workspace_id,
            meta=meta,
        )


# ---------------------------------------------------------------- one run


def run(
    db: Session, mat: Materialization, user: Any, *, request: Any = None, trigger: str = "manual"
) -> Outcome:
    """Run the recipe as ``user`` (its owner) and write the next version. Commits on success."""
    check_owner(db, mat, user)
    cap = limits.row_cap(db, mat.workspace_id, mat.row_limit)
    try:
        frame, truncated, upstream = _run_source(db, user, mat, request, cap)
        if cap is not None and len(frame) > cap:
            frame, truncated = frame.iloc[:cap], True
        out = write_version(
            db, mat, frame, user=user, trigger=trigger, truncated=truncated, upstream_id=upstream
        )
    except ApiError as exc:
        db.rollback()
        _record_failure(db, mat.id, exc.code, str(exc.detail))
        raise
    except Exception as exc:
        db.rollback()
        _record_failure(db, mat.id, "materialize_failed", type(exc).__name__)
        _log.warning("materialisation %s failed", mat.id, exc_info=True)
        raise ApiError(
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            "materialize_failed",
            "the data could not be kept as a dataset; the cause is in the server log",
        ) from exc
    mat = db.get(Materialization, mat.id) or mat
    mat.last_run_at = _now()
    mat.last_status = out.status
    mat.last_error = mat.last_error_code = None
    mat.last_version = out.version
    mat.last_rows = out.rows
    mat.run_count = int(mat.run_count or 0) + 1
    _attach_to_request(db, mat)
    db.commit()
    return out


def _record_failure(db: Session, mat_id: str, code: str, message: str) -> None:
    """Stamp the failure on the recipe in its own commit (the run's work is rolled back)."""
    mat = db.get(Materialization, mat_id)
    if mat is None:
        return
    mat.last_run_at = _now()
    mat.last_status = "error"
    mat.last_error_code = code[:60]
    mat.last_error = message[:500]
    db.commit()


def _attach_to_request(db: Session, mat: Materialization) -> None:
    """When a request owns the recipe, keep its dataset pointer current."""
    if not mat.request_id:
        return
    from pycaret_server.requests.models import DataRequest

    r = db.get(DataRequest, mat.request_id)
    if r is not None and r.data_source_id != mat.data_source_id:
        r.data_source_id = mat.data_source_id
