"""Run a study on the server: build the objective, then ask / evaluate / tell in threads.

A study is a ``Job`` of kind ``hpo_study`` (queue worker or in-process thread, like the
other long jobs). ``parallelism`` threads of the job each loop ask -> evaluate -> tell until
the budget, the timeout, an exhausted grid or a cancel stops them. Model studies evaluate
candidates with the engine's cross-validation objective on the data and split of the
source trial; ``external`` studies with a registered launcher (custom training jobs, see
``pycaret.core.hpo.interface``) launch a job per candidate. Without a launcher an external
study is driven by whoever calls ``ask`` / ``report`` / ``tell`` over REST.
"""

from __future__ import annotations

import logging
import threading
from concurrent.futures import Future, ThreadPoolExecutor
from datetime import UTC, datetime
from typing import Any

from pycaret.core.hpo.interface import LAUNCHERS, run_launched_trial
from pycaret.core.hpo.study import StudySpec
from pycaret.core.hpo.tabular import TrialPruned, measured_for
from sqlalchemy import update
from sqlalchemy.orm import Session

from pycaret_server.config import get_settings
from pycaret_server.db import HpoStudy, HpoTrial, Job, Run, Trial, get_session
from pycaret_server.errors import ApiError
from pycaret_server.hpo import service

_log = logging.getLogger(__name__)

JOB_KIND = "hpo_study"
#: Failed trials in a row, with nothing completed, after which a study gives up.
GIVE_UP_AFTER = 5


class _StudyFailed(Exception):
    def __init__(self, code: str, detail: str = "") -> None:
        super().__init__(code)
        self.code = code
        self.detail = detail


# ------------------------------------------------------------------- queueing


def enqueue(db: Session, study: HpoStudy) -> None:
    """Mark the study queued, create its queue row and submit it."""
    q = Job(kind=JOB_KIND, status="queued", payload={"study_id": study.id}, max_attempts=1)
    db.add(q)
    db.flush()
    study.job_id = q.id
    study.status = "queued"
    study.stop_reason = None
    study.error_code = None
    study.error_detail = None
    study.finished_at = None
    study.started_at = datetime.now(UTC)
    db.commit()
    submit(study.id, q.id)


_executor: ThreadPoolExecutor | None = None
_executor_lock = threading.Lock()


def _get_executor() -> ThreadPoolExecutor:
    global _executor
    with _executor_lock:
        if _executor is None:
            _executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="pyc-hpo")
        return _executor


def submit(study_id: str, job_id: str | None) -> Future | None:
    settings = get_settings()
    if settings.runs_backend == "redis" and job_id:
        try:
            from pycaret_server.runs.queue_redis import enqueue_job

            enqueue_job(job_id, queue="default", redis_url=settings.redis_url)
            return None
        except Exception:  # noqa: BLE001
            _log.warning("redis backend selected but enqueue failed; running in-process")
    return _get_executor().submit(run_inprocess, study_id, job_id)


def run_inprocess(study_id: str, job_id: str | None) -> None:
    session = get_session()
    try:
        q = session.get(Job, job_id) if job_id else None
        if q is not None:
            q.status = "running"
            q.started_at = datetime.now(UTC)
            q.attempts += 1
            session.commit()
        try:
            final = execute(study_id)
        except Exception:  # noqa: BLE001 - execute records its own failures
            _log.exception("hpo study %s crashed", study_id)
            final = "failed"
        if q is not None:
            q.status = "succeeded" if final in ("completed", "cancelled") else "failed"
            q.finished_at = datetime.now(UTC)
            session.commit()
    finally:
        session.close()


def handle_job(job: Job, session: Session) -> None:
    """Worker handler for ``kind="hpo_study"``."""
    study_id = (job.payload or {}).get("study_id")
    row = session.get(HpoStudy, study_id) if study_id else None
    if row is None or row.job_id != job.id:
        raise ValueError("job payload does not match its study")
    execute(study_id)


