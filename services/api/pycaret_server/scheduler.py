"""In-process background scheduler for periodic platform jobs.

Backed by ``apscheduler.schedulers.background.BackgroundScheduler`` — runs
inside the FastAPI process. No Redis / Celery required for v1; if you need
multi-worker concurrency, swap to a queue-backed orchestrator at the
``RunOrchestrator`` boundary (the schedule definitions stay the same).

Two job kinds today:

- ``drift_monitor``  — periodically snapshots prediction-log distributions
  vs. each deployment's baseline and writes a ``DriftReport`` row when
  drift is detected.
- ``retrain``        — re-runs a configured experiment on its current data
  source so the deployed model stays fresh.
- ``deployment_retrain`` — guarded retrain of a deployment: re-runs its
  Pipeline Studio recipe on the latest dataset version and promotes only
  when the candidate beats the current model (``pycaret_server.retraining``).

Schedules live in the ``scheduled_jobs`` table; the scheduler hydrates
from that table at startup. Additions / deletions go through the
``ScheduledJob`` SQLAlchemy model + the API routes.
"""

from __future__ import annotations

import functools
import logging
import re
import threading
from datetime import UTC, datetime
from typing import Any

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger
from sqlalchemy import select

from pycaret_server.db import ScheduledJob, get_session

_log = logging.getLogger(__name__)

class _LeaderGatedScheduler(BackgroundScheduler):
    """Every job it runs fires only on the replica that holds the scheduler lease."""

    def add_job(self, func, trigger=None, args=None, kwargs=None, id=None, **kw):  # noqa: A002
        from pycaret_server.scheduler_lock import gate_scheduler_job

        if callable(func):
            func = gate_scheduler_job(func, id or getattr(func, "__name__", "job"))
        return super().add_job(func, trigger, args, kwargs, id, **kw)


# Single in-process scheduler. Lazily created on first ``get_scheduler()``.
_scheduler: BackgroundScheduler | None = None
_lock = threading.Lock()


def get_scheduler() -> BackgroundScheduler:
    """Return the process-singleton APScheduler instance, started lazily."""
    global _scheduler
    with _lock:
        if _scheduler is None:
            from pycaret_server.config import get_settings

            # Every job fires only on the replica holding the leader lease
            # (``pycaret_server.leader``: Redis or DB lease, see _LeaderGatedScheduler).
            _scheduler = _LeaderGatedScheduler(timezone="UTC")
            # ``PYCARET_SCHEDULER_ENABLED=false`` (API pods behind a separate
            # scheduler Deployment): jobs are still registered, so the API's
            # bookkeeping works, but nothing fires in this process.
            enabled = get_settings().scheduler_enabled
            _scheduler.start(paused=not enabled)
            _log.info("Scheduler started%s.", "" if enabled else " paused (scheduler_enabled=false)")
        return _scheduler


def shutdown_scheduler() -> None:
    """For test fixtures + reload mode."""
    global _scheduler
    with _lock:
        if _scheduler is not None:
            try:
                _scheduler.shutdown(wait=False)
            except Exception:  # noqa: BLE001 — never block shutdown on the scheduler
                pass
            _scheduler = None


# ----------------------------------------------------------------- registry


def register_jobs_from_db() -> int:
    """Hydrate the scheduler from ``ScheduledJob`` rows. Returns count loaded."""
    sched = get_scheduler()
    with get_session() as s:
        rows = s.query(ScheduledJob).filter(ScheduledJob.enabled.is_(True)).all()
        n = 0
        for row in rows:
            try:
                _add_to_scheduler(sched, row)
                n += 1
            except Exception as exc:  # noqa: BLE001
                _log.exception("failed to schedule job %s: %s", row.id, exc)
    try:
        from pycaret_server.pred_schedules.jobs import register_from_db

        n += register_from_db()
    except Exception:  # noqa: BLE001 - the other schedules are already loaded
        _log.exception("failed to load scheduled predictions")
    try:
        from pycaret_server.analyst_reports.jobs import register_from_db as register_reports

        n += register_reports()
    except Exception:  # noqa: BLE001
        _log.exception("failed to load scheduled reports")
    try:
        from pycaret_server.drivers.digest import register_from_db as register_digests

        n += register_digests()
    except Exception:  # noqa: BLE001
        _log.exception("failed to load saved summaries")
    return n


#: APScheduler id of the periodic resync from ``scheduled_jobs``.
RECONCILE_JOB_ID = "system:scheduled-jobs-reconcile"
#: ``ScheduledJob`` ids this process scheduled, with what they were scheduled as.
_db_jobs: dict[str, tuple[str, str]] = {}


def _fingerprint(row: ScheduledJob) -> tuple[str, str]:
    import json

    return (str(row.kind), json.dumps(row.schedule or {}, sort_keys=True, default=str))


