"""Scale datasets: create, materialize (stream a source to Parquet), size facts, jobs.

A materialization runs as a ``scale_materialize`` Job (Redis worker or the
in-process executor): it streams the source with :mod:`scale.extract`, writes
parts with :class:`~pycaret_server.scale.store.PartitionWriter`, records
progress on the row, and on success makes the dataset the source's active
large-data copy (``DataSource.config.scale_dataset_id``). Failures delete the
parts written so far and store a coded error on the row.
"""

from __future__ import annotations

import logging
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from pycaret_server.errors import ApiError
from pycaret_server.scale.errors import ScaleError, as_dict

_log = logging.getLogger("pycaret.scale")


def api_error_dict(exc: ApiError) -> dict[str, Any]:
    """``{"code", "message", "params"}`` of an ``ApiError`` (plan limits keep their detail)."""
    detail = exc.detail
    message = detail if isinstance(detail, str) else str((detail or {}).get("message") or exc.code)
    return {"code": exc.code, "message": message, "params": dict(exc.params or {})}

JOB_MATERIALIZE = "scale_materialize"
JOB_PREPARE = "scale_prepare"
ACTIVE = ("queued", "running")
#: Ready copies of one source kept (older ones are deleted when a new one is ready).
KEEP_READY = 2

_executor: ThreadPoolExecutor | None = None


def _settings() -> Any:
    from pycaret_server.config import get_settings

    return get_settings()


def _now() -> datetime:
    return datetime.now(UTC)


# ------------------------------------------------------------------ lookups


def get_dataset(db: Session, dataset_id: str, workspace_id: str | None = None) -> Any:
    from pycaret_server.db import ScaleDataset

    row = db.get(ScaleDataset, dataset_id)
    if row is None or (workspace_id is not None and row.workspace_id != workspace_id):
        raise ScaleError(
            "scale_dataset_not_found", "Large dataset not found.", status=404
        )
    return row


def active_dataset(db: Session, ds: Any) -> Any | None:
    """The ready partitioned copy a data source points at, if any."""
    from pycaret_server.db import ScaleDataset

    sid = (ds.config or {}).get("scale_dataset_id")
    if not sid:
        return None
    row = db.get(ScaleDataset, str(sid))
    if row is None or row.workspace_id != ds.workspace_id or row.status != "ready":
        return None
    return row


def partitioned(row: Any) -> Any:
    from pycaret_server.scale.store import PartitionedDataset

    if row.status != "ready":
        raise ScaleError(
            "scale_dataset_not_ready",
            "This large dataset is not ready yet.",
            status=409,
        )
    return PartitionedDataset.from_row(row)


def serialise(row: Any) -> dict[str, Any]:
    from pycaret_server.scale import memory

    row_bytes = float((row.schema_json or {}).get("row_bytes") or 0.0)
    mem = memory.describe(int(row.n_rows or 0), row_bytes or 64.0) if row.status == "ready" else None
    return {
        "id": row.id,
        "workspace_id": row.workspace_id,
        "data_source_id": row.data_source_id,
        "origin": row.origin,
        "status": row.status,
        "rows": int(row.n_rows or 0),
        "columns": int(row.n_columns or 0),
        "partitions": int(row.n_partitions or 0),
        "size_bytes": int(row.size_bytes or 0),
        "schema": list((row.schema_json or {}).get("columns") or []),
        "truncated": bool(row.truncated),
        "spec": row.spec_json or {},
        "progress": row.progress or {},
        "error": row.error,
        "memory": mem,
        "partition_sizes": [
            {"rows": int(p.get("rows") or 0), "bytes": int(p.get("bytes") or 0)}
            for p in (row.partitions_json or [])
        ][:500],
        "created_at": row.created_at,
        "started_at": row.started_at,
        "finished_at": row.finished_at,
    }


# ------------------------------------------------------------------ caps


