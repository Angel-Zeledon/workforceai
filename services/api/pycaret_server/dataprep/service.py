"""Reading inputs, building the derived dataset, lineage, refresh and queueing.

Everything that touches the database or the object store lives here; the
engine (:mod:`pycaret_server.dataprep.engine`) only sees pandas tables.
"""

from __future__ import annotations

import hashlib
import logging
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from typing import Any

import pandas as pd
from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from pycaret_server.config import get_settings
from pycaret_server.dataprep import engine
from pycaret_server.dataprep import expr as expr_mod
from pycaret_server.dataprep.errors import DataPrepError
from pycaret_server.dataprep.recipe import validate_recipe
from pycaret_server.datasources.base import DatasourceDriverError
from pycaret_server.datasources.normalize import NormalizeError
from pycaret_server.datasources.uploads import (
    CSV_KINDS,
    UPLOAD_KINDS,
    delete_upload,
    open_upload,
    upload_is_shared,
    upload_key,
    upload_uri,
)
from pycaret_server.db import Dataset, DataSource, Job, Lineage, get_session
from pycaret_server.errors import ApiError

_log = logging.getLogger("pycaret.dataprep")

JOB_KIND = "dataprep_run"
MAX_CHAIN_DEPTH = 10
_executor: ThreadPoolExecutor | None = None


# ------------------------------------------------------------------- limits


def limits_for(*, preview: bool) -> engine.Limits:
    s = get_settings()
    return engine.Limits(
        max_input_rows=s.dataprep_max_input_rows,
        max_rows=s.dataprep_max_rows,
        max_columns=s.dataprep_max_columns,
        max_cells=s.dataprep_max_cells,
        max_memory_mb=s.dataprep_max_memory_mb,
        max_pivot_columns=s.dataprep_max_pivot_columns,
        timeout_seconds=s.dataprep_preview_timeout_seconds
        if preview
        else s.dataprep_timeout_seconds,
        preview_rows=s.dataprep_preview_rows,
        sample_input_rows=s.dataprep_preview_input_rows if preview else 0,
    )


def to_api_error(exc: DataPrepError) -> ApiError:
    code = exc.code
    return ApiError(exc.status, code, exc.message, **exc.params)


# ------------------------------------------------------------------- inputs


def resolve_inputs(db: Session, workspace_id: str, recipe: dict) -> dict[str, DataSource]:
    """Data sources of the recipe's inputs; they must be file-backed and in this workspace."""
    out: dict[str, DataSource] = {}
    for inp in recipe["inputs"]:
        ds = db.get(DataSource, inp["data_source_id"])
        if ds is None or ds.workspace_id != workspace_id:
            raise DataPrepError(
                "dataprep_input_not_found",
                "The dataset {alias} does not exist in this workspace.",
                status=404,
                alias=inp["alias"],
            )
        if ds.kind not in UPLOAD_KINDS:
            raise DataPrepError(
                "dataprep_input_unsupported",
                "The dataset {name} is a live connection. Import it as a file first.",
                name=ds.name[:80],
            )
        if ds.kind not in CSV_KINDS:
            raise DataPrepError(
                "dataprep_input_format",
                "The dataset {name} is not a CSV file. Prepare data reads CSV files only for now.",
                name=ds.name[:80],
            )
        cfg = ds.config or {}
        if ds.kind == "derived" and cfg.get("status") != "ready":
            raise DataPrepError(
                "dataprep_input_not_ready",
                "The prepared dataset {name} is not ready yet.",
                status=409,
                name=ds.name[:80],
            )
        out[inp["alias"]] = ds
    return out


_MAX_HEADER_BYTES = 1_048_576


def _check_width(columns: int, limits: engine.Limits) -> None:
    if columns > limits.max_columns:
        raise DataPrepError(
            "dataprep_columns_over_cap",
            "This step would produce {columns} columns; the limit is {cap}.",
            status=413,
            columns=int(columns),
            cap=limits.max_columns,
            step="input",
        )


def _check_header_width(fh: Any, ds: DataSource, limits: engine.Limits) -> None:
    """Refuse a file with an absurd number of columns before pandas parses its header."""
    import csv

    if not (hasattr(fh, "seekable") and fh.seekable()):
        return
    start = fh.tell()
    line = fh.readline(_MAX_HEADER_BYTES)
    fh.seek(start)
    if not line:
        return
    if len(line) >= _MAX_HEADER_BYTES and not line.endswith((bytes([10]), chr(10))):
        _check_width(limits.max_columns + 1, limits)
    text = line.decode("utf-8", "replace") if isinstance(line, bytes) else line
    try:
        names = next(csv.reader([text]))
    except (csv.Error, StopIteration):
        return
    _check_width(len(names), limits)


