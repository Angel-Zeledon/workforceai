"""Distributed batch scoring: a large dataset scored partition by partition.

A partitioned batch is an ordinary ``BatchPrediction`` row
(``input_format="scale_dataset"``, ``options["scale"]`` with the plan) plus one
``ScaleTask`` per slice of the input (``scale_batch_partition_rows`` rows of
one part, written ``<part uri>#rows=<start>:<stop>``). Each task is run by

* a queue worker or a local thread (backend ``auto``),
* a compute agent of the workspace (backend ``agents``: the agent claims a
  task, downloads the slice and the model, and uploads the predictions as
  Parquet; it never uploads code or pickles), or
* a Ray / Dask cluster (backends ``ray`` / ``dask``: pure functions on bytes,
  see :mod:`scale.backends`).

Whoever computed the predictions, the server finishes each partition the
same way the single-file batch does: the deployment's decision rule
(``decision`` / ``rank`` — the rank is within the partition), the opt-out
suppression, and the output part written under the output dataset. A task
holds a lease while it runs; a lease that expires (worker died, agent went
offline) puts the task back in the queue, and ``resume`` re-queues failed
partitions without touching the finished ones. When every partition is done
the output becomes a ready ``ScaleDataset`` (and a Spark table, if asked),
monitoring runs on a capped sample, and a single downloadable file is
written when the output is small enough.
"""

from __future__ import annotations

import io
import logging
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from pycaret_server.scale.errors import ScaleError, as_dict

_log = logging.getLogger("pycaret.scale")

INPUT_FORMAT = "scale_dataset"
JOB_KIND = "scale_batch_partition"
BACKENDS = ("auto", "agents", "ray", "dask")
#: A merged single output file is written up to this many rows.
MERGED_OUTPUT_MAX_ROWS = 1_000_000
_ROW_MARK = "__mymlflow_row__"


def _settings() -> Any:
    from pycaret_server.config import get_settings

    return get_settings()


def _now() -> datetime:
    return datetime.now(UTC)


def _aware(t: datetime | None) -> datetime | None:
    if t is not None and t.tzinfo is None:
        return t.replace(tzinfo=UTC)
    return t


# ------------------------------------------------------------------ slices


def slice_uri(part_uri: str, start: int, stop: int) -> str:
    return f"{part_uri}#rows={int(start)}:{int(stop)}"


def parse_slice(uri: str) -> tuple[str, int | None, int | None]:
    base, sep, frag = uri.partition("#rows=")
    if not sep:
        return uri, None, None
    a, _, b = frag.partition(":")
    return base, int(a), int(b)


def read_slice(uri: str, workspace_id: str, dataset_id: str) -> Any:
    """The rows of one task as a pandas frame (only this dataset's own parts)."""
    import pyarrow.parquet as pq

    from pycaret_server.scale.store import is_dataset_uri, local_part_path

    base, start, stop = parse_slice(uri)
    if not is_dataset_uri(base, workspace_id, dataset_id):
        raise ScaleError(
            "scale_dataset_unreadable",
            "A part of this large dataset could not be read.",
            status=409,
        )
    table = pq.read_table(local_part_path(base))
    if start is not None and stop is not None:
        table = table.slice(start, max(0, stop - start))
    return table.to_pandas()


def slice_bytes(uri: str, workspace_id: str, dataset_id: str) -> bytes:
    """One task's input as Parquet bytes (for agents and remote backends)."""
    frame = read_slice(uri, workspace_id, dataset_id)
    return frame_to_parquet(frame)


def frame_to_parquet(frame: Any) -> bytes:
    import pyarrow as pa
    import pyarrow.parquet as pq

    from pycaret_server.scale.store import _as_table

    buf = io.BytesIO()
    table = frame if isinstance(frame, pa.Table) else _as_table(frame)
    pq.write_table(table, buf, compression="zstd")
    return buf.getvalue()


def parquet_to_frame(blob: bytes, *, max_rows: int | None = None) -> Any:
    """Parquet bytes from an agent / remote backend; data only, size-checked."""
    import pyarrow.parquet as pq

    try:
        pf = pq.ParquetFile(io.BytesIO(blob))
    except Exception as exc:  # noqa: BLE001
        raise ScaleError(
            "scale_task_output_invalid", "The uploaded predictions are not a Parquet file."
        ) from exc
    if max_rows is not None and pf.metadata.num_rows != max_rows:
        raise ScaleError(
            "scale_task_output_invalid",
            "The uploaded predictions do not have one row per input row.",
        )
    return pf.read().to_pandas()