def reconcile_jobs_from_db() -> tuple[int, int]:
    """Bring the live scheduler in line with ``scheduled_jobs``: ``(added_or_changed, removed)``.

    A schedule created, edited or deleted through another replica's API only
    reaches this process's scheduler through the table, so the process that
    runs the jobs re-reads it every minute. Idempotent; safe on every replica.
    """
    sched = get_scheduler()
    with get_session() as s:
        rows = s.query(ScheduledJob).filter(ScheduledJob.enabled.is_(True)).all()
        wanted = {row.id: row for row in rows}
        changed = 0
        for job_id, row in wanted.items():
            fp = _fingerprint(row)
            if _db_jobs.get(job_id) == fp and sched.get_job(job_id) is not None:
                continue
            try:
                _add_to_scheduler(sched, row)
                changed += 1
            except Exception as exc:  # noqa: BLE001
                _log.warning("reconcile: cannot schedule job %s: %s", job_id, exc)
    removed = 0
    for job_id in [j for j in list(_db_jobs) if j not in wanted]:
        try:
            sched.remove_job(job_id)
        except Exception:  # noqa: BLE001 - already gone
            pass
        _db_jobs.pop(job_id, None)
        removed += 1
    return changed, removed


def run_reconcile() -> None:
    try:
        reconcile_jobs_from_db()
    except Exception:  # noqa: BLE001 - the next tick retries
        _log.exception("scheduled-jobs reconcile failed")


def schedule_reconcile() -> None:
    """Resync ``scheduled_jobs`` every minute (multi-replica installs)."""
    get_scheduler().add_job(
        run_reconcile,
        IntervalTrigger(seconds=60),
        id=RECONCILE_JOB_ID,
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )


def schedule_job(job: ScheduledJob) -> None:
    """Add or replace a job in the live scheduler."""
    sched = get_scheduler()
    try:
        sched.remove_job(job.id)
    except Exception:  # noqa: BLE001 — job not yet scheduled
        pass
    if job.enabled:
        _add_to_scheduler(sched, job)


def unschedule_job(job_id: str) -> None:
    _db_jobs.pop(job_id, None)
    sched = get_scheduler()
    try:
        sched.remove_job(job_id)
    except Exception:  # noqa: BLE001 — already gone
        pass


def _add_to_scheduler(sched: BackgroundScheduler, row: ScheduledJob) -> None:
    """Translate a ``ScheduledJob`` row into an APScheduler trigger."""
    handler = JOB_HANDLERS.get(row.kind)
    if handler is None:
        raise ValueError(f"unknown scheduled-job kind: {row.kind!r}")
    # With several API replicas only the lease holder runs a tick (scheduler_lock).
    from pycaret_server.scheduler_lock import leader_gate

    handler = leader_gate(handler)

    trigger: Any
    schedule = row.schedule or {}
    if schedule.get("interval_seconds"):
        trigger = IntervalTrigger(seconds=int(schedule["interval_seconds"]))
    elif schedule.get("cron"):
        trigger = CronTrigger.from_crontab(schedule["cron"], timezone="UTC")
    else:
        raise ValueError(f"scheduled job {row.id} has no interval_seconds or cron in schedule")

    sched.add_job(
        handler,
        trigger=trigger,
        id=row.id,
        kwargs={"job_id": row.id},
        replace_existing=True,
        misfire_grace_time=300,
    )
    _db_jobs[row.id] = _fingerprint(row)


#: ``last_error`` text written when a retrain tick cannot find its experiment.
_EXPERIMENT_MISSING = "experiment not found"
_EXC_PREFIX = re.compile(r"^([A-Za-z_][A-Za-z0-9_.]*(?:Error|Exception|Exit|Warning)): ")


def classify_last_error(
    last_status: str | None, last_error: str | None
) -> tuple[str | None, dict[str, Any]]:
    """Stable ``(code, params)`` for a job's last outcome, or ``(None, {})``.

    ``last_error`` is English prose written by the handlers (and by the
    drift/retrain services); the web app shows a translated sentence for the
    code and keeps the raw text as the technical detail. Codes (snake_case):

    ``schedule_experiment_missing``
        a retrain tick found its experiment deleted.
    ``schedule_run_failed``
        the tick raised; ``error_type`` is the exception class when known.
    ``schedule_skipped``
        the tick ran but had nothing to do (``last_error`` says why).
    """
    if last_status == "skipped":
        return "schedule_skipped", {}
    if last_status != "error":
        return None, {}
    text = (last_error or "").strip()
    if text == _EXPERIMENT_MISSING:
        return "schedule_experiment_missing", {}
    m = _EXC_PREFIX.match(text)
    return "schedule_run_failed", ({"error_type": m.group(1)} if m else {})


def _last_run_marker(job_id: str) -> tuple[datetime | None, str | None]:
    with get_session() as s:
        row = s.get(ScheduledJob, job_id)
        if row is None:
            return None, None
        return row.last_run_at, row.last_status


def _emit_schedule_failed(job_id: str, before: datetime | None) -> None:
    """Fire ``schedule.failed`` when this tick ended in error (best-effort)."""
    try:
        with get_session() as s:
            row = s.get(ScheduledJob, job_id)
            if row is None or row.last_status != "error" or row.last_run_at == before:
                return
            payload = {
                "workspace_id": row.workspace_id,
                "schedule_id": row.id,
                "kind": row.kind,
                "target_id": row.target_id,
                "error": row.last_error,
            }
        from pycaret_server.webhooks import fire_event_async

        fire_event_async("schedule.failed", payload)
    except Exception:  # noqa: BLE001 - a webhook must never break a tick
        _log.exception("could not emit schedule.failed for %s", job_id)