def read_input(db: Session, ds: DataSource, limits: engine.Limits) -> tuple[pd.DataFrame, bool]:
    """``(table, sampled)``: the input, or its first rows when previewing."""
    cfg = ds.config or {}
    total = int(cfg.get("rows") or 0)
    if not limits.sample_input_rows and total > limits.max_input_rows:
        raise DataPrepError(
            "dataprep_input_too_large",
            "The dataset {name} has {rows} rows; a recipe can read at most {cap}.",
            status=413,
            name=ds.name[:80],
            rows=total,
            cap=limits.max_input_rows,
        )
    nrows = limits.sample_input_rows or None
    # Streamed: a preview reads only the head of the file, never the whole blob.
    try:
        fh = open_upload(cfg, workspace_id=ds.workspace_id, db=db)
    except DatasourceDriverError as exc:
        raise DataPrepError(
            "dataprep_input_unreadable",
            "The file of the dataset {name} could not be read.",
            status=409,
            name=ds.name[:80],
        ) from exc
    try:
        _check_header_width(fh, ds, limits)
        df = pd.read_csv(fh, nrows=nrows)
    except DataPrepError:
        fh.close()
        raise
    except Exception as exc:  # noqa: BLE001
        raise DataPrepError(
            "dataprep_input_unreadable",
            "The file of the dataset {name} could not be read.",
            status=409,
            name=ds.name[:80],
        ) from exc
    finally:
        fh.close()
    df.columns = [str(c) for c in df.columns]
    _check_width(df.shape[1], limits)
    for c in df.select_dtypes(include=["object", "string"]).columns:  # one huge cell would defeat every growth bound
        widest = df[c].str.len().max()
        if pd.notna(widest) and widest > expr_mod.MAX_CELL_CHARS:
            raise DataPrepError(
                "dataprep_text_too_long",
                "A text value is or would become longer than {cap} characters.",
                status=413,
                cap=expr_mod.MAX_CELL_CHARS,
            )
    return df, bool(nrows and total > nrows)


# ------------------------------------------------------------------ preview


_preview_lock = threading.Lock()
_preview_sem: tuple[int, threading.BoundedSemaphore] | None = None


def _preview_semaphore() -> threading.BoundedSemaphore:
    """Process-wide cap on previews running at once (they run inside the API process)."""
    global _preview_sem
    size = get_settings().dataprep_preview_concurrency
    with _preview_lock:
        if _preview_sem is None or _preview_sem[0] != size:
            _preview_sem = (size, threading.BoundedSemaphore(size))
        return _preview_sem[1]


def preview(db: Session, workspace_id: str, raw_recipe: Any, stop_after: str | None = None) -> dict:
    """Run the recipe on a sample of each input and describe every step.

    Inputs are streamed (head only) and the database connection is released
    before the tables are computed; at most ``dataprep_preview_concurrency``
    previews run at once, the others answer 429 ``dataprep_busy``.
    """
    recipe = _checked(raw_recipe)
    sources = resolve_inputs(db, workspace_id, recipe)
    limits = limits_for(preview=True)
    sem = _preview_semaphore()
    if not sem.acquire(blocking=False):
        raise ApiError(
            429,
            "dataprep_busy",
            "Other datasets are still being prepared; try again in a minute.",
            headers={"Retry-After": "5"},
        )
    try:
        sampled: dict[str, dict[str, Any]] = {}
        tables: dict[str, pd.DataFrame] = {}
        for alias, ds in sources.items():
            df, cut = read_input(db, ds, limits)
            tables[alias] = df
            sampled[alias] = {
                "name": ds.name,
                "total_rows": int((ds.config or {}).get("rows") or len(df)),
                "used_rows": len(df),
                "sampled": cut,
            }
        db.commit()  # no database connection stays checked out while pandas works
        res = engine.run(recipe, tables.__getitem__, limits, stop_after=stop_after)
    finally:
        sem.release()
    frame = res.frame
    return {
        "recipe": recipe,
        "steps": [s.as_dict() for s in res.steps],
        "warnings": res.warnings,
        "error": res.error,
        "inputs": sampled,
        "sampled": any(v["sampled"] for v in sampled.values()),
        "rows": None if frame is None else len(frame),
        "columns": [] if frame is None else engine.describe_columns(frame),
    }


def _checked(raw: Any) -> dict:
    try:
        return validate_recipe(raw)
    except DataPrepError as exc:
        raise to_api_error(exc) from exc


def validated(raw: Any) -> dict:
    return _checked(raw)