# ------------------------------------------------------------------ predictions


def predictions(pipe: Any, frame: Any) -> Any:
    """``prediction`` + ``probability_<class>`` columns, as ``serving.predict_frame``.

    A pure function of a loaded pipeline and a frame, so agents and Ray / Dask
    workers compute exactly what the server would.
    """
    import pandas as pd

    from pycaret_server.serving import _jsonify, conform_input, predict_typed

    df = conform_input(pipe, frame)
    y = predict_typed(pipe, df)
    out = pd.DataFrame({"prediction": list(y)}, index=df.index)
    if hasattr(pipe, "predict_proba"):
        try:
            proba = pipe.predict_proba(df)
            classes = list(getattr(pipe, "classes_", range(proba.shape[1])))
            for j, c in enumerate(classes):
                out[f"probability_{_jsonify(c)}"] = proba[:, j]
        except Exception:  # noqa: BLE001 - probabilities are best effort, as online
            _log.warning("predict_proba failed on a partition; probabilities omitted")
    return out


def predict_bytes(model_blob: bytes, input_blob: bytes) -> bytes:
    """Remote-worker entry point: pickled model + Parquet rows -> Parquet predictions."""
    try:
        import cloudpickle
    except ImportError:  # noqa: BLE001
        import pickle as cloudpickle  # type: ignore[no-redef]
    # The server checked the bytes against their signature before sending them
    # (``integrity.read_verified`` in ``run_batch`` / ``agent_tasks.model_blob``);
    # remote workers do not hold the server secret.
    pipe = cloudpickle.loads(model_blob)
    frame = parquet_to_frame(input_blob)
    return frame_to_parquet(predictions(pipe, frame).reset_index(drop=True))


# ------------------------------------------------------------------ start


def _expected(db: Session, d: Any) -> tuple[list[str] | None, list[str], str]:
    from pycaret_server.batch_predictions import BatchError, _artifact_uri, _expected_columns

    try:
        uri = _artifact_uri(db, d)
    except BatchError as exc:
        raise ScaleError(
            "batch_model_not_found", "The deployment has no model to score with.", status=409
        ) from exc
    cols, warnings = _expected_columns(db, d, uri)
    return cols, warnings, uri


def rows_cap(db: Session, workspace_id: str) -> int:
    from pycaret_server.billing import plans

    cap = int(_settings().scale_batch_max_rows)
    _plan, limits = plans._workspace_limits(db, workspace_id)  # noqa: SLF001
    if limits is not None and limits.max_scale_batch_rows is not None:
        cap = min(cap, int(limits.max_scale_batch_rows))
    return cap


def _check_target(db: Session, d: Any, target: dict[str, Any] | None) -> dict[str, Any]:
    t = dict(target or {"kind": "dataset"})
    kind = t.get("kind") or "dataset"
    if kind == "dataset":
        return {"kind": "dataset"}
    if kind != "spark":
        raise ScaleError(
            "scale_batch_target_invalid", "The output target must be dataset or spark."
        )
    from pycaret_server.db import DataSource
    from pycaret_server.scale.spark import table_ref

    ds = db.get(DataSource, str(t.get("data_source_id") or ""))
    if ds is None or ds.workspace_id != d.workspace_id or ds.kind != "spark":
        raise ScaleError(
            "scale_batch_target_invalid", "The output target must be dataset or spark."
        )
    table_ref(t.get("table"), "target table")
    mode = t.get("mode") or "append"
    if mode not in ("append", "overwrite"):
        raise ScaleError("spark_write_mode_invalid", "The write mode must be append or overwrite.")
    return {"kind": "spark", "data_source_id": ds.id, "table": str(t["table"]), "mode": mode}