def _emits_schedule_failed(fn):
    """Wrap a job handler so a failed tick emits the ``schedule.failed`` webhook."""

    @functools.wraps(fn)
    def wrapper(job_id: str) -> None:
        before, _ = _last_run_marker(job_id)
        fn(job_id)
        _emit_schedule_failed(job_id, before)

    return wrapper


# ----------------------------------------------------------- job handlers


@_emits_schedule_failed
def run_drift_monitor(job_id: str) -> None:
    """Snapshot drift for the deployment configured on this job.

    Reads the most recent ``PredictionLog`` rows for the deployment's
    workspace, computes a simple distribution-shift score per numeric
    feature, and writes a ``DriftReport`` row. UI surfaces it in
    ``/workspaces/{ws}/drift`` automatically.
    """
    from pycaret_server.drift_monitor import check_drift

    with get_session() as s:
        job = s.get(ScheduledJob, job_id)
        if job is None or not job.enabled:
            return
        deployment_id = (job.target_id or "").strip()
        if not deployment_id:
            _log.warning("drift_monitor job %s has no target_id; skipping", job_id)
            return
        try:
            result = check_drift(s, deployment_id, job.created_by)
            job.last_run_at = datetime.now(UTC)
            # Nothing scored (too few values): say so instead of a silent "ok".
            job.last_status = "ok" if result.report is not None else "skipped"
            job.last_error = result.reason
        except Exception as exc:  # noqa: BLE001
            _log.exception("drift_monitor job %s failed", job_id)
            job.last_run_at = datetime.now(UTC)
            job.last_status = "error"
            job.last_error = f"{type(exc).__name__}: {exc}"
        s.commit()


@_emits_schedule_failed
def run_retrain(job_id: str) -> None:
    """Re-run a configured experiment using the currently-attached data source."""
    from pycaret_server.api.schemas import RunCreate
    from pycaret_server.db import Experiment
    from pycaret_server.runs.dispatch import dispatch_run

    with get_session() as s:
        job = s.get(ScheduledJob, job_id)
        if job is None or not job.enabled:
            return
        experiment_id = (job.target_id or "").strip()
        if not experiment_id:
            _log.warning("retrain job %s has no target_id; skipping", job_id)
            return
        exp = s.get(Experiment, experiment_id)
        if exp is None:
            _log.warning("retrain job %s: experiment %s missing", job_id, experiment_id)
            job.last_status = "error"
            job.last_error = _EXPERIMENT_MISSING
            job.last_run_at = datetime.now(UTC)
            s.commit()
            return

        spec = job.spec or {}
        body = RunCreate(
            plan=spec.get("plan", "compare"),
            model_id=spec.get("model_id"),
            plan_params=spec.get("plan_params"),
            sklearn_dataset=spec.get("sklearn_dataset"),
            data_source_id=spec.get("data_source_id")
            or (None if spec.get("sklearn_dataset") else exp.data_source_id),
        )
        try:
            # A replay of a recipe-aware run keeps its recipes: it needs the
            # pipeline it was built from (``spec.pipeline_spec_id``). Without
            # it ``trial_entries`` is refused instead of training the base.
            from pycaret_server.db import PipelineSpec

            spec_id = spec.get("pipeline_spec_id")
            pipeline_spec = s.get(PipelineSpec, spec_id) if spec_id else None
            if pipeline_spec is not None and pipeline_spec.experiment_id != exp.id:
                pipeline_spec = None
            # Phase 0 attribution: scheduled runs are tagged so the Run
            # detail page can render "triggered by schedule <name>".
            run = dispatch_run(
                s,
                exp,
                body,
                user_id=job.created_by,
                triggered_by="schedule",
                triggered_by_id=job_id,
                pipeline_spec=pipeline_spec,
            )
            job.last_run_at = datetime.now(UTC)
            job.last_status = "ok"
            job.last_run_run_id = run.id
            job.last_error = None
        except Exception as exc:  # noqa: BLE001
            _log.exception("retrain job %s failed", job_id)
            job.last_run_at = datetime.now(UTC)
            job.last_status = "error"
            job.last_error = f"{type(exc).__name__}: {exc}"
        s.commit()