# ----------------------------------------------------------------- building


def fingerprint(sources: dict[str, DataSource]) -> list[dict[str, Any]]:
    out = []
    for alias, ds in sources.items():
        cfg = ds.config or {}
        out.append(
            {
                "alias": alias,
                "data_source_id": ds.id,
                "name": ds.name,
                "sha256": cfg.get("sha256"),
                "rows": cfg.get("rows"),
            }
        )
    return out


def _fail(session: Session, ds: DataSource, err: dict[str, Any]) -> None:
    cfg = dict(ds.config or {})
    cfg["status"] = "failed"
    cfg["error"] = {
        "code": err.get("code"),
        "message": err.get("message"),
        "params": err.get("params", {}),
        "step": err.get("step"),
    }
    cfg["finished_at"] = datetime.now(UTC).isoformat()
    ds.config = cfg
    session.commit()


def _plan_checks(session: Session, ds: DataSource, rows: int, columns: int, size: int) -> None:
    from pycaret_server.billing import plans
    from pycaret_server.billing.account_limits import check_dataset_shape

    from pycaret_server import demo

    check_dataset_shape(session, ds.workspace_id, rows=rows, columns=columns)
    demo.check_dataset_quota(session, ds.workspace_id, size)
    old_size = int((ds.config or {}).get("size_bytes") or 0)
    plans.check_storage_left(session, ds.workspace_id, max(0, size - old_size))
    _plan, limits = plans._workspace_limits(session, ds.workspace_id)
    if (
        limits is not None
        and limits.max_dataset_bytes is not None
        and size > limits.max_dataset_bytes
    ):
        raise plans.PlanLimitExceeded(
            limit="dataset_size", current=size, max_=limits.max_dataset_bytes, plan=_plan
        )


def compute_derived(
    session: Session, ds_id: str, *, _depth: int = 0, queue_deps: bool = True
) -> bool:
    """Run the stored recipe of a derived data source and replace its file.

    Returns True when the table was built. A recipe or limit problem is stored
    on the data source (``config.status = "failed"`` and ``config.error``), not
    raised, so the page can show it.
    """
    from pycaret_server.api.data_sources import (
        _staging_dir,
        _store_upload,
        invalidate_profile_cache,
    )
    from pycaret_server.datasources.csv_text import csv_summary

    ds = session.get(DataSource, ds_id)
    if ds is None or ds.kind != "derived":
        return False
    cfg = dict(ds.config or {})
    started = datetime.now(UTC)
    cfg.update(status="building", error=None, started_at=started.isoformat())
    ds.config = cfg
    session.commit()
    try:
        recipe = validate_recipe(cfg.get("recipe"))
        sources = resolve_inputs(session, ds.workspace_id, recipe)
        limits = limits_for(preview=False)

        def load(alias: str) -> pd.DataFrame:
            return read_input(session, sources[alias], limits)[0]

        res = engine.run(recipe, load, limits)
        if res.error is not None or res.frame is None:
            _fail(session, ds, res.error or {"code": "dataprep_step_failed", "message": "failed"})
            return False
        frame = res.frame
        if len(frame) == 0:
            raise DataPrepError(
                "dataprep_empty_result",
                "The recipe produced no rows. Check the filters and joins.",
            )
        if frame.shape[1] == 0:
            raise DataPrepError("dataprep_no_columns", "This step would remove every column.")
        names = [str(c) for c in frame.columns]
        if len(set(names)) != len(names):
            raise DataPrepError(
                "dataprep_duplicate_column",
                "The column name {column} would appear twice.",
                column=next(n for n in names if names.count(n) > 1)[:80],
            )
        frame.columns = names
        file_id = str(uuid.uuid4())
        with _staging_dir() as staging:
            target = staging / f"{file_id}.csv"
            frame.to_csv(target, index=False, encoding="utf-8")
            size = target.stat().st_size
            _plan_checks(session, ds, len(frame), frame.shape[1], size)
            columns, rows = csv_summary(target)
            sha = hashlib.sha256(target.read_bytes()).hexdigest()
            old_cfg = dict(ds.config or {})
            uri = _store_upload(upload_key(ds.workspace_id, file_id, ".csv"), target)
    except DataPrepError as exc:
        _fail(session, ds, _error_dict(exc))
        return False
    except NormalizeError as exc:
        _fail(session, ds, {"code": exc.code, "message": exc.message, "params": dict(exc.params)})
        return False
    except ApiError as exc:
        msg = (
            exc.detail
            if isinstance(exc.detail, str)
            else "This dataset is over a limit of this account."
        )
        _fail(session, ds, {"code": exc.code, "message": msg, "params": exc.params})
        return False
    except HTTPException as exc:  # demo quota: {"code": "demo_restricted", "message": ...}
        detail = exc.detail if isinstance(exc.detail, dict) else {}
        _fail(
            session,
            ds,
            {
                "code": detail.get("code") or "dataprep_step_failed",
                "message": detail.get("message") or "This dataset is over a limit.",
                "params": {},
            },
        )
        return False
    except Exception as exc:  # noqa: BLE001
        _log.exception("derived dataset %s failed", ds_id)
        _fail(
            session,
            ds,
            {
                "code": "dataprep_step_failed",
                "message": "This recipe could not run on this data.",
                "params": {"reason": type(exc).__name__},
            },
        )
        return False

    old_cfg.pop("error", None)
    new_cfg = {
        **old_cfg,
        "path": uri,
        "sha256": sha,
        "size_bytes": size,
        "rows": rows,
        "columns": columns,
        "status": "ready",
        "error": None,
        "recipe": recipe,
        "inputs": fingerprint(sources),
        "computed_at": datetime.now(UTC).isoformat(),
        "uploaded_at": datetime.now(UTC).isoformat(),
        "seconds": round((datetime.now(UTC) - started).total_seconds(), 2),
        "warnings": res.warnings[:50],
        "steps": [
            {"id": s.id, "op": s.op, "rows_in": s.rows_in, "rows_out": s.rows_out}
            for s in res.steps
        ],
    }
    old_uri = upload_uri(old_cfg)
    ds.config = new_cfg
    prior = session.scalar(select(func.max(Dataset.version)).where(Dataset.data_source_id == ds.id))
    session.add(
        Dataset(
            workspace_id=ds.workspace_id,
            data_source_id=ds.id,
            version=(prior or 0) + 1,
            name=ds.name,
            schema_json={"columns": columns, "recipe": True},
            row_count=rows,
            byte_count=size,
            snapshot_uri=uri,
            created_by=ds.created_by,
        )
    )
    _record_lineage(session, ds, sources)
    session.commit()
    if (
        old_uri
        and old_uri != uri
        and not upload_is_shared(
            session, old_uri, workspace_id=ds.workspace_id, exclude_data_source_ids=[ds.id]
        )
    ):
        delete_upload({"path": old_uri}, workspace_id=ds.workspace_id, db=session)
    invalidate_profile_cache(ds.id)
    if queue_deps and _depth < MAX_CHAIN_DEPTH:
        queue_dependents(session, ds.id, only_auto=True, _depth=_depth + 1)
    return True