def rows_cap(db: Session, workspace_id: str) -> int:
    """Rows one large dataset may hold here: the safety cap, or the evaluation cap."""
    from pycaret_server.billing import plans

    cap = int(_settings().scale_extract_max_rows)
    _plan, limits = plans._workspace_limits(db, workspace_id)  # noqa: SLF001
    if limits is not None and limits.max_scale_rows is not None:
        cap = min(cap, int(limits.max_scale_rows))
    return cap


def check_active_jobs(db: Session, workspace_id: str) -> None:
    from pycaret_server.db import ScaleDataset

    n = db.scalar(
        select(func.count())
        .select_from(ScaleDataset)
        .where(ScaleDataset.workspace_id == workspace_id, ScaleDataset.status.in_(ACTIVE))
    )
    cap = int(_settings().scale_max_active_jobs_per_workspace)
    if int(n or 0) >= cap:
        raise ScaleError(
            "scale_too_many_active_jobs",
            f"{cap} large-data jobs are already running in this workspace; wait for one to finish.",
            status=429,
            cap=cap,
        )


# ------------------------------------------------------------------ materialize


def start_materialize(
    db: Session, ds: Any, *, user_id: str | None, spec: dict[str, Any] | None, on_cap: str
) -> Any:
    """Queue a streamed extraction of ``ds`` to partitioned Parquet; returns the row."""
    from pycaret_server.db import Job, ScaleDataset

    if on_cap not in ("fail", "truncate"):
        raise ScaleError(
            "scale_on_cap_invalid", "on_cap must be fail or truncate."
        )
    if ds.kind in ("images", "parquet_dataset"):
        raise ScaleError(
            "scale_source_not_supported",
            "This kind of data source cannot be prepared for large data.",
            kind=ds.kind,
        )
    if ds.kind == "derived" and (ds.config or {}).get("status") != "ready":
        raise ScaleError(
            "scale_source_not_ready",
            "This prepared dataset is not ready yet.",
            status=409,
        )
    check_active_jobs(db, ds.workspace_id)
    if spec:
        from pycaret_server.scale.extract import parse_pushdown

        parse_pushdown(spec, None)  # shape only; columns are checked when it runs
    row = ScaleDataset(
        id=str(uuid.uuid4()),
        workspace_id=ds.workspace_id,
        data_source_id=ds.id,
        origin="extract",
        status="queued",
        spec_json={"pushdown": spec or {}, "on_cap": on_cap},
        progress={"rows": 0, "partitions": 0},
        created_by=user_id,
    )
    db.add(row)
    db.flush()
    job = Job(
        kind=JOB_MATERIALIZE,
        status="queued",
        queue="cpu-heavy",
        payload={"scale_dataset_id": row.id},
        max_attempts=1,
    )
    db.add(job)
    db.flush()
    row.job_id = job.id
    db.commit()
    submit(JOB_MATERIALIZE, row.id, job.id)
    return row


