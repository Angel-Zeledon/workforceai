"""Server side of the agent protocol: claim, heartbeat, events, finish and the sweeps.

Every function takes the calling agent (or none, for sweeps) and re-checks that
the job is assigned to it. A job of another agent, of another workspace or one
that does not exist answers the same "not found".
"""

from __future__ import annotations

import json
import logging
import math
import os
import re
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import status
from sqlalchemy import func, or_, select, update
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


def own_job(db: Session, agent: AgentPrincipal, job_id: str, kinds: tuple[str, ...] = ("trial",)) -> Job:
    """The job if it is assigned to ``agent`` (and so to its workspace), else 404."""
    job = db.get(Job, job_id)
    if job is None or job.agent_id != agent.id or job.kind not in kinds:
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
            "that compute agent is offline; start it or train on the mymlflow server",
            agent=agent.name,
        )
    return agent


def ensure_agent_usable(db: Session, workspace_id: str, agent_id: str) -> ComputeAgent:
    """Same workspace and not revoked (online-ness is checked when the run is admitted)."""
    agent = db.get(ComputeAgent, agent_id)
    if agent is None or agent.workspace_id != workspace_id or agent.revoked_at is not None:
        raise ApiError(
            status.HTTP_404_NOT_FOUND, "compute_agent_not_found", "compute agent not found"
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
    caps = raw.get("capabilities") if isinstance(raw.get("capabilities"), list) else []
    addr = raw.get("advertise_addr")
    addr = str(addr).strip()[:255] if isinstance(addr, str) and addr.strip() else None
    if addr is not None and not re.fullmatch(r"[A-Za-z0-9.\-:\[\]]{1,255}", addr):
        addr = None
    # Reproducibility: the agent's own Python, pip freeze and image digest (what it trains with).
    pkgs = [
        str(x)[:120]
        for x in (raw.get("packages") or [])[:5000]
        if isinstance(x, str) and "==" in x and len(x) <= 120
    ]
    digest = str(raw.get("image_digest") or "").strip().lower()
    return {
        "python": str(raw.get("python", ""))[:32],
        "packages": pkgs,
        "image_digest": digest if re.fullmatch(r"sha256:[0-9a-f]{64}", digest) else "",
        "version": str(raw.get("version", ""))[:32],
        "os": str(raw.get("os", ""))[:64],
        "hostname": str(raw.get("hostname", ""))[:64],
        "cpu_count": int(num(raw.get("cpu_count"), 4096) or 0),
        "ram_gb": num(raw.get("ram_gb"), 65536),
        "gpus": gpus,
        "frameworks": {str(k)[:24]: bool(v) for k, v in list(frameworks.items())[:12]},
        # What this agent can run beyond AutoML trials (training jobs, package serving).
        "capabilities": sorted({str(c)[:32] for c in caps[:16] if str(c) in _CAPABILITIES}),
        # Address other agents of the workspace reach this one on (multi-machine training).
        "advertise_addr": addr,
    }


_CAPABILITIES = frozenset({"custom_train", "pkg_serve"})


def _agent_info(db: Session, agent_id: str) -> dict[str, Any]:
    row = db.get(ComputeAgent, agent_id)
    return dict(row.info or {}) if row is not None else {}


def hello(db: Session, agent: AgentPrincipal, raw_info: dict[str, Any]) -> dict[str, Any]:
    row = db.get(ComputeAgent, agent.id)
    assert row is not None
    row.info = _clean_info(raw_info)
    row.last_seen_at = _now()
    db.commit()
    s = get_settings()
    from pycaret_server.agents.onnx_check import verify_mode

    return {
        "onnx_upload": verify_mode() != "off",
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
    from pycaret_server.dltrain import agent_side

    maybe_sweep(db)
    db.rollback()
    # "trial" and "hpo_worker" (hpo) are handled here; dltrain adds its own kinds.
    kinds = ("trial", "hpo_worker", *agent_side.kinds_for(db, agent))
    candidates = db.scalars(
        select(Job)
        .where(Job.agent_id == agent.id, Job.status == "queued", Job.kind.in_(kinds))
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
        if job.kind not in ("trial", "hpo_worker"):
            try:
                return agent_side.describe(db, agent, job)
            except ApiError as exc:
                db.rollback()
                job = db.get(Job, job.id)
                if job is not None:
                    agent_side.unusable(db, job, str(exc.detail))
                continue
        try:
            if job.kind == "hpo_worker":
                from pycaret_server.agents import hpo_service

                return hpo_service.describe(db, agent, job)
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
    try:
        from pycaret_server.repro.service import record_trial_start

        record_trial_start(db, trial, run, origin="agent", agent_info=_agent_info(db, agent.id))
    except Exception:  # noqa: BLE001 - provenance never blocks training
        db.rollback()
        _log.warning("could not record the provenance of agent trial %s", trial.id, exc_info=True)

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
            # Frozen custom metrics and bring-your-own estimators (``pycaret_server.breadth``).
            **{
                k: (run.snapshot or {})[k]
                for k in ("custom_metrics", "byo_estimators")
                if (run.snapshot or {}).get(k)
            },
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
    """Extend the lease; tell the agent to stop when the job no longer is its to run.

    Beats faster than ``agent_min_heartbeat_seconds`` are answered but not stored, and a
    progress line becomes an event at most every ``agent_progress_event_seconds``.
    """
    s = get_settings()
    job = own_job(db, agent, job_id, ("trial", "hpo_worker"))
    if job.kind == "hpo_worker":
        from pycaret_server.agents import hpo_service

        return hpo_service.heartbeat(db, agent, job, hpo_service.study_of(db, job))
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
    last = _aware(job.heartbeat_at)
    if last is not None and (now - last).total_seconds() < s.agent_min_heartbeat_seconds:
        return {"cancel": False, "status": job.status}
    if progress and (last is None or (now - last).total_seconds() >= s.agent_progress_event_seconds):
        _add_events(db, job, [{"kind": "agent.progress", "message": str(progress)[:300]}])
    job.heartbeat_at = now
    job.locked_at = now
    db.commit()
    return {"cancel": False, "status": job.status}


# ------------------------------------------------------------------- events


def _add_events(db: Session, job: Job, events: list[dict[str, Any]]) -> int:
    """Store agent events within the job's budget; returns how many were kept.

    Agent events are untrusted text: no payload is kept, kind and message are cut and
    stripped of control characters, a job may write ``agent_max_events_per_job`` rows
    and ``agent_max_event_bytes_per_job`` bytes, and the bytes are charged to the
    workspace owner's daily log budget like prediction logs.
    """
    from pycaret_server.billing.account_limits import claim_log_bytes
    from pycaret_server.runs.broker import event_broker

    s = get_settings()
    run = db.get(Run, job.run_id) if job.run_id else None
    ws = _run_workspace(db, run) if run is not None else None
    n = 0
    for ev in events[: s.agent_max_events_per_post]:
        if not isinstance(ev, dict):
            continue
        kind = _plain(ev.get("kind") or "agent.event", 64)
        msg = ev.get("message")
        msg = _plain(msg, 500) if msg is not None else None
        size = len(kind) + len(msg or "") + 64
        if (
            job.event_count >= s.agent_max_events_per_job
            or job.event_bytes + size > s.agent_max_event_bytes_per_job
        ):
            break
        if ws is not None and not claim_log_bytes(db, ws, size):
            break
        ts = ev.get("timestamp")
        try:
            at = datetime.fromtimestamp(float(ts), tz=UTC) if ts is not None else _now()
        except (TypeError, ValueError, OverflowError, OSError):
            at = _now()
        dur = ev.get("duration_ms")
        row = Event(
            run_id=job.run_id,
            kind=kind,
            message=msg,
            payload=None,
            duration_ms=float(dur) if isinstance(dur, (int, float)) and math.isfinite(dur) else None,
            emitted_at=at,
        )
        db.add(row)
        job.event_count += 1
        job.event_bytes += size
        n += 1
        try:
            event_broker.publish(
                job.run_id,
                {"kind": kind, "message": msg, "payload": {}, "timestamp": at.timestamp(),
                 "duration_ms": row.duration_ms},
            )
        except Exception:  # noqa: BLE001
            pass
    return n


def _plain(value: Any, limit: int) -> str:
    """Text from an untrusted source: printable characters only, cut to ``limit``."""
    text = "".join(ch if ch.isprintable() else " " for ch in str(value))
    return text[:limit]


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
) -> bool:
    """End a job and its trial as failed with a coded reason (server decided, not the agent).

    Conditional: nothing happens (``False``) when the job is not queued or running any
    more, e.g. the agent finished it a moment ago.
    """
    from pycaret_server.runs.orchestrator import (
        _duration_ms,
        _finish_trial_if_active,
        _fire_run_event,
        reconcile_run_status,
    )

    now = _now()
    res = db.execute(
        update(Job)
        .where(Job.id == job.id, Job.status.in_(("queued", "running")))
        .values(status=status_value, error=message[:2000], finished_at=now, locked_by=None)
        .execution_options(synchronize_session=False)
    )
    if res.rowcount == 0:
        db.rollback()
        return False
    trial = _trial_of(db, job)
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
    ws = None
    run = db.get(Run, job.run_id) if job.run_id else None
    if run is not None:
        ws = _run_workspace(db, run)
    purge_job_artifacts(db, job.id)
    audit(db, ws, f"agent.job.{code}"[:64], target_id=job.id, agent_id=job.agent_id,
          payload={"message": message[:200]})
    db.commit()
    if job.run_id:
        reconcile_run_status(db, job.run_id)
    return True


def requeue_job(db: Session, job: Job, why: str, *, stale_before: datetime | None = None) -> bool:
    """Put a job whose agent went silent back in the queue (its trial too).

    One conditional UPDATE decides: it only applies while the job is still running and
    (when ``stale_before`` is given) still silent, so two sweeps never both requeue it and
    a job the agent just finished is left alone.
    """
    cond = [Job.id == job.id, Job.status == "running", Job.agent_id.is_not(None)]
    if stale_before is not None:
        cond.append(or_(Job.heartbeat_at.is_(None), Job.heartbeat_at < stale_before))
    res = db.execute(
        update(Job)
        .where(*cond)
        .values(status="queued", locked_by=None, locked_at=None, started_at=None, heartbeat_at=None)
        .execution_options(synchronize_session=False)
    )
    if res.rowcount == 0:
        db.rollback()
        return False
    tid = (job.payload or {}).get("trial_id")
    if isinstance(tid, str):
        db.execute(
            update(Trial)
            .where(Trial.id == tid, Trial.status == "running")
            .values(status="queued", started_at=None)
            .execution_options(synchronize_session=False)
        )
    run = db.get(Run, job.run_id) if job.run_id else None
    purge_job_artifacts(db, job.id)
    audit(db, _run_workspace(db, run) if run else None, "agent.job.requeue", target_id=job.id,
          agent_id=job.agent_id, payload={"why": why, "attempts": job.attempts})
    db.commit()
    return True


def sweep(db: Session) -> dict[str, int]:
    """Requeue or fail what agents left behind. Safe to call from anywhere, any time."""
    s = get_settings()
    now = _now()
    out = {"requeued": 0, "failed": 0}
    db.rollback()
    from pycaret_server.agents import hpo_service

    out["failed"] += hpo_service.sweep(db)
    stale_before = now - timedelta(seconds=s.agent_heartbeat_timeout_seconds)
    max_run = now - timedelta(seconds=s.agent_job_max_seconds)
    running = db.scalars(
        select(Job).where(Job.agent_id.is_not(None), Job.status == "running", Job.kind == "trial")
    ).all()
    for job in running:
        beat = _aware(job.heartbeat_at or job.locked_at or job.started_at)
        started = _aware(job.started_at)
        cap = _job_cap_seconds(db, job)
        too_long = started is not None and (
            started < max_run or (now - started).total_seconds() > cap
        )
        if too_long:
            if fail_job(db, job, "agent_job_timeout", "the job ran longer than the allowed time"):
                out["failed"] += 1
        elif beat is not None and beat < stale_before:
            if job.attempts < job.max_attempts:
                if requeue_job(db, job, "heartbeat timeout", stale_before=stale_before):
                    out["requeued"] += 1
            elif fail_job(db, job, "agent_lost", "the compute agent stopped responding"):
                out["failed"] += 1
    queued = db.scalars(
        select(Job).where(Job.agent_id.is_not(None), Job.status == "queued", Job.kind == "trial")
    ).all()
    queue_cutoff = now - timedelta(seconds=s.agent_queue_timeout_seconds)
    for job in queued:
        agent = db.get(ComputeAgent, job.agent_id)
        if agent is None or agent.revoked_at is not None:
            if fail_job(db, job, "agent_revoked", "the compute agent was removed"):
                out["failed"] += 1
            continue
        seen = _aware(agent.last_seen_at) or _aware(agent.created_at)
        if seen is not None and seen < queue_cutoff:
            if fail_job(db, job, "agent_offline", "the compute agent has been offline too long"):
                out["failed"] += 1
    purge_abandoned_artifacts(db)
    resume_onnx_checks(db)
    try:
        from pycaret_server.dltrain import agent_side

        agent_side.sweep(db)
    except Exception:  # noqa: BLE001 - the trial sweep above must not depend on it
        _log.exception("training job sweep failed")
        db.rollback()
    return out


def _job_cap_seconds(db: Session, job: Job) -> float:
    """Longest a job may run: the server's own cap, or the plan's ``max_run_seconds`` if lower."""
    cap = float(get_settings().agent_job_max_seconds)
    try:
        from pycaret_server.billing import plans

        run = db.get(Run, job.run_id) if job.run_id else None
        ws = _run_workspace(db, run) if run is not None else None
        if ws is not None:
            _plan, limits = plans._workspace_limits(db, ws)  # noqa: SLF001
            if limits is not None and limits.max_run_seconds:
                cap = min(cap, float(limits.max_run_seconds))
    except Exception:  # noqa: BLE001 - a plan lookup must never stop the sweep
        pass
    return cap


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
        return _plain(value, 2000)
    if isinstance(value, dict):
        return {_plain(k, 120): _finite_json(v, depth + 1) for k, v in list(value.items())[:300]}
    if isinstance(value, (list, tuple)):
        return [_finite_json(v, depth + 1) for v in list(value)[:1000]]
    return _plain(value, 200)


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


_CODE_RE = re.compile(r"^[a-z][a-z0-9_]{2,63}$")
_AGENT_CODES = frozenset(
    {"agent_failed", "agent_lost", "agent_offline", "agent_revoked", "agent_job_timeout", "agent_job_unusable"}
)


def known_failure_codes() -> frozenset[str]:
    """Codes an agent may report: the ones the hosted worker itself produces, plus ours."""
    global _known_codes  # noqa: PLW0603
    if _known_codes is None:
        import inspect

        from pycaret_server.runs import model_failures, step_failures

        found: set[str] = set(_AGENT_CODES)
        for mod in (model_failures, step_failures):
            found |= set(re.findall(r'code="([a-z][a-z0-9_]+)"', inspect.getsource(mod)))
        _known_codes = frozenset(found)
    return _known_codes


_known_codes: frozenset[str] | None = None
#: What the agent's own failure becomes when it names no usable code.
FALLBACK_CODE = "agent_failed"
#: The only text a run, an email or a webhook shows for an agent's failure.
FAILURE_TEXT = "The compute agent reported a failure while training this model."
_RESERVED_PARAMS = ("_agent", "_error", "_agent_error", "stored_path", "fitted_pipeline_id", "origin")


def _clean_error(body: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    """``(code, params)`` of an agent's failure: a well-formed code, scalar params, or the fallback."""
    code = body.get("error_code")
    if not isinstance(code, str) or not _CODE_RE.match(code) or code not in known_failure_codes():
        return FALLBACK_CODE, {}
    raw = body.get("error_params")
    params: dict[str, Any] = {}
    if isinstance(raw, dict):
        for k, v in list(raw.items())[:20]:
            key = _plain(k, 40)
            if isinstance(v, bool) or v is None:
                params[key] = v
            elif isinstance(v, (int, float)):
                params[key] = v if math.isfinite(v) else None
            elif isinstance(v, str):
                params[key] = _plain(v, 80)
    return code, params


def _clean_metrics(raw: Any) -> dict[str, float]:
    """Finite numbers under short names; anything else is dropped."""
    out: dict[str, float] = {}
    if not isinstance(raw, dict):
        return out
    for k, v in list(raw.items())[:100]:
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
            continue
        out[_plain(k, 64)] = v
    return out


def _num(v: Any) -> float | None:
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) else None


def _clean_explain(raw: Any) -> dict[str, Any] | None:
    """The shape ``runs.explain.compute_explainability`` returns, nothing more."""
    if not isinstance(raw, dict):
        return None
    out: dict[str, Any] = {"status": _plain(raw.get("status") or "ok", 32)}
    imp = raw.get("importance")
    if isinstance(imp, list):
        rows = []
        for r in imp[:500]:
            if isinstance(r, dict) and _num(r.get("mean")) is not None:
                rows.append({"column": _plain(r.get("column", ""), 200), "mean": _num(r["mean"]),
                             "std": _num(r.get("std")) or 0.0})
        out["importance"] = rows
    over = raw.get("overfit")
    if isinstance(over, dict):
        out["overfit"] = {
            _plain(k, 60): (_num(v) if not isinstance(v, (str, bool)) and v is not None else
                            (v if isinstance(v, bool) else (_plain(v, 120) if isinstance(v, str) else None)))
            for k, v in list(over.items())[:20]
        }
    shap = raw.get("shap")
    if isinstance(shap, list):
        out["shap"] = [_finite_json(r, 6) for r in shap[:500] if isinstance(r, dict)]
        out["shap_names"] = _plain(raw.get("shap_names") or "transformed", 32)
    return _bounded(out, "explanation")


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
        code, eparams = _clean_error(body)
        params: dict[str, Any] = {
            **(trial.params or {}),
            "_agent": _agent_stamp(db, agent),
            "_error": {"code": code, "params": eparams},
            # The agent's own words stay on the trial page of its workspace only.
            "_agent_error": _plain(body.get("error") or "", 300),
        }
        wrote = _finish_trial_if_active(
            db, trial.id,
            {"status": "failed", "error": FAILURE_TEXT, "finished_at": now,
             "duration_ms": _duration_ms(trial.started_at, now), "params": params,
             "origin": "agent", "agent_id": agent.id},
        )
        _settle_job(db, job, "failed", FAILURE_TEXT)
        purge_job_artifacts(db, job.id)
        audit(db, ws_id, "agent.job.failed", target_id=job.id, agent_id=agent.id, payload={"code": code})
        db.commit()
        if wrote:
            _fire_run_event(run.id, "trial.failed")
        reconcile_run_status(db, run.id)
        return {"ok": True}

    task = str((run.snapshot or {}).get("task") or "")
    metrics, _notes = sanitize_metrics(_clean_metrics(body.get("metrics")), task)
    metrics, _absurd = drop_absurd_metrics(metrics)
    params = _bounded(body.get("params") or {}, "params")
    if not isinstance(params, dict):
        params = {}
    for key in _RESERVED_PARAMS:
        params.pop(key, None)
    explain = _clean_explain(body.get("explain"))

    sha = size = None
    onnx_status = None
    artifacts = body.get("artifacts") if isinstance(body.get("artifacts"), dict) else {}
    model_art = _own_artifact(db, job, artifacts.get("model"), "model")
    onnx_art = _own_artifact(db, job, artifacts.get("onnx"), "onnx")
    keep = {a.id for a in (model_art, onnx_art) if a is not None}
    if model_art is not None:
        sha, size = model_art.sha256, int(model_art.size_bytes)
        model_art.trial_id = trial.id
    if onnx_art is not None:
        onnx_art.trial_id = trial.id
        # Checked in the background by a bounded pool; the trial does not wait for it.
        onnx_status = _admit_onnx(db, onnx_art, agent.workspace_id)
    purge_job_artifacts(db, job.id, keep=keep)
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
    if onnx_status == "pending":
        schedule_onnx_verification(onnx_art.id)
    if wrote:
        _fire_run_event(run.id, "trial.succeeded")
    reconcile_run_status(db, run.id)
    return {"ok": True, "onnx": onnx_status}


def _admit_onnx(db: Session, art: AgentArtifact, workspace_id: str) -> str:
    """``pending`` when there is room in the check queue, else ``skipped`` (stored, not checked)."""
    from pycaret_server.agents.onnx_check import DETAILS, verify_mode

    s = get_settings()
    mine = db.scalar(
        select(func.count()).select_from(AgentArtifact).where(
            AgentArtifact.workspace_id == workspace_id, AgentArtifact.status == "pending"
        )
    )
    total = db.scalar(
        select(func.count()).select_from(AgentArtifact).where(AgentArtifact.status == "pending")
    )
    if (
        verify_mode() == "off"
        or int(mine or 0) >= s.agent_onnx_pending_per_workspace
        or int(total or 0) >= s.agent_onnx_queue_max
    ):
        art.status, art.detail = "skipped", DETAILS["skipped"]
        return "skipped"
    art.status = "pending"
    return "pending"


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


# ----------------------------------------------------- stored uploads: purge


def _delete_object(uri: str) -> None:
    try:
        from pycaret_server.storage import get_object_store

        get_object_store().delete(uri)
    except Exception:  # noqa: BLE001
        _log.warning("could not delete an agent upload", exc_info=True)


def purge_job_artifacts(db: Session, job_id: str, keep: set[str] | frozenset[str] = frozenset()) -> int:
    """Delete the files and rows of a job's uploads (except ``keep``); the caller commits."""
    rows = db.scalars(select(AgentArtifact).where(AgentArtifact.job_id == job_id)).all()
    n = 0
    for r in rows:
        if r.id in keep:
            continue
        _delete_object(r.stored_path)
        db.delete(r)
        n += 1
    return n


def purge_trial_artifacts(db: Session, trial_ids: list[str]) -> int:
    """Delete everything agents uploaded for these trials; the caller commits."""
    if not trial_ids:
        return 0
    rows = db.scalars(select(AgentArtifact).where(AgentArtifact.trial_id.in_(trial_ids))).all()
    for r in rows:
        _delete_object(r.stored_path)
        db.delete(r)
    return len(rows)


def purge_abandoned_artifacts(db: Session) -> int:
    """Uploads nothing will ever use, older than 10 minutes, decided by the job's state.

    Gone when the job is missing, failed or cancelled; when it succeeded but its trial is
    gone (deleted project, experiment or run); or when the trial the file names no longer
    exists. A file of a queued or running job is never touched.
    """
    cutoff = _now() - timedelta(minutes=10)
    # Training-job packages and batch outputs have their own lifecycle (dltrain).
    rows = db.scalars(
        select(AgentArtifact).where(
            AgentArtifact.created_at < cutoff, AgentArtifact.kind.in_(("model", "onnx"))
        )
    ).all()
    n = 0
    for r in rows:
        job = db.get(Job, r.job_id) if r.job_id else None
        if job is not None and job.status in ("queued", "running"):
            continue
        trial = db.get(Trial, r.trial_id) if r.trial_id else None
        dead = (
            job is None
            or job.status in ("failed", "cancelled")
            or trial is None
            or (r.kind == "model" and trial.status in ("failed", "cancelled"))
        )
        if dead:
            _delete_object(r.stored_path)
            db.delete(r)
            n += 1
    if n:
        db.commit()
    return n


# ------------------------------------------------------------ ONNX checks

_onnx_lock = threading.Lock()
_onnx_pool: ThreadPoolExecutor | None = None
_onnx_inflight: set[str] = set()


def schedule_onnx_verification(artifact_id: str) -> None:
    """Queue one ONNX check on the bounded background pool (never on a request thread)."""
    global _onnx_pool  # noqa: PLW0603
    with _onnx_lock:
        if artifact_id in _onnx_inflight:
            return
        if _onnx_pool is None:
            _onnx_pool = ThreadPoolExecutor(
                max_workers=get_settings().agent_onnx_concurrency, thread_name_prefix="onnx-check"
            )
        _onnx_inflight.add(artifact_id)
        _onnx_pool.submit(_run_onnx_check, artifact_id)


def reset_onnx_pool() -> None:
    """Tests: drop the pool so a new setting takes effect."""
    global _onnx_pool  # noqa: PLW0603
    with _onnx_lock:
        pool, _onnx_pool = _onnx_pool, None
        _onnx_inflight.clear()
    if pool is not None:
        pool.shutdown(wait=True)


def resume_onnx_checks(db: Session) -> int:
    """After a restart: queue the checks that were pending and nobody is running."""
    ids = db.scalars(select(AgentArtifact.id).where(AgentArtifact.status == "pending")).all()
    for i in ids:
        schedule_onnx_verification(i)
    return len(ids)


def _run_onnx_check(artifact_id: str) -> None:
    from pycaret_server.agents.onnx_check import OnnxVerdict, verify_onnx_file
    from pycaret_server.db import session as _sess
    from pycaret_server.storage import get_object_store

    try:
        with _sess.session_factory() as db:
            art = db.get(AgentArtifact, artifact_id)
            if art is None or art.status != "pending":
                return
            uri, trial_id = art.stored_path, art.trial_id
            fd, path = tempfile.mkstemp(suffix=".onnx", dir=_scratch())
            try:
                with os.fdopen(fd, "wb") as fh, get_object_store().open(uri) as src:
                    while chunk := src.read(1 << 20):
                        fh.write(chunk)
                verdict = verify_onnx_file(path)
            except Exception:  # noqa: BLE001
                verdict = OnnxVerdict("unverified", "This server could not check the file.")
            finally:
                try:
                    os.unlink(path)
                except OSError:
                    pass
            res = db.execute(
                update(AgentArtifact)
                .where(AgentArtifact.id == artifact_id, AgentArtifact.status == "pending")
                .values(status=verdict.status, detail=verdict.detail or None)
                .execution_options(synchronize_session=False)
            )
            if res.rowcount and trial_id:
                trial = db.get(Trial, trial_id)
                if trial is not None:
                    p = dict(trial.params or {})
                    ag = dict(p.get("_agent") or {})
                    ag["onnx"] = verdict.status
                    p["_agent"] = ag
                    trial.params = p
            db.commit()
    except Exception:  # noqa: BLE001
        _log.exception("ONNX check of %s failed", artifact_id)
    finally:
        with _onnx_lock:
            _onnx_inflight.discard(artifact_id)


def _scratch() -> str | None:
    root = get_settings().artifact_dir / "agent-tmp"
    try:
        root.mkdir(parents=True, exist_ok=True)
        return str(root)
    except OSError:
        return None
