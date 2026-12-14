"""Checkpoint-resume for training jobs on (spot) pools.

Contract with the job's code (environment set by the agent):

* ``MLFLOW_CHECKPOINT_DIR`` — write checkpoints here, any files;
* ``MLFLOW_RESUME=1`` and ``MLFLOW_RESUME_FROM`` (the same folder, already filled) when an
  earlier attempt left a checkpoint; ``MLFLOW_ATTEMPT``; ``MLFLOW_PREEMPTED=1`` when the
  previous attempt was preempted;
* SIGTERM arrives the pool's ``grace_seconds`` before the pod is killed: save then.

Rank 0's agent uploads the folder as one ``tar.gz`` every ``interval_seconds`` when it
changed and once more at the end; the next attempt downloads it. The archive is user
data: it is stored under the quarantine prefix and never opened by the server.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from fastapi import status
from sqlalchemy.orm import Session

from pycaret_server.config import get_settings
from pycaret_server.errors import ApiError


def enabled(tj: Any) -> bool:
    ck = ((tj.spec or {}).get("compute") or {}).get("checkpoint") or {}
    return bool(ck.get("enabled"))


def claim_info(tj: Any, rank: int) -> dict[str, Any] | None:
    """The ``checkpoint`` block of a training node's claim answer (``None`` = not used)."""
    if not enabled(tj):
        return None
    spec = tj.spec or {}
    ck = (spec.get("compute") or {}).get("checkpoint") or {}
    have = isinstance(spec.get("_checkpoint"), dict)
    return {
        "interval_seconds": int(ck.get("interval_seconds") or get_settings().k8s_checkpoint_interval_seconds),
        "upload": rank == 0,
        "resume": have,
        "attempt": int(tj.attempt),
        "preempted": int(spec.get("_preemptions") or 0) > 0,
        "max_bytes": int(get_settings().k8s_checkpoint_max_bytes),
    }


def _training_job(db: Session, job: Any) -> Any:
    from pycaret_server.db import TrainingJob

    tj = db.get(TrainingJob, str((job.payload or {}).get("training_job_id") or ""))
    if tj is None or not enabled(tj):
        raise ApiError(status.HTTP_404_NOT_FOUND, "checkpoint_not_found", "this job keeps no checkpoint")
    return tj


def check_upload(db: Session, agent: Any, job_id: str, length: int) -> None:
    from pycaret_server.billing.plans import check_storage_left
    from pycaret_server.dltrain import agent_side

    job = agent_side.own_work(db, agent, job_id)
    _training_job(db, job)
    if int((job.payload or {}).get("node_rank") or 0) != 0:
        raise ApiError(status.HTTP_404_NOT_FOUND, "checkpoint_not_found", "this job keeps no checkpoint")
    cap = get_settings().k8s_checkpoint_max_bytes
    if length > cap:
        raise ApiError(status.HTTP_413_CONTENT_TOO_LARGE, "checkpoint_too_large",
                       "the checkpoint is larger than allowed", max_bytes=cap)
    check_storage_left(db, agent.workspace_id, adding=length)


def store(db: Session, agent: Any, job_id: str, fh: Any, sha: str, size: int) -> dict[str, Any]:
    """Keep the archive as the job's latest checkpoint (the previous one is replaced)."""
    from pycaret_server.agents.trust import quarantine_key
    from pycaret_server.dltrain import agent_side
    from pycaret_server.storage import get_object_store

    job = agent_side.own_work(db, agent, job_id)
    tj = _training_job(db, job)
    fh.seek(0)
    store_ = get_object_store()
    uri = store_.put_file(quarantine_key(tj.workspace_id, tj.id, "checkpoint-latest.tar.gz"), fh)
    spec = dict(tj.spec or {})
    old = (spec.get("_checkpoint") or {}).get("uri")
    if old and old != uri:
        try:
            store_.delete(old)
        except Exception:  # noqa: BLE001 - a stale object is only wasted space
            pass
    at = datetime.now(UTC).isoformat()
    spec["_checkpoint"] = {"uri": uri, "sha256": sha, "size_bytes": int(size), "at": at, "attempt": int(tj.attempt)}
    tj.spec = spec
    db.commit()
    return {"sha256": sha, "size_bytes": int(size), "at": at}


def open_latest(db: Session, agent: Any, job_id: str) -> Any:
    from pycaret_server.dltrain import agent_side
    from pycaret_server.storage import get_object_store

    job = agent_side.own_work(db, agent, job_id)
    tj = _training_job(db, job)
    ck = (tj.spec or {}).get("_checkpoint") or {}
    if not ck.get("uri"):
        raise ApiError(status.HTTP_404_NOT_FOUND, "checkpoint_not_found", "this job keeps no checkpoint")
    return get_object_store().open(ck["uri"])


def purge(db: Session, tj: Any) -> None:
    """Delete a finished job's checkpoint (called when the job succeeds)."""
    from pycaret_server.storage import get_object_store

    spec = dict(tj.spec or {})
    ck = spec.get("_checkpoint") or {}
    if ck.get("uri"):
        try:
            get_object_store().delete(ck["uri"])
        except Exception:  # noqa: BLE001
            pass
        spec["_checkpoint"] = {k: v for k, v in ck.items() if k != "uri"}
        tj.spec = spec