def _error_dict(exc: DataPrepError) -> dict[str, Any]:
    return {
        "code": exc.code,
        "message": exc.message,
        "params": dict(exc.params),
        "step": exc.params.get("step"),
    }


def _record_lineage(session: Session, ds: DataSource, sources: dict[str, DataSource]) -> None:
    try:
        for edge in session.scalars(
            select(Lineage).where(
                Lineage.target_kind == "data_source",
                Lineage.target_id == ds.id,
                Lineage.relation == "derived_into",
            )
        ).all():
            session.delete(edge)
        for alias, src in sources.items():
            session.add(
                Lineage(
                    workspace_id=ds.workspace_id,
                    source_kind="data_source",
                    source_id=src.id,
                    target_kind="data_source",
                    target_id=ds.id,
                    relation="derived_into",
                    metadata_json={"alias": alias, "rows": (src.config or {}).get("rows")},
                )
            )
    except Exception:  # noqa: BLE001 - lineage never fails a build
        _log.warning("could not record lineage for %s", ds.id, exc_info=True)


# ------------------------------------------------------- dependents / cycle


def input_ids(ds: DataSource) -> list[str]:
    recipe = (ds.config or {}).get("recipe") or {}
    return [i.get("data_source_id") for i in recipe.get("inputs", []) if i.get("data_source_id")]


def dependents(db: Session, ds_id: str, workspace_id: str) -> list[DataSource]:
    """Derived data sources of the workspace that read ``ds_id`` directly."""
    rows = db.scalars(
        select(DataSource).where(
            DataSource.workspace_id == workspace_id, DataSource.kind == "derived"
        )
    ).all()
    return [r for r in rows if ds_id in input_ids(r)]