def enqueue_agent(db: Session, study: HpoStudy, agent_id: str) -> None:
    """Hand a model study to a compute agent: one ``hpo_worker`` job per parallel slot.

    The agent downloads the data like for a training job, builds the objective itself and pulls
    candidates with ask / report / tell over the agent protocol.
    """
    from pycaret_server.api.runs import _build_action_spec_from_trial

    run = db.get(Run, study.source_run_id) if study.source_run_id else None
    trial = db.get(Trial, study.source_trial_id) if study.source_trial_id else None
    if run is None or trial is None:
        raise ApiError(409, "hpo_source_missing", "the trial this study tunes no longer exists")
    spec = service.spec_of(study)
    action = _build_action_spec_from_trial(run, trial, action="hpo", action_params={}, db=db)
    payload = {
        "study_id": study.id,
        "task": action.task.value,
        "target": action.target,
        "setup_params": action.setup_params,
        "sklearn_dataset": action.sklearn_dataset,
        "data_source_path": action.data_source_path,
        "model_id": trial.model_id,
        "experiment_id": action.experiment_id,
    }
    first = None
    for _ in range(max(1, spec.parallelism)):
        job = Job(
            kind="hpo_worker", status="queued", run_id=run.id, agent_id=agent_id, payload=payload,
            max_attempts=1, queue="agent",
        )
        db.add(job)
        db.flush()
        first = first or job
    study.job_id = first.id if first else None
    study.status = "running"
    study.stop_reason = None
    study.error_code = None
    study.error_detail = None
    study.finished_at = None
    study.started_at = datetime.now(UTC)
    db.commit()


# ------------------------------------------------------------------ objective


def build_objective(db: Session, study: HpoStudy, spec: StudySpec) -> Any:
    """``objective(params, report) -> Evaluation`` for the study."""
    if study.kind == "external":
        from pycaret_server import seams

        seams.install()
        cfg = (study.spec or {}).get("launcher") or {}
        factory = LAUNCHERS.get(str(cfg.get("kind")))
        if factory is None:
            raise _StudyFailed("hpo_no_launcher")
        # Ids the launcher needs to start jobs on the study's behalf (INT21b dltrain seam).
        config = {
            **(cfg.get("config") or {}),
            "_study_id": study.id,
            "_project_id": study.project_id,
            "_user_id": study.created_by,
        }
        launcher = factory(study.workspace_id, study.spec, config)
        n = len(spec.objectives)

        def launched(params: dict[str, Any], report: Any) -> Any:
            return run_launched_trial(launcher, params, report, n_values=n, timeout=cfg.get("trial_timeout_s"))

        return launched

    run = db.get(Run, study.source_run_id) if study.source_run_id else None
    trial = db.get(Trial, study.source_trial_id) if study.source_trial_id else None
    if run is None or trial is None:
        raise _StudyFailed("hpo_source_missing")
    from pycaret_server.api.runs import _build_action_spec_from_trial
    from pycaret_server.runs.orchestrator import get_orchestrator

    try:
        action = _build_action_spec_from_trial(run, trial, action="hpo", action_params={}, db=db)
    except ApiError as exc:
        raise _StudyFailed(exc.code) from exc
    exp, sources = get_orchestrator().prepare_action(action)
    return exp.hpo_prepare(
        sources[0], objectives=spec.objectives, fold=spec.folds,
        measure=measured_for(spec), resource=spec.resource,
    )


# ----------------------------------------------------------------------- loop


def _evaluate_loop(study_id: str, objective: Any, worker: str, outcome: dict[str, Any]) -> None:
    from pycaret_server.compute import trial_limits

    limits = outcome.get("limits") or trial_limits.Limits()
    project_id = outcome.get("project_id")
    while not outcome["stop"].is_set():
        db = get_session()
        try:
            study = db.get(HpoStudy, study_id)
            row, reason = service.ask(db, study, worker=worker)
            if row is None:
                outcome["reasons"].append(reason)
                return
            trial_id, params = row.id, dict(row.params)
        finally:
            db.close()

        def report(step: int, value: float, _id: str = trial_id) -> bool:
            s = get_session()
            try:
                return service.report(s, s.get(HpoTrial, _id), step, value)
            finally:
                s.close()

        error: str | None = None
        result: Any = None
        pruned = False
        try:
            # The project's trial limits (CPU threads, memory, trials at once) apply here too.
            with trial_limits.applied(limits, project_id):
                result = objective(params, report)
        except TrialPruned:
            pruned = True
        except trial_limits.TrialLimitError as exc:
            error = exc.code
            _log.info("hpo trial %s stopped by a project limit: %s", trial_id, exc)
        except Exception as exc:  # noqa: BLE001 - one bad candidate never ends the study
            error = f"{type(exc).__name__}: {exc}"[:300]
            _log.info("hpo trial %s failed: %s", trial_id, error)
        db = get_session()
        try:
            row = db.get(HpoTrial, trial_id)
            if row.state != "running":
                continue
            if pruned:
                service.tell_pruned(db, row)
            elif error is None:
                try:
                    service.tell(db, row, list(result.values), dict(result.metrics))
                except ApiError as exc:
                    db.rollback()
                    service.tell_failed(db, db.get(HpoTrial, trial_id), exc.code)
            else:
                service.tell_failed(db, row, error)
                counts = service.counts(db, study_id)
                if counts["complete"] == 0 and counts["fail"] >= GIVE_UP_AFTER:
                    outcome["give_up"] = error
                    outcome["stop"].set()
        finally:
            db.close()