def start(
    db: Session,
    d: Any,
    row: Any,
    *,
    user_id: str | None,
    backend: str = "auto",
    ignore_extra_columns: bool = True,
    id_column: str | None = None,
    target: dict[str, Any] | None = None,
    partition_rows: int | None = None,
    control_pct: int = 0,
) -> Any:
    """Create the batch row and its partition tasks, then hand them to ``backend``."""
    from pycaret_server.db import BatchPrediction, ScaleTask
    from pycaret_server.scale import service
    from pycaret_server.scale.store import PartitionedDataset

    if backend not in BACKENDS:
        raise ScaleError(
            "scale_backend_unknown", f"Unknown execution backend {backend!r}.", backend=backend[:20]
        )
    if row.workspace_id != d.workspace_id:
        raise ScaleError("scale_dataset_not_found", "Large dataset not found.", status=404)
    pds = service.partitioned(row)
    from pycaret_server.texts.deployment import text_features_of

    if text_features_of(db, d) is not None:
        raise ScaleError(
            "text_batch_unsupported",
            "This deployment classifies raw text; send texts to its predict route.",
        )
    cap = rows_cap(db, d.workspace_id)
    if pds.rows > cap:
        raise ScaleError(
            "scale_batch_too_many_rows",
            f"This dataset has {pds.rows:,} rows; a partitioned batch here scores at most {cap:,}.",
            status=413,
            rows=pds.rows,
            max_rows=cap,
        )
    _check_backend(backend)
    _check_active(db, d.workspace_id)
    expected, warnings, _uri = _expected(db, d)
    have = pds.column_names
    if expected is not None:
        missing = [c for c in expected if c not in have]
        extra = [c for c in have if c not in expected]
        if missing or (extra and not ignore_extra_columns):
            raise ScaleError(
                "scale_batch_columns_mismatch",
                "The dataset does not match the model's input columns.",
                missing=", ".join(missing[:20]),
                extra=", ".join(extra[:20]) if not ignore_extra_columns else "",
            )
    if id_column and id_column not in have:
        raise ScaleError(
            "scale_column_not_found",
            f"The column {id_column!r} (id) is not in this dataset.",
            column=id_column,
            what="id",
        )
    tgt = _check_target(db, d, target)
    step = int(partition_rows or _settings().scale_batch_partition_rows)
    step = max(1_000, min(step, 5_000_000))
    b = BatchPrediction(
        id=str(uuid.uuid4()),
        workspace_id=d.workspace_id,
        deployment_id=d.id,
        status="queued",
        input_format=INPUT_FORMAT,
        input_filename=f"dataset-{row.id[:8]}",
        input_uri=f"scale-dataset:{row.id}",
        input_bytes=None,
        n_rows=None,
        options={
            "ignore_extra_columns": bool(ignore_extra_columns),
            "id_column": id_column,
            **({"control_pct": int(control_pct)} if control_pct else {}),
            "scale": {
                "dataset_id": row.id,
                "output_dataset_id": str(uuid.uuid4()),
                "backend": backend,
                "target": tgt,
                "partition_rows": step,
                "expected_columns": expected,
                "rows": pds.rows,
            },
        },
        warnings=[
            *warnings,
            "rank is computed within each partition of a partitioned batch",
        ],
        created_by=user_id,
    )
    db.add(b)
    db.flush()
    index = 0
    for part in pds.parts:
        for a in range(0, max(1, part.rows), step):
            stop = min(part.rows, a + step)
            if stop <= a:
                continue
            db.add(
                ScaleTask(
                    workspace_id=b.workspace_id,
                    batch_prediction_id=b.id,
                    index=index,
                    status="queued",
                    rows=stop - a,
                    input_uri=slice_uri(part.uri, a, stop),
                )
            )
            index += 1
    if index == 0:
        raise ScaleError("scale_dataset_empty", "This large dataset has no rows.")
    b.status = "running"
    b.started_at = _now()
    db.commit()
    dispatch(b.id)
    return b


def _check_backend(backend: str) -> None:
    from pycaret_server.scale.backends import get_backend

    if backend in ("ray", "dask"):
        get_backend(backend).check()


def _check_active(db: Session, workspace_id: str) -> None:
    from pycaret_server.db import BatchPrediction

    n = db.scalar(
        select(func.count())
        .select_from(BatchPrediction)
        .where(
            BatchPrediction.workspace_id == workspace_id,
            BatchPrediction.input_format == INPUT_FORMAT,
            BatchPrediction.status.in_(("queued", "running")),
        )
    )
    cap = int(_settings().scale_max_active_jobs_per_workspace)
    if int(n or 0) >= cap:
        raise ScaleError(
            "scale_too_many_active_jobs",
            f"{cap} large-data jobs are already running in this workspace; wait for one to finish.",
            status=429,
            cap=cap,
        )


