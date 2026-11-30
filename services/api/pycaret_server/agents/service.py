"""Server side of the agent protocol: claim, heartbeat, events, finish and the sweeps.

Every function takes the calling agent (or none, for sweeps) and re-checks that
the job is assigned to it. A job of another agent, of another workspace or one
that does not exist answers the same "not found".
"""

from __future__ import annotations

import json
import logging
import math
import time
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import status
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from pycaret_server.agents import signing
from pycaret_server.agents.auth import AgentPrincipal
from pycaret_server.config import get_settings
from pycaret_server.db import (
    AgentArtifact,
    AuditLog,
    ComputeAgent,
    Event,
    Job,
    Run,
    Trial,
)
from pycaret_server.errors import ApiError

_log = logging.getLogger(__name__)

API = "/api/v1/agent"
#: Data placeholder a job payload carries instead of the server's storage path.
AGENT_DATA_PATH = "agent-data"


# ------------------------------------------------------------------- audit


def audit(
    db: Session,
    workspace_id: str | None,
    action: str,
    *,
    target_type: str = "job",
    target_id: str | None = None,
    agent_id: str | None = None,
    payload: dict | None = None,
    status_code: int = 200,
) -> None:
    """One audit row for something an agent did (no person made the request)."""
    body = dict(payload or {})
    if agent_id:
        body["agent_id"] = agent_id
    db.add(
        AuditLog(
            workspace_id=workspace_id,
            user_id=None,
            action=action[:64],
            method="AGENT",
            path=f"agent/{action}"[:512],
            target_type=target_type,
            target_id=target_id,
            status_code=status_code,
            payload=body or None,
        )
    )


def _now() -> datetime:
    return datetime.now(UTC)


def _aware(dt: datetime | None) -> datetime | None:
    if dt is not None and dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt


def not_found() -> ApiError:
    return ApiError(status.HTTP_404_NOT_FOUND, "agent_job_not_found", "job not found")


def _trial_of(db: Session, job: Job) -> Trial | None:
    tid = (job.payload or {}).get("trial_id")
    return db.get(Trial, tid) if isinstance(tid, str) else None


def own_job(db: Session, agent: AgentPrincipal, job_id: str) -> Job:
    """The job if it is assigned to ``agent`` (and so to its workspace), else 404."""
    job = db.get(Job, job_id)
    if job is None or job.agent_id != agent.id or job.kind != "trial":
        raise not_found()
    run = db.get(Run, job.run_id) if job.run_id else None
    if run is None or _run_workspace(db, run) != agent.workspace_id:
        raise not_found()
    return job


def _run_workspace(db: Session, run: Run) -> str | None:
    from pycaret_server.db import Experiment, Project

    exp = db.get(Experiment, run.experiment_id)
    proj = db.get(Project, exp.project_id) if exp is not None else None
    return proj.workspace_id if proj is not None else None


# ----------------------------------------------------------------- dispatch


def resolve_agent_for_dispatch(db: Session, workspace_id: str, agent_id: str) -> ComputeAgent:
    """The agent a run may be sent to: same workspace, not revoked, online."""
    from pycaret_server.agents.auth import status_of

    agent = db.get(ComputeAgent, agent_id)
    if agent is None or agent.workspace_id != workspace_id or agent.revoked_at is not None:
        raise ApiError(
            status.HTTP_404_NOT_FOUND, "compute_agent_not_found", "compute agent not found"
        )
    if status_of(agent) != "online":
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "compute_agent_offline",
            "that compute agent is offline; start it or train on the mlflow server",
            agent=agent.name,
        )
    return agent


# -------------------------------------------------------------------- hello