def run_materialize(dataset_id: str) -> str:
    """Execute one materialization end to end; never raises (the row records failures)."""
    from pycaret_server.api.connections import record_lineage, resolve_datasource_read
    from pycaret_server.datasources import get_driver
    from pycaret_server.db import DataSource, get_session
    from pycaret_server.scale.extract import iter_source_tables, parse_pushdown
    from pycaret_server.scale.store import PartitionWriter

    session = get_session()
    writer: PartitionWriter | None = None
    try:
        row = get_dataset(session, dataset_id)
        if row.status not in ACTIVE:
            return row.status
        ds = session.get(DataSource, row.data_source_id) if row.data_source_id else None
        if ds is None or ds.workspace_id != row.workspace_id:
            raise ScaleError(
                "scale_source_missing",
                "The data source of this large dataset no longer exists.",
                status=409,
            )
        row.status = "running"
        row.started_at = _now()
        session.commit()
        spec = row.spec_json or {}
        on_cap = str(spec.get("on_cap") or "fail")
        cap = rows_cap(session, row.workspace_id)
        driver = get_driver(ds.kind)
        config, secret = resolve_datasource_read(session, ds)
        known = _known_columns(driver, config, secret, ds)
        pushdown = parse_pushdown(spec.get("pushdown") or {}, known)
        writer = PartitionWriter(row.workspace_id, row.id, max_rows=cap, on_cap=on_cap)
        limit = cap + 1 if on_cap == "fail" else cap
        last = 0
        for table in iter_source_tables(
            ds.kind, driver, config, secret, pushdown=pushdown, max_rows=limit
        ):
            writer.write(table)
            if writer.full:
                break
            if writer.rows_written - last >= int(_settings().scale_partition_rows) // 2:
                last = writer.rows_written
                row.progress = {"rows": writer.rows_written, "partitions": len(writer.parts)}
                session.commit()
        result = writer.close()
        _check_storage(session, row.workspace_id, result.bytes)
        _finish_ready(session, row, result)
        _activate(session, ds, row)
        record_lineage(
            session,
            workspace_id=row.workspace_id,
            source_kind="data_source",
            source_id=ds.id,
            target_kind="scale_dataset",
            target_id=row.id,
            relation="partitioned_copy",
            metadata={"rows": result.rows, "partitions": len(result.parts)},
        )
        return "ready"
    except ScaleError as exc:
        return _fail(session, dataset_id, writer, as_dict(exc))
    except ApiError as exc:  # plan limits (storage), coded query rejections
        return _fail(session, dataset_id, writer, api_error_dict(exc))
    except Exception as exc:  # noqa: BLE001 - drivers raise anything; record it
        code = getattr(exc, "code", None)
        if isinstance(code, str) and code:  # QueryRejectedError and other coded errors
            return _fail(
                session,
                dataset_id,
                writer,
                {"code": code, "message": str(exc), "params": dict(getattr(exc, "params", {}) or {})},
            )
        _log.warning("materialization %s failed", dataset_id, exc_info=True)
        from pycaret_server.api.connections import safe_driver_error

        return _fail(
            session,
            dataset_id,
            writer,
            {
                "code": "scale_extract_failed",
                "message": safe_driver_error(exc, "read the data source"),
                "params": {"reason": type(exc).__name__},
            },
        )
    finally:
        session.close()


def _known_columns(driver: Any, config: dict, secret: str | None, ds: Any) -> list[str] | None:
    """Columns of the source (for push-down name checks); ``None`` when unknown."""
    try:
        desc = driver.introspect(config=config, secret_value=secret, sample_rows=1)
        return [str(c["name"]) for c in desc.columns]
    except Exception:  # noqa: BLE001 - the database re-checks names anyway
        _log.info("could not introspect %s before a push-down; names unchecked", ds.id)
        return None


def _check_storage(db: Session, workspace_id: str, size: int) -> None:
    from pycaret_server.billing.plans import check_storage_left

    check_storage_left(db, workspace_id, size)


def _finish_ready(db: Session, row: Any, result: Any) -> None:
    row.status = "ready"
    row.n_rows = result.rows
    row.n_columns = len(result.columns)
    row.n_partitions = len(result.parts)
    row.size_bytes = result.bytes
    row.schema_json = {"columns": result.columns, "row_bytes": result.row_bytes}
    row.partitions_json = [p.as_dict() for p in result.parts]
    row.truncated = bool(result.truncated)
    row.progress = {"rows": result.rows, "partitions": len(result.parts)}
    row.finished_at = _now()
    row.error = None
    db.commit()


def _activate(db: Session, ds: Any, row: Any) -> None:
    """Point the source at ``row`` and delete the files of older ready copies."""
    from pycaret_server.db import ScaleDataset

    cfg = dict(ds.config or {})
    cfg["scale_dataset_id"] = row.id
    ds.config = cfg
    db.commit()
    older = db.scalars(
        select(ScaleDataset)
        .where(
            ScaleDataset.data_source_id == ds.id,
            ScaleDataset.status == "ready",
            ScaleDataset.id != row.id,
        )
        .order_by(ScaleDataset.created_at.desc())
    ).all()
    for old in older[KEEP_READY - 1 :]:
        if _in_use(db, old.id):
            continue
        delete_files(old)
        old.status = "deleted"
        old.partitions_json = []
    db.commit()