# ------------------------------------------------------------------ dispatch


def dispatch(batch_id: str) -> int:
    """Hand the queued partitions of a batch to its backend; returns how many."""
    from pycaret_server.db import BatchPrediction, Job, ScaleTask, get_session
    from pycaret_server.scale import service

    session = get_session()
    try:
        b = session.get(BatchPrediction, batch_id)
        if b is None or b.status != "running":
            return 0
        backend = ((b.options or {}).get("scale") or {}).get("backend") or "auto"
        tasks = session.scalars(
            select(ScaleTask)
            .where(ScaleTask.batch_prediction_id == batch_id, ScaleTask.status == "queued")
            .order_by(ScaleTask.index)
        ).all()
        if backend == "agents":
            return len(tasks)  # agents pull with /agent/scale/claim
        if backend in ("ray", "dask"):
            ids = [t.id for t in tasks]
            service._get_executor().submit(_run_remote, backend, batch_id, ids)  # noqa: SLF001
            return len(ids)
        redis = _settings().runs_backend == "redis"
        pairs: list[tuple[str, str | None]] = []
        for t in tasks:
            job_id = None
            if redis:
                job = Job(
                    kind=JOB_KIND,
                    status="queued",
                    queue="default",
                    payload={"scale_task_id": t.id},
                    max_attempts=1,
                )
                session.add(job)
                session.flush()
                job_id = job.id
            pairs.append((t.id, job_id))
        session.commit()
        for task_id, job_id in pairs:
            service.submit(JOB_KIND, task_id, job_id, queue="default")
        return len(pairs)
    finally:
        session.close()


# ------------------------------------------------------------------ leases


def claim(session: Session, task: Any, runner: str, agent_id: str | None = None) -> bool:
    """Take ``task`` (queued, or running with an expired lease); ``False`` if someone else did."""
    from pycaret_server.db import ScaleTask

    now = _now()
    lease = now + timedelta(seconds=int(_settings().scale_task_lease_seconds))
    res = session.execute(
        update(ScaleTask)
        .where(
            ScaleTask.id == task.id,
            ScaleTask.attempts == task.attempts,
            ScaleTask.status.in_(("queued", "running")),
        )
        .values(
            status="running",
            attempts=task.attempts + 1,
            runner=runner[:128],
            agent_id=agent_id,
            lease_until=lease,
            started_at=now,
            error=None,
        )
        .execution_options(synchronize_session=False)
    )
    session.commit()
    return bool(res.rowcount)


def renew(session: Session, task: Any) -> None:
    task.lease_until = _now() + timedelta(seconds=int(_settings().scale_task_lease_seconds))
    session.commit()


def requeue_expired(session: Session, batch_id: str | None = None) -> int:
    """Put running tasks whose lease expired back in the queue (or fail them)."""
    from pycaret_server.db import ScaleTask

    q = select(ScaleTask).where(ScaleTask.status == "running")
    if batch_id:
        q = q.where(ScaleTask.batch_prediction_id == batch_id)
    now = _now()
    max_attempts = int(_settings().scale_task_max_attempts)
    n = 0
    for t in session.scalars(q).all():
        lease = _aware(t.lease_until)
        if lease is None or lease > now:
            continue
        if t.attempts >= max_attempts:
            t.status = "failed"
            t.error = {
                "code": "scale_task_lease_expired",
                "message": "The partition stopped reporting progress too many times.",
                "params": {"attempts": t.attempts},
            }
        else:
            t.status = "queued"
        t.lease_until = None
        n += 1
    session.commit()
    return n


def resume(db: Session, b: Any) -> int:
    """Re-queue failed / stalled partitions of a batch; finished ones are kept."""
    from pycaret_server.db import ScaleTask

    if b.input_format != INPUT_FORMAT:
        raise ScaleError(
            "scale_batch_not_partitioned", "This batch prediction is not a partitioned one."
        )
    if b.status == "succeeded":
        raise ScaleError(
            "scale_batch_already_done", "This batch prediction has already finished.", status=409
        )
    requeue_expired(db, b.id)
    tasks = db.scalars(
        select(ScaleTask).where(
            ScaleTask.batch_prediction_id == b.id, ScaleTask.status == "failed"
        )
    ).all()
    for t in tasks:
        t.status = "queued"
        t.attempts = 0
        t.error = None
    b.status = "running"
    b.error = None
    b.error_details = None
    b.finished_at = None
    db.commit()
    dispatch(b.id)
    return len(tasks)


