"""Partition scoring on the user's own compute agents (``/agent/scale/*``).

An agent that advertises ``frameworks.scale_v1`` in its hello pulls one partition of a
partitioned batch whose backend is ``agents``: it claims a task with a lease, downloads the
rows (Parquet) and the model, scores them on its own machine, uploads the predictions
(Parquet) and the server finishes the partition (decision rule, opt-out, output part).

Trust model, unchanged from trial jobs: the model travels only to an agent of the batch's own
workspace, and what comes back is *data*: a Parquet file of exactly one row per input row,
read with pyarrow. The server never unpickles anything an agent sends.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server.scale import batch
from pycaret_server.scale.errors import ScaleError

SCALE_V1 = "scale_v1"


def _not_found() -> ScaleError:
    return ScaleError("scale_task_not_found", "Partition not found.", status=404)


def speaks_scale(db: Session, agent_id: str) -> bool:
    from pycaret_server.db import ComputeAgent

    row = db.get(ComputeAgent, agent_id)
    fw = ((row.info or {}).get("frameworks") or {}) if row is not None else {}
    return bool(fw.get(SCALE_V1))


def claim_next(db: Session, agent: Any) -> dict[str, Any] | None:
    """Lease the next queued (or lease-expired) partition of an ``agents`` batch of this workspace."""
    from pycaret_server.db import BatchPrediction, ScaleTask

    if not speaks_scale(db, agent.id):
        raise ScaleError(
            "scale_agent_not_capable",
            "This agent does not support partition scoring; update it.",
            status=409,
        )
    batch.requeue_expired(db)
    batches = db.scalars(
        select(BatchPrediction).where(
            BatchPrediction.workspace_id == agent.workspace_id,
            BatchPrediction.input_format == batch.INPUT_FORMAT,
            BatchPrediction.status == "running",
        )
    ).all()
    ids = [
        b.id for b in batches if ((b.options or {}).get("scale") or {}).get("backend") == "agents"
    ]
    if not ids:
        return None
    candidates = db.scalars(
        select(ScaleTask)
        .where(ScaleTask.batch_prediction_id.in_(ids), ScaleTask.status == "queued")
        .order_by(ScaleTask.created_at, ScaleTask.index)
        .limit(5)
    ).all()
    for task in candidates:
        if batch.claim(db, task, runner=f"agent:{agent.name}", agent_id=agent.id):
            db.refresh(task)
            _b, _d, sc = batch._context(db, task)  # noqa: SLF001
            return {
                "task_id": task.id,
                "batch_id": task.batch_prediction_id,
                "index": task.index,
                "rows": int(task.rows or 0),
                "attempt": task.attempts,
                "lease_seconds": int(batch._settings().scale_task_lease_seconds),  # noqa: SLF001
                "heartbeat_interval_seconds": max(
                    5, int(batch._settings().scale_task_lease_seconds) // 6  # noqa: SLF001
                ),
                "expected_columns": sc.get("expected_columns"),
            }
    return None


def own_task(db: Session, agent: Any, task_id: str) -> Any:
    """The running task this agent holds with a live lease, else a coded 404 (never a hint why)."""
    from pycaret_server.db import ScaleTask

    task = db.get(ScaleTask, task_id)
    if (
        task is None
        or task.workspace_id != agent.workspace_id
        or task.agent_id != agent.id
        or task.status != "running"
    ):
        raise _not_found()
    lease = batch._aware(task.lease_until)  # noqa: SLF001
    if lease is None or lease <= batch._now():  # noqa: SLF001
        raise _not_found()
    return task


def heartbeat(db: Session, agent: Any, task_id: str) -> dict[str, Any]:
    from pycaret_server.db import ScaleTask

    task = db.get(ScaleTask, task_id)
    if (
        task is None
        or task.workspace_id != agent.workspace_id
        or task.agent_id != agent.id
        or task.status != "running"
    ):
        return {"cancel": True}
    batch.renew(db, task)
    return {"cancel": False}


def input_blob(db: Session, agent: Any, task_id: str) -> bytes:
    task = own_task(db, agent, task_id)
    _b, _d, sc = batch._context(db, task)  # noqa: SLF001
    return batch.slice_bytes(task.input_uri, task.workspace_id, sc["dataset_id"])


def model_blob(db: Session, agent: Any, task_id: str) -> bytes:
    from pycaret_server.storage import get_object_store

    task = own_task(db, agent, task_id)
    _b, d, _sc = batch._context(db, task)  # noqa: SLF001
    from pycaret_server.artifact_integrity import integrity

    return integrity.read_verified(batch._expected(db, d)[2], get_object_store())  # noqa: SLF001


def accept_output(db: Session, agent: Any, task_id: str, blob: bytes) -> dict[str, Any]:
    """Validate the uploaded predictions and finish the partition on the server."""
    task = own_task(db, agent, task_id)
    _b, _d, sc = batch._context(db, task)  # noqa: SLF001
    try:
        frame = batch.read_slice(task.input_uri, task.workspace_id, sc["dataset_id"])
        preds = batch.parquet_to_frame(blob, max_rows=len(frame))
        batch.finish(db, task, frame, preds)
    except Exception as exc:  # noqa: BLE001 - recorded on the partition
        batch.fail(db, task, exc)
        if isinstance(exc, ScaleError):
            raise
        raise ScaleError(
            "scale_task_output_invalid", "The uploaded predictions could not be used."
        ) from exc
    return {"status": "succeeded", "rows": int(task.output_rows or 0)}


def report_failure(db: Session, agent: Any, task_id: str, message: str) -> dict[str, Any]:
    task = own_task(db, agent, task_id)
    batch.fail(db, task, RuntimeError(f"agent: {message[:300]}"))
    return {"status": "failed"}