def _in_use(db: Session, dataset_id: str) -> bool:
    """Is a partitioned batch still reading this dataset?"""
    from pycaret_server.db import BatchPrediction

    rows = db.scalars(
        select(BatchPrediction).where(
            BatchPrediction.input_format == "scale_dataset",
            BatchPrediction.status.in_(("queued", "running")),
        )
    ).all()
    return any(((b.options or {}).get("scale") or {}).get("dataset_id") == dataset_id for b in rows)


def delete_files(row: Any) -> int:
    from pycaret_server.scale.store import Part, delete_dataset_files, is_dataset_uri

    parts = [
        Part(str(p["uri"]), 0, 0)
        for p in (row.partitions_json or [])
        if is_dataset_uri(str(p.get("uri")), row.workspace_id, row.id)
    ]
    return delete_dataset_files(row.workspace_id, row.id, parts)


def purge_workspace(db: Session, workspace_id: str) -> int:
    """Delete the Parquet parts of every large dataset of a workspace (before it is removed).

    Rows go with the workspace (cascade); only the object-store files need this.
    Never raises: a part that cannot be deleted is left to the storage clean-up.
    """
    from pycaret_server.db import ScaleDataset

    n = 0
    for row in db.scalars(select(ScaleDataset).where(ScaleDataset.workspace_id == workspace_id)):
        try:
            n += delete_files(row)
        except Exception:  # noqa: BLE001
            _log.warning("could not delete the files of scale dataset %s", row.id, exc_info=True)
    return n


def purge_source(db: Session, data_source_id: str) -> int:
    """Delete the large datasets (rows and parts) that belong to a data source being removed."""
    from pycaret_server.db import ScaleDataset

    n = 0
    for row in db.scalars(select(ScaleDataset).where(ScaleDataset.data_source_id == data_source_id)):
        try:
            delete_files(row)
        except Exception:  # noqa: BLE001
            _log.warning("could not delete the files of scale dataset %s", row.id, exc_info=True)
        db.delete(row)
        n += 1
    return n


def _fail(session: Session, dataset_id: str, writer: Any, err: dict[str, Any]) -> str:
    try:
        session.rollback()
        if writer is not None:
            writer.abort()
        from pycaret_server.db import ScaleDataset

        row = session.get(ScaleDataset, dataset_id)
        if row is not None:
            row.status = "failed"
            row.error = err
            row.partitions_json = []
            row.finished_at = _now()
            session.commit()
    except Exception:  # noqa: BLE001
        _log.exception("could not record the failure of scale dataset %s", dataset_id)
    return "failed"


def create_output_dataset(
    db: Session, workspace_id: str, *, origin: str, result: Any, user_id: str | None,
    data_source_id: str | None = None, spec: dict[str, Any] | None = None,
) -> Any:
    """Register an already-written partitioned dataset (recipe / batch output) as ready."""
    from pycaret_server.db import ScaleDataset

    row = ScaleDataset(
        id=result.dataset_id,
        workspace_id=workspace_id,
        data_source_id=data_source_id,
        origin=origin,
        status="running",
        spec_json=spec or {},
        created_by=user_id,
        started_at=_now(),
    )
    db.add(row)
    db.flush()
    _finish_ready(db, row, result)
    return row


# ------------------------------------------------------------------ jobs


def _get_executor() -> ThreadPoolExecutor:
    global _executor  # noqa: PLW0603
    if _executor is None:
        _executor = ThreadPoolExecutor(
            max_workers=int(_settings().scale_local_parallelism), thread_name_prefix="pyc-scale"
        )
    return _executor


def _runner(kind: str):  # noqa: ANN202
    if kind == JOB_MATERIALIZE:
        return run_materialize
    if kind == JOB_PREPARE:
        from pycaret_server.scale.recipes import run_prepare

        return run_prepare
    if kind == "scale_batch_partition":
        from pycaret_server.scale.batch import run_task

        return run_task
    if kind == "scale_sample":
        from pycaret_server.scale.training import run_sample

        return run_sample  # its target is the Job row (the request is in the payload)
    raise ValueError(f"unknown scale job kind {kind!r}")