# ------------------------------------------------------------------ run a task


def _context(session: Session, task: Any) -> tuple[Any, Any, dict[str, Any]]:
    from pycaret_server.db import BatchPrediction, Deployment

    b = session.get(BatchPrediction, task.batch_prediction_id)
    if b is None or b.input_format != INPUT_FORMAT or b.workspace_id != task.workspace_id:
        raise ScaleError("scale_task_not_found", "Partition not found.", status=404)
    d = session.get(Deployment, b.deployment_id)
    if d is None or d.workspace_id != b.workspace_id:
        raise ScaleError("deployment_not_found", "The deployment no longer exists.", status=409)
    return b, d, dict((b.options or {}).get("scale") or {})


def run_task(task_id: str) -> str:
    """Score one partition on this process (local thread or queue worker)."""
    from pycaret_server.db import ScaleTask, get_session
    from pycaret_server.serving import get_registry

    session = get_session()
    try:
        task = session.get(ScaleTask, task_id)
        if task is None or task.status not in ("queued", "running"):
            return "skipped"
        if task.status == "running":
            lease = _aware(task.lease_until)
            if lease is not None and lease > _now():
                return "skipped"  # someone holds it
        if not claim(session, task, runner="local"):
            return "skipped"
        session.refresh(task)
        try:
            b, d, sc = _context(session, task)
            frame = read_slice(task.input_uri, task.workspace_id, sc["dataset_id"])
            _uri = _expected(session, d)[2]
            model_input = _model_input(frame, sc.get("expected_columns"))
            pipe = get_registry().get(d.endpoint_slug, _uri)
            preds = predictions(pipe, model_input)
            finish(session, task, frame, preds)
            return "succeeded"
        except Exception as exc:  # noqa: BLE001 - recorded on the task
            fail(session, task, exc)
            return "failed"
    finally:
        session.close()


def _model_input(frame: Any, expected: list[str] | None) -> Any:
    if not expected:
        return frame
    return frame[[c for c in expected if c in frame.columns]]


def fail(session: Session, task: Any, exc: BaseException) -> None:
    session.rollback()
    if isinstance(exc, ScaleError):
        err = as_dict(exc)
    else:
        from pycaret_server.errors import coded_params

        try:
            code, params = coded_params(exc)
        except Exception:  # noqa: BLE001
            code, params = None, {}
        err = {
            "code": code or "scale_task_failed",
            "message": f"{type(exc).__name__}: {str(exc)[:300]}",
            "params": params or {},
        }
    _log.warning("partition %s failed: %s", task.id, err["message"])
    task.status = "failed"
    task.error = err
    task.lease_until = None
    task.finished_at = _now()
    session.commit()
    _maybe_finalize(session, task.batch_prediction_id)