def _clean_info(raw: dict[str, Any]) -> dict[str, Any]:
    """Keep only the hardware facts the UI shows, with sane types and sizes."""

    def num(v: Any, hi: float) -> float | None:
        try:
            f = float(v)
        except (TypeError, ValueError):
            return None
        return round(f, 1) if math.isfinite(f) and 0 <= f <= hi else None

    gpus = []
    for g in (raw.get("gpus") or [])[:16]:
        if isinstance(g, dict):
            gpus.append(
                {"name": str(g.get("name", ""))[:80], "memory_gb": num(g.get("memory_gb"), 4096)}
            )
    frameworks = raw.get("frameworks") if isinstance(raw.get("frameworks"), dict) else {}
    return {
        "version": str(raw.get("version", ""))[:32],
        "os": str(raw.get("os", ""))[:64],
        "hostname": str(raw.get("hostname", ""))[:64],
        "cpu_count": int(num(raw.get("cpu_count"), 4096) or 0),
        "ram_gb": num(raw.get("ram_gb"), 65536),
        "gpus": gpus,
        "frameworks": {str(k)[:24]: bool(v) for k, v in list(frameworks.items())[:12]},
    }


def hello(db: Session, agent: AgentPrincipal, raw_info: dict[str, Any]) -> dict[str, Any]:
    row = db.get(ComputeAgent, agent.id)
    assert row is not None
    row.info = _clean_info(raw_info)
    row.last_seen_at = _now()
    db.commit()
    s = get_settings()
    return {
        "agent_id": row.id,
        "workspace_id": row.workspace_id,
        "name": row.name,
        "heartbeat_interval_seconds": max(5, s.agent_heartbeat_timeout_seconds // 6),
        "long_poll_seconds": s.agent_long_poll_seconds,
        "limits": {
            "max_model_bytes": s.agent_max_artifact_bytes,
            "max_onnx_bytes": s.agent_max_onnx_bytes,
            "max_events_per_post": s.agent_max_events_per_post,
        },
    }


# -------------------------------------------------------------------- claim

_last_sweep = 0.0


def maybe_sweep(db: Session) -> None:
    """Run the stale-job sweep at most every ``agent_sweep_interval_seconds`` per process."""
    global _last_sweep  # noqa: PLW0603
    now = time.monotonic()
    if now - _last_sweep < get_settings().agent_sweep_interval_seconds:
        return
    _last_sweep = now
    sweep(db)


def try_claim(db: Session, agent: AgentPrincipal) -> dict[str, Any] | None:
    """Atomically take the oldest queued job assigned to ``agent``; its descriptor or ``None``."""
    maybe_sweep(db)
    db.rollback()
    candidates = db.scalars(
        select(Job)
        .where(Job.agent_id == agent.id, Job.status == "queued", Job.kind == "trial")
        .order_by(Job.created_at)
        .limit(5)
    ).all()
    for job in candidates:
        now = _now()
        res = db.execute(
            update(Job)
            .where(Job.id == job.id, Job.status == "queued", Job.agent_id == agent.id)
            .values(
                status="running",
                locked_by=f"agent:{agent.id}",
                locked_at=now,
                heartbeat_at=now,
                started_at=now,
                attempts=Job.attempts + 1,
            )
            .execution_options(synchronize_session=False)
        )
        db.commit()
        if res.rowcount == 0:
            continue
        db.expire_all()
        job = db.get(Job, job.id)
        assert job is not None
        try:
            return _start_and_describe(db, agent, job)
        except ApiError as exc:
            fail_job(db, job, "agent_job_unusable", str(exc.detail))
    return None


def _start_and_describe(db: Session, agent: AgentPrincipal, job: Job) -> dict[str, Any]:
    from pycaret_server.datasources.uploads import authorize_upload
    from pycaret_server.runs.orchestrator import _fire_run_event

    payload = dict(job.payload or {})
    run = db.get(Run, job.run_id)
    trial = _trial_of(db, job)
    if run is None or trial is None or trial.run_id != run.id:
        raise ApiError(status.HTTP_409_CONFLICT, "agent_job_unusable", "the job has no trial")
    ws_id = _run_workspace(db, run)
    if ws_id != agent.workspace_id:
        raise not_found()
    if trial.status in ("cancelled", "failed", "succeeded"):
        raise ApiError(status.HTTP_409_CONFLICT, "agent_job_unusable", "the trial already ended")
    now = _now()
    trial.status = "running"
    trial.started_at = trial.started_at or now
    if run.status == "queued":
        run.status = "running"
        run.started_at = run.started_at or now
    audit(db, ws_id, "agent.job.claim", target_id=job.id, agent_id=agent.id,
          payload={"run_id": run.id, "trial_id": trial.id, "model_id": trial.model_id})
    db.commit()
    _fire_run_event(run.id, "trial.running")

    data = None
    path = payload.get("data_source_path")
    if path:
        if not authorize_upload(str(path), ws_id, db=db):
            raise ApiError(
                status.HTTP_409_CONFLICT,
                "agent_job_unusable",
                "the dataset of this run could not be read; upload it again",
            )
        payload["data_source_path"] = AGENT_DATA_PATH
        data = {
            "url": signing.sign_path(f"{API}/jobs/{job.id}/data", agent.id, job.id, "data"),
            "format": "csv",
        }
    base = f"{API}/jobs/{job.id}/artifacts"
    s = get_settings()
    return {
        "job_id": job.id,
        "run_id": run.id,
        "trial_id": trial.id,
        "model_id": trial.model_id,
        "is_baseline": bool(trial.is_baseline),
        "payload": payload,
        "snapshot": {
            "task": (run.snapshot or {}).get("task"),
            "target": (run.snapshot or {}).get("target"),
            "plan_params": (run.snapshot or {}).get("plan_params") or {},
        },
        "data": data,
        "uploads": {
            "model": {
                "url": signing.sign_path(f"{base}/model", agent.id, job.id, "artifact:model"),
                "max_bytes": s.agent_max_artifact_bytes,
            },
            "onnx": {
                "url": signing.sign_path(f"{base}/onnx", agent.id, job.id, "artifact:onnx"),
                "max_bytes": s.agent_max_onnx_bytes,
            },
        },
        "heartbeat_interval_seconds": max(5, s.agent_heartbeat_timeout_seconds // 6),
        "lease_seconds": s.agent_heartbeat_timeout_seconds,
    }


# ---------------------------------------------------------------- heartbeat


def heartbeat(db: Session, agent: AgentPrincipal, job_id: str, progress: str | None) -> dict[str, Any]:
    """Extend the lease; tell the agent to stop when the job no longer is its to run."""
    job = own_job(db, agent, job_id)
    trial = _trial_of(db, job)
    stopped = (
        job.status != "running"
        or job.locked_by != f"agent:{agent.id}"
        or trial is None
        or trial.status in ("cancelled", "failed", "succeeded")
    )
    if stopped:
        return {"cancel": True, "status": job.status}
    now = _now()
    job.heartbeat_at = now
    job.locked_at = now
    if progress:
        _add_events(db, job, [{"kind": "agent.progress", "message": str(progress)[:300]}])
    db.commit()
    return {"cancel": False, "status": job.status}


# ------------------------------------------------------------------- events


def _add_events(db: Session, job: Job, events: list[dict[str, Any]]) -> int:
    from pycaret_server.runs.broker import event_broker

    s = get_settings()
    n = 0
    for ev in events[: s.agent_max_events_per_post]:
        if not isinstance(ev, dict):
            continue
        kind = str(ev.get("kind") or "agent.event")[:64]
        msg = ev.get("message")
        pay = ev.get("payload") if isinstance(ev.get("payload"), dict) else None
        if pay is not None and len(json.dumps(pay, default=str)) > 16_000:
            pay = {"_truncated": True}
        ts = ev.get("timestamp")
        try:
            at = datetime.fromtimestamp(float(ts), tz=UTC) if ts is not None else _now()
        except (TypeError, ValueError, OverflowError, OSError):
            at = _now()
        dur = ev.get("duration_ms")
        row = Event(
            run_id=job.run_id,
            kind=kind,
            message=str(msg)[:2000] if msg is not None else None,
            payload=pay,
            duration_ms=float(dur) if isinstance(dur, (int, float)) and math.isfinite(dur) else None,
            emitted_at=at,
        )
        db.add(row)
        n += 1
        try:
            event_broker.publish(
                job.run_id,
                {"kind": kind, "message": row.message, "payload": pay, "timestamp": at.timestamp(),
                 "duration_ms": row.duration_ms},
            )
        except Exception:  # noqa: BLE001
            pass
    return n


def post_events(db: Session, agent: AgentPrincipal, job_id: str, events: list[dict[str, Any]]) -> int:
    job = own_job(db, agent, job_id)
    if job.status != "running":
        return 0
    n = _add_events(db, job, events)
    db.commit()
    return n


# ---------------------------------------------------------------- fail / requeue


def _failure_params(code: str, message: str) -> dict[str, Any]:
    return {"_error": {"code": code, "params": {}}, "_agent_error": message[:300]}


def fail_job(
    db: Session, job: Job, code: str, message: str, *, status_value: str = "failed"
) -> None:
    """End a job and its trial as failed with a coded reason (server decided, not the agent)."""
    from pycaret_server.runs.orchestrator import (
        _duration_ms,
        _finish_trial_if_active,
        _fire_run_event,
        reconcile_run_status,
    )

    trial = _trial_of(db, job)
    now = _now()
    if trial is not None:
        wrote = _finish_trial_if_active(
            db,
            trial.id,
            {
                "status": "failed",
                "error": message[:2000],
                "finished_at": now,
                "duration_ms": _duration_ms(trial.started_at, now),
                "params": {**(trial.params or {}), **_failure_params(code, message)},
            },
        )
        if wrote:
            _fire_run_event(job.run_id, "trial.failed")
    db.execute(
        update(Job)
        .where(Job.id == job.id, Job.status.notin_(("cancelled", "succeeded", "failed")))
        .values(status=status_value, error=message[:2000], finished_at=now, locked_by=None)
        .execution_options(synchronize_session=False)
    )
    ws = None
    run = db.get(Run, job.run_id) if job.run_id else None
    if run is not None:
        ws = _run_workspace(db, run)
    audit(db, ws, f"agent.job.{code}"[:64], target_id=job.id, agent_id=job.agent_id,
          payload={"message": message[:200]})
    db.commit()
    if job.run_id:
        reconcile_run_status(db, job.run_id)


def requeue_job(db: Session, job: Job, why: str) -> None:
    """Put a job whose agent went silent back in the queue (its trial too)."""
    trial = _trial_of(db, job)
    if trial is not None and trial.status == "running":
        trial.status = "queued"
        trial.started_at = None
    job.status = "queued"
    job.locked_by = None
    job.locked_at = None
    job.started_at = None
    job.heartbeat_at = None
    run = db.get(Run, job.run_id) if job.run_id else None
    audit(db, _run_workspace(db, run) if run else None, "agent.job.requeue", target_id=job.id,
          agent_id=job.agent_id, payload={"why": why, "attempts": job.attempts})
    db.commit()


def sweep(db: Session) -> dict[str, int]:
    """Requeue or fail what agents left behind. Safe to call from anywhere, any time."""
    s = get_settings()
    now = _now()
    out = {"requeued": 0, "failed": 0}
    db.rollback()
    stale_before = now - timedelta(seconds=s.agent_heartbeat_timeout_seconds)
    max_run = now - timedelta(seconds=s.agent_job_max_seconds)
    running = db.scalars(
        select(Job).where(Job.agent_id.is_not(None), Job.status == "running", Job.kind == "trial")
    ).all()
    for job in running:
        beat = _aware(job.heartbeat_at or job.locked_at or job.started_at)
        started = _aware(job.started_at)
        if started is not None and started < max_run:
            fail_job(db, job, "agent_job_timeout", "the job ran longer than the allowed time")
            out["failed"] += 1
        elif beat is not None and beat < stale_before:
            if job.attempts < job.max_attempts:
                requeue_job(db, job, "heartbeat timeout")
                out["requeued"] += 1
            else:
                fail_job(db, job, "agent_lost", "the compute agent stopped responding")
                out["failed"] += 1
    queued = db.scalars(
        select(Job).where(Job.agent_id.is_not(None), Job.status == "queued", Job.kind == "trial")
    ).all()
    queue_cutoff = now - timedelta(seconds=s.agent_queue_timeout_seconds)
    for job in queued:
        agent = db.get(ComputeAgent, job.agent_id)
        if agent is None or agent.revoked_at is not None:
            fail_job(db, job, "agent_revoked", "the compute agent was removed")
            out["failed"] += 1
            continue
        seen = _aware(agent.last_seen_at) or _aware(agent.created_at)
        if seen is not None and seen < queue_cutoff:
            fail_job(db, job, "agent_offline", "the compute agent has been offline too long")
            out["failed"] += 1
    return out


def fail_agent_jobs(db: Session, agent_id: str, code: str, message: str) -> int:
    """Fail every active job of an agent (it was revoked)."""
    jobs = db.scalars(
        select(Job).where(
            Job.agent_id == agent_id, Job.status.in_(("queued", "running")), Job.kind == "trial"
        )
    ).all()
    for job in jobs:
        fail_job(db, job, code, message)
    return len(jobs)


# ------------------------------------------------------------------- finish


def _finite_json(value: Any, depth: int = 0) -> Any:
    """JSON-safe copy: NaN / inf become ``None``, depth and containers bounded."""
    if depth > 8:
        return None
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if value is None or isinstance(value, (bool, int)):
        return value
    if isinstance(value, str):
        return value[:5000]
    if isinstance(value, dict):
        return {str(k)[:120]: _finite_json(v, depth + 1) for k, v in list(value.items())[:300]}
    if isinstance(value, (list, tuple)):
        return [_finite_json(v, depth + 1) for v in list(value)[:1000]]
    return str(value)[:200]


def _bounded(value: Any, what: str) -> Any:
    clean = _finite_json(value)
    if len(json.dumps(clean)) > get_settings().agent_max_json_bytes:
        raise ApiError(
            413,
            "agent_result_too_large",
            f"the {what} sent by the agent is too large",
            what=what,
        )
    return clean


def finish(db: Session, agent: AgentPrincipal, job_id: str, body: dict[str, Any]) -> dict[str, Any]:
    """Apply an agent's result to its trial, as the hosted worker would."""
    from pycaret_server.runs.orchestrator import (
        _duration_ms,
        _finish_trial_if_active,
        _fire_run_event,
        reconcile_run_status,
    )
    from pycaret_server.runs.preflight import sanitize_metrics
    from pycaret_server.runs.result_checks import drop_absurd_metrics

    job = own_job(db, agent, job_id)
    if job.status in ("succeeded", "failed") and job.locked_by is None:
        return {"ok": True, "already_finished": True}
    if job.status != "running" or job.locked_by != f"agent:{agent.id}":
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "agent_job_not_active",
            "this job is not running on your agent any more",
        )
    trial = _trial_of(db, job)
    run = db.get(Run, job.run_id)
    if trial is None or run is None or trial.run_id != run.id:
        raise not_found()
    ws_id = _run_workspace(db, run)
    now = _now()

    if body.get("status") != "succeeded":
        err = str(body.get("error") or "the agent reported a failure")[:2000]
        code = body.get("error_code")
        params: dict[str, Any] = {**(trial.params or {}), "_agent": _agent_stamp(db, agent)}
        if isinstance(code, str) and 0 < len(code) <= 64:
            params["_error"] = {
                "code": code,
                "params": _bounded(body.get("error_params") or {}, "error")
                if isinstance(body.get("error_params"), dict) else {},
            }
        wrote = _finish_trial_if_active(
            db, trial.id,
            {"status": "failed", "error": err, "finished_at": now,
             "duration_ms": _duration_ms(trial.started_at, now), "params": params,
             "origin": "agent", "agent_id": agent.id},
        )
        _settle_job(db, job, "failed", err)
        audit(db, ws_id, "agent.job.failed", target_id=job.id, agent_id=agent.id,
              payload={"error": err[:200]})
        db.commit()
        if wrote:
            _fire_run_event(run.id, "trial.failed")
        reconcile_run_status(db, run.id)
        return {"ok": True}

    task = str((run.snapshot or {}).get("task") or "")
    raw_metrics = body.get("metrics")
    if not isinstance(raw_metrics, dict):
        raw_metrics = {}
    metrics, _notes = sanitize_metrics(_bounded(raw_metrics, "metrics"), task)
    metrics, _absurd = drop_absurd_metrics(metrics)
    params = _bounded(body.get("params") or {}, "params")
    if not isinstance(params, dict):
        params = {}
    explain = body.get("explain")
    explain = _bounded(explain, "explanation") if isinstance(explain, dict) else None

    sha = size = None
    onnx_status = None
    artifacts = body.get("artifacts") if isinstance(body.get("artifacts"), dict) else {}
    model_art = _own_artifact(db, job, artifacts.get("model"), "model")
    onnx_art = _own_artifact(db, job, artifacts.get("onnx"), "onnx")
    if model_art is not None:
        sha, size = model_art.sha256, int(model_art.size_bytes)
        model_art.trial_id = trial.id
    if onnx_art is not None:
        onnx_art.trial_id = trial.id
        onnx_status = _verify_onnx(onnx_art)
    params["_agent"] = {
        **_agent_stamp(db, agent),
        "model_kept_on_agent": model_art is not None,
        "onnx": onnx_status,
    }
    wrote = _finish_trial_if_active(
        db, trial.id,
        {
            "metrics": metrics,
            # Never a stored_path: nothing the server loads can point at an agent upload.
            "stored_path": None,
            "sha256": sha,
            "size_bytes": size,
            "params": params,
            "explain": explain,
            "status": "succeeded",
            "finished_at": now,
            "duration_ms": float(body["duration_ms"])
            if isinstance(body.get("duration_ms"), (int, float)) and math.isfinite(body["duration_ms"])
            else _duration_ms(trial.started_at, now),
            "origin": "agent",
            "agent_id": agent.id,
        },
    )
    _settle_job(db, job, "succeeded", None)
    audit(db, ws_id, "agent.job.finish", target_id=job.id, agent_id=agent.id,
          payload={"trial_id": trial.id, "model_bytes": size, "onnx": onnx_status})
    db.commit()
    if wrote:
        _fire_run_event(run.id, "trial.succeeded")
    reconcile_run_status(db, run.id)
    return {"ok": True, "onnx": onnx_status}


def _agent_stamp(db: Session, agent: AgentPrincipal) -> dict[str, Any]:
    return {"id": agent.id, "name": agent.name}


def _settle_job(db: Session, job: Job, status_value: str, error: str | None) -> None:
    db.execute(
        update(Job)
        .where(Job.id == job.id, Job.status != "cancelled")
        .values(status=status_value, error=error, finished_at=_now(), locked_by=None)
        .execution_options(synchronize_session=False)
    )


def _own_artifact(db: Session, job: Job, ref: Any, kind: str) -> AgentArtifact | None:
    """The artifact this job uploaded under ``ref`` (an id), or ``None``; never another job's."""
    art_id = ref.get("artifact_id") if isinstance(ref, dict) else None
    if not isinstance(art_id, str):
        return None
    art = db.get(AgentArtifact, art_id)
    if art is None or art.job_id != job.id or art.kind != kind:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "agent_artifact_unknown",
            "the result names an upload this job did not make",
        )
    return art


def _verify_onnx(art: AgentArtifact) -> str:
    """Check the uploaded ONNX in an isolated child; record the verdict."""
    from pycaret_server.agents.onnx_check import verify_onnx_file
    from pycaret_server.storage import get_object_store

    store = get_object_store()
    local = _local_copy(store, art.stored_path)
    try:
        verdict = verify_onnx_file(local[0])
    finally:
        local[1]()
    art.status = verdict.status
    art.detail = verdict.detail or None
    return verdict.status


def _local_copy(store: Any, uri: str):
    """A temp file with the object's bytes (the child needs a path) + its cleanup."""
    import os
    import tempfile

    fd, path = tempfile.mkstemp(suffix=".onnx")
    with os.fdopen(fd, "wb") as fh, store.open(uri) as src:
        while chunk := src.read(1 << 20):
            fh.write(chunk)

    def cleanup() -> None:
        try:
            os.unlink(path)
        except OSError:
            pass

    return path, cleanup