def _spawn_worker_job(
    *,
    job_id: str,
    job_kind: str,
    payload: dict,
) -> None:
    """Phase 9: scheduled tick that produces a worker Job.

    For ``drift_check`` / ``batch_predict`` / ``dataset_refresh`` the
    schedule's "work" is just to enqueue a Job row that the worker
    handler executes asynchronously. Marks the schedule's bookkeeping
    fields on its way out so the UI shows green/red status.
    """
    from pycaret_server.config import get_settings
    from pycaret_server.db import Job

    settings = get_settings()
    with get_session() as s:
        sched = s.get(ScheduledJob, job_id)
        if sched is None or not sched.enabled:
            return
        try:
            job = Job(
                kind=job_kind,
                status="queued",
                payload=payload,
                queue="default",
                correlation_id=job_id,
            )
            s.add(job)
            s.commit()
            s.refresh(job)
            if settings.runs_backend == "redis":
                try:
                    from pycaret_server.runs.queue_redis import enqueue_job

                    enqueue_job(job.id, queue=job.queue, redis_url=settings.redis_url)
                except Exception:  # noqa: BLE001
                    pass
            else:
                # Inprocess: run synchronously via the worker handler
                # registry so the user sees results without standing up
                # a separate worker container.
                from pycaret_server.worker import _HANDLERS  # noqa: PLC2701

                handler = _HANDLERS.get(job_kind)
                if handler is not None:
                    handler(job, s)
            sched.last_run_at = datetime.now(UTC)
            sched.last_status = "ok"
            sched.last_error = None
        except Exception as exc:  # noqa: BLE001
            _log.exception("%s job %s failed", job_kind, job_id)
            sched.last_run_at = datetime.now(UTC)
            sched.last_status = "error"
            sched.last_error = f"{type(exc).__name__}: {exc}"
        s.commit()


@_emits_schedule_failed
def run_drift_check(job_id: str) -> None:
    """Phase 9: scheduled drift-rule evaluation across a workspace.

    The target_id is the workspace id. Pulls every enabled AlertRule
    in the workspace and evaluates it; delivery (Slack/email/webhook)
    fires for each fired rule.
    """
    with get_session() as s:
        sched = s.get(ScheduledJob, job_id)
    if sched is None or not sched.enabled:
        return
    workspace_id = (sched.target_id or "").strip()
    spec = sched.spec or {}
    _spawn_worker_job(
        job_id=job_id,
        job_kind="drift_check",
        payload={**spec, "workspace_id": workspace_id},
    )


@_emits_schedule_failed
def run_batch_predict(job_id: str) -> None:
    """Phase 9: scheduled batch-predict. Target is the deployment id;
    spec carries ``input_data_source_id`` (and any other knobs)."""
    with get_session() as s:
        sched = s.get(ScheduledJob, job_id)
    if sched is None or not sched.enabled:
        return
    deployment_id = (sched.target_id or "").strip()
    spec = sched.spec or {}
    _spawn_worker_job(
        job_id=job_id,
        job_kind="batch_predict",
        payload={**spec, "deployment_id": deployment_id},
    )


@_emits_schedule_failed
def run_dataset_refresh(job_id: str) -> None:
    """Phase 9: scheduled DataSource re-introspection. Target is the
    data_source id."""
    with get_session() as s:
        sched = s.get(ScheduledJob, job_id)
    if sched is None or not sched.enabled:
        return
    data_source_id = (sched.target_id or "").strip()
    spec = sched.spec or {}
    _spawn_worker_job(
        job_id=job_id,
        job_kind="dataset_refresh",
        payload={**spec, "data_source_id": data_source_id},
    )


@_emits_schedule_failed
def run_deployment_retrain(job_id: str) -> None:
    """Guarded retrain tick: dispatch the deployment's recipe, promote only on a win.

    Target is the deployment id. See ``pycaret_server.retraining``; every tick
    leaves a ``RetrainDecision`` row (pending / promoted / kept / failed /
    skipped). Tests drive this function directly instead of waiting on the
    trigger.
    """
    from pycaret_server.retraining import start_retrain

    with get_session() as s:
        job = s.get(ScheduledJob, job_id)
        if job is None or not job.enabled:
            return
        try:
            decision = start_retrain(s, job)
            job.last_status = "error" if decision.status == "failed" else "ok"
            job.last_error = decision.reason if decision.status == "failed" else None
            job.last_run_run_id = decision.run_id or job.last_run_run_id
        except Exception as exc:  # noqa: BLE001
            _log.exception("deployment_retrain job %s failed", job_id)
            s.rollback()
            job = s.get(ScheduledJob, job_id)
            if job is None:
                return
            job.last_status = "error"
            job.last_error = f"{type(exc).__name__}: {exc}"
        job.last_run_at = datetime.now(UTC)
        s.commit()


@_emits_schedule_failed
def run_notebook_run(job_id: str) -> None:
    """Scheduled notebook job: queue a parameterised run on a compute agent (never on this host)."""
    from pycaret_server.db import Notebook, ScheduledJob as _SJ
    from pycaret_server.notebooks import jobs as nb_jobs

    with get_session() as s:
        sched = s.get(_SJ, job_id)
        if sched is None or not sched.enabled:
            return
        spec = sched.spec or {}
        nb = s.get(Notebook, sched.target_id or "")
        status_text, err = "ok", None
        run_id = None
        try:
            if nb is None:
                raise ValueError("notebook not found")
            run = nb_jobs.submit_run(
                s, nb=nb, user_id=sched.created_by or nb.created_by, parameters=spec.get("parameters"),
                version=spec.get("version"), agent_id=spec.get("agent_id"), trigger="schedule",
                schedule_id=sched.id,
            )
            run_id = run.id
        except Exception as exc:  # noqa: BLE001 - recorded on the schedule, next tick retries
            s.rollback()
            status_text, err = "error", f"{type(exc).__name__}: {getattr(exc, 'detail', None) or exc}"[:500]
        sched = s.get(_SJ, job_id)
        if sched is not None:
            sched.last_run_at = datetime.now(UTC)
            sched.last_status = status_text
            sched.last_error = err
            sched.last_run_run_id = run_id
            s.commit()


