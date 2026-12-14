"""Refresh a data source: copy its current data, keep a short history, spot schema changes.

``refresh_data_source`` is the one function behind the Refresh button, the
``dataset_refresh`` schedule and anything else that needs fresh data (scheduled
predictions call it too):

- a **database / HTTP source** is read in full through its driver (the read-only guard,
  the row cap and the egress policy of the driver apply) and written as a CSV snapshot;
- a **link source** (``csv_upload`` created from a link, which keeps its link encrypted in
  ``config.refresh_url_secret``) is fetched again with the same guarded download;
- a plain upload has nothing to fetch: its stored file is registered as version 1;
- a **customer-pack table** (``config.customers_recipe``) is made again from its orders
  source (refreshed first when it can pull new data); a refresh of an orders source that
  changed remakes every pack table built on it, so the weekly list follows the new orders.

Every new snapshot is a ``Dataset`` row (version, content hash, schema, row count, bytes,
``snapshot_uri``). **Unchanged data creates no version** (same hash). Changed columns
(added / removed / renamed / type changed) are listed on the version; a *breaking* change
(anything but added columns) in a scheduled refresh is **held**: stored, visible and
waiting for a person to accept it, so no pipeline silently trains on different columns.

Runs read ``active_snapshot_path`` (see ``runs/dispatch.py``); old snapshot files beyond the
keep count are deleted, their metadata rows stay.
"""

from __future__ import annotations

import difflib
import hashlib
import logging
import tempfile
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server.db import Dataset, DataSource, Deployment, Pipeline, PipelineSpec, ScheduledJob
from pycaret_server.errors import ApiError

_log = logging.getLogger(__name__)

DEFAULT_KEEP = 5
MAX_KEEP = 20
SCHEMA_POLICIES = ("pause", "accept")
TRIGGERS = ("manual", "schedule", "first_use", "create")
#: Kinds whose ``config.path`` is a stored file.
_UPLOAD_KINDS = frozenset({"csv_upload", "excel_upload", "parquet_upload", "derived"})
_SAMPLE_ROWS = 20
_SCHEMA_SCAN_ROWS = 20000


# ------------------------------------------------------------------ schema diff


def coarse_type(dtype: str | None) -> str:
    """Family of a pandas dtype: ``number`` | ``boolean`` | ``date`` | ``text``.

    ``int64`` turning ``float64`` (a NULL appeared) is not a type change; a number turning
    text is.
    """
    d = (dtype or "").lower()
    if d.startswith("bool"):
        return "boolean"
    if d.startswith(("int", "uint", "float", "decimal")):
        return "number"
    if d.startswith("datetime") or "timedelta" in d or d.startswith("date"):
        return "date"
    return "text"


def diff_schemas(
    old: list[dict[str, Any]] | None, new: list[dict[str, Any]] | None
) -> list[dict[str, Any]]:
    """Column changes from ``old`` to ``new`` (each a ``{name, dtype}`` dict).

    Kinds: ``added``, ``removed``, ``renamed`` (a removed and an added column of the same
    type family that sit at the same position or have similar names) and ``type_changed``.
    """
    if not old or not new:
        return []
    old_by = {str(c["name"]): c for c in old}
    new_by = {str(c["name"]): c for c in new}
    changes: list[dict[str, Any]] = []
    for name, col in new_by.items():
        prev = old_by.get(name)
        if prev is None:
            continue
        a, b = coarse_type(prev.get("dtype")), coarse_type(col.get("dtype"))
        if a != b:
            changes.append({"kind": "type_changed", "column": name, "from": a, "to": b})
    removed = [n for n in old_by if n not in new_by]
    added = [n for n in new_by if n not in old_by]
    old_pos = {str(c["name"]): i for i, c in enumerate(old)}
    new_pos = {str(c["name"]): i for i, c in enumerate(new)}
    for r in list(removed):
        best: tuple[float, str] | None = None
        for a in added:
            if coarse_type(old_by[r].get("dtype")) != coarse_type(new_by[a].get("dtype")):
                continue
            ratio = difflib.SequenceMatcher(None, r.lower(), a.lower()).ratio()
            same_slot = old_pos[r] == new_pos[a] and len(old) == len(new)
            if ratio >= 0.6 or same_slot:
                score = ratio + (0.5 if same_slot else 0.0)
                if best is None or score > best[0]:
                    best = (score, a)
        if best is not None:
            changes.append({"kind": "renamed", "column": r, "to_column": best[1]})
            removed.remove(r)
            added.remove(best[1])
    changes.extend({"kind": "removed", "column": n} for n in removed)
    changes.extend({"kind": "added", "column": n} for n in added)
    return changes


def is_breaking(changes: list[dict[str, Any]] | None) -> bool:
    """Anything but added columns can break a pipeline that was built on the old ones."""
    return any(c.get("kind") != "added" for c in changes or [])


# ------------------------------------------------------------------ result + errors


@dataclass
class RefreshResult:
    """What one refresh did. ``status``: ``unchanged`` | ``updated`` | ``held``."""

    data_source_id: str
    status: str
    dataset: Dataset | None
    first: bool = False
    schema_changes: list[dict[str, Any]] = field(default_factory=list)
    breaking: bool = False
    rows: int | None = None
    previous_rows: int | None = None
    pruned: int = 0
    # Customer-pack tables remade from this source by the cascade: {data_source_id, status[, reason]}.
    dependents: list[dict[str, Any]] = field(default_factory=list)

    @property
    def changed(self) -> bool:
        return self.status in ("updated", "held")

    @property
    def held(self) -> bool:
        return self.status == "held"

    def summary(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "changed": self.changed,
            "first": self.first,
            "held": self.held,
            "breaking": self.breaking,
            "schema_changes": self.schema_changes,
            "rows": self.rows,
            "previous_rows": self.previous_rows,
            "dependents": self.dependents,
        }


class RefreshFailed(Exception):  # noqa: N818 - reads better than RefreshFailedError
    """A refresh could not finish. ``code`` is stable; ``message`` is safe for a client."""

    def __init__(self, code: str, message: str, original: BaseException | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.original = original


def failure_of(exc: BaseException, user_values: list[Any] | None = None) -> RefreshFailed:
    """Map any exception raised while refreshing to a coded, client-safe failure."""
    from pycaret_server.datasources.connect_errors import classify_connect_error
    from pycaret_server.datasources.sql_guard import QueryRejectedError, RowCapExceededError
    from pycaret_server.datasources.url_fetch import UrlImportError

    if isinstance(exc, RefreshFailed):
        return exc
    if isinstance(exc, ApiError):
        return RefreshFailed(exc.code, str(exc.detail), exc)
    if isinstance(exc, UrlImportError):
        return RefreshFailed(exc.code, exc.message, exc)
    if isinstance(exc, RowCapExceededError):
        return RefreshFailed("row_cap_exceeded", str(exc), exc)
    if isinstance(exc, QueryRejectedError):
        return RefreshFailed("query_rejected", str(exc), exc)
    result = classify_connect_error(exc, user_values or [])
    return RefreshFailed(result.code, result.message, exc)


def to_api_error(failed: RefreshFailed) -> ApiError:
    """The HTTP error for a failed refresh: the original coded error when it had one."""
    from pycaret_server.datasources.sql_guard import QueryRejectedError, RowCapExceededError
    from pycaret_server.errors import from_exception

    orig = failed.original
    if isinstance(orig, ApiError):
        return orig
    if isinstance(orig, QueryRejectedError | RowCapExceededError):
        return from_exception(422, orig)
    return ApiError(400, "data_refresh_failed", failed.message, reason=failed.code)


# ------------------------------------------------------------------ settings


def settings_from_spec(spec: dict[str, Any] | None) -> dict[str, Any]:
    """The schedule spec of a refresh with defaults filled in."""
    spec = spec or {}
    on = spec.get("on_change") if isinstance(spec.get("on_change"), dict) else {}
    try:
        keep = int(spec.get("keep", DEFAULT_KEEP))
    except (TypeError, ValueError):
        keep = DEFAULT_KEEP
    policy = spec.get("schema_policy")
    return {
        "keep": max(1, min(keep, MAX_KEEP)),
        "schema_policy": policy if policy in SCHEMA_POLICIES else "pause",
        "notify": spec.get("notify", True) is not False,
        "on_change": {
            "retrain_deployment_ids": [str(i) for i in on.get("retrain_deployment_ids") or []],
            "rerun_pipeline_ids": [str(i) for i in on.get("rerun_pipeline_ids") or []],
            "drift_check": bool(on.get("drift_check", False)),
        },
    }


def refresh_schedule(db: Session, ds: DataSource) -> ScheduledJob | None:
    """The ``dataset_refresh`` schedule of ``ds`` (at most one)."""
    return db.scalars(
        select(ScheduledJob)
        .where(ScheduledJob.kind == "dataset_refresh", ScheduledJob.target_id == ds.id)
        .order_by(ScheduledJob.created_at)
        .limit(1)
    ).first()


# ------------------------------------------------------------------ what can refresh


def refresh_url(ds: DataSource) -> str | None:
    """The stored link of a link source (decrypted), else ``None``."""
    token = (ds.config or {}).get("refresh_url_secret")
    if not token:
        return None
    from pycaret_server.crypto import decrypt

    try:
        return decrypt(str(token))
    except Exception:  # noqa: BLE001 - a key rotated away: the source just cannot refresh
        return None


def refreshable(ds: DataSource) -> tuple[bool, str | None]:
    """``(True, None)`` when new data can be pulled, else ``(False, reason_code)``."""
    cfg = ds.config or {}
    if cfg.get("customers_recipe"):
        return True, None
    if ds.kind in _UPLOAD_KINDS:
        if cfg.get("refresh_url_secret"):
            return True, None
        return False, "upload_not_refreshable"
    if cfg.get("source") == "sample":
        return False, "upload_not_refreshable"
    return True, None


def active_snapshot(db: Session, ds: DataSource) -> Dataset | None:
    """Newest version that runs may read (not held)."""
    return db.scalars(
        select(Dataset)
        .where(Dataset.data_source_id == ds.id, Dataset.status != "held")
        .order_by(Dataset.version.desc())
        .limit(1)
    ).first()


def active_snapshot_path(db: Session, ds: DataSource, *, user_id: str | None = None) -> str | None:
    """File runs train on: an upload's stored path, or a database source's active snapshot.

    A database / HTTP source with no snapshot yet gets its first one here (the person's own
    action asked for it); a failure raises :class:`RefreshFailed`.
    """
    if ds.kind in _UPLOAD_KINDS:
        return (ds.config or {}).get("path")
    snap = active_snapshot(db, ds)
    if snap is None or not snap.snapshot_uri:
        result = refresh_data_source(
            db, ds, user_id=user_id or ds.created_by, trigger="first_use", notify=False
        )
        snap = result.dataset
    return snap.snapshot_uri if snap is not None else None


# ------------------------------------------------------------------ the refresh


def _now() -> datetime:
    return datetime.now(UTC)


def _row_multiset_hash(df: Any) -> str:
    """Hash of a table that ignores row order (a query without ORDER BY must not look changed)."""
    import pandas as pd

    try:
        h = pd.util.hash_pandas_object(df, index=False).to_numpy(dtype="uint64")
    except TypeError:
        h = pd.util.hash_pandas_object(df.astype(str), index=False).to_numpy(dtype="uint64")
    h = h.copy()
    h.sort()
    digest = hashlib.sha256()
    digest.update("\x1f".join(str(c) for c in df.columns).encode("utf-8"))
    digest.update(h.tobytes())
    return digest.hexdigest()


def _file_hash(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fp:
        for block in iter(lambda: fp.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _describe(path: Path, rows: int) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """``(columns, sample_rows)`` of a CSV, read from its first rows."""
    import pandas as pd

    from pycaret_server.datasources._sql_common import (
        columns_from_dataframe,
        sample_rows_from_dataframe,
    )

    head = pd.read_csv(path, nrows=_SCHEMA_SCAN_ROWS, low_memory=False)
    return columns_from_dataframe(head), sample_rows_from_dataframe(head.head(_SAMPLE_ROWS))


def _fetch_link(db: Session, ds: DataSource, staging: Path, user_id: str) -> tuple[Path, int]:
    """Download the stored link and convert it to CSV; returns ``(csv_path, downloaded_bytes)``."""
    from pycaret_server.api.data_sources import (
        csv_convert,
        excel_converter,
        file_converter,
        json_convert,
        parquet_convert,
    )
    from pycaret_server.billing.plans import download_byte_cap
    from pycaret_server.config import get_settings
    from pycaret_server.datasources.url_fetch import fetch_to_file, normalise_url, validate_url

    link = refresh_url(ds)
    if not link:
        raise RefreshFailed("link_not_stored", "The link of this data source is no longer stored.")
    s = get_settings()
    file_id = str(uuid.uuid4())
    received = staging / f"{file_id}.download"
    fetched = fetch_to_file(
        normalise_url(validate_url(link)),
        received,
        cap=download_byte_cap(db, ds.workspace_id),
        owner=f"refresh:{user_id}",
    )
    convert = {
        "csv": csv_convert,
        "excel": excel_converter((ds.config or {}).get("sheet_name")),
        "parquet": parquet_convert,
        "json": json_convert,
        "avro": file_converter("avro", None, None),
        "orc": file_converter("orc", None, None),
    }[fetched.format]
    target = staging / f"{file_id}.csv"
    convert(received, target, s.url_import_max_decompressed_bytes)
    return target, fetched.size_bytes


def _read_database(db: Session, ds: DataSource, staging: Path, *, full: bool = False) -> tuple[Path, str]:
    """Read a database / HTTP source into a CSV; returns ``(csv_path, content_hash)``.

    A source with an incremental sync (``config.sync``) reads only the rows past its cursor and
    merges them into the stored copy (see ``transforms.sync``); ``full`` forces a complete read.
    """
    from pycaret_server.api.connections import resolve_datasource_read
    from pycaret_server.api.data_sources import check_upload_rows
    from pycaret_server.datasources import get_driver

    driver = get_driver(ds.kind)
    config, secret = resolve_datasource_read(db, ds)
    from pycaret_server.connectors import incremental
    from pycaret_server.datasources.sql_guard import row_cap_scope
    from pycaret_server.transforms import sync as sync_mod

    inc_plan = None
    sync = sync_mod.settings(ds)
    if sync is not None:
        # A SQL source with ``config.sync`` (cursor column, merge keys) uses the transforms sync.
        df, _info = sync_mod.pull(db, ds, driver, config, secret, sync, full=full)
    else:
        # w1-connectors: an ``incremental_key`` option (any connector) reads only newer rows.
        inc_plan = None if full else incremental.begin(db, ds, config)
        with row_cap_scope(config):
            df = driver.read_full(config=config, secret_value=secret)
    if df is None or len(df.columns) == 0:
        raise RefreshFailed("source_empty", "The source returned no columns.")
    df, unchanged = incremental.finish(inc_plan, df)
    if unchanged and inc_plan is not None and inc_plan.previous_hash:
        target = staging / f"{uuid.uuid4()}.csv"
        df.to_csv(target, index=False, encoding="utf-8")
        return target, inc_plan.previous_hash
    # Store connectors: re-check what the key can see (Shopify's 60-day order window), so a
    # scheduled refresh shows the warning on the data source, not only a manual Test.
    from pycaret_server.api.connections import record_connection_warnings

    record_connection_warnings(db, config.get("connection_id"), driver, config, secret)
    check_upload_rows(len(df))
    target = staging / f"{uuid.uuid4()}.csv"
    df.to_csv(target, index=False, encoding="utf-8")
    return target, _row_multiset_hash(df)


def _check_limits(db: Session, ds: DataSource, *, size: int, rows: int, columns: int) -> None:
    from pycaret_server.billing import plans
    from pycaret_server.billing.account_limits import check_dataset_shape

    plan, limits = plans._workspace_limits(db, ds.workspace_id)
    if limits is not None and limits.max_dataset_bytes is not None and size > limits.max_dataset_bytes:
        raise plans.PlanLimitExceeded(
            limit="dataset_size", current=size, max_=limits.max_dataset_bytes, plan=plan
        )
    check_dataset_shape(db, ds.workspace_id, rows=rows, columns=columns)
    plans.check_storage_left(db, ds.workspace_id, size)


def _delete_file(db: Session, ds: DataSource, uri: str | None) -> bool:
    """Delete one snapshot file unless another data source still names it."""
    from pycaret_server.datasources.uploads import delete_upload, upload_is_shared

    if not uri:
        return False
    if upload_is_shared(db, uri, workspace_id=ds.workspace_id, exclude_data_source_ids=[ds.id]):
        return False
    delete_upload({"path": uri}, workspace_id=ds.workspace_id, db=db)
    return True


def prune_snapshots(db: Session, ds: DataSource, keep: int) -> int:
    """Delete the files of snapshots older than the newest ``keep`` (rows stay). Returns how many."""
    rows = db.scalars(
        select(Dataset).where(Dataset.data_source_id == ds.id).order_by(Dataset.version.desc())
    ).all()
    live = (ds.config or {}).get("path") if ds.kind in _UPLOAD_KINDS else None
    active = active_snapshot(db, ds)
    n = 0
    for old in rows[max(1, keep) :]:
        if not old.snapshot_uri or old.snapshot_uri == live:
            continue
        if active is not None and old.id == active.id:
            continue
        if _delete_file(db, ds, old.snapshot_uri):
            n += 1
        old.snapshot_uri = None
    return n


def _activate(ds: DataSource, snap: Dataset, *, size: int | None = None) -> None:
    """Make ``snap`` what an upload-kind source reads (database sources read the newest active row)."""
    if ds.kind not in _UPLOAD_KINDS or not snap.snapshot_uri:
        return
    cfg = dict(ds.config or {})
    cols = [c["name"] for c in (snap.schema_json or {}).get("columns", [])]
    cfg.update(
        {
            "path": snap.snapshot_uri,
            "sha256": snap.content_hash,
            "size_bytes": size if size is not None else snap.byte_count,
            "rows": snap.row_count,
            "columns": cols,
            "refreshed_at": _now().isoformat(),
        }
    )
    ds.config = cfg


def refresh_data_source(
    db: Session,
    ds: DataSource | str,
    *,
    user_id: str | None = None,
    trigger: str = "manual",
    schema_policy: str = "accept",
    keep: int = DEFAULT_KEEP,
    notify: bool = False,
    notify_user_id: str | None = None,
    cascade: bool = True,
    refresh_parent: bool = True,
    full: bool = False,
    _skip: frozenset[str] = frozenset(),
) -> RefreshResult:
    """Pull the source's current data and record it. Never raises for "nothing changed".

    Parameters
    ----------
    trigger
        ``manual`` | ``schedule`` | ``first_use`` | ``create``. Only a ``schedule`` refresh
        is held back by ``schema_policy="pause"``; a person pressing Refresh accepts.
    notify
        Announce a first failure (webhook + email to ``notify_user_id``).
    cascade
        After a change, remake the customer-pack tables built on this source.
    refresh_parent
        For a customer-pack table: refresh its orders source first.
    full
        Ignore the incremental cursor of a source with a sync setting and read everything.

    Raises
    ------
    RefreshFailed
        With a stable ``code``; the failure is also stamped on the data source.
    """
    if isinstance(ds, str):
        found = db.get(DataSource, ds)
        if found is None:
            raise RefreshFailed("data_source_not_found", "The data source no longer exists.")
        ds = found
    actor = user_id or ds.created_by
    try:
        result = _refresh(
            db,
            ds,
            user_id=actor,
            trigger=trigger,
            schema_policy=schema_policy,
            keep=keep,
            refresh_parent=refresh_parent,
            full=full,
        )
    except Exception as exc:  # noqa: BLE001 - every failure becomes a coded, recorded one
        db.rollback()
        cfg = dict(ds.config or {})
        failed = failure_of(exc, [v for v in cfg.values() if isinstance(v, str | int)])
        if failed.original is exc and not isinstance(exc, ApiError):
            _log.warning(
                "refresh of data source %s failed (%s): %s", ds.id, failed.code, type(exc).__name__
            )
        _record_failure(db, ds, failed, notify=notify, notify_user_id=notify_user_id)
        raise failed from exc
    if cascade and result.changed and not result.held:
        result.dependents = refresh_dependents(
            db, ds, user_id=actor, trigger=trigger, skip=_skip
        )
    _check_contract(db, ds)
    return result


def _check_contract(db: Session, ds: DataSource) -> None:
    """Check the dataset's stored data contract after a refresh (best effort, never fails it)."""
    try:
        from pycaret_server.contracts import service as contracts

        contracts.check_after_change(db, ds, trigger="refresh")
    except Exception:  # noqa: BLE001
        _log.warning("contract check after refresh of %s failed", ds.id, exc_info=True)


def dependents(db: Session, ds: DataSource) -> list[DataSource]:
    """Customer-pack tables of the workspace whose recipe reads ``ds``."""
    rows = db.scalars(
        select(DataSource).where(
            DataSource.workspace_id == ds.workspace_id, DataSource.id != ds.id
        )
    ).all()
    return [
        r
        for r in rows
        if ((r.config or {}).get("customers_recipe") or {}).get("orders_source_id") == ds.id
    ]


def refresh_dependents(
    db: Session, ds: DataSource, *, user_id: str, trigger: str, skip: frozenset[str] = frozenset()
) -> list[dict[str, Any]]:
    """Remake every table built on ``ds``; a failure is recorded on that table, not raised."""
    out: list[dict[str, Any]] = []
    for dep in dependents(db, ds):
        if dep.id in skip:
            continue
        try:
            r = refresh_data_source(
                db, dep, user_id=user_id, trigger=trigger, cascade=False, refresh_parent=False
            )
            out.append({"data_source_id": dep.id, "status": r.status})
        except RefreshFailed as exc:
            out.append({"data_source_id": dep.id, "status": "failed", "reason": exc.code})
    return out


def _rebuild_customers(
    db: Session, ds: DataSource, staging: Path, *, user_id: str, trigger: str, refresh_parent: bool
) -> tuple[Path, str]:
    """Make a customer-pack table again from its orders; returns ``(csv_path, content_hash)``."""
    from pycaret_server.config import get_settings
    from pycaret_server.customers import service as customers_service
    from pycaret_server.customers.orders import OrdersError
    from pycaret_server.customers.source import read_orders

    recipe = dict((ds.config or {}).get("customers_recipe") or {})
    parent = db.get(DataSource, str(recipe.get("orders_source_id") or ""))
    if parent is None or parent.workspace_id != ds.workspace_id:
        raise RefreshFailed(
            "customers_orders_missing", "The orders this table is made from no longer exist."
        )
    if refresh_parent and refreshable(parent)[0]:
        # The siblings (the other pack tables) follow the new orders too; this one is next.
        refresh_data_source(db, parent, user_id=user_id, trigger=trigger, _skip=frozenset({ds.id}))
    s = get_settings()
    df = read_orders(db, parent, s.customers_max_rows, user_id)
    try:
        table = customers_service.rebuild(
            df, recipe, max_rows=s.customers_max_rows, max_customers=s.customers_max_customers
        )
    except OrdersError as exc:
        raise RefreshFailed(exc.code, exc.message, exc) from exc
    target = staging / f"{uuid.uuid4()}.csv"
    table.to_csv(target, index=False, encoding="utf-8")
    return target, _row_multiset_hash(table)


def _refresh(
    db: Session,
    ds: DataSource,
    *,
    user_id: str,
    trigger: str,
    schema_policy: str,
    keep: int,
    refresh_parent: bool = True,
    full: bool = False,
) -> RefreshResult:
    from pycaret_server.api.data_sources import (
        _store_upload,
        invalidate_profile_cache,
    )
    from pycaret_server.datasources.csv_text import csv_summary
    from pycaret_server.datasources.uploads import upload_key, upload_uri

    invalidate_profile_cache(ds.id)
    prior = active_snapshot(db, ds)
    last = db.scalars(
        select(Dataset).where(Dataset.data_source_id == ds.id).order_by(Dataset.version.desc())
    ).first()
    version = (last.version + 1) if last else 1
    keep = max(1, min(int(keep), MAX_KEEP))

    recipe = bool((ds.config or {}).get("customers_recipe"))
    # A plain upload (no link) has nothing to fetch: its stored file is version 1.
    if (
        ds.kind in _UPLOAD_KINDS
        and not (ds.config or {}).get("refresh_url_secret")
        and not recipe
    ):
        return _register_stored_upload(db, ds, prior, version, user_id, trigger)
    # A link source's file from when it was added is version 1, so the first fetch is
    # compared with it (same data: nothing new) and that file is pruned like any other.
    if ds.kind in _UPLOAD_KINDS and prior is None and upload_uri(ds.config):
        first = _register_stored_upload(db, ds, None, version, user_id, "create")
        prior, version = first.dataset, version + 1

    with tempfile.TemporaryDirectory(prefix="refresh-") as tmp:
        staging = Path(tmp)
        if recipe:
            target, content_hash = _rebuild_customers(
                db, ds, staging, user_id=user_id, trigger=trigger, refresh_parent=refresh_parent
            )
        elif ds.kind in _UPLOAD_KINDS:
            target, _downloaded = _fetch_link(db, ds, staging, user_id)
            content_hash = _file_hash(target)
        else:
            target, content_hash = _read_database(db, ds, staging, full=full)
        columns_names, rows = csv_summary(target)
        size = target.stat().st_size

        if prior is not None and prior.content_hash and prior.content_hash == content_hash:
            ds.last_checked_at = _now()
            ds.last_refresh_status = "ok"
            ds.last_refresh_error = None
            ds.refresh_failures = 0
            db.commit()
            return RefreshResult(
                ds.id, "unchanged", prior, rows=rows, previous_rows=prior.row_count
            )

        columns, sample_rows = _describe(target, rows)
        _check_limits(db, ds, size=size, rows=rows, columns=len(columns_names))
        changes = diff_schemas((prior.schema_json or {}).get("columns") if prior else None, columns)
        breaking = is_breaking(changes)
        held = bool(prior and breaking and trigger == "schedule" and schema_policy == "pause")
        uri = _store_upload(upload_key(ds.workspace_id, str(uuid.uuid4()), ".csv"), target)

    # An upload's previous file becomes the previous version's snapshot so it can be pruned.
    if ds.kind in _UPLOAD_KINDS and prior is not None and not prior.snapshot_uri:
        prior.snapshot_uri = upload_uri(ds.config)
    snap = Dataset(
        workspace_id=ds.workspace_id,
        data_source_id=ds.id,
        version=version,
        name=ds.name,
        schema_json={"columns": columns, "sample_rows": sample_rows},
        row_count=rows,
        byte_count=size,
        snapshot_uri=uri,
        content_hash=content_hash,
        schema_changes=changes or None,
        trigger=trigger,
        status="held" if held else "active",
        created_by=user_id,
    )
    db.add(snap)
    db.flush()
    if not held:
        # Validation suites (stage ingest for the first copy, refresh after): a `block`
        # policy that fails keeps the new version aside like a breaking column change.
        from pycaret_server.dataval import service as dataval

        if dataval.hold_new_version(
            db,
            ds,
            snap,
            stage="ingest" if trigger in ("create", "first_use") else "refresh",
            has_prior=prior is not None,
        ):
            snap.status = "held"
            held = True
    if not held:
        _activate(ds, snap, size=size)
    else:
        # A held version is not what runs read: the next sync starts again from the stored copy.
        cfg_h = dict(ds.config or {})
        if cfg_h.pop("sync_state", None) is not None:
            ds.config = cfg_h
    now = _now()
    ds.last_checked_at = now
    ds.last_refresh_at = now
    ds.last_refresh_status = "ok"
    ds.last_refresh_error = None
    ds.refresh_failures = 0
    db.flush()
    pruned = prune_snapshots(db, ds, keep)
    db.commit()
    db.refresh(snap)
    return RefreshResult(
        ds.id,
        "held" if held else "updated",
        snap,
        first=prior is None,
        schema_changes=changes,
        breaking=breaking,
        rows=rows,
        previous_rows=prior.row_count if prior else None,
        pruned=pruned,
    )


def _register_stored_upload(
    db: Session,
    ds: DataSource,
    prior: Dataset | None,
    version: int,
    user_id: str,
    trigger: str,
) -> RefreshResult:
    """Version 1 of an upload: its stored file is the snapshot, nothing is copied."""
    from pycaret_server.datasources import get_driver
    from pycaret_server.datasources.uploads import upload_uri

    from pycaret_server.api.connections import resolve_datasource_read

    cfg = ds.config or {}
    sha = cfg.get("sha256")
    if prior is not None and (prior.content_hash or None) == (sha or None):
        ds.last_checked_at = _now()
        db.commit()
        return RefreshResult(ds.id, "unchanged", prior, rows=prior.row_count)
    config, secret = resolve_datasource_read(db, ds)
    schema = get_driver(ds.kind).introspect(config=config, secret_value=secret, sample_rows=20)
    changes = diff_schemas(
        (prior.schema_json or {}).get("columns") if prior else None, schema.columns
    )
    snap = Dataset(
        workspace_id=ds.workspace_id,
        data_source_id=ds.id,
        version=version,
        name=ds.name,
        schema_json={"columns": schema.columns, "sample_rows": schema.sample_rows},
        row_count=schema.row_count,
        byte_count=schema.byte_count,
        snapshot_uri=upload_uri(cfg),
        content_hash=sha,
        schema_changes=changes or None,
        trigger=trigger,
        status="active",
        created_by=user_id,
    )
    db.add(snap)
    db.flush()
    from pycaret_server.dataval import service as dataval

    dataval.hold_new_version(
        db, ds, snap, stage="ingest" if trigger in ("create", "first_use") else "refresh", has_prior=False
    )
    ds.last_checked_at = ds.last_refresh_at = _now()
    ds.last_refresh_status = "ok"
    db.commit()
    db.refresh(snap)
    return RefreshResult(
        ds.id,
        "updated",
        snap,
        first=prior is None,
        schema_changes=changes,
        breaking=is_breaking(changes),
        rows=schema.row_count,
        previous_rows=prior.row_count if prior else None,
    )


def accept_snapshot(db: Session, ds: DataSource, snap: Dataset) -> Dataset:
    """Activate a held version (a person looked at the column changes and agrees)."""
    if snap.data_source_id != ds.id:
        raise RefreshFailed("snapshot_not_found", "That version belongs to another data source.")
    if snap.status == "held":
        snap.status = "active"
        _activate(ds, snap)
        from pycaret_server.api.data_sources import invalidate_profile_cache

        invalidate_profile_cache(ds.id)
        db.commit()
        db.refresh(snap)
    return snap


# ------------------------------------------------------------------ failures + notices


def _record_failure(
    db: Session,
    ds: DataSource,
    failed: RefreshFailed,
    *,
    notify: bool,
    notify_user_id: str | None,
) -> None:
    previous = ds.last_refresh_error
    ds.last_checked_at = _now()
    ds.last_refresh_status = "error"
    ds.last_refresh_error = failed.code[:64]
    ds.refresh_failures = int(ds.refresh_failures or 0) + 1
    db.commit()
    # One notice per outage (and again when the reason changes), not one per tick.
    if notify and (ds.refresh_failures == 1 or previous != ds.last_refresh_error):
        notify_event(db, ds, "refresh_failed", {"code": failed.code}, notify_user_id)


def notify_event(
    db: Session,
    ds: DataSource,
    event: str,
    extra: dict[str, Any],
    user_id: str | None,
) -> dict[str, str]:
    """Webhook + email for ``event`` (``schema_changed`` | ``held`` | ``refresh_failed``)."""
    from pycaret_server import notifications

    payload = {
        "workspace_id": ds.workspace_id,
        "data_source_id": ds.id,
        "name": ds.name,
        "event": event,
        "notify_user_id": user_id,
        **extra,
    }
    name = {"refresh_failed": "data_source.refresh_failed", "stale": "data_source.stale"}.get(event, "data_source.changed")
    kind = {"refresh_failed": "data_source_refresh_failed", "stale": "data_source_stale"}.get(event, "data_source_changed")
    _emit_activity(ds, event, extra, user_id)
    return {
        "webhook": notifications._fire_webhook(name, payload),  # noqa: SLF001
        "email": notifications._send_email(db, kind, payload),  # noqa: SLF001
    }


def _emit_activity(ds: DataSource, event: str, extra: dict[str, Any], user_id: str | None) -> None:
    """Tell the inbox too: a failed or stale refresh is a bell item for the owner, not only a mail."""
    try:
        from pycaret_server.activity import emit

        verbs = {
            "refresh_failed": ("data_source.refresh_failed", f"The refresh of {ds.name} failed ({extra.get('code') or 'unknown'}); the last copy is still in use."),
            "stale": ("data_source.stale", f"{ds.name} has not been refreshed for {extra.get('age_hours')} hours (limit {extra.get('limit_hours')})."),
        }
        verb, summary = verbs.get(event, ("data_source.changed", f"The columns of {ds.name} changed."))
        emit(
            verb,
            workspace_id=ds.workspace_id,
            entity_kind="data_source",
            entity_id=ds.id,
            entity_name=ds.name,
            actor_label="scheduler",
            summary=summary,
            severity="warning" if event in ("stale", "held", "schema_changed") else None,
            notify=[u for u in (user_id, ds.created_by) if u],
            owners=[ds.created_by] if ds.created_by else [],
            payload={k: v for k, v in extra.items() if isinstance(v, str | int | float | bool)},
        )
    except Exception:  # noqa: BLE001 - never break a refresh over a notice
        _log.warning("activity event for data source %s failed", ds.id, exc_info=True)


# ------------------------------------------------------------------ freshness (SLA)


def freshness_sla_hours(ds: DataSource) -> float | None:
    v = (ds.config or {}).get("freshness_sla_hours")
    return float(v) if isinstance(v, int | float) and not isinstance(v, bool) and v > 0 else None


def check_freshness(db: Session, *, now: datetime | None = None) -> list[dict[str, Any]]:
    """Alert once per outage on every source whose last good refresh is older than its SLA.

    A source opts in with ``config.freshness_sla_hours``. The alert is remembered (``config.stale_alerted_for`` is the
    refresh time it was raised for), so a source that stays stale is not announced every tick; the next successful
    refresh clears the memory. Returns the alerts raised, newest facts included, for the tests and the admin log.
    """
    now = now or _now()
    raised: list[dict[str, Any]] = []
    for ds in db.scalars(select(DataSource)):
        sla = freshness_sla_hours(ds)
        if sla is None:
            continue
        as_of = ds.last_refresh_at or getattr(ds, "created_at", None)
        if as_of is None:
            continue
        if as_of.tzinfo is None:
            as_of = as_of.replace(tzinfo=UTC)
        age = (now - as_of).total_seconds() / 3600
        marker = as_of.isoformat()
        cfg = dict(ds.config or {})
        if age <= sla:
            if cfg.pop("stale_alerted_for", None) is not None:
                ds.config = cfg
            continue
        if cfg.get("stale_alerted_for") == marker:
            continue
        cfg["stale_alerted_for"] = marker
        ds.config = cfg
        info = {"age_hours": round(age, 1), "limit_hours": sla, "last_refresh_at": marker}
        notify_event(db, ds, "stale", info, ds.created_by)
        raised.append({"data_source_id": ds.id, **info})
    db.commit()
    return raised


# ------------------------------------------------------------------ links to pipelines


def linked_pipelines(db: Session, ds: DataSource) -> list[dict[str, Any]]:
    """Newest live version of every pipeline recipe built on this data source.

    Pipelines of the customer-pack tables made from ``ds`` are included too (with
    ``data_source_id`` naming that table): they train on what ``ds`` becomes after a refresh.
    """
    from pycaret_server.db import Experiment

    source_ids = [ds.id, *[d.id for d in dependents(db, ds)]]
    dataset_ids = select(Dataset.id).where(Dataset.data_source_id.in_(source_ids))
    specs = db.scalars(
        select(PipelineSpec)
        .where(PipelineSpec.dataset_id.in_(dataset_ids), PipelineSpec.deleted_at.is_(None))
        .order_by(PipelineSpec.version.desc())
    ).all()
    seen: set[str] = set()
    out: list[dict[str, Any]] = []
    for spec in specs:
        if spec.family_id in seen:
            continue
        seen.add(spec.family_id)
        exp = db.get(Experiment, spec.experiment_id)
        row = db.get(Dataset, spec.dataset_id) if spec.dataset_id else None
        out.append(
            {
                "id": spec.id,
                "name": spec.name,
                "version": spec.version,
                "family_id": spec.family_id,
                "project_id": exp.project_id if exp is not None else None,
                "data_source_id": row.data_source_id if row is not None else ds.id,
            }
        )
    return out


def linked_deployments(db: Session, ds: DataSource) -> list[dict[str, Any]]:
    """Deployments serving a model trained from a pipeline recipe of this data source."""
    families = {p["family_id"] for p in linked_pipelines(db, ds)}
    if not families:
        return []
    spec_ids = select(PipelineSpec.id).where(PipelineSpec.family_id.in_(families))
    pipeline_ids = select(Pipeline.id).where(Pipeline.pipeline_spec_id.in_(spec_ids))
    deps = db.scalars(
        select(Deployment)
        .where(
            Deployment.workspace_id == ds.workspace_id,
            Deployment.pipeline_id.in_(pipeline_ids),
            Deployment.status != "archived",
        )
        .order_by(Deployment.created_at.desc())
    ).all()
    guarded = set(
        db.scalars(
            select(ScheduledJob.target_id).where(
                ScheduledJob.kind == "deployment_retrain",
                ScheduledJob.target_id.in_([d.id for d in deps] or [""]),
            )
        )
    )
    return [
        {
            "id": d.id,
            "slug": d.endpoint_slug,
            "status": d.status,
            "has_retrain_schedule": d.id in guarded,
        }
        for d in deps
    ]


# ------------------------------------------------------------------ after a refresh


def run_after_refresh(
    db: Session, ds: DataSource, result: RefreshResult, spec: dict[str, Any] | None, user_id: str
) -> dict[str, Any]:
    """Announce a schema change and start the follow-ups the schedule asks for.

    Nothing starts for unchanged data, and nothing retrains on a held version.
    """
    settings = settings_from_spec(spec)
    out: dict[str, Any] = {"notified": {}, "retrain": [], "rerun": [], "drift": [], "recommenders": []}
    if not result.changed:
        return out
    if settings["notify"] and result.schema_changes:
        out["notified"] = notify_event(
            db,
            ds,
            "held" if result.held else "schema_changed",
            {
                "schema_changes": result.schema_changes,
                "breaking": result.breaking,
                "dataset_id": result.dataset.id if result.dataset else None,
            },
            user_id,
        )
    if result.held:
        return out
    out["recommenders"] = refresh_recommenders_after_change(db, ds)
    try:
        from pycaret_server.pipedag import triggers as pipedag_triggers

        out["pipelines"] = pipedag_triggers.on_data_arrival(db, ds)
    except Exception:  # noqa: BLE001 - a pipeline problem never blocks a refresh
        db.rollback()
        _log.warning("pipeline data trigger failed for %s", ds.id, exc_info=True)
    on = settings["on_change"]
    for dep_id in on["retrain_deployment_ids"]:
        out["retrain"].append(_start_guarded_retrain(db, ds, dep_id))
    remade = {d["data_source_id"]: d for d in result.dependents}
    for spec_id in on["rerun_pipeline_ids"]:
        train_on = _train_source(db, ds, spec_id)
        table = remade.get(train_on) if train_on != ds.id else None
        if table is not None and table["status"] in ("failed", "held"):
            # The pack table still holds the old orders: training now would repeat the last run.
            out["rerun"].append(
                {
                    "pipeline_id": spec_id,
                    "status": "skipped",
                    "reason": table.get("reason") or "customers_table_not_refreshed",
                    "data_source_id": train_on,
                }
            )
            continue
        out["rerun"].append(_rerun_pipeline(db, ds, spec_id, user_id))
    if on["drift_check"]:
        for dep in linked_deployments(db, ds):
            out["drift"].append(_drift_check(db, dep["id"], user_id))
    return out


def refresh_recommenders_after_change(db: Session, ds: DataSource) -> list[dict[str, Any]]:
    """Product recommenders set to follow this source learn from the new data (never raises)."""
    try:
        from pycaret_server.api.recommenders import refresh_recommenders_for_source

        return refresh_recommenders_for_source(db, ds)
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        _log.warning("recommender refresh after %s failed: %s", ds.id, type(exc).__name__)
        return []


def _start_guarded_retrain(db: Session, ds: DataSource, deployment_id: str) -> dict[str, Any]:
    from pycaret_server.retraining import start_retrain

    dep = db.get(Deployment, deployment_id)
    if dep is None or dep.workspace_id != ds.workspace_id:
        return {"deployment_id": deployment_id, "status": "skipped", "reason": "deployment_not_found"}
    sched = db.scalars(
        select(ScheduledJob)
        .where(ScheduledJob.kind == "deployment_retrain", ScheduledJob.target_id == dep.id)
        .limit(1)
    ).first()
    if sched is None:
        return {"deployment_id": dep.id, "status": "skipped", "reason": "no_retrain_schedule"}
    try:
        decision = start_retrain(db, sched)
        return {"deployment_id": dep.id, "status": decision.status, "decision_id": decision.id}
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        _log.warning("retrain after refresh of %s failed: %s", ds.id, type(exc).__name__)
        return {"deployment_id": dep.id, "status": "failed", "reason": type(exc).__name__}


def _train_source(db: Session, ds: DataSource, spec_id: str) -> str:
    """What a re-run after a refresh of ``ds`` trains on.

    A pipeline built on a customer-pack table made from ``ds`` trains on that table (already
    remade from the new orders by the cascade), never on the raw orders; any other pipeline
    trains on ``ds`` as before.
    """
    spec = db.get(PipelineSpec, spec_id)
    row = db.get(Dataset, spec.dataset_id) if spec is not None and spec.dataset_id else None
    if row is not None and row.data_source_id != ds.id:
        if row.data_source_id in {d.id for d in dependents(db, ds)}:
            return row.data_source_id
    return ds.id


def _rerun_pipeline(db: Session, ds: DataSource, spec_id: str, user_id: str) -> dict[str, Any]:
    from pycaret_server.api.model_selection import run_plan_from_selection, validate_model_selection
    from pycaret_server.api.schemas import RunCreate
    from pycaret_server.db import Experiment
    from pycaret_server.runs.dispatch import dispatch_run

    base = db.get(PipelineSpec, spec_id)
    if base is None:
        return {"pipeline_id": spec_id, "status": "skipped", "reason": "pipeline_not_found"}
    spec = (
        db.scalars(
            select(PipelineSpec)
            .where(PipelineSpec.family_id == base.family_id, PipelineSpec.deleted_at.is_(None))
            .order_by(PipelineSpec.version.desc())
            .limit(1)
        ).first()
        or base
    )
    exp = db.get(Experiment, spec.experiment_id)
    if spec.deleted_at is not None or exp is None:
        return {"pipeline_id": spec_id, "status": "skipped", "reason": "pipeline_not_found"}
    try:
        selection = dict(spec.model_selection_json or {})
        validate_model_selection(exp.task, selection)
        plan, model_id, plan_params = run_plan_from_selection(selection, exp.task)
        body = RunCreate(
            plan=plan,
            model_id=model_id,
            plan_params=plan_params,
            data_source_id=_train_source(db, ds, spec_id),
        )
        run = dispatch_run(
            db,
            exp,
            body,
            user_id=user_id,
            triggered_by="data_refresh",
            triggered_by_id=ds.id,
            pipeline_spec=spec,
        )
        return {"pipeline_id": spec_id, "status": "started", "run_id": run.id}
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        detail = getattr(exc, "code", None) or type(exc).__name__
        _log.warning("pipeline re-run after refresh of %s failed: %s", ds.id, detail)
        return {"pipeline_id": spec_id, "status": "failed", "reason": str(detail)}


def _drift_check(db: Session, deployment_id: str, user_id: str) -> dict[str, Any]:
    from pycaret_server.drift_monitor import check_drift

    try:
        result = check_drift(db, deployment_id, user_id)
        db.commit()
        return {
            "deployment_id": deployment_id,
            "status": "ok" if result.report is not None else "skipped",
            "reason": result.reason,
        }
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        return {"deployment_id": deployment_id, "status": "failed", "reason": type(exc).__name__}