def finish(session: Session, task: Any, frame: Any, preds: Any) -> None:
    """Rule, opt-out and output part for one scored partition (server side)."""
    import pandas as pd

    from pycaret_server.api.decision import apply_rule_frame
    from pycaret_server.compliance import suppression
    from pycaret_server.scale.store import dataset_key
    from pycaret_server.storage import get_object_store

    b, d, sc = _context(session, task)
    if len(preds) != len(frame):
        raise ScaleError(
            "scale_task_output_invalid",
            "The uploaded predictions do not have one row per input row.",
        )
    preds = preds.reset_index(drop=True)
    frame = frame.reset_index(drop=True)
    rule_cols = apply_rule_frame(d, preds)
    control_pct = int((b.options or {}).get("control_pct") or 0)
    if control_pct:
        # Customers held out on purpose (same rule as a file batch): with an id column the
        # choice is stable per customer, without one it is a draw seeded by batch and partition.
        from pycaret_server import action_monitor

        id_col = (b.options or {}).get("id_column")
        ids = action_monitor.id_series(frame, [id_col]) if id_col and id_col in frame.columns else None
        eligible = (
            preds[rule_cols["decision"]] == "yes"
            if rule_cols
            else pd.Series(True, index=preds.index)
        )
        control = action_monitor.control_mask(
            action_monitor.control_scope(session, d),
            ids,
            eligible,
            control_pct,
            f"{b.id}:{task.index}",
        )
        preds["control"] = control.astype(int)
    out = frame.copy()
    renamed: dict[str, str] = {}
    for col in preds.columns:
        name = str(col)
        while name in out.columns:
            name = f"{name}_predicted"
        out[name] = preds[col].to_numpy()
        renamed[str(col)] = name
    try:
        kept, n_opt_out = suppression.filter_frame(
            session, b.workspace_id, out.assign(**{_ROW_MARK: range(len(out))}), source="batch"
        )
    except suppression.NoIdentityColumn as exc:
        raise ScaleError(
            "opt_out_no_identity_column",
            str(exc),
            source="batch",
            columns=", ".join(c for c in exc.available if c != _ROW_MARK),
        ) from exc
    kept = kept.drop(columns=[_ROW_MARK])
    key = dataset_key(b.workspace_id, sc["output_dataset_id"], f"part-{task.index:05d}.parquet")
    blob = frame_to_parquet(kept.reset_index(drop=True))
    uri = get_object_store().put_bytes(key, blob)
    task.status = "succeeded"
    task.output_uri = uri
    task.output_rows = int(len(kept))
    task.lease_until = None
    task.finished_at = _now()
    if not sc.get("pred_columns"):
        sc["pred_columns"] = renamed
        b.options = {**(b.options or {}), "scale": sc}
    d.inference_count = int(d.inference_count or 0) + int(len(frame))
    d.last_inference_at = _now()
    session.commit()
    _maybe_finalize(session, task.batch_prediction_id)


# ------------------------------------------------------------------ remote backends


def _run_remote(backend: str, batch_id: str, task_ids: list[str]) -> None:
    """Score tasks on a Ray / Dask cluster: bytes in, bytes out, finished here."""
    from pycaret_server.db import ScaleTask, get_session
    from pycaret_server.scale.backends import get_backend
    from pycaret_server.storage import get_object_store

    session = get_session()
    try:
        runner = get_backend(backend)
        claimed = []
        model_blob: bytes | None = None
        for tid in task_ids:
            t = session.get(ScaleTask, tid)
            if t is None or not claim(session, t, runner=backend):
                continue
            session.refresh(t)
            claimed.append(t)
        if not claimed:
            return
        try:
            _b, d, sc = _context(session, claimed[0])
            from pycaret_server.artifact_integrity import integrity

            model_blob = integrity.read_verified(_expected(session, d)[2], get_object_store())
        except Exception as exc:  # noqa: BLE001
            for t in claimed:
                fail(session, t, exc)
            return
        inputs = []
        for t in claimed:
            inputs.append(slice_bytes(t.input_uri, t.workspace_id, sc["dataset_id"]))
        results = runner.map_predict(model_blob, inputs)
        for t, res in zip(claimed, results, strict=True):
            try:
                if isinstance(res, BaseException):
                    raise res
                frame = read_slice(t.input_uri, t.workspace_id, sc["dataset_id"])
                finish(session, t, frame, parquet_to_frame(res, max_rows=len(frame)))
            except Exception as exc:  # noqa: BLE001
                fail(session, t, exc)
    finally:
        session.close()


# ------------------------------------------------------------------ finalize


def progress(session: Session, batch_id: str) -> dict[str, Any]:
    from pycaret_server.db import ScaleTask

    rows = session.execute(
        select(ScaleTask.status, func.count(), func.coalesce(func.sum(ScaleTask.rows), 0))
        .where(ScaleTask.batch_prediction_id == batch_id)
        .group_by(ScaleTask.status)
    ).all()
    by = {str(s): (int(n), int(r)) for s, n, r in rows}
    total = sum(n for n, _ in by.values())
    total_rows = sum(r for _, r in by.values())
    done, done_rows = by.get("succeeded", (0, 0))
    return {
        "partitions": total,
        "succeeded": done,
        "running": by.get("running", (0, 0))[0],
        "queued": by.get("queued", (0, 0))[0],
        "failed": by.get("failed", (0, 0))[0],
        "rows": total_rows,
        "rows_scored": done_rows,
        "pct": round(100.0 * done / total, 1) if total else 0.0,
    }


def _maybe_finalize(session: Session, batch_id: str) -> None:
    from pycaret_server.db import BatchPrediction

    p = progress(session, batch_id)
    if p["queued"] or p["running"]:
        return
    if p["failed"]:
        res = session.execute(
            update(BatchPrediction)
            .where(BatchPrediction.id == batch_id, BatchPrediction.status == "running")
            .values(
                status="failed",
                error=f"{p['failed']} of {p['partitions']} partitions failed; resume to retry them",
                error_details={
                    "code": "scale_batch_partitions_failed",
                    "params": {"failed": p["failed"], "partitions": p["partitions"]},
                },
                finished_at=_now(),
            )
            .execution_options(synchronize_session=False)
        )
        session.commit()
        if res.rowcount:
            _log.info("partitioned batch %s failed (%s partitions)", batch_id, p["failed"])
        return
    # Exactly one finisher: running -> finalizing.
    res = session.execute(
        update(BatchPrediction)
        .where(BatchPrediction.id == batch_id, BatchPrediction.status == "running")
        .values(status="finalizing")
        .execution_options(synchronize_session=False)
    )
    session.commit()
    if not res.rowcount:
        return
    try:
        finalize(session, batch_id)
    except Exception as exc:  # noqa: BLE001
        _log.exception("finalizing partitioned batch %s failed", batch_id)
        session.rollback()
        b = session.get(BatchPrediction, batch_id)
        if b is not None:
            b.status = "failed"
            b.error = f"finalizing failed: {type(exc).__name__}: {str(exc)[:300]}"
            b.finished_at = _now()
            session.commit()


def finalize(session: Session, batch_id: str) -> None:
    """Output dataset, optional Spark table, merged file, monitoring sample."""
    import pyarrow.parquet as pq

    from pycaret_server.db import BatchPrediction, ScaleTask
    from pycaret_server.scale import service
    from pycaret_server.scale.store import Part, PartitionedDataset, local_part_path
    from pycaret_server.storage import get_object_store

    b = session.get(BatchPrediction, batch_id)
    sc = dict((b.options or {}).get("scale") or {})
    tasks = session.scalars(
        select(ScaleTask)
        .where(ScaleTask.batch_prediction_id == batch_id)
        .order_by(ScaleTask.index)
    ).all()
    parts = [
        Part(str(t.output_uri), int(t.output_rows or 0), _size(t.output_uri)) for t in tasks
    ]
    schema = pq.read_schema(local_part_path(parts[0].uri))
    from pycaret_server.scale.memory import arrow_row_bytes

    out_ds = PartitionedDataset(
        workspace_id=b.workspace_id,
        dataset_id=sc["output_dataset_id"],
        parts=parts,
        columns=[{"name": f.name, "type": str(f.type)} for f in schema],
        row_bytes=arrow_row_bytes(schema, {}),
        truncated=False,
    )
    service.create_output_dataset(
        session,
        b.workspace_id,
        origin="batch_output",
        result=out_ds,
        user_id=b.created_by,
        spec={"batch_prediction_id": b.id},
    )
    target = sc.get("target") or {"kind": "dataset"}
    if target.get("kind") == "spark":
        sc["spark_rows_written"] = _write_spark(session, b, out_ds, target)
    total = out_ds.rows
    if total <= MERGED_OUTPUT_MAX_ROWS:
        import pyarrow as pa

        tables = [pq.read_table(local_part_path(p.uri)) for p in parts]
        merged = pa.concat_tables(tables) if len(tables) > 1 else tables[0]
        buf = io.BytesIO()
        pq.write_table(merged, buf, compression="zstd")
        b.output_uri = get_object_store().put_bytes(
            f"batch-predictions/{b.id}/output.parquet", buf.getvalue()
        )
        b.output_filename = f"{b.input_filename or 'dataset'}_predictions.parquet"
    b.n_rows = int(sc.get("rows") or total)
    sc["output_rows"] = total
    b.options = {**(b.options or {}), "scale": sc}
    b.status = "succeeded"
    b.finished_at = _now()
    session.commit()
    _monitor(session, b, out_ds, sc)


def _size(uri: str | None) -> int:
    from pycaret_server.storage import get_object_store

    try:
        return int(get_object_store().size(str(uri)))
    except Exception:  # noqa: BLE001
        return 0


def _write_spark(session: Session, b: Any, out_ds: Any, target: dict[str, Any]) -> int:
    from pycaret_server.api.connections import resolve_datasource_read
    from pycaret_server.db import DataSource
    from pycaret_server.scale.spark import write_table
    from pycaret_server.scale.store import iter_frames

    ds = session.get(DataSource, target["data_source_id"])
    if ds is None or ds.workspace_id != b.workspace_id:
        raise ScaleError("scale_batch_target_invalid", "The output target must be dataset or spark.")
    config, secret = resolve_datasource_read(session, ds)
    written = 0
    mode = target.get("mode") or "append"
    for frame in iter_frames(out_ds):
        written += write_table(config, secret, target["table"], frame, mode=mode)
        mode = "append"
    return written


def _monitor(session: Session, b: Any, out_ds: Any, sc: dict[str, Any]) -> None:
    """Monitoring (run log, drift, scored ids) on a capped sample of the output."""
    import pandas as pd

    from pycaret_server.batch_predictions import _monitor_batch
    from pycaret_server.scale.store import iter_frames

    try:
        cap = int(_settings().scale_monitor_sample_rows)
        expected = sc.get("expected_columns")
        renamed = sc.get("pred_columns") or {}
        frames, n = [], 0
        for f in iter_frames(out_ds):
            frames.append(f.head(cap - n))
            n += len(frames[-1])
            if n >= cap:
                break
        if not frames:
            return
        sample = pd.concat(frames, ignore_index=True)
        pred_cols = [c for c in renamed.values() if c in sample.columns]
        scored = sample[pred_cols].rename(columns={v: k for k, v in renamed.items()})
        id_col = (b.options or {}).get("id_column")
        id_cols = [id_col] if id_col and id_col in sample.columns else []
        for c in id_cols:
            scored[c] = sample[c].to_numpy()
        model_input = _model_input(sample, expected)
        rule_cols = None
        if "decision" in scored.columns:
            rule_cols = {"decision": "decision", "rank": "rank"}
            if "score" in scored.columns:
                rule_cols["score"] = "score"
        _monitor_batch(
            session,
            b,
            {
                "model_input": model_input,
                "scored": scored,
                "rule_cols": rule_cols,
                "id_cols": id_cols,
                "control": (
                    scored["control"].astype(bool) if "control" in scored.columns else None
                ),
            },
        )
    except Exception:  # noqa: BLE001 - monitoring never fails the batch
        _log.warning("monitoring of partitioned batch %s failed", b.id, exc_info=True)


def partitions(session: Session, batch_id: str, *, limit: int = 500) -> list[dict[str, Any]]:
    from pycaret_server.db import ScaleTask

    tasks = session.scalars(
        select(ScaleTask)
        .where(ScaleTask.batch_prediction_id == batch_id)
        .order_by(ScaleTask.index)
        .limit(limit)
    ).all()
    return [
        {
            "id": t.id,
            "index": t.index,
            "status": t.status,
            "rows": int(t.rows or 0),
            "output_rows": t.output_rows,
            "attempts": t.attempts,
            "runner": t.runner,
            "error": t.error,
            "started_at": t.started_at,
            "finished_at": t.finished_at,
        }
        for t in tasks
    ]


# ------------------------------------------------------------------ sweeper


def sweep(session: Session) -> int:
    """Requeue partitions whose lease expired, in every batch; returns how many batches changed.

    Run by the scheduler (``scheduler.run_scale_sweep``). A partition that ran out of attempts
    becomes ``failed`` (the batch is then finished or marked failed), the others go back to
    the queue and are handed to their backend again. Idempotent: several API processes may
    run it, a claim is a compare-and-set on ``attempts``.
    """
    from pycaret_server.db import ScaleTask

    now = _now()
    stale = session.scalars(
        select(ScaleTask.batch_prediction_id)
        .where(ScaleTask.status == "running", ScaleTask.lease_until < now)
        .distinct()
    ).all()
    changed = 0
    for batch_id in stale:
        if requeue_expired(session, batch_id):
            changed += 1
            _maybe_finalize(session, batch_id)
            try:
                dispatch(batch_id)
            except Exception:  # noqa: BLE001 - the next tick retries
                _log.warning("could not re-dispatch partitions of %s", batch_id, exc_info=True)
    return changed