@_emits_schedule_failed
def run_pipedag(job_id: str) -> None:
    """Schedule trigger of a DAG pipeline: target is the pipeline id (``pipedag.triggers``)."""
    from pycaret_server.pipedag.triggers import run_schedule_tick

    run_schedule_tick(job_id)


def run_model_monitor(job_id: str) -> None:
    """Monitoring v2 tick: compute the deployment's due windows and evaluate its alert rules.

    Target is the deployment id (see ``pycaret_server.monitor2.engine``).
    """
    from pycaret_server.monitor2.engine import run_monitor

    with get_session() as s:
        job = s.get(ScheduledJob, job_id)
        if job is None or not job.enabled:
            return
        deployment_id = (job.target_id or "").strip()
        try:
            result = run_monitor(s, deployment_id)
            job = s.get(ScheduledJob, job_id)
            if job is None:
                return
            job.last_status = "ok" if result.get("status") == "ok" else "skipped"
            job.last_error = result.get("reason")
        except Exception as exc:  # noqa: BLE001 - stored on the job; the next tick retries
            _log.exception("model_monitor job %s failed", job_id)
            s.rollback()
            job = s.get(ScheduledJob, job_id)
            if job is None:
                return
            job.last_status = "error"
            job.last_error = f"{type(exc).__name__}: {exc}"[:2000]
        job.last_run_at = datetime.now(UTC)
        s.commit()


@_emits_schedule_failed
def run_feature_materialize(job_id: str) -> None:
    """Refresh a feature view's online store (target = the feature view id).

    The outcome is recorded on a ``FeatureMaterialization`` row and on the
    view (freshness); a failed refresh keeps the previous online values.
    """
    from pycaret_server.db import FeatureView
    from pycaret_server.featstore.online import materialize

    with get_session() as s:
        job = s.get(ScheduledJob, job_id)
        if job is None or not job.enabled:
            return
        view = s.get(FeatureView, (job.target_id or "").strip())
        if view is None or view.status != "active" or not view.online_enabled:
            job.last_run_at = datetime.now(UTC)
            job.last_status = "skipped"
            job.last_error = "feature view not found or not served online"
            s.commit()
            return
        creator = job.created_by
        outcome = materialize(s, view, trigger="schedule", user_id=creator)
        job = s.get(ScheduledJob, job_id)
        if job is None:
            return
        job.last_run_at = datetime.now(UTC)
        if outcome.error is None:
            job.last_status = "ok"
            job.last_error = None
        else:
            job.last_status = "error"
            job.last_error = f"{outcome.error.code}: {outcome.error.detail}"
        s.commit()


@_emits_schedule_failed
def run_data_validation(job_id: str) -> None:
    """Scheduled run of a data validation suite (target = the suite id)."""
    from pycaret_server.dataval.service import run_scheduled

    run_scheduled(job_id)


@_emits_schedule_failed
def run_data_contract_check(job_id: str) -> None:
    """Scheduled check of a stored data contract (target = the contract id)."""
    from pycaret_server.contracts.service import run_scheduled

    run_scheduled(job_id)


@_emits_schedule_failed
def run_fairness_check(job_id: str) -> None:
    """Check the fairness of a deployment's recent decisions (`fairness.monitor`)."""
    from pycaret_server.fairness.monitor import run_check

    with get_session() as s:
        job = s.get(ScheduledJob, job_id)
        if job is None or not job.enabled:
            return
        deployment_id = (job.target_id or "").strip()
        try:
            result = run_check(s, deployment_id, job.spec, source="scheduled")
            job.last_run_at = datetime.now(UTC)
            job.last_status = "ok" if result.check is not None else "skipped"
            job.last_error = result.reason
        except Exception as exc:  # noqa: BLE001
            _log.exception("fairness_check job %s failed", job_id)
            s.rollback()
            job = s.get(ScheduledJob, job_id)
            if job is None:
                return
            job.last_run_at = datetime.now(UTC)
            job.last_status = "error"
            job.last_error = f"{type(exc).__name__}: {exc}"
        s.commit()


@_emits_schedule_failed
def run_validation_monitor(job_id: str) -> None:
    """Monthly / quarterly monitoring report of a deployment (``pycaret_server.valreport``)."""
    from pycaret_server.valreport.service import run_scheduled

    run_scheduled(job_id)


@_emits_schedule_failed
def run_agent_trigger(job_id: str) -> None:
    """A schedule trigger of an AI agent (``agent_runtime.triggers``)."""
    from pycaret_server.agent_runtime.triggers import run_schedule_tick

    run_schedule_tick(job_id)


def run_materialize(job_id: str) -> None:
    """Scheduled run of a materialisation: a saved query or pivot kept as a dataset (requests-materialize)."""
    from pycaret_server.requests.jobs import run_scheduled

    run_scheduled(job_id)