def _set_study(session: Session, study_id: str, allowed: tuple[str, ...], **values: Any) -> bool:
    res = session.execute(
        update(HpoStudy)
        .where(HpoStudy.id == study_id, HpoStudy.status.in_(allowed))
        .values(updated_at=datetime.now(UTC), **values)
        .execution_options(synchronize_session=False)
    )
    session.commit()
    return bool(res.rowcount)


def execute(study_id: str) -> str:
    """Run (or continue) a study to its end; returns the final status."""
    session = get_session()
    try:
        study = session.get(HpoStudy, study_id)
        if study is None:
            return "failed"
        if not _set_study(session, study_id, ("queued",), status="running"):
            return study.status  # cancelled while queued, or already taken
        session.refresh(study)
        spec = service.spec_of(study)
        try:
            objective = build_objective(session, study, spec)
        except _StudyFailed as exc:
            return _finish(session, study_id, "failed", "error", exc.code, exc.detail)
        except Exception as exc:  # noqa: BLE001
            _log.exception("hpo study %s could not prepare its data", study_id)
            return _finish(session, study_id, "failed", "error", "hpo_data_unavailable", str(exc)[:300])
        session.close()

        from pycaret_server.compute import trial_limits

        try:
            limits = trial_limits.resolve(session, study.project_id)
        except Exception:  # noqa: BLE001
            limits = trial_limits.Limits()
        outcome: dict[str, Any] = {"stop": threading.Event(), "reasons": [], "give_up": None,
                                   "limits": limits, "project_id": study.project_id}
        workers = max(1, spec.parallelism)
        with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="pyc-hpo-trial") as pool:
            futures = [
                pool.submit(_evaluate_loop, study_id, objective, f"server-{i}", outcome) for i in range(workers)
            ]
            for f in futures:
                f.result()
        session = get_session()
        return settle(session, study_id, outcome["reasons"], outcome["give_up"])
    except Exception as exc:  # noqa: BLE001
        try:
            session.rollback()
        except Exception:  # noqa: BLE001
            pass
        _log.exception("hpo study %s failed", study_id)
        s2 = get_session()
        try:
            return _finish(s2, study_id, "failed", "error", "hpo_failed", str(exc)[:300])
        finally:
            s2.close()
    finally:
        session.close()


def settle(session: Session, study_id: str, reasons: list[str | None], give_up: str | None) -> str:
    """Close a study once its workers are done: completed, failed or cancelled, with the reason."""
    if give_up:
        return _finish(session, study_id, "failed", "error", "hpo_no_trial_succeeded", give_up)
    seen = [r for r in reasons if r]
    if "worker_lost" in seen and not any(r in seen for r in ("max_trials", "exhausted", "timeout", "cancelled")):
        return _finish(session, study_id, "failed", "error", "hpo_worker_lost", "")
    reason = next((p for p in ("cancelled", "timeout", "max_trials", "exhausted") if p in seen), "max_trials")
    counts = service.counts(session, study_id)
    if counts["complete"] == 0 and reason != "cancelled":
        return _finish(session, study_id, "failed", reason, "hpo_no_trial_succeeded", "")
    return _finish(session, study_id, "completed", reason, None, "")


def _finish(session: Session, study_id: str, status_value: str, reason: str, code: str | None, detail: str) -> str:
    """Close the study and fail the trials a stopped worker left running."""
    study = session.get(HpoStudy, study_id)
    if study is None:
        return status_value
    for row in service.trial_rows(session, study_id):
        if row.state == "running":
            row.state = "fail"
            row.error = "interrupted"
            row.finished_at = datetime.now(UTC)
    final = "cancelled" if study.status == "cancelled" else status_value
    study.status = final
    study.stop_reason = "cancelled" if final == "cancelled" else reason
    study.error_code = code if final == "failed" else None
    study.error_detail = detail[:300] if final == "failed" and detail else None
    study.finished_at = datetime.now(UTC)
    session.commit()
    if final == "completed" and (study.spec or {}).get("train_best"):
        _train_when_finished(session, study)
    return final


def _train_when_finished(session: Session, study: HpoStudy) -> None:
    """"Train best when finished": queue the fit of the best settings. A refusal (quota, no feasible
    trial, source model gone) never fails the study: the user can still press "Train best settings"."""
    try:
        from pycaret_server.api.hpo import train_best_of

        if study.created_by:
            train_best_of(session, study, study.created_by)
    except Exception:  # noqa: BLE001 - best effort by design
        _log.warning("hpo study %s: training the best settings after the study was not possible", study.id, exc_info=True)
        session.rollback()
