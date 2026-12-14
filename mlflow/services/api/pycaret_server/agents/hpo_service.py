"""Compute agents as optimization workers.

A model study sent to an agent becomes one ``hpo_worker`` job per parallel slot. The agent claims a
job like any other, downloads the data, builds the objective locally and then pulls candidates:
``ask`` -> evaluate -> ``report`` / ``tell``, all job-scoped (a job can only touch the trials of
its own study) and under the same lease as training jobs. Studies whose workers all finished are
settled by the last ``finish``; a study whose agent vanished fails with ``hpo_worker_lost``.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import status
from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server.agents import signing
from pycaret_server.agents.auth import AgentPrincipal
from pycaret_server.config import get_settings
from pycaret_server.db import ComputeAgent, HpoStudy, HpoTrial, Job
from pycaret_server.errors import ApiError
from pycaret_server.hpo import runner, service

KIND = "hpo_worker"
API = "/api/v1/agent"
OPEN = ("queued", "running")


def _now() -> datetime:
    return datetime.now(UTC)


def _aware(dt: datetime | None) -> datetime | None:
    return dt if dt is None or dt.tzinfo else dt.replace(tzinfo=UTC)


def _missing() -> ApiError:
    return ApiError(status.HTTP_404_NOT_FOUND, "not_found", "not found")


def study_of(db: Session, job: Job) -> HpoStudy | None:
    sid = (job.payload or {}).get("study_id")
    return db.get(HpoStudy, sid) if isinstance(sid, str) else None


def own(db: Session, agent: AgentPrincipal, job_id: str) -> tuple[Job, HpoStudy]:
    """The running worker job of ``agent`` and its study, else 404."""
    job = db.get(Job, job_id)
    if job is None or job.kind != KIND or job.agent_id != agent.id:
        raise _missing()
    study = study_of(db, job)
    if study is None or study.workspace_id != agent.workspace_id:
        raise _missing()
    return job, study


def describe(db: Session, agent: AgentPrincipal, job: Job) -> dict[str, Any]:
    """What a worker needs to start: the study spec and, for model studies, a data URL."""
    study = study_of(db, job)
    if study is None or study.workspace_id != agent.workspace_id:
        raise ApiError(status.HTTP_409_CONFLICT, "agent_job_unusable", "the job has no study")
    if study.status in ("cancelled", "failed", "completed"):
        raise ApiError(status.HTTP_409_CONFLICT, "agent_job_unusable", "the study already ended")
    payload = dict(job.payload or {})
    data = None
    path = payload.get("data_source_path")
    if path:
        from pycaret_server.agents.service import AGENT_DATA_PATH
        from pycaret_server.datasources.uploads import authorize_upload

        if not authorize_upload(str(path), study.workspace_id, db=db):
            raise ApiError(
                status.HTTP_409_CONFLICT, "agent_job_unusable", "the dataset of this study could not be read"
            )
        payload["data_source_path"] = AGENT_DATA_PATH
        data = {"url": signing.sign_path(f"{API}/jobs/{job.id}/data", agent.id, job.id, "data"), "format": "csv"}
    s = get_settings()
    return {
        "kind": KIND,
        "job_id": job.id,
        "model_id": payload.get("model_id"),
        "payload": payload,
        "study": {"id": study.id, "name": study.name, "spec": service.spec_of(study).to_json()},
        "data": data,
        "heartbeat_interval_seconds": max(5, s.agent_heartbeat_timeout_seconds // 6),
        "lease_seconds": s.agent_heartbeat_timeout_seconds,
    }


def heartbeat(db: Session, agent: AgentPrincipal, job: Job, study: HpoStudy) -> dict[str, Any]:
    stopped = job.status != "running" or job.locked_by != f"agent:{agent.id}" or study.status != "running"
    if stopped:
        return {"cancel": True, "status": job.status}
    job.heartbeat_at = job.locked_at = _now()
    db.commit()
    return {"cancel": False, "status": job.status}


def _worker(agent: AgentPrincipal) -> str:
    return f"agent:{agent.id}"[:64]


def ask(db: Session, agent: AgentPrincipal, job_id: str) -> dict[str, Any]:
    job, study = own(db, agent, job_id)
    if job.status != "running" or study.status != "running":
        return {"trial": None, "stop_reason": study.stop_reason or study.status}
    job.heartbeat_at = _now()
    row, reason = service.ask(db, study, worker=_worker(agent))
    return {"trial": service.trial_json(row) if row else None, "stop_reason": reason}


def _trial(db: Session, agent: AgentPrincipal, job_id: str, trial_id: str) -> HpoTrial:
    job, study = own(db, agent, job_id)
    row = db.get(HpoTrial, trial_id)
    if row is None or row.study_id != study.id or row.worker != _worker(agent):
        raise _missing()
    job.heartbeat_at = _now()
    return row


def report(db: Session, agent: AgentPrincipal, job_id: str, trial_id: str, step: Any, value: Any) -> dict[str, Any]:
    return {"should_prune": service.report(db, _trial(db, agent, job_id, trial_id), step, value)}


def tell(db: Session, agent: AgentPrincipal, job_id: str, trial_id: str, body: dict[str, Any]) -> dict[str, Any]:
    row = _trial(db, agent, job_id, trial_id)
    state = body.get("state", "complete")
    if state == "pruned":
        service.tell_pruned(db, row)
    elif state == "fail":
        service.tell_failed(db, row, str(body.get("error") or "")[:300] or None)
    else:
        if body.get("values") is None:
            raise ApiError(422, "hpo_values_invalid", "values are required for a finished trial", count=1)
        service.tell(db, row, body["values"], body.get("metrics"))
    db.refresh(row)
    return service.trial_json(row)


def finish(db: Session, agent: AgentPrincipal, job_id: str, body: dict[str, Any]) -> dict[str, Any]:
    """The worker is done (budget used, grid exhausted, cancelled, or it could not start)."""
    job, study = own(db, agent, job_id)
    if job.status == "running":
        job.status = "failed" if body.get("error") else "succeeded"
        job.error = str(body.get("error") or "")[:500] or None
        job.finished_at = _now()
        _remember(job, body)
        db.commit()
    _settle_if_last(db, study.id)
    return {"ok": True}


def _remember(job: Job, body: dict[str, Any]) -> None:
    payload = dict(job.payload or {})
    payload["reason"] = body.get("reason")
    payload["error"] = str(body.get("error") or "")[:300] or None
    job.payload = payload


def _open_jobs(db: Session, study_id: str) -> list[Job]:
    rows = db.scalars(select(Job).where(Job.kind == KIND, Job.status.in_(OPEN))).all()
    return [j for j in rows if (j.payload or {}).get("study_id") == study_id]


def _settle_if_last(db: Session, study_id: str) -> None:
    study = db.get(HpoStudy, study_id)
    if study is None or study.status not in ("running", "queued"):
        return
    if _open_jobs(db, study_id):
        return
    jobs = [j for j in db.scalars(select(Job).where(Job.kind == KIND)).all() if (j.payload or {}).get("study_id") == study_id]
    reasons = [(j.payload or {}).get("reason") for j in jobs]
    errors = [(j.payload or {}).get("error") for j in jobs if (j.payload or {}).get("error")]
    counts = service.counts(db, study_id)
    give_up = errors[0] if errors and counts["complete"] == 0 and "worker_lost" not in reasons else None
    runner.settle(db, study_id, reasons, give_up)


def sweep(db: Session) -> int:
    """Fail worker jobs whose agent stopped answering or was removed; settle their studies."""
    s = get_settings()
    now = _now()
    stale_before = now - timedelta(seconds=s.agent_heartbeat_timeout_seconds)
    queue_cutoff = now - timedelta(seconds=s.agent_queue_timeout_seconds)
    failed = 0
    studies: set[str] = set()
    for job in db.scalars(select(Job).where(Job.kind == KIND, Job.status.in_(OPEN))).all():
        agent = db.get(ComputeAgent, job.agent_id) if job.agent_id else None
        lost = False
        if agent is None or agent.revoked_at is not None:
            lost = True
        elif job.status == "running":
            beat = _aware(job.heartbeat_at or job.locked_at or job.started_at)
            lost = beat is not None and beat < stale_before
        else:
            seen = _aware(agent.last_seen_at) or _aware(agent.created_at)
            lost = seen is not None and seen < queue_cutoff
        if not lost:
            continue
        job.status = "failed"
        job.error = "agent_lost"
        job.finished_at = now
        _remember(job, {"error": "hpo_worker_lost", "reason": "worker_lost"})
        studies.add((job.payload or {}).get("study_id") or "")
        failed += 1
    db.commit()
    for sid in studies:
        if sid:
            service.sweep_stale(db, sid)
            _settle_if_last(db, sid)
    return failed