JOB_HANDLERS = {
    "drift_monitor": run_drift_monitor,
    "retrain": run_retrain,
    "drift_check": run_drift_check,
    "batch_predict": run_batch_predict,
    "dataset_refresh": run_dataset_refresh,
    "deployment_retrain": run_deployment_retrain,
    "validation_monitor": run_validation_monitor,
    "fairness_check": run_fairness_check,
    "data_validation": run_data_validation,
    "data_contract_check": run_data_contract_check,
    "feature_materialize": run_feature_materialize,
    "model_monitor": run_model_monitor,
    "pipedag_run": run_pipedag,
    "notebook_run": run_notebook_run,
    # agents-ship: schedule triggers of AI agents.
    "agent_trigger": run_agent_trigger,
    "materialize": run_materialize,
}


# ------------------------------------------------------------ system jobs

#: APScheduler id of the built-in demo purge (not a ``ScheduledJob`` row).
DEMO_PURGE_JOB_ID = "system:demo-purge"


def run_demo_purge() -> None:
    """Delete demo accounts past their expiry + grace period (``pycaret_server.demo``)."""
    from pycaret_server.demo import purge_expired

    try:
        purge_expired()
    except Exception:  # noqa: BLE001 - the next tick retries
        _log.exception("demo purge failed")


def schedule_demo_purge() -> None:
    """Run :func:`run_demo_purge` every ``PYCARET_DEMO_PURGE_INTERVAL_MINUTES``.

    Registered even while the demo is switched off, so accounts created
    before an operator turned it off are still cleaned up. The purge is
    idempotent, so several API processes running it is harmless.
    """
    from pycaret_server.config import get_settings

    get_scheduler().add_job(
        run_demo_purge,
        IntervalTrigger(minutes=get_settings().demo_purge_interval_minutes),
        id=DEMO_PURGE_JOB_ID,
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )


#: APScheduler id of the compute-agent sweep (requeue / fail jobs of silent agents).
AGENT_SWEEP_JOB_ID = "system:agent-sweep"


def run_agent_sweep() -> None:
    from pycaret_server.agents.service import sweep
    from pycaret_server.db import session as _sess

    try:
        with _sess.session_factory() as db:
            sweep(db)
    except Exception:  # noqa: BLE001 - the next tick retries
        _log.exception("agent sweep failed")


def schedule_agent_sweep() -> None:
    from pycaret_server.config import get_settings

    get_scheduler().add_job(
        run_agent_sweep,
        IntervalTrigger(seconds=get_settings().agent_sweep_interval_seconds),
        id=AGENT_SWEEP_JOB_ID,
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )


#: APScheduler id of the partition sweep (requeue partitions whose lease expired).
SCALE_SWEEP_JOB_ID = "system:scale-sweep"


def run_scale_sweep() -> None:
    from pycaret_server.db import session as _sess
    from pycaret_server.scale.batch import sweep

    try:
        with _sess.session_factory() as db:
            sweep(db)
    except Exception:  # noqa: BLE001 - the next tick retries
        _log.exception("scale sweep failed")


def schedule_scale_sweep() -> None:
    from pycaret_server.config import get_settings

    get_scheduler().add_job(
        run_scale_sweep,
        IntervalTrigger(seconds=get_settings().scale_sweep_interval_seconds),
        id=SCALE_SWEEP_JOB_ID,
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )


#: APScheduler id of the public-share clean-up (expired images, old revoked rows, stuck renders).
SHARE_PURGE_JOB_ID = "system:share-purge"


def run_share_purge() -> None:
    from pycaret_server.sharing.jobs import purge

    try:
        purge()
    except Exception:  # noqa: BLE001 - the next tick retries
        _log.exception("share purge failed")


def schedule_share_purge() -> None:
    """Run :func:`run_share_purge` every ``PYCARET_SHARE_PURGE_INTERVAL_MINUTES``."""
    from pycaret_server.config import get_settings

    get_scheduler().add_job(
        run_share_purge,
        IntervalTrigger(minutes=get_settings().share_purge_interval_minutes),
        id=SHARE_PURGE_JOB_ID,
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )


#: APScheduler id of the per-workspace audit retention sweep.
AUDIT_RETENTION_JOB_ID = "system:audit-retention"


def run_audit_retention() -> None:
    from pycaret_server.audit_export import apply_retention

    try:
        apply_retention()
    except Exception:  # noqa: BLE001 - the next tick retries
        _log.exception("audit retention failed")


def schedule_audit_retention() -> None:
    """Run :func:`run_audit_retention` every ``PYCARET_AUDIT_RETENTION_INTERVAL_HOURS``."""
    from pycaret_server.config import get_settings

    get_scheduler().add_job(
        run_audit_retention,
        IntervalTrigger(hours=get_settings().audit_retention_interval_hours),
        id=AUDIT_RETENTION_JOB_ID,
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )


#: APScheduler id of the audit-stream shipper (syslog / HTTP / S3 Object Lock).
AUDIT_SINKS_JOB_ID = "system:audit-sinks"


def run_audit_sinks() -> None:
    from pycaret_server.govern2.sinks import run_all

    try:
        run_all()
    except Exception:  # noqa: BLE001 - the next tick retries
        _log.exception("audit streams failed")