def upstream_ids(
    db: Session, ds_id: str, *, limit: int = 200, workspace_id: str | None = None
) -> set[str]:
    """Every data source ``ds_id`` is (transitively) built from.

    With ``workspace_id`` a source of another workspace is neither followed nor
    reported (the same-workspace rule stays true even if inputs are ever forged).
    """
    seen: set[str] = set()
    stack = [ds_id]
    while stack and len(seen) < limit:
        cur = db.get(DataSource, stack.pop())
        if cur is None or cur.kind != "derived":
            continue
        if workspace_id is not None and cur.workspace_id != workspace_id:
            continue
        for i in input_ids(cur):
            if i in seen:
                continue
            if workspace_id is not None:
                nxt = db.get(DataSource, i)
                if nxt is None or nxt.workspace_id != workspace_id:
                    continue
            seen.add(i)
            stack.append(i)
    return seen


def check_no_cycle(db: Session, ds_id: str, recipe: dict) -> None:
    for inp in recipe["inputs"]:
        i = inp["data_source_id"]
        if i == ds_id or ds_id in upstream_ids(db, i):
            raise DataPrepError(
                "dataprep_cycle",
                "A prepared dataset cannot be built from itself, directly or through another one.",
            )


def queue_dependents(db: Session, ds_id: str, *, only_auto: bool, _depth: int = 0) -> int:
    """Queue a rebuild of the derived datasets that read ``ds_id`` (called after it changed)."""
    ds = db.get(DataSource, ds_id)
    if ds is None:
        return 0
    n = 0
    for dep in dependents(db, ds_id, ds.workspace_id):
        cfg = dep.config or {}
        if only_auto and (not cfg.get("auto_recompute") or not derivation(db, dep)["stale"]):
            continue
        if cfg.get("status") == "building" and not is_stale_build(dep):
            continue
        if free_slots(db, ds.workspace_id) <= 0:
            _defer(db, dep)  # same per-workspace cap as a user's build; picked up by drain_deferred
            continue
        try:
            enqueue_build(db, dep)
            n += 1
        except ApiError:
            _log.info("dependent %s not queued", dep.id)
    return n


def _defer(db: Session, dep: DataSource) -> None:
    cfg = dict(dep.config or {})
    if not cfg.get("deferred"):
        cfg["deferred"] = True
        dep.config = cfg
        db.commit()


def drain_deferred(db: Session, workspace_id: str) -> int:
    """Queue the rebuilds that were held back by the workspace cap, as slots free up."""
    n = 0
    rows = db.scalars(
        select(DataSource).where(
            DataSource.workspace_id == workspace_id, DataSource.kind == "derived"
        )
    ).all()
    for dep in rows:
        cfg = dep.config or {}
        if not cfg.get("deferred"):
            continue
        if cfg.get("status") == "building" and not is_stale_build(dep):
            continue
        if free_slots(db, workspace_id) <= 0:
            break
        try:
            enqueue_build(db, dep)
            n += 1
        except ApiError:
            _log.info("deferred dependent %s not queued", dep.id)
    return n


# --------------------------------------------------------------- admission


def is_stale_build(ds: DataSource) -> bool:
    """A build that has run for much longer than its budget died with its worker."""
    cfg = ds.config or {}
    raw = cfg.get("started_at") or cfg.get("queued_at")
    if not raw:
        return True
    try:
        t = datetime.fromisoformat(raw)
    except ValueError:
        return True
    if t.tzinfo is None:
        t = t.replace(tzinfo=UTC)
    return datetime.now(UTC) - t > timedelta(
        seconds=get_settings().dataprep_timeout_seconds * 2 + 60
    )


def free_slots(db: Session, workspace_id: str) -> int:
    """How many more builds this workspace may queue or run right now."""
    cap = get_settings().dataprep_max_concurrent_per_workspace
    busy = [
        d
        for d in db.scalars(
            select(DataSource).where(
                DataSource.workspace_id == workspace_id, DataSource.kind == "derived"
            )
        ).all()
        if (d.config or {}).get("status") == "building" and not is_stale_build(d)
    ]
    return cap - len(busy)


def admit(db: Session, workspace_id: str) -> None:
    """Refuse a new build while the workspace already runs its share of them."""
    if free_slots(db, workspace_id) <= 0:
        raise ApiError(
            429,
            "dataprep_busy",
            "Other datasets are still being prepared; try again in a minute.",
            headers={"Retry-After": "30"},
        )


def require_not_building(ds: DataSource) -> None:
    if (ds.config or {}).get("status") == "building" and not is_stale_build(ds):
        raise ApiError(
            409,
            "dataprep_already_building",
            "This dataset is already being prepared.",
        )


def _over_cap(db: Session, ds: DataSource) -> bool:
    """True when ``ds`` (already marked building) is not among the oldest builds the cap allows."""
    cap = get_settings().dataprep_max_concurrent_per_workspace
    busy = [
        d
        for d in db.scalars(
            select(DataSource).where(
                DataSource.workspace_id == ds.workspace_id, DataSource.kind == "derived"
            )
        ).all()
        if d.id != ds.id
        and (d.config or {}).get("status") == "building"
        and not is_stale_build(d)
    ]
    busy.append(ds)  # this build was just marked building: it always counts
    busy.sort(key=lambda d: ((d.config or {}).get("queued_at") or "", d.id))
    return ds.id not in {d.id for d in busy[:cap]}


def enqueue_build(db: Session, ds: DataSource, *, enforce_cap: bool = False) -> Job:
    """Mark ``ds`` as building and queue its job.

    ``enforce_cap`` closes the check-then-act gap of ``admit``: after the row is
    committed as building, the workspace's builds are counted again, and when this
    one is beyond the cap (parallel requests all passed ``admit``) it is put back as
    it was and refused with 429 ``dataprep_busy``.
    """
    before = dict(ds.config or {})
    cfg = dict(before)
    require_not_building(ds)
    cfg.update(status="building", error=None, queued_at=datetime.now(UTC).isoformat())
    cfg.pop("started_at", None)
    cfg.pop("deferred", None)
    ds.config = cfg
    job = Job(
        kind=JOB_KIND,
        status="queued",
        payload={"data_source_id": ds.id},
        max_attempts=1,
        queue=get_settings().dataprep_queue,
    )
    db.add(job)
    db.commit()
    if enforce_cap and _over_cap(db, ds):
        ds.config = before
        db.delete(job)
        db.commit()
        raise ApiError(
            429,
            "dataprep_busy",
            "Other datasets are still being prepared; try again in a minute.",
            headers={"Retry-After": "30"},
        )
    submit(ds.id, job.id)
    return job


#: Environment the build child gets. Anything not listed is left out (no shell
#: secrets, cloud credentials, tokens of other tools). ``PYCARET_*`` settings are
#: kept except every secret-bearing one: the child never signs tokens, decrypts
#: stored credentials, sends mail or talks to a payment provider.
_CHILD_ENV_KEEP = (
    "PATH",
    "HOME",
    "LANG",
    "LC_",
    "TZ",
    "LD_LIBRARY_PATH",
    "PYTHON",
    "VIRTUAL_ENV",
    "SYSTEMROOT",
    "SYSTEMDRIVE",
    "WINDIR",
    "COMSPEC",
    "PATHEXT",
    "SSL_CERT_",
    "REQUESTS_CA_BUNDLE",
    "PYCARET_",
)
#: Names the child never receives (exact names, plus the markers below).
_CHILD_ENV_DROP = frozenset(
    {
        "PYCARET_JWT_SECRET",
        "PYCARET_SECRETS_KEY",
        "PYCARET_SMTP_PASSWORD",
        "PYCARET_GOOGLE_CLIENT_SECRET",
        "PYCARET_STRIPE_SECRET_KEY",
        "PYCARET_STRIPE_WEBHOOK_SECRET",
        "PYCARET_ONVO_SECRET_KEY",
        "PYCARET_ONVO_WEBHOOK_SECRET",
        "PYCARET_REDIS_URL",
    }
)
_CHILD_ENV_MARKERS = ("SECRET", "PASSWORD", "TOKEN", "API_KEY", "PRIVATE", "STRIPE", "ONVO")
#: Object-store credentials: sent only when the store is remote (the child must read
#: and write the derived file there); a local store needs none.
_STORAGE_KEYS = frozenset({"PYCARET_STORAGE_ACCESS_KEY", "PYCARET_STORAGE_SECRET_KEY"})


def _child_env(tmp: str, memory_mb: int) -> dict[str, str]:
    s = get_settings()
    remote = s.storage_backend != "local"
    env: dict[str, str] = {}
    for k, v in os.environ.items():
        if not k.startswith(_CHILD_ENV_KEEP) or k in _CHILD_ENV_DROP:
            continue
        if k in _STORAGE_KEYS:
            if remote:
                env[k] = v
            continue
        if any(m in k for m in _CHILD_ENV_MARKERS):
            continue
        env[k] = v
    env.update(
        # The prod start-up guard demands a real JWT secret and encryption key; the child
        # has neither, so it starts in dev mode. Plan caps travel as an explicit flag.
        PYCARET_ENVIRONMENT="dev",
        PYCARET_DATAPREP_CHILD_BILLING="1" if s.billing_enabled else "0",
        TMPDIR=tmp,
        TEMP=tmp,
        TMP=tmp,
        OMP_NUM_THREADS="1",
        OPENBLAS_NUM_THREADS="1",
        MKL_NUM_THREADS="1",
        # Applied by build_main at start-up (no preexec_fn: it can deadlock a threaded server).
        DATAPREP_CHILD_MEMORY_MB=str(memory_mb),
        DATAPREP_CHILD_FILE_MB=str(s.dataprep_process_file_mb),
        DATAPREP_CHILD_CPU_SECONDS=str(
            int(
                s.dataprep_timeout_seconds
                + s.dataprep_kill_grace_seconds
                + s.dataprep_process_cpu_slack_seconds
            )
        ),
    )
    return env


def _kill_group(proc: subprocess.Popen[bytes]) -> None:
    try:
        if os.name == "posix":
            if proc.poll() is None:  # a reaped child's group id may belong to someone else now
                os.killpg(proc.pid, signal.SIGKILL)
        elif proc.poll() is None:
            proc.kill()
    except (ProcessLookupError, PermissionError):
        pass
    except OSError:
        if proc.poll() is None:
            proc.kill()
    proc.wait()


def run_isolated(
    ds_id: str, timeout: float, argv: list[str] | None = None, memory_mb: int | None = None
) -> tuple[bool, str]:
    """Build in a child process killed at ``timeout`` seconds (hard wall-clock limit).

    Returns ``(ok, reason)``: ``ok`` is the child's clean exit, ``reason`` is
    ``ok``, ``timeout`` or ``exit <code>``. The child gets its own temp
    directory and an address-space limit (``memory_mb``, from the settings when
    ``None``; 0 turns it off). ``argv`` is for tests.
    """
    if memory_mb is None:
        memory_mb = get_settings().dataprep_process_memory_mb
    cmd = argv or [sys.executable, "-m", "pycaret_server.dataprep.build_main", ds_id]
    posix = os.name == "posix"
    tmp = tempfile.mkdtemp(prefix="dataprep-")
    env = _child_env(tmp, memory_mb)
    proc = subprocess.Popen(  # noqa: S603 - fixed argv, no shell
        cmd,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        env=env,
        start_new_session=posix,
    )
    try:
        try:
            code = proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            return False, "timeout"
        return (code == 0), ("ok" if code == 0 else f"exit {code}")
    finally:
        _kill_group(proc)
        shutil.rmtree(tmp, ignore_errors=True)


def execute(ds_id: str) -> bool:
    """Build ``ds_id``: in a killable child process (default) or in this process.

    The child's deadline is the cooperative time budget plus a short grace, so a
    recipe that is merely slow ends with the clear ``dataprep_timeout`` message and
    only a call that cannot be interrupted is killed. A killed or crashed child
    leaves the data source ``failed`` with a code. Dependents are queued here.
    """
    s = get_settings()
    session = get_session()
    try:
        built = _execute(session, ds_id, s)
        ds = session.get(DataSource, ds_id)
        if ds is not None:
            drain_deferred(session, ds.workspace_id)
        return built
    finally:
        session.close()


#: Exit reasons of a child that ran out of memory: it crashed at the address-space
#: ceiling (exit 1, ``MemoryError``) or the kernel killed it (SIGKILL).
_MEMORY_EXITS = frozenset({"exit 1", "exit -9", "exit 137"})


def _abnormal_exit_error(reason: str, s: Any) -> dict[str, Any]:
    """The stored error of a child that ended without writing one.

    A timeout is a timeout. A crash or kill of the kind a memory ceiling causes is
    reported as the memory cap (what the user can act on) instead of blaming the
    column types; any other abnormal end keeps the generic step error.
    """
    if reason == "timeout":
        return {
            "code": "dataprep_timeout",
            "message": "This recipe took too long to run. Filter or sample the data first, or split it in two.",
            "params": {"seconds": int(s.dataprep_timeout_seconds)},
        }
    if reason in _MEMORY_EXITS:
        cap = int(s.dataprep_process_memory_mb) or int(s.dataprep_max_memory_mb)
        return {
            "code": "dataprep_memory_over_cap",
            "message": "This table would use about {mb} MB of memory; the limit is {cap} MB.",
            "params": {"mb": cap, "cap": cap, "reason": reason},
        }
    return {
        "code": "dataprep_step_failed",
        "message": "This step could not run on this data. Check the column types.",
        "params": {"reason": reason},
    }


def _execute(session: Session, ds_id: str, s: Any) -> bool:
    if not s.dataprep_isolate:
        return compute_derived(session, ds_id)
    ok, reason = run_isolated(ds_id, s.dataprep_timeout_seconds + s.dataprep_kill_grace_seconds)
    session.expire_all()
    ds = session.get(DataSource, ds_id)
    if ds is None:
        return False
    status = (ds.config or {}).get("status")
    if not ok and status == "building":
        _log.warning("derived dataset %s build ended abnormally (%s)", ds_id, reason)
        _fail(session, ds, _abnormal_exit_error(reason, s))
        return False
    if status == "ready":
        queue_dependents(session, ds_id, only_auto=True, _depth=1)
        return True
    return False


def handle_job(job: Job, session: Session) -> None:
    """Worker handler for ``kind="dataprep_run"``."""
    ds_id = (job.payload or {}).get("data_source_id")
    if not ds_id:
        raise ValueError("dataprep job names no data source")
    session.commit()  # no transaction stays open while the child builds
    execute(ds_id)


def _run_inprocess(ds_id: str, job_id: str | None) -> None:
    session = get_session()
    try:
        job = session.get(Job, job_id) if job_id else None
        if job is not None:
            job.status = "running"
            job.started_at = datetime.now(UTC)
            job.attempts += 1
            session.commit()
        ok = True
        try:
            execute(ds_id)
        except Exception as exc:  # noqa: BLE001
            _log.exception("dataprep job for %s crashed", ds_id)
            ok = False
            session.rollback()
            ds = session.get(DataSource, ds_id)
            if ds is not None:
                _fail(
                    session,
                    ds,
                    {
                        "code": "dataprep_step_failed",
                        "message": "This recipe could not run on this data.",
                        "params": {"reason": type(exc).__name__},
                    },
                )
        if job is not None:
            job.status = "succeeded" if ok else "failed"
            job.finished_at = datetime.now(UTC)
            session.commit()
    finally:
        session.close()


def submit(ds_id: str, job_id: str | None) -> None:
    """Hand the build to the Redis queue, or to one background thread as the fallback."""
    global _executor
    settings = get_settings()
    if settings.runs_backend == "redis" and job_id:
        try:
            from pycaret_server.runs.queue_redis import enqueue_job

            enqueue_job(job_id, queue=settings.dataprep_queue, redis_url=settings.redis_url)
            return
        except Exception:  # noqa: BLE001
            _log.warning("redis backend selected but enqueue failed; building in-process")
    if _executor is None:
        _executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="pyc-dataprep")
    _executor.submit(_run_inprocess, ds_id, job_id)


# ----------------------------------------------------------------- reading


def derivation(db: Session, ds: DataSource) -> dict[str, Any]:
    """What a derived data source is built from, and whether it is out of date."""
    cfg = ds.config or {}
    if ds.kind != "derived":
        deps = dependents(db, ds.id, ds.workspace_id)
        return {
            "derived": False,
            "dependents": [{"id": d.id, "name": d.name} for d in deps],
            "upstream": [],
        }
    inputs = []
    stale = False
    for fp in cfg.get("inputs") or []:
        src = db.get(DataSource, fp.get("data_source_id"))
        if src is not None and src.workspace_id != ds.workspace_id:
            src = None  # same-workspace invariant: a foreign source is never named
        exists = src is not None
        changed = (
            exists
            and fp.get("sha256") is not None
            and (src.config or {}).get("sha256") != fp.get("sha256")
        )
        stale = stale or (not exists) or bool(changed)
        inputs.append(
            {
                "alias": fp.get("alias"),
                "data_source_id": fp.get("data_source_id"),
                "name": src.name if exists else fp.get("name"),
                "exists": exists,
                "kind": src.kind if exists else None,
                "rows": (src.config or {}).get("rows") if exists else fp.get("rows"),
                "changed": bool(changed),
            }
        )
    recipe_inputs = {i["data_source_id"] for i in (cfg.get("recipe") or {}).get("inputs", [])}
    if recipe_inputs != {i["data_source_id"] for i in inputs} and cfg.get("status") == "ready":
        stale = True  # the recipe was edited after the last build
    upstream = []
    for uid in sorted(upstream_ids(db, ds.id, workspace_id=ds.workspace_id)):
        u = db.get(DataSource, uid)
        upstream.append({"id": uid, "name": u.name if u else None, "kind": u.kind if u else None})
    return {
        "derived": True,
        "status": cfg.get("status", "ready"),
        "error": cfg.get("error"),
        "recipe": cfg.get("recipe"),
        "inputs": inputs,
        "stale": stale,
        "auto_recompute": bool(cfg.get("auto_recompute")),
        "computed_at": cfg.get("computed_at"),
        "warnings": cfg.get("warnings") or [],
        "steps": cfg.get("steps") or [],
        "rows": cfg.get("rows"),
        "dependents": [
            {"id": d.id, "name": d.name} for d in dependents(db, ds.id, ds.workspace_id)
        ],
        "upstream": upstream,
    }