def _run_inprocess(kind: str, target_id: str, job_id: str | None) -> None:
    from pycaret_server.db import Job, get_session

    session = get_session()
    try:
        job = session.get(Job, job_id) if job_id else None
        if job is not None:
            job.status = "running"
            job.started_at = _now()
            job.attempts += 1
            session.commit()
        try:
            status = _runner(kind)(target_id)
        except Exception as exc:  # noqa: BLE001
            _log.exception("scale job %s %s crashed", kind, target_id)
            status = f"failed: {type(exc).__name__}"
        if job is not None:
            ok = status in ("ready", "succeeded", "skipped")
            job.status = "succeeded" if ok else "failed"
            job.error = None if ok else str(status)[:500]
            job.finished_at = _now()
            session.commit()
    finally:
        session.close()


def submit(kind: str, target_id: str, job_id: str | None, queue: str = "cpu-heavy") -> None:
    """Hand the job to the Redis queue, or run it on the local executor."""
    s = _settings()
    if s.runs_backend == "redis" and job_id:
        try:
            from pycaret_server.runs.queue_redis import enqueue_job

            enqueue_job(job_id, queue=queue, redis_url=s.redis_url)
            return
        except Exception:  # noqa: BLE001
            _log.warning("redis backend selected but enqueue failed; running in-process")
    _get_executor().submit(_run_inprocess, kind, target_id, job_id)


def handle_job(job: Any, session: Session) -> None:
    """Worker handler for the scale job kinds (payload names the row it may run)."""
    p = job.payload or {}
    if job.kind == "scale_batch_partition":
        target = p.get("scale_task_id")
    elif job.kind == "scale_sample":
        target = job.id
    else:
        target = p.get("scale_dataset_id")
    if not target:
        raise ValueError(f"{job.kind} payload has no target id")
    if job.kind in (JOB_MATERIALIZE, JOB_PREPARE):
        row = get_dataset(session, str(target))
        if row.job_id != job.id:
            raise ValueError("job payload does not match its scale dataset")
    status = _runner(job.kind)(str(target))
    if status not in ("ready", "succeeded", "skipped"):
        raise RuntimeError(f"{job.kind} {target} ended {status}")


def reset_for_tests() -> None:
    global _executor  # noqa: PLW0603
    if _executor is not None:
        _executor.shutdown(wait=True)
    _executor = None


def register_as_source(db: Session, row: Any, *, name: str, user_id: str) -> Any:
    """A ``parquet_dataset`` data source over a ready dataset (recipe / batch output)."""
    from pycaret_server.db import DataSource

    if row.status != "ready":
        raise ScaleError(
            "scale_dataset_not_ready", "This large dataset is not ready yet.", status=409
        )
    if row.data_source_id:
        existing = db.get(DataSource, row.data_source_id)
        if existing is not None and existing.kind == "parquet_dataset":
            return existing
        if existing is not None:
            raise ScaleError(
                "scale_dataset_already_registered",
                "This large dataset already belongs to a data source.",
                status=409,
            )
    clean = " ".join(str(name or "").split())[:120]
    if not clean:
        raise ScaleError("scale_name_required", "Give the data source a name.")
    taken = db.scalar(
        select(func.count())
        .select_from(DataSource)
        .where(DataSource.workspace_id == row.workspace_id, DataSource.name == clean)
    )
    if taken:
        raise ScaleError(
            "scale_name_taken", "A data source with this name already exists.", status=409
        )
    ds = DataSource(
        id=str(uuid.uuid4()),
        workspace_id=row.workspace_id,
        name=clean,
        kind="parquet_dataset",
        config={"scale_dataset_id": row.id},
        description=f"Large dataset ({row.origin})",
        created_by=user_id,
    )
    db.add(ds)
    db.flush()
    row.data_source_id = ds.id
    db.commit()
    return ds