def schedule_audit_sinks() -> None:
    from pycaret_server.config import get_settings

    get_scheduler().add_job(
        run_audit_sinks,
        IntervalTrigger(seconds=get_settings().audit_sink_interval_seconds),
        id=AUDIT_SINKS_JOB_ID,
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )


#: APScheduler id of the LLM endpoints maintenance (stale reservations, old usage rows).
LLM_MAINTENANCE_JOB_ID = "system:llm-endpoints-maintenance"


def run_llm_maintenance() -> None:
    """Sweep stale budget reservations and prune old usage rows (idempotent)."""
    from pycaret_server.llm_endpoints.core import run_maintenance
    from pycaret_server.llm_eval.service import reap_stale as reap_eval
    from pycaret_server.llm_vs.service import reap_stale

    run_maintenance()
    try:
        reap_stale()
    except Exception:  # noqa: BLE001 - the next tick retries
        logging.getLogger(__name__).exception("llm-vs maintenance failed")
    try:
        reap_eval()
    except Exception:  # noqa: BLE001 - the next tick retries
        logging.getLogger(__name__).exception("llm-eval maintenance failed")


def schedule_llm_maintenance() -> None:
    """Run :func:`run_llm_maintenance` every 5 minutes while LLM endpoints are enabled."""
    from pycaret_server.config import get_settings

    if not get_settings().llm_endpoints_enabled:
        return
    get_scheduler().add_job(
        run_llm_maintenance,
        IntervalTrigger(minutes=5),
        id=LLM_MAINTENANCE_JOB_ID,
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )


#: APScheduler id of the data freshness check (sources that set a freshness limit).
FRESHNESS_JOB_ID = "system:data-freshness"


def run_freshness_check() -> None:
    """Alert on sources that are older than their ``freshness_sla_hours`` (once per outage)."""
    from pycaret_server.data_refresh import check_freshness

    with get_session() as s:
        check_freshness(s)


def schedule_freshness_check() -> None:
    """Run :func:`run_freshness_check` every 10 minutes."""
    get_scheduler().add_job(
        run_freshness_check,
        IntervalTrigger(minutes=10),
        id=FRESHNESS_JOB_ID,
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )


#: APScheduler id of the GenAI ops maintenance (expired traces, interrupted judge jobs).
GENAI_MAINTENANCE_JOB_ID = "system:genai-maintenance"


def run_genai_maintenance() -> None:
    """Delete traces past their retention and fail judge jobs nothing works on (idempotent)."""
    from pycaret_server.genai.service import run_maintenance

    run_maintenance()


def schedule_genai_maintenance() -> None:
    """Run :func:`run_genai_maintenance` every 15 minutes while GenAI ops are enabled."""
    from pycaret_server.config import get_settings

    if not get_settings().genai_enabled:
        return
    get_scheduler().add_job(
        run_genai_maintenance,
        IntervalTrigger(minutes=15),
        id=GENAI_MAINTENANCE_JOB_ID,
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )


#: APScheduler id of the online evaluation job (judges on sampled live traces).
GENAI_ONLINE_JOB_ID = "system:genai-online"


def run_genai_online() -> None:
    """Score newly settled, sampled traces for every enabled online rule (idempotent)."""
    from pycaret_server.genai.online import run_tick

    run_tick()


def schedule_genai_online() -> None:
    """Run :func:`run_genai_online` every ``genai_online_interval_seconds``."""
    from pycaret_server.config import get_settings

    s = get_settings()
    if not (s.genai_enabled and s.genai_online_enabled):
        return
    get_scheduler().add_job(
        run_genai_online,
        IntervalTrigger(seconds=s.genai_online_interval_seconds),
        id=GENAI_ONLINE_JOB_ID,
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )


#: APScheduler id of the daily deletion of prediction records past their retention.
RECORD_RETENTION_JOB_ID = "system:record-retention"


def schedule_record_retention() -> None:
    """Delete prediction records older than each deployment's retention, daily.

    Only deployments with a retention set (EU compliance pack) are touched; the
    sweep is idempotent, so several API processes running it is harmless.
    """
    from pycaret_server.compliance.records import run_retention

    get_scheduler().add_job(
        run_retention,
        IntervalTrigger(hours=24),
        id=RECORD_RETENTION_JOB_ID,
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )


#: APScheduler id of the built-in ONVO subscription sync.
ONVO_SYNC_JOB_ID = "system:onvo-sync"


def run_onvo_sync() -> None:
    """Re-read live ONVO subscriptions (``pycaret_server.billing.onvo.sweep``)."""
    from pycaret_server.billing.onvo import sweep

    try:
        sweep()
    except Exception:  # noqa: BLE001 - the next tick retries
        _log.exception("onvo sync failed")


def schedule_onvo_sync() -> None:
    """Run :func:`run_onvo_sync` every ``PYCARET_ONVO_SYNC_INTERVAL_MINUTES``.

    Only while ONVO is configured. ONVO webhooks are hints, so this is what
    applies renewals and dashboard cancellations if a delivery is lost; it is
    idempotent (states are keyed by ONVO's ``updatedAt``).
    """
    from pycaret_server.config import get_settings

    settings = get_settings()
    if not settings.onvo_enabled:
        return
    get_scheduler().add_job(
        run_onvo_sync,
        IntervalTrigger(minutes=settings.onvo_sync_interval_minutes),
        id=ONVO_SYNC_JOB_ID,
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )


#: APScheduler id of the public status probe.
STATUS_PROBE_JOB_ID = "system:status-probe"


def run_status_probe() -> None:
    from pycaret_server import status_page

    try:
        status_page.run_probe()
    except Exception:  # noqa: BLE001 - the next tick retries
        _log.exception("status probe failed")


def schedule_status_probe() -> None:
    """Probe the public status components every 5 minutes."""
    get_scheduler().add_job(
        run_status_probe,
        IntervalTrigger(minutes=5),
        id=STATUS_PROBE_JOB_ID,
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )


#: APScheduler id of the notebook-server housekeeping tick (meter, idle shutdown, lost commands).
NOTEBOOK_REAPER_JOB_ID = "system:notebook-reaper"


def run_notebook_reaper() -> None:
    from pycaret_server.config import get_settings
    from pycaret_server.db import session as _sess
    from pycaret_server.notebooks import jobs as nb_jobs
    from pycaret_server.notebooks import servers

    if not get_settings().notebook_servers_enabled:
        return
    try:
        with _sess.session_factory() as db:
            servers.reap(db)
            nb_jobs.sweep_stale(db)
    except Exception:  # noqa: BLE001 - the next tick retries
        _log.exception("notebook reaper failed")


def schedule_notebook_reaper() -> None:
    from pycaret_server.config import get_settings

    s = get_settings()
    if not s.notebook_servers_enabled:
        return
    get_scheduler().add_job(
        run_notebook_reaper,
        IntervalTrigger(seconds=s.notebook_server_reap_interval_seconds),
        id=NOTEBOOK_REAPER_JOB_ID,
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )


#: APScheduler id of the periodic pricing of always-on resources and budget check.
COST_ACCRUAL_JOB_ID = "system:cost-accrual"


def run_cost_accrual() -> None:
    """Price deployments and notebook sessions up to now and raise budget alerts (idempotent)."""
    from pycaret_server.costs.budgets import evaluate_budgets
    from pycaret_server.costs.usage import accrue_always_on
    from pycaret_server.db import Workspace
    from pycaret_server.db import session as sess_mod

    try:
        with sess_mod.session_factory() as db:
            accrue_always_on(db)
            for ws_id in db.scalars(select(Workspace.id)).all():
                evaluate_budgets(db, ws_id)
    except Exception:  # noqa: BLE001 - the next tick retries
        _log.exception("cost accrual failed")


def schedule_cost_accrual() -> None:
    """Accrue serving and notebook cost every 15 minutes."""
    get_scheduler().add_job(
        run_cost_accrual,
        IntervalTrigger(minutes=15),
        id=COST_ACCRUAL_JOB_ID,
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )


#: APScheduler id of the cost-control idle stop of notebook sessions and notebook servers.
NOTEBOOK_IDLE_STOP_JOB_ID = "system:notebook-idle-stop"


def run_notebook_idle_stop() -> list[dict]:
    """Stop notebook sessions and servers idle longer than ``cost_notebook_idle_stop_hours``.

    Separate from the cost accrual so a pricing failure never keeps idle notebooks running.
    Returns what was stopped (empty when the setting is 0 = off).
    """
    from pycaret_server.config import get_settings
    from pycaret_server.db import session as sess_mod

    if not get_settings().cost_notebook_idle_stop_hours:
        return []
    try:
        from pycaret_server import seams
        from pycaret_server.costs.notebook_hook import stop_idle_sessions

        seams.install()  # registers the notebook-server stopper (idempotent)
        with sess_mod.session_factory() as db:
            return stop_idle_sessions(db)
    except Exception:  # noqa: BLE001 - the next tick retries
        _log.exception("notebook idle stop failed")
        return []


def schedule_notebook_idle_stop() -> bool:
    """Every 15 minutes, only when ``PYCARET_COST_NOTEBOOK_IDLE_STOP_HOURS`` is above 0."""
    from pycaret_server.config import get_settings

    if not get_settings().cost_notebook_idle_stop_hours:
        return False
    get_scheduler().add_job(
        run_notebook_idle_stop,
        IntervalTrigger(minutes=15),
        id=NOTEBOOK_IDLE_STOP_JOB_ID,
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )
    return True


#: APScheduler id of the RAG document-source sync tick.
RAG_SOURCES_JOB_ID = "system:rag-sources"


def run_rag_sources() -> None:
    """Sync the document sources that are due (a few per tick) and repair syncs a crash left running."""
    from pycaret_server.ragops import sources

    sources.reap_stale()
    sources.run_due()


def schedule_rag_sources() -> None:
    """Run :func:`run_rag_sources` every 5 minutes while RAG pipelines are enabled."""
    from pycaret_server.config import get_settings

    if not get_settings().ragops_enabled:
        return
    get_scheduler().add_job(
        run_rag_sources,
        IntervalTrigger(minutes=5),
        id=RAG_SOURCES_JOB_ID,
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )
