"""In-process run orchestrator.

Turns a persisted `Run` row (status=queued) into an actual engine invocation:

- Marks the row `running`, then executes the requested plan in a thread-pool
  worker.
- Attaches a `DBEventLogger` so every engine `Event` becomes an `events` row
  and also fans out to any WebSocket subscribers.
- On success: saves the fitted pipeline to `ARTIFACT_DIR/runs/<run_id>/pipeline.pkl`,
  writes an `Artifact` row, stores the leaderboard JSON on the Run, marks
  status=succeeded.
- On failure: captures the exception repr in `error`, marks status=failed.

No Celery / Redis — MVP runs inside the FastAPI process. Swap `_executor` for
a process pool or out-of-process queue without touching call sites.
"""

from __future__ import annotations

import hashlib
import logging
import math
import os
import threading
import uuid
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pandas as pd
from pycaret.core.label_pipeline import with_original_labels, without_labels
from pycaret.core.tasks import TaskType
from sqlalchemy import select, update

from pycaret_server.billing.account_limits import (
    TrainingBudget,
    TrainingTimeExceeded,
    training_budget,
)
from pycaret_server.config import get_settings
from pycaret_server.db import Artifact, Experiment, Job, Project, Run, Trial, get_session
from pycaret_server.errors import coded_params
from pycaret_server.automl import search as automl_search
from pycaret_server.runs.broker import event_broker
from pycaret_server.runs.leaderboard import best_leaderboard_row
from pycaret_server.runs.logger_bridge import DBEventLogger
from pycaret_server.runs.model_failures import coded_model_failure
from pycaret_server.runs.plans import (
    PlanName,
    execute_plan,
    execute_search_plan,
    load_csv,
    load_inline,
    load_sklearn_dataset,
)
from pycaret_server.runs.preflight import (
    DROP_RARE_KEY,
    DROP_TEXT_KEY,
    preflight_supervised,
    sanitize_metrics,
)
from pycaret_server.runs.ranking import rank_metrics
from pycaret_server.runs.result_checks import drop_absurd_metrics, result_notes
from pycaret_server.runs.step_failures import coded_step_failure
from pycaret_server.runs.time_limit import limited
from pycaret_server.tuning_limits import (
    DEFAULT_TUNING_FOLDS,
    DEFAULT_TUNING_ITER,
    DEFAULT_TUNING_TIMEOUT_S,
    DEFAULT_TUNING_TRIALS,
    MAX_GRID_COMBINATIONS,
    OPTUNA_MISSING,
    optuna_available,
)

_log = logging.getLogger(__name__)


class _CancelledError(RuntimeError):
    """Raised inside a worker when its cancel_event is set. Mapped to
    ``Run.status = "cancelled"`` by the outer catch block."""


# ----------------------------------------------------------------------- spec


@dataclass
class RunSpec:
    """Everything the worker needs to execute a run. Plain-Python; built by the
    API route from DB + request payload."""

    run_id: str
    experiment_id: str
    task: TaskType
    target: str | None
    setup_params: dict[str, Any]

    plan: PlanName = "setup"
    model_id: str | None = None
    plan_params: dict[str, Any] | None = None
    # Pipeline Studio: when set, ``_build_experiment`` compiles these into a
    # ``custom_preprocessing`` sklearn Pipeline instead of using the
    # normalize/transformation/... built-in flags. ``None`` (the default)
    # means "not a PipelineSpec run" — classic setup_params-driven runs are
    # unaffected.
    pipeline_spec_steps: list[dict[str, Any]] | None = None

    # Exactly one of these must be set.
    sklearn_dataset: str | None = None
    data_inline: list[dict] | None = None
    data_source_path: str | None = None  # resolved CSV path from DataSource.config
    # Override target column (e.g. data source didn't embed one).
    target_override: str | None = None
    # Repairs the data preflight made before training (``{"code", "params"}``).
    preflight_notes: list[dict[str, Any]] = field(default_factory=list)
    # Cooperative cancellation: submit() stamps this; the worker checks it
    # between stages. The API route's cancel endpoint sets it.
    cancel_event: Any | None = None


def _without_acted_rows(run_id: str | None, df: pd.DataFrame) -> pd.DataFrame:
    """A scheduled retrain does not learn from customers someone acted on (``action_monitor``)."""
    if not run_id:
        return df
    try:
        from pycaret_server.action_monitor import exclude_acted

        session = get_session()
        try:
            return exclude_acted(session, run_id, df)
        finally:
            session.close()
    except Exception:  # noqa: BLE001 - never block training on this
        _log.warning("could not leave acted-on rows out of run %s", run_id, exc_info=True)
        return df


def _set_slot_job(job_id: str | None, status: str) -> None:
    """Move an action's concurrency-slot Job to ``status``. Best-effort."""
    if not job_id:
        return
    session = get_session()
    try:
        job = session.get(Job, job_id)
        if job is None or job.status in ("succeeded", "failed", "cancelled"):
            return
        now = datetime.now(UTC)
        job.status = status
        if status == "running":
            job.started_at = job.started_at or now
        else:
            job.finished_at = now
        session.commit()
    except Exception:  # noqa: BLE001
        session.rollback()
        _log.exception("could not update action slot job %s", job_id)
    finally:
        session.close()


def fail_unsubmitted_jobs(job_ids: list[str], error: str) -> None:
    """Move jobs that could not be handed to a worker (and their trials) to ``failed``.

    Conditional updates only touch rows still ``queued``, so a job or trial
    the user cancelled in the meantime stays cancelled. Each trial actually
    failed here fires ``trial.failed``; the owning Runs are reconciled and, if
    that left them ``failed`` without a message, given ``error``.
    Best-effort: never raises.
    """
    if not job_ids:
        return
    session = get_session()
    failed_by_run: dict[str, int] = {}
    run_ids: set[str] = set()
    try:
        now = datetime.now(UTC)
        for job_id in job_ids:
            job = session.get(Job, job_id)
            if job is None:
                continue
            if job.run_id:
                run_ids.add(job.run_id)
            session.execute(
                update(Job)
                .where(Job.id == job_id, Job.status == "queued")
                .values(status="failed", error=error, finished_at=now)
            )
            if job.correlation_id:
                res = session.execute(
                    update(Trial)
                    .where(Trial.id == job.correlation_id, Trial.status == "queued")
                    .values(status="failed", error=error, finished_at=now)
                )
                if res.rowcount and job.run_id:
                    failed_by_run[job.run_id] = failed_by_run.get(job.run_id, 0) + res.rowcount
        session.commit()
    except Exception:  # noqa: BLE001
        session.rollback()
        _log.exception("could not fail unsubmitted jobs %s", job_ids)
        session.close()
        return
    try:
        for run_id, n in failed_by_run.items():
            for _ in range(n):
                _fire_run_event(run_id, "trial.failed")
        for run_id in run_ids:
            try:
                reconcile_run_status(session, run_id)
                session.execute(
                    update(Run)
                    .where(Run.id == run_id, Run.status == "failed", Run.error.is_(None))
                    .values(error=error)
                )
                session.commit()
            except Exception:  # noqa: BLE001
                session.rollback()
                _log.exception("could not reconcile run %s after failing unsubmitted jobs", run_id)
    finally:
        session.close()


@dataclass
class TrialActionSpec:
    """A follow-on action on existing trial(s) of a succeeded run.

    Tune / Ensemble work on one source trial (blend / stack are Trial jobs
    in ``runs/ensembles.py``). The action runs in a worker and persists its result as a *new trial*
    inside the same run (no new Run row) with ``kind`` set accordingly and
    ``parent_trial_ids`` back-linking the sources. Events stream into the
    run's existing event stream so the user's open log drawer keeps
    updating without any extra wiring.
    """

    run_id: str
    experiment_id: str
    workspace_id: str
    task: TaskType
    target: str | None
    setup_params: dict[str, Any]

    # Data resolution — copied from the source run's snapshot so we
    # reproduce its split.
    sklearn_dataset: str | None = None
    data_inline: list[dict] | None = None
    data_source_path: str | None = None

    # tune | ensemble — drives both the engine call and
    # the Trial.kind on the resulting row.
    action: str = "tune"
    action_params: dict[str, Any] | None = None

    # Source trials (pickle paths + ids for the back-link).
    source_stored_paths: list[str] | None = None
    source_trial_ids: list[str] | None = None
    # Label of the first source, used to suggest a model_id on the result.
    source_model_id: str | None = None
    # Job row holding this action's plan concurrency slot (billing T28);
    # marked running, then terminal, by ``_execute_action``.
    slot_job_id: str | None = None


# -------------------------------------------------------------- engine factory


def _build_experiment(task: TaskType, target: str | None, setup_params: dict[str, Any]):
    """Instantiate the right `Experiment` subclass and attach a quiet logger."""
    from pycaret.tasks import (
        AnomalyExperiment,
        ClassificationExperiment,
        ClusteringExperiment,
        RegressionExperiment,
        TimeSeriesExperiment,
    )

    cls = {
        TaskType.CLASSIFICATION: ClassificationExperiment,
        TaskType.REGRESSION: RegressionExperiment,
        TaskType.CLUSTERING: ClusteringExperiment,
        TaskType.ANOMALY: AnomalyExperiment,
        TaskType.TIME_SERIES: TimeSeriesExperiment,
    }[task]

    kwargs: dict[str, Any] = dict(setup_params)
    # Pop any server-only keys we might sneak in later (none today, but reserved).
    kwargs.pop("_server", None)
    # Consumed when the data is loaded (``RunOrchestrator._load_data``).
    kwargs.pop("_date_column", None)
    kwargs.pop("_time_index", None)  # bookkeeping recorded at execute time
    for key in (
        "_duplicates",
        "_bad_dates",
        "_gap_fill",
        "_calendar",
        "_series_column",
        "_series_cap",
        DROP_RARE_KEY,
        DROP_TEXT_KEY,
    ):
        kwargs.pop(key, None)  # data choices, consumed before the engine sees the data

    # Pipeline Studio: caller (``_execute`` / ``execute_trial_job``) smuggles
    # the PipelineSpec's steps + the dataset's initial column list through
    # ``setup_params`` under these two reserved keys. Compile them into a
    # ``custom_preprocessing`` sklearn Pipeline here so the rest of the
    # engine never needs to know about ``PipelineSpec`` at all.
    pipeline_spec_steps = kwargs.pop("_pipeline_spec_steps", None)
    if pipeline_spec_steps is not None:
        initial_columns = kwargs.pop("_pipeline_spec_columns", [])
        # The engine drops the fold-groups column from the features before
        # the steps see the data, so the steps are compiled without it.
        group_column = kwargs.get("fold_groups")
        if isinstance(group_column, str):
            initial_columns = [c for c in initial_columns if c != group_column]
        if cls is TimeSeriesExperiment:
            # Forecasting splits the steps: target-series transforms (inverted
            # on the forecasts) vs exogenous-column transforms.
            from pycaret.steps.time_series import compile_time_series_spec

            compiled = compile_time_series_spec(pipeline_spec_steps, initial_columns, target or "")
            kwargs["exogenous_preprocessing"] = compiled.exogenous
            kwargs["target_preprocessing"] = compiled.target
        else:
            from pycaret.steps.compiler import compile_pipeline_spec

            kwargs["custom_preprocessing"] = compile_pipeline_spec(
                pipeline_spec_steps, initial_columns=initial_columns
            )
    else:
        kwargs.pop("_pipeline_spec_columns", None)

    if cls is TimeSeriesExperiment:
        # Trials of a run already execute in parallel, one worker thread each;
        # sktime's cross-validation spinning up its own process pool per
        # trial on top of that breaks with "executor ... has been shutdown".
        kwargs.setdefault("n_jobs", 1)

    jobs = kwargs.get("n_jobs")
    if isinstance(jobs, int) and not isinstance(jobs, bool):
        # Never more worker processes than cores, whatever the caller asked.
        kwargs["n_jobs"] = min(jobs, os.cpu_count() or 1)
    from pycaret_server.compute.trial_limits import clamp_n_jobs, cpu_cap

    if cpu_cap() is not None:
        # The project's CPU limit for one trial (compute quotas).
        kwargs["n_jobs"] = clamp_n_jobs(kwargs.get("n_jobs"))

    if target is not None and cls in (
        ClassificationExperiment,
        RegressionExperiment,
        TimeSeriesExperiment,
    ):
        kwargs.setdefault("target", target)
    return cls(**kwargs)


# ----------------------------------------------------------------- orchestrator


class RunOrchestrator:
    """Run submit + execute. One per app; fetch via `get_orchestrator()`."""

    def __init__(self, max_workers: int = 2) -> None:
        self._executor = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="pyc-run")
        # Tracks in-flight Futures so shutdown can wait on them.
        self._futures: dict[str, Future] = {}
        # Per-run cancellation flags the worker polls between stages.
        self._cancel_events: dict[str, threading.Event] = {}
        self._lock = threading.Lock()

    # --------------------------------------------------- public submit / status

    def submit(self, spec: RunSpec) -> Future:
        """Queue `spec` for background execution. Returns a Future for tests."""
        # Install a cancellation event every submit so the worker can poll it.
        if spec.cancel_event is None:
            spec.cancel_event = threading.Event()
        with self._lock:
            self._cancel_events[spec.run_id] = spec.cancel_event
        fut = self._executor.submit(self._execute, spec)
        with self._lock:
            self._futures[spec.run_id] = fut

        def _cleanup(_f: Future) -> None:
            with self._lock:
                self._futures.pop(spec.run_id, None)
                self._cancel_events.pop(spec.run_id, None)

        fut.add_done_callback(_cleanup)
        return fut

    def submit_trial_action(self, spec: TrialActionSpec) -> Future:
        """Queue a follow-on tune / ensemble action.

        Resolution is by run_id — the action's events stream into the
        parent run and the resulting Trial lands in that run's trials
        table. No new Run row is created.
        """
        return self._executor.submit(self._execute_action, spec)

    def submit_trial_job(self, job_id: str) -> Future:
        """Phase 0-v2: submit one ``kind="trial"`` Job to the executor.

        Each Trial-Job runs independently of every other one — that's
        what makes ``compare`` parallel. The executor pool's
        ``max_workers`` caps concurrency in inprocess mode; redis mode
        scales out via the worker container instead.
        """
        fut = self._executor.submit(execute_trial_job, job_id)
        with self._lock:
            self._futures.setdefault(job_id, fut)
        return fut

    def submit_job(self, job_id: str, fn: Any) -> Future:
        """Submit ``fn(job_id)`` for any other Job kind (e.g. ``ensemble``).

        Tracked under ``job_id`` like a Trial-Job so ``wait_for`` and
        shutdown see it.
        """
        fut = self._executor.submit(fn, job_id)
        with self._lock:
            self._futures.setdefault(job_id, fut)
        return fut

    def cancel(self, run_id: str) -> bool:
        """Signal cooperative cancellation. Returns True if a worker was notified.

        The worker checks the event between plan stages and raises a
        `_CancelledError` if set, which the `_execute` catch block maps to
        ``Run.status = "cancelled"``.
        """
        with self._lock:
            ev = self._cancel_events.get(run_id)
        if ev is None:
            return False
        ev.set()
        return True

    def wait_for(self, run_id: str, timeout: float | None = None) -> None:
        """Block until a given Run reaches a terminal state.

        Phase 0-v2: a Run owns N Trial-Jobs; the Run is "done" when
        every Trial-Job future has completed (the reconciler runs as
        part of each Trial-Job's tail, so the Run status flips before
        we return).

        Walks every in-flight Future associated with this Run's Jobs
        and awaits them. Legacy setup runs still register under the
        ``run_id`` key directly; we wait on that future too.
        """
        # 1. Direct ``run_id`` future (legacy setup path).
        with self._lock:
            direct = self._futures.get(run_id)
        if direct is not None:
            try:
                direct.result(timeout=timeout)
            except Exception:  # noqa: BLE001 — Run row carries the error
                pass
        # 2. Trial-Job futures associated with this Run.
        from sqlalchemy import select

        from pycaret_server.db import Job, get_session

        with get_session() as s:
            job_ids = list(
                s.scalars(
                    select(Job.id).where(Job.run_id == run_id, Job.kind.in_(("trial", "ensemble")))
                ).all()
            )
        for jid in job_ids:
            with self._lock:
                fut = self._futures.get(jid)
            if fut is not None:
                try:
                    fut.result(timeout=timeout)
                except Exception:  # noqa: BLE001
                    pass
        # 3. Redis backend: the trials run in worker pods, so no Future of this
        #    process knows them. With a timeout, poll the run row instead.
        if timeout is not None:
            self._poll_db_until_terminal(run_id, timeout)

    @staticmethod
    def _poll_db_until_terminal(run_id: str, timeout: float, interval: float = 1.0) -> None:
        """Wait up to ``timeout`` s for the Run row to turn terminal (redis backend only)."""
        from pycaret_server.config import get_settings

        if get_settings().runs_backend != "redis":
            return
        import time as _time

        from pycaret_server.db import Run, get_session

        deadline = _time.monotonic() + max(0.0, timeout)
        while True:
            with get_session() as s:
                run = s.get(Run, run_id)
                if run is None or run.status in TERMINAL_RUN_STATUSES:
                    return
            if _time.monotonic() >= deadline:
                return
            _time.sleep(interval)

    def shutdown(self) -> None:
        self._executor.shutdown(wait=True, cancel_futures=True)

    # ---------------------------------------------------------------- worker

    def _execute(self, spec: RunSpec) -> None:
        """Run the plan within the workspace plan's training time, if it has one."""
        try:
            with limited(_training_budget(spec.run_id, whole_run=False)):
                self._execute_spec(spec)
        except TrainingTimeExceeded as exc:
            _log.warning("run %s stopped at its time limit", spec.run_id)
            if self._transition(
                spec.run_id,
                status="failed",
                finished_at=datetime.now(UTC),
                error=f"{type(exc).__name__}: {exc}",
            ):
                _fire_run_event(spec.run_id, "run.failed")
            event_broker.close_run(spec.run_id)

    def _execute_spec(self, spec: RunSpec) -> None:
        """Run the plan. Catches every exception and writes it back to the row."""

        def _checkpoint() -> None:
            """Raise if cancellation was signalled. Called at stage boundaries."""
            if spec.cancel_event is not None and spec.cancel_event.is_set():
                raise _CancelledError("run cancelled by user")

        self._transition(spec.run_id, status="running", started_at=datetime.now(UTC))
        t0 = datetime.now(UTC)
        try:
            _checkpoint()
            df, target = self._load_data(spec)
            _checkpoint()

            if spec.plan == "search":
                # Search plan re-fits per variant; orchestrator owns the
                # build/fit loop instead of pre-fitting one experiment.
                def _build(setup_params: dict[str, Any], tgt: str | None):
                    exp_inner = _build_experiment(spec.task, tgt, setup_params)
                    exp_inner.logger = DBEventLogger(
                        run_id=spec.run_id, experiment_id=spec.experiment_id
                    )
                    return exp_inner

                outcome = execute_search_plan(
                    build_exp=_build,
                    df=df,
                    target=target or spec.target,
                    base_setup_params=spec.setup_params,
                    plan_params=spec.plan_params,
                    checkpoint=_checkpoint,
                )
            else:
                effective_setup_params = dict(spec.setup_params)
                if spec.pipeline_spec_steps is not None:
                    effective_setup_params["_pipeline_spec_steps"] = spec.pipeline_spec_steps
                    effective_setup_params["_pipeline_spec_columns"] = list(df.columns)
                exp = _build_experiment(spec.task, target or spec.target, effective_setup_params)
                exp.logger = DBEventLogger(run_id=spec.run_id, experiment_id=spec.experiment_id)
                exp.fit(df)
                _breadth_for_run(spec.run_id, exp)
                _checkpoint()
                outcome = execute_plan(
                    exp,
                    spec.plan,
                    model_id=spec.model_id,
                    plan_params=spec.plan_params,
                )
            _checkpoint()

            artifact_row = None
            if outcome.best_model is not None:
                artifact_row = self._save_pipeline(
                    spec.run_id, with_original_labels(outcome.best_model, exp)
                )

            # Session 25: keep every fitted candidate so the UI can offer
            # model-detail / download / per-trial promote.
            trial_artifacts: dict[str, dict[str, Any]] = {}
            ranked_ids = list(outcome.extra.get("ranked_ids") or [])
            for idx, model in enumerate(outcome.models or []):
                if model is None:
                    continue
                mid = ranked_ids[idx] if idx < len(ranked_ids) else f"trial_{idx}"
                try:
                    trial_artifacts[str(mid)] = self._save_trial_artifact(
                        spec.run_id, str(mid), with_original_labels(model, exp)
                    )
                except Exception:  # noqa: BLE001 — one bad pickle shouldn't kill the run
                    _log.exception("failed to persist trial %s", mid)

            leaderboard = _leaderboard_to_json(outcome.leaderboard)
            won = self._transition(
                spec.run_id,
                status="succeeded",
                finished_at=datetime.now(UTC),
                duration_ms=(datetime.now(UTC) - t0).total_seconds() * 1000,
                leaderboard=leaderboard,
                metrics_summary=_summarise_metrics(leaderboard),
                extra_artifact=artifact_row,
                trial_artifacts=trial_artifacts,
            )
            if won:
                _fire_run_event(spec.run_id, "run.succeeded")
        except _CancelledError:
            _log.info("run %s cancelled", spec.run_id)
            if self._transition(
                spec.run_id,
                status="cancelled",
                finished_at=datetime.now(UTC),
                duration_ms=(datetime.now(UTC) - t0).total_seconds() * 1000,
                error="cancelled by user",
            ):
                _fire_run_event(spec.run_id, "run.cancelled")
        except Exception as exc:  # noqa: BLE001 — persist *everything* the worker throws
            _log.exception("run %s failed", spec.run_id)
            if self._transition(
                spec.run_id,
                status="failed",
                finished_at=datetime.now(UTC),
                duration_ms=(datetime.now(UTC) - t0).total_seconds() * 1000,
                error=f"{type(exc).__name__}: {exc}",
            ):
                _fire_run_event(spec.run_id, "run.failed")
        finally:
            # Close the WebSocket stream cleanly.
            event_broker.close_run(spec.run_id)

    def _execute_action(self, spec: TrialActionSpec) -> None:
        """Run an action, keeping its concurrency-slot Job (if any) current."""
        _set_slot_job(spec.slot_job_id, "running")
        ok = False
        try:
            with limited(_training_budget(spec.run_id, whole_run=False)):
                ok = self._run_action(spec)
        except TrainingTimeExceeded as exc:
            ok = False
            _log.warning("trial action on run %s stopped at its time limit", spec.run_id)
            _report_action_failure(spec, exc)
        finally:
            _set_slot_job(spec.slot_job_id, "succeeded" if ok else "failed")

    def prepare_experiment(self, spec: Any, *, log_to_run: bool = False) -> Any:
        """The fitted experiment of an action spec (data loaded, preflighted, fitted).

        ``spec`` needs ``run_id``, ``experiment_id``, ``task``, ``target``, ``setup_params``,
        ``sklearn_dataset``, ``data_inline`` and ``data_source_path``; compute agents call this
        with a loader that serves the downloaded frame.
        """
        data_spec = RunSpec(
            run_id=spec.run_id,
            experiment_id=spec.experiment_id,
            task=spec.task,
            target=spec.target,
            setup_params=spec.setup_params,
            sklearn_dataset=spec.sklearn_dataset,
            data_inline=spec.data_inline,
            data_source_path=spec.data_source_path,
        )
        df, resolved_target = self._load_data(data_spec)
        pre = preflight_supervised(
            df,
            resolved_target or spec.target,
            spec.task.value,
            spec.setup_params,
            (spec.setup_params or {}).get("_pipeline_spec_steps"),
        )
        exp = _build_experiment(spec.task, resolved_target or spec.target, pre.setup_params)
        if log_to_run:
            exp.logger = DBEventLogger(run_id=spec.run_id, experiment_id=spec.experiment_id)
        exp.fit(pre.df)
        _breadth_for_run(spec.run_id, exp)
        return exp

    def prepare_action(self, spec: TrialActionSpec, *, log_to_run: bool = False) -> tuple[Any, list[Any]]:
        """``(fitted experiment, source models)`` of an action spec, as ``_run_action`` builds them.

        Used by hyperparameter studies, which evaluate many candidates on the data and
        split the source trial was trained on instead of running one engine verb.
        """
        exp = self.prepare_experiment(spec, log_to_run=log_to_run)
        try:
            import cloudpickle
        except ImportError:  # noqa: BLE001
            import pickle as cloudpickle  # type: ignore[no-redef]
        from pycaret_server.agents.trust import refuse_quarantine
        from pycaret_server.storage import get_object_store

        store = get_object_store()
        sources = []
        for p in spec.source_stored_paths or []:
            refuse_quarantine(p)
            if "://" in p:
                sources.append(cloudpickle.loads(store.get_bytes(p)))
            else:
                sources.append(cloudpickle.loads(Path(p).read_bytes()))
        if not sources:
            raise ValueError("no source trial pickles provided")
        return exp, [without_labels(m) for m in sources]

    def _run_action(self, spec: TrialActionSpec) -> bool:
        """Run a follow-on tune / ensemble / calibrate action.

        Returns True on success; failures are reported as a run event.

        Walks the same path the main worker does for compare: rebuild the
        engine `Experiment` from the source run's setup, re-fit on the
        original dataset (so the split is reproducible), then call the
        matching engine verb against the source trial pickle(s). Persists
        the result as a new ``Trial`` row inside the source run, labelled
        with ``kind`` + ``parent_trial_ids``.
        """
        run_id = spec.run_id
        if spec.action == "full_fit":
            return self._run_full_fit(spec)
        try:
            # Re-load data + re-fit experiment so the verbs have a live
            # ``self._fit_state`` to draw splits from.
            data_spec = RunSpec(
                run_id=run_id,
                experiment_id=spec.experiment_id,
                task=spec.task,
                target=spec.target,
                setup_params=spec.setup_params,
                sklearn_dataset=spec.sklearn_dataset,
                data_inline=spec.data_inline,
                data_source_path=spec.data_source_path,
            )
            df, resolved_target = self._load_data(data_spec)
            # The same repairs the source trial trained on (missing targets,
            # infinite values, fold count), or this action would see other data.
            pre = preflight_supervised(
                df,
                resolved_target or spec.target,
                spec.task.value,
                spec.setup_params,
                (spec.setup_params or {}).get("_pipeline_spec_steps"),
            )
            df = pre.df
            exp = _build_experiment(spec.task, resolved_target or spec.target, pre.setup_params)
            exp.logger = DBEventLogger(run_id=run_id, experiment_id=spec.experiment_id)
            exp.fit(df)
            _breadth_for_run(run_id, exp)

            # Load the source pickle(s) and hand them to the engine verb.
            # Phase 2: source URIs may be ``file://`` or ``s3://`` — route
            # through the ObjectStore so cloud backends work without a
            # second code path.
            try:
                import cloudpickle
            except ImportError:  # noqa: BLE001
                import pickle as cloudpickle  # type: ignore[no-redef]
            from pycaret_server.storage import get_object_store

            store = get_object_store()
            source_paths = spec.source_stored_paths or []
            sources = []
            from pycaret_server.agents.trust import refuse_quarantine

            for p in source_paths:
                refuse_quarantine(p)
                if "://" in p:
                    sources.append(cloudpickle.loads(store.get_bytes(p)))
                else:
                    # Legacy bare path — read directly.
                    sources.append(cloudpickle.loads(Path(p).read_bytes()))
            if not sources:
                raise ValueError("no source trial pickles provided")
            sources = [without_labels(m) for m in sources]

            params = dict(spec.action_params or {})
            action = spec.action

            if action == "tune":
                result = exp.tune_model(sources[0], **params)
                output_kind = "tuned"
                output_model_id = spec.source_model_id or "tuned"
            elif action == "hpo_fit":
                # The best configuration of a hyperparameter study, trained as it is.
                study_id = params.pop("study_id", None)
                result = exp.hpo_fit(sources[0], **params)
                output_kind = "tuned"
                output_model_id = spec.source_model_id or "tuned"
            elif action == "ensemble":
                result = exp.ensemble_model(sources[0], **params)
                output_kind = "ensembled"
                method = params.get("method", "Bagging")
                output_model_id = f"{spec.source_model_id or 'model'}_{str(method).lower()}"
            elif action == "calibrate":
                # Probabilities re-mapped to match observed rates (audit H5).
                result = exp.calibrate_model(sources[0], **params)
                output_kind = "calibrated"
                output_model_id = f"{spec.source_model_id or 'model'}_calibrated"
            else:
                raise ValueError(f"unknown action {action!r}")

            pipeline = getattr(result, "pipeline", None)
            metrics_df = getattr(result, "metrics", None)
            if pipeline is None:
                raise RuntimeError(f"{action} returned no pipeline — engine misbehaved")

            # Pickle + insert Trial row in the source run.
            artifact = self._save_trial_artifact(
                run_id, output_model_id, with_original_labels(pipeline, exp)
            )

            metrics_payload: dict[str, Any] = {}
            if metrics_df is not None and hasattr(metrics_df, "loc"):
                try:
                    if "Mean" in metrics_df.index:
                        metrics_payload = {
                            k: (float(v) if isinstance(v, (int, float)) else v)
                            for k, v in metrics_df.loc["Mean"].to_dict().items()
                        }
                except Exception:  # noqa: BLE001
                    metrics_payload = {}

            # Tune carries the search history on the result; stash it on the
            # new trial's params so the UI can render an optimization-history
            # chart without a separate endpoint.
            extra_params: dict[str, Any] = dict(artifact.get("params") or {})
            inherited = _source_recipe(spec.source_trial_ids or [])
            if inherited is not None:
                extra_params["_recipe"] = inherited
            if action == "hpo_fit":
                extra_params["_best_params"] = _jsonable_dict(getattr(result, "best_params", None) or {})
                extra_params["_hpo_study_id"] = study_id
            if action == "tune":
                best_params = getattr(result, "best_params", None)
                cv_results = getattr(result, "cv_results", None)
                if best_params is not None:
                    extra_params["_best_params"] = _jsonable_dict(best_params)
                if cv_results is not None:
                    extra_params["_cv_history"] = _shrink_cv_history(cv_results)

            self._insert_followon_trial(
                run_id=run_id,
                workspace_id=spec.workspace_id,
                model_id=output_model_id,
                kind=output_kind,
                parent_trial_ids=spec.source_trial_ids or [],
                metrics=metrics_payload,
                stored_path=artifact["stored_path"],
                sha256=artifact["sha256"],
                size_bytes=artifact["size_bytes"],
                params=extra_params,
            )
            _fire_run_event(run_id, f"trial.{action}.succeeded")
            return True
        except Exception as exc:  # noqa: BLE001
            # Stack to stderr so dev users actually see why the action failed
            # even if uvicorn's reloader is muting the logging tree.
            import traceback as _tb

            print(
                f"[orchestrator] trial action {spec.action!r} on run "
                f"{run_id} failed: {type(exc).__name__}: {exc}",
                flush=True,
            )
            _tb.print_exc()
            _log.exception("trial action %s on run %s failed", spec.action, run_id)
            _report_action_failure(spec, exc)
            return False

    def _run_full_fit(self, spec: TrialActionSpec) -> bool:
        """Refit a trial's estimator on every row of the run's large dataset.

        The searched pipeline keeps its fitted preprocessing; only the
        estimator learns again, streamed partition by partition
        (``scale/training.py``). The result is a new trial of kind
        ``full_data`` with metrics on a held-out slice of the full data.
        """
        run_id = spec.run_id
        try:
            try:
                import cloudpickle
            except ImportError:  # noqa: BLE001
                import pickle as cloudpickle  # type: ignore[no-redef]
            from pycaret_server.agents.trust import refuse_quarantine
            from pycaret_server.db import ScaleDataset
            from pycaret_server.scale.store import PartitionedDataset
            from pycaret_server.scale.training import full_fit
            from pycaret_server.storage import get_object_store

            params = dict(spec.action_params or {})
            paths = spec.source_stored_paths or []
            if not paths:
                raise ValueError("no source trial pickles provided")
            refuse_quarantine(paths[0])
            if "://" not in paths[0]:
                raise ValueError("the source trial has no stored model")
            model = cloudpickle.loads(get_object_store().get_bytes(paths[0]))
            session = get_session()
            try:
                row = session.get(ScaleDataset, str(params.get("scale_dataset_id") or ""))
                if row is None or row.workspace_id != spec.workspace_id or row.status != "ready":
                    raise ValueError("the large dataset of this run is no longer available")
                ds = PartitionedDataset.from_row(row)
            finally:
                session.close()
            result = full_fit(
                model,
                ds,
                task=spec.task.value,
                target=str(spec.target or ""),
                model_id=spec.source_model_id,
                epochs=params.get("epochs"),
                seed=int(params.get("seed") or 0),
            )
            output_model_id = f"{spec.source_model_id or 'model'}_full_data"
            artifact = self._save_trial_artifact(run_id, output_model_id, result.pipeline)
            extra_params: dict[str, Any] = dict(artifact.get("params") or {})
            inherited = _source_recipe(spec.source_trial_ids or [])
            if inherited is not None:
                extra_params["_recipe"] = inherited
            extra_params["_full_data"] = _jsonable_dict(result.info)
            self._insert_followon_trial(
                run_id=run_id,
                workspace_id=spec.workspace_id,
                model_id=output_model_id,
                kind="full_data",
                parent_trial_ids=spec.source_trial_ids or [],
                metrics=result.metrics,
                stored_path=artifact["stored_path"],
                sha256=artifact["sha256"],
                size_bytes=artifact["size_bytes"],
                params=extra_params,
            )
            _fire_run_event(run_id, "trial.full_fit.succeeded")
            return True
        except Exception as exc:  # noqa: BLE001
            _log.exception("full-data refit on run %s failed", run_id)
            _report_action_failure(spec, exc)
            return False

    def _insert_followon_trial(
        self,
        *,
        run_id: str,
        workspace_id: str,
        model_id: str,
        kind: str,
        parent_trial_ids: list[str],
        metrics: dict[str, Any],
        stored_path: str,
        sha256: str,
        size_bytes: int,
        params: dict[str, Any],
    ) -> None:
        """Append a follow-on trial spawned by a tune / ensemble action.

        Phase 0-v2: a follow-on Trial lands in the *same Run* as its
        source (parent_trial_ids[0] resolves the parent Trial → its
        run_id). The new Trial is created with status=succeeded since
        we already have the artifact + metrics at this point — no
        separate Job scheduling needed.
        """
        session = get_session()
        try:
            umbrella: Run | None = session.get(Run, run_id)
            experiment_id = umbrella.experiment_id if umbrella is not None else None
            # Find the source trial's run (the new follow-on Trial
            # lands in that same Run so the leaderboard groups them).
            source_run_id: str | None = run_id  # default to the umbrella
            if parent_trial_ids:
                src = session.get(Trial, parent_trial_ids[0])
                if src is not None and src.run_id:
                    source_run_id = src.run_id

            trial_id = str(uuid.uuid4())
            now = datetime.now(UTC)
            session.add(
                Trial(
                    id=trial_id,
                    run_id=source_run_id,
                    experiment_id=experiment_id,
                    workspace_id=workspace_id,
                    name=model_id,
                    model_id=model_id,
                    kind=kind,
                    status="succeeded",
                    started_at=now,
                    finished_at=now,
                    duration_ms=0.0,
                    metrics=metrics,
                    stored_path=stored_path,
                    sha256=sha256,
                    size_bytes=size_bytes,
                    params=params,
                    parent_trial_ids=list(parent_trial_ids),
                    created_by_action_id=run_id,
                    fitted_pipeline_id=None,
                )
            )
            session.commit()
            # The new trial takes its place in the finished run's ranking.
            try:
                reconcile_run_status(session, source_run_id)
            except Exception:  # noqa: BLE001 - ranking never fails the action
                _log.exception("re-ranking run %s after a follow-on trial failed", source_run_id)
        finally:
            session.close()

    # ------------------------------------------------------ supporting methods

    def _load_data(self, spec: RunSpec) -> tuple[pd.DataFrame, str | None]:
        df, target = self._load_raw_data(spec)
        if spec.task != TaskType.TIME_SERIES:  # a series needs every period
            df = _without_acted_rows(spec.run_id, df)
        if spec.task == TaskType.TIME_SERIES:
            from pycaret_server.api.model_selection import time_series_choices
            from pycaret_server.runs.time_series import prepare_time_series_frame

            # Raises TimeSeriesDataError (the trial's error) rather than ever
            # training on rows out of time order.
            df = prepare_time_series_frame(
                df,
                target or spec.target,
                steps=spec.pipeline_spec_steps or [],
                **time_series_choices(spec.setup_params),
            )
        return df, target

    def _load_raw_data(self, spec: RunSpec) -> tuple[pd.DataFrame, str | None]:
        if spec.sklearn_dataset:
            df, tgt = load_sklearn_dataset(spec.sklearn_dataset)
            # An explicit override wins (useful if the frame has the target
            # under a different column name).
            return df, spec.target_override or tgt
        if spec.data_inline:
            return load_inline(spec.data_inline), spec.target_override
        if spec.data_source_path:
            # The path comes from a Job payload or a RunSpec, both stored (DB,
            # Redis) and so untrusted: it is read only as an upload of the
            # Run's own workspace, resolved from the DB, never from the spec.
            workspace_id = _run_workspace_id(spec.run_id)
            if workspace_id is None:
                _log.warning("refused a data load for run %s: no workspace", spec.run_id)
                raise ValueError(DATASET_UNREADABLE)
            return (
                load_csv(spec.data_source_path, workspace_id=workspace_id),
                spec.target_override,
            )
        raise ValueError("run spec must supply sklearn_dataset, data_inline, or data_source_path")

    def _save_pipeline(self, run_id: str, model: Any) -> dict[str, Any] | None:
        """Pickle ``model`` via the ObjectStore. Returns Artifact-row fields.

        Phase 2: routes through the ObjectStore singleton so the same code
        works against local-fs, S3, or MinIO. ``path`` is now a URI
        (``file:///...`` or ``s3://bucket/...``); downstream code reads
        it back via the same ObjectStore.
        """
        try:
            import cloudpickle
        except ImportError:  # cloudpickle is a pycaret-server core dep; safety net only
            import pickle as cloudpickle  # type: ignore[no-redef]
        from pycaret_server.storage import get_object_store

        blob = cloudpickle.dumps(model)
        sha = hashlib.sha256(blob).hexdigest()
        uri = get_object_store().put_bytes(f"runs/{run_id}/pipeline.pkl", blob)

        return {
            "kind": "pipeline_pickle",
            "path": uri,
            "sha256": sha,
            "size_bytes": len(blob),
            "content_type": "application/octet-stream",
        }

    def _save_trial_artifact(self, run_id: str, model_id: str, model: Any) -> dict[str, Any]:
        """Pickle one trial's fitted pipeline via the ObjectStore.

        Each trial's bytes live at ``runs/<run_id>/trials/<safe_id>-<unique>.pkl``
        on whichever backend ``get_object_store()`` resolves to. The unique
        suffix matters: one run can hold several trials of the same algorithm
        (a tuned copy, an ensemble member) and they must never share a file.
        """
        try:
            import cloudpickle
        except ImportError:
            import pickle as cloudpickle  # type: ignore[no-redef]
        from pycaret_server.storage import get_object_store

        safe = "".join(c if c.isalnum() or c in "-_." else "_" for c in model_id) or "trial"
        blob = cloudpickle.dumps(model)
        sha = hashlib.sha256(blob).hexdigest()
        uri = get_object_store().put_bytes(
            f"runs/{run_id}/trials/{safe}-{uuid.uuid4().hex[:12]}.pkl", blob
        )
        return {
            "stored_path": uri,
            "sha256": sha,
            "size_bytes": len(blob),
            "params": _extract_params(model),
        }

    def _transition(
        self,
        run_id: str,
        *,
        status: str | None = None,
        started_at: datetime | None = None,
        finished_at: datetime | None = None,
        duration_ms: float | None = None,
        leaderboard: dict | list | None = None,
        metrics_summary: dict | None = None,
        error: str | None = None,
        extra_artifact: dict[str, Any] | None = None,
        trial_artifacts: dict[str, dict[str, Any]] | None = None,
    ) -> bool:
        """Apply a status change plus its payload; ``False`` when it lost.

        The status moves through :func:`_claim_run_status`, so a Run that is
        already terminal is left alone and the caller must not fire the
        terminal side effects a second time.
        """
        session = get_session()
        try:
            run: Run | None = session.get(Run, run_id)
            if run is None:  # deleted while running — nothing to do
                return False
            if status is not None and not _claim_run_status(session, run_id, status):
                session.rollback()
                return False
            if started_at is not None:
                run.started_at = started_at
            if finished_at is not None:
                run.finished_at = finished_at
            if duration_ms is not None:
                run.duration_ms = duration_ms
            if leaderboard is not None:
                # Phase 0-v2: the leaderboard JSON stays on the Run for
                # legacy UI surfaces, but the *authoritative* per-trial
                # rows are now written at dispatch time and stamped by
                # the Trial-Job workers themselves. No more lazy
                # post-completion persistence.
                run.leaderboard = leaderboard
            if metrics_summary is not None:
                run.metrics_summary = metrics_summary
            if error is not None:
                run.error = error
            if extra_artifact is not None:
                session.add(
                    Artifact(
                        id=str(uuid.uuid4()),
                        run_id=run_id,
                        **extra_artifact,
                    )
                )
            session.commit()
            return True
        finally:
            session.close()


# --------------------------------------------------------------- helpers


TERMINAL_RUN_STATUSES = ("succeeded", "failed", "cancelled")


def _training_budget(run_id: str | None, *, whole_run: bool = True) -> TrainingBudget:
    """The training time ``run_id`` has left; unlimited while billing is off."""
    if not get_settings().billing_enabled:
        return TrainingBudget(None)
    with get_session() as s:
        return training_budget(s, run_id, whole_run=whole_run)


def _report_action_failure(spec: TrialActionSpec, exc: BaseException) -> None:
    """Surface a failed action as one event on the run's stream.

    The user sees it in their drawer; the Run's status does not change.
    """
    try:
        logger = DBEventLogger(run_id=spec.run_id, experiment_id=spec.experiment_id)
        from pycaret.logging.events import EventKind  # late import

        logger.log(
            EventKind.ERROR,
            message=(f"{spec.action} failed: {type(exc).__name__}: {exc}"),
            payload={"action": spec.action, "error": str(exc)},
        )
    except Exception as inner:  # noqa: BLE001
        print(f"[orchestrator] also failed to emit error event: {inner}", flush=True)


def _fail_timed_out_job(job_id: str, exc: TrainingTimeExceeded) -> None:
    """Write a job's time-limit failure on its trial, its Job and its Run.

    Uses its own session: it runs in the timer's thread while the training
    thread may still be inside a native call, and again from that thread. A
    trial that already ended (it may have succeeded a moment ago, and only
    its explanation was cut short) is left as it is.
    """
    with get_session() as s:
        job = s.get(Job, job_id)
        if job is None:
            return
        trial_id = (job.payload or {}).get("trial_id")
        trial = s.get(Trial, trial_id) if trial_id else None
        if trial is None or trial.run_id != job.run_id:
            return
        run_id = str(job.run_id)
        finished = datetime.now(UTC)
        failed = _finish_trial_if_active(
            s,
            trial.id,
            {
                "status": "failed",
                "error": f"{type(exc).__name__}: {exc}",
                "finished_at": finished,
                "duration_ms": _duration_ms(trial.started_at, finished),
            },
        )
        if failed:
            s.execute(
                update(Job)
                .where(Job.id == job_id, Job.status.in_(("queued", "running")))
                .values(status="failed", error=str(exc), finished_at=finished)
                .execution_options(synchronize_session=False)
            )
            s.commit()
            _fire_run_event(run_id, "trial.failed")
        reconcile_run_status(s, run_id)


def run_trial_job_limited(job_id: str, body: Callable[[str], None], *, whole_run: bool) -> None:
    """Run ``body(job_id)`` within the project's trial limits and the plan's training time."""
    from pycaret_server.compute import trial_limits

    try:
        limits, project_id = trial_limits.limits_for_job(job_id)
    except Exception:  # noqa: BLE001 - a lookup error never blocks training
        _log.exception("could not read the trial limits of job %s", job_id)
        limits, project_id = trial_limits.Limits(), None
    try:
        with trial_limits.applied(limits, project_id):
            _run_trial_job_timed(job_id, body, whole_run=whole_run)
    except trial_limits.TrialLimitError as exc:
        _log.warning("trial job %s stopped by a project limit (%s)", job_id, exc.code)
        trial_limits.fail_job_with(job_id, exc)


def _run_trial_job_timed(job_id: str, body: Callable[[str], None], *, whole_run: bool) -> None:
    if not get_settings().billing_enabled:
        body(job_id)
        return
    with get_session() as s:
        job = s.get(Job, job_id)
        run_id = job.run_id if job is not None else None
    try:
        budget = _training_budget(run_id, whole_run=whole_run)
        with limited(budget, lambda exc: _fail_timed_out_job(job_id, exc)):
            body(job_id)
    except TrainingTimeExceeded as exc:
        _log.warning("trial job %s stopped at its time limit (%s)", job_id, exc.scope)
        _fail_timed_out_job(job_id, exc)


def _claim_run_status(session, run_id: str, status: str, **values: Any) -> bool:
    """Move a Run to ``status`` unless it is already terminal; ``True`` if this call did.

    A single conditional ``UPDATE ... WHERE status NOT IN (terminal)`` is the
    arbiter between concurrent finalisers (two trial workers that both see
    the last trial finish, a retried delivery, a stale reconcile): exactly
    one of them matches the row, so only that caller may fire the run's
    terminal side effects (webhooks, emails, rank stamping, auto-publish).
    Postgres re-checks the predicate after waiting on the row lock and
    SQLite serialises writers, so both backends give one winner. A terminal
    Run is also never moved back to ``running`` by a stale in-flight check.
    The caller owns the commit.
    """
    result = session.execute(
        update(Run)
        .where(Run.id == run_id, Run.status.notin_(TERMINAL_RUN_STATUSES))
        .values(status=status, **values)
    )
    return result.rowcount == 1


def _leaderboard_to_json(lb: pd.DataFrame | None) -> list[dict[str, Any]] | None:
    if lb is None:
        return None
    try:
        return lb.reset_index().to_dict(orient="records")
    except Exception:
        return None


def _summarise_metrics(
    leaderboard: list[dict[str, Any]] | None,
) -> dict[str, Any] | None:
    """Very small summary: number of rows + best non-baseline row."""
    if not leaderboard:
        return None
    return {
        "rows": len(leaderboard),
        "best": best_leaderboard_row(leaderboard),
    }


DATASET_UNREADABLE = "the dataset of this run could not be read; upload it again"


def _run_workspace_id(run_id: str | None) -> str | None:
    """Workspace of ``run_id`` via its experiment and project, else ``None``.

    The one source of truth for whose data a run, trial, ensemble or action
    may load: a workspace named in a payload is never used.
    """
    if not run_id:
        return None
    try:
        with get_session() as s:
            return s.scalar(
                select(Project.workspace_id)
                .join(Experiment, Experiment.project_id == Project.id)
                .join(Run, Run.experiment_id == Experiment.id)
                .where(Run.id == run_id)
            )
    except Exception:  # noqa: BLE001 — no DB, no workspace, no read
        _log.exception("could not resolve the workspace of run %s", run_id)
        return None


def _fire_run_event(run_id: str, event_type: str) -> None:
    """Best-effort webhook fan-out for run lifecycle transitions.

    Loads the workspace_id off the run's experiment → project chain and
    asynchronously dispatches. Never raises so a webhook target outage
    can't escalate into a run-status corruption.
    """
    try:
        from pycaret_server.webhooks import fire_event_async

        with get_session() as s:
            run: Run | None = s.get(Run, run_id)
            if run is None:
                return
            workspace_id = (
                s.query(Project.workspace_id)
                .join(Experiment, Experiment.project_id == Project.id)
                .filter(Experiment.id == run.experiment_id)
                .scalar()
            )
            if not workspace_id:
                return
            payload = {
                "workspace_id": workspace_id,
                "run_id": run.id,
                "experiment_id": run.experiment_id,
                "status": run.status,
                "duration_ms": run.duration_ms,
                "error": run.error,
            }
        fire_event_async(event_type, payload)
    except Exception:  # noqa: BLE001
        _log.exception("failed to fire webhook %s for run %s", event_type, run_id)
    if event_type in ("run.succeeded", "run.failed"):
        # Email notification per the creator's preferences; best-effort.
        from pycaret_server.notifications import notify_run_finished

        notify_run_finished(run_id)


def _duration_ms(started_at: datetime | None, finished_at: datetime) -> float:
    """Compute a duration in ms, treating naive datetimes as UTC.

    SQLite drops ``tzinfo`` on round-trip; rows loaded back from the DB
    are tz-naive even though we stamp them tz-aware. Coerce both sides
    to UTC before subtracting so the arithmetic never trips on a
    naive/aware mismatch.
    """
    if started_at is None:
        return 0.0
    if started_at.tzinfo is None:
        started_at = started_at.replace(tzinfo=UTC)
    if finished_at.tzinfo is None:
        finished_at = finished_at.replace(tzinfo=UTC)
    return (finished_at - started_at).total_seconds() * 1000


def _configured_metric(*param_sources: dict[str, Any] | None) -> str | None:
    """First ``optimize`` / ``sort`` metric found in the given plan_params dicts.

    A compare Run's original ``plan_params`` (kept on ``run.snapshot``) carry the
    user's primary metric; the per-trial copies do not reliably do so. ``create``
    runs have no such setting, so this returns None and Accuracy / R2 apply.
    """
    for params in param_sources:
        for key in ("optimize", "sort"):
            value = (params or {}).get(key)
            if value:
                return str(value)
    return None


def _safe_explain(exp: Any, model: Any, task: Any, metric: str | None = None) -> dict[str, Any]:
    """Compute explainability; never raises and never returns None.

    Returns the result dict (``status="ok"``), ``{"status": "skipped", ...}`` for
    unsupported tasks, or ``{"status": "failed", "error": ...}`` so the API can
    tell "failed" apart from "never computed".
    """
    import time

    from pycaret.core.tasks import TaskType
    from pycaret.logging.events import EventKind

    if task not in (TaskType.CLASSIFICATION, TaskType.REGRESSION):
        return {"status": "skipped", "reason": f"explainability not supported for task {task}"}
    t0 = time.perf_counter()
    try:
        from pycaret_server.runs.explain import explain_from_experiment

        result = explain_from_experiment(
            exp,
            model,
            is_classification=task == TaskType.CLASSIFICATION,
            metric=metric,
        )
        _log.info("explainability computed in %.2fs", time.perf_counter() - t0)
        return result
    except Exception as exc:  # noqa: BLE001
        elapsed = time.perf_counter() - t0
        _log.warning("explainability failed after %.2fs", elapsed, exc_info=True)
        err = f"{type(exc).__name__}: {exc}"
        try:
            exp.logger.log(
                EventKind.WARNING,
                message=f"Explainability failed: {err}",
                payload={"stage": "explain", "error": err},
            )
        except Exception:  # noqa: BLE001
            pass
        return {"status": "failed", "error": err}


def _cv_mean_metrics(metrics_df: Any) -> dict[str, Any]:
    """Summarise an engine CV table as the cross-validation mean.

    The engine's tables hold one row per fold plus ``Mean`` and ``Std`` rows;
    a trial's leaderboard metrics are the ``Mean`` row. Member trials and
    ensembles both go through here so the leaderboard compares the same
    statistic. A table without a ``Mean`` row falls back to its first row;
    no table (clustering / anomaly models) gives ``{}``.
    """
    if metrics_df is None or not hasattr(metrics_df, "loc") or len(metrics_df) == 0:
        return {}
    try:
        row = metrics_df.loc["Mean"] if "Mean" in metrics_df.index else metrics_df.iloc[0]
        values = row.to_dict()
    except Exception:  # noqa: BLE001 — an odd table must not fail the trial
        _log.warning("could not read the metrics table", exc_info=True)
        return {}
    return {str(k): v for k, v in values.items() if k not in ("Model", "index")}


def _spec_from_payload(
    payload: dict[str, Any], run: Run, setup_override: dict[str, Any] | None = None
) -> RunSpec:
    """The ``RunSpec`` a trial / ensemble Job describes (setup layered as documented below)."""
    snapshot = run.snapshot or {}
    return RunSpec(
        run_id=run.id,
        experiment_id=payload.get("experiment_id") or run.experiment_id,
        task=TaskType(payload.get("task") or payload.get("task_type") or snapshot.get("task")),
        target=payload.get("target") or snapshot.get("target"),
        setup_params={
            **dict(payload.get("setup_params") or {}),
            **dict(payload.get("variant_override") or {}),
            **dict(setup_override or {}),
        },
        model_id=payload.get("model_id"),
        plan_params=dict(payload.get("plan_params") or {}),
        sklearn_dataset=payload.get("sklearn_dataset"),
        data_inline=payload.get("data_inline"),
        data_source_path=payload.get("data_source_path"),
        target_override=payload.get("target_override"),
        pipeline_spec_steps=payload.get("pipeline_spec_steps"),
    )


def _is_panel_payload(payload: dict[str, Any], run: Run) -> bool:
    """A forecasting trial over many series (a series column is set)."""
    from pycaret_server.api.model_selection import SERIES_COLUMN_SETUP_KEY

    task = payload.get("task") or payload.get("task_type") or (run.snapshot or {}).get("task")
    setup = payload.get("setup_params") or {}
    return task == TaskType.TIME_SERIES.value and bool(setup.get(SERIES_COLUMN_SETUP_KEY))


def _load_panel(payload: dict[str, Any], run: Run) -> tuple[Any, RunSpec]:
    """The prepared series of a many-series trial, and its ``RunSpec``."""
    from pycaret_server.api.model_selection import time_series_choices
    from pycaret_server.runs.panel import prepare_panel
    from pycaret_server.runs.time_series import GAP_FILL_INTERPOLATE, GAP_FILL_RULES

    spec = _spec_from_payload(payload, run)
    df, target = get_orchestrator()._load_raw_data(spec)  # noqa: SLF001
    target = target or spec.target
    choices = time_series_choices(spec.setup_params)
    rule = choices.get("gap_fill")
    panel = prepare_panel(
        df,
        target,
        choices["series_column"],
        date_column=choices["date_column"],
        steps=spec.pipeline_spec_steps or [],
        duplicates=choices["duplicates"],
        bad_dates=choices["bad_dates"],
        drop_text=choices["drop_text"],
        gap_fill=rule if rule in GAP_FILL_RULES else GAP_FILL_INTERPOLATE,
        calendar=choices.get("calendar"),
        cap=choices.get("series_cap"),
        min_rows=int(choices.get("series_min_rows") or 0),
    )
    spec.target = target
    return panel, spec


def _panel_trial_values(
    payload: dict[str, Any], trial: Trial, panel: Any, spec: RunSpec, run_id: str
) -> dict[str, Any]:
    """Train ``trial``'s algorithm on every series; the trial row's new values.

    The engine is called once per series with the run's settings; the
    trial's metrics are their mean, ``params._series`` the per-series table
    and the artifact a :class:`~pycaret_server.runs.panel.PanelForecaster`.
    Tuning and explanations are per-series work this trial does not do.
    """
    from pycaret_server.api.model_selection import DEFAULT_FH
    from pycaret_server.runs.panel import fit_panel

    model_id = str(spec.model_id or trial.model_id)

    def fit_one(_key: str, frame: pd.DataFrame) -> tuple[Any, dict[str, Any]]:
        setup = dict(spec.setup_params)
        if spec.pipeline_spec_steps is not None:
            setup["_pipeline_spec_steps"] = spec.pipeline_spec_steps
            setup["_pipeline_spec_columns"] = list(frame.columns)
        exp = _build_experiment(TaskType.TIME_SERIES, spec.target, setup)
        exp.fit(frame)
        outcome = execute_plan(exp, "create", model_id=model_id, plan_params=spec.plan_params)
        model = (outcome.models or [None])[0] or outcome.best_model
        if model is None:
            raise RuntimeError("engine returned no fitted model")
        return with_original_labels(model, exp), _cv_mean_metrics(outcome.leaderboard)

    fh = int(spec.setup_params.get("fh") or DEFAULT_FH)
    model, raw_metrics, record = fit_panel(panel, fit_one, fh=fh)
    metrics_dict, metric_notes = sanitize_metrics(raw_metrics, TaskType.TIME_SERIES.value)
    metrics_dict, absurd = drop_absurd_metrics(metrics_dict)
    artifact = get_orchestrator()._save_trial_artifact(run_id, trial.model_id, model)  # noqa: SLF001
    first = next(iter(model.forecasters.values()))
    params: dict[str, Any] = {**_extract_params(first), "_series": record}
    notes = [*panel.notes, *metric_notes, *absurd]
    if notes:
        params["_notes"] = notes
    if (payload.get("tuning") or {}).get("method") in ("random", "grid", "optuna", "hpo"):
        params["_tuning_skipped"] = "several series"
    return {
        "metrics": metrics_dict,
        "stored_path": artifact["stored_path"],
        "sha256": artifact["sha256"],
        "size_bytes": artifact["size_bytes"],
        "params": params,
        "status": "succeeded",
    }


def _breadth_for_run(run_id: str, exp: Any) -> None:
    """Custom metrics of a run, for the whole-run path (bring-your-own estimators need an agent)."""
    from pycaret_server import breadth

    session = get_session()
    try:
        run = session.get(Run, run_id)
        breadth.prepare_experiment(exp, run.snapshot if run else None, on_agent=False, server_actions=True)
    finally:
        session.close()


def _fit_experiment_from_payload(
    payload: dict[str, Any],
    run: Run,
    *,
    setup_override: dict[str, Any] | None = None,
    loader: Any = None,
    logger: Any = None,
) -> tuple[Any, RunSpec]:
    """Rebuild and fit the engine ``Experiment`` a trial / ensemble Job describes.

    Member trials and the ensembles built from them must see the same data,
    split and preprocessing for their metrics to be comparable, so both job
    kinds fit through this one function. ``setup_params`` are layered as:
    the Job's own, then a search-plan ``variant_override``, then
    ``setup_override`` (e.g. ensembles force ``n_jobs=1``).

    Returns
    -------
    tuple
        The fitted experiment and the ``RunSpec`` it was built from.
    """
    spec = _spec_from_payload(payload, run, setup_override)
    # ``loader`` / ``logger`` let a compute agent reuse this very function with
    # its own data source and event sink (no database on its side).
    df, target = (loader or get_orchestrator())._load_data(spec)  # noqa: SLF001
    pre = preflight_supervised(
        df,
        target or spec.target,
        spec.task.value,
        spec.setup_params,
        spec.pipeline_spec_steps,
    )
    df, spec.setup_params = pre.df, pre.setup_params
    spec.preflight_notes = [*pre.notes, *(df.attrs.get("notes") or [])]
    share = automl_search.sample_share(payload)
    if share is not None:
        # AutoML screening stage: a reproducible sample of the rows (see automl.search).
        total = len(df)
        df = automl_search.sample_rows(
            df,
            target or spec.target,
            spec.task.value,
            share,
            min_rows=int((payload.get("automl") or {}).get("min_sample_rows") or 0),
            full_below=int((payload.get("automl") or {}).get("full_data_below_rows") or 0),
            min_per_class=int((payload.get("automl") or {}).get("min_rows_per_class") or 0),
            seed=int(spec.setup_params.get("session_id") or 0),
        )
        payload["_automl_rows"] = [len(df), total]
    setup_params = dict(spec.setup_params)
    if spec.pipeline_spec_steps is not None:
        setup_params["_pipeline_spec_steps"] = spec.pipeline_spec_steps
        setup_params["_pipeline_spec_columns"] = list(df.columns)
    exp = _build_experiment(spec.task, target or spec.target, setup_params)
    exp.logger = logger or DBEventLogger(run_id=run.id, experiment_id=spec.experiment_id)
    exp.fit(df)
    # Custom metrics and bring-your-own estimators of the run (an agent passes its own ``loader``).
    from pycaret_server import breadth

    breadth.prepare_experiment(exp, run.snapshot, on_agent=loader is not None)
    return exp, spec


def _check_job_run(job: Job, run_id: str) -> None:
    """Refuse a payload whose run is not the Job row's own run.

    The payload is stored in the DB and Redis, so it is checked against the
    Job's ``run_id`` column before anything is loaded or written.
    """
    if job.run_id and str(job.run_id) != str(run_id):
        _log.warning("job %s: payload run does not match the job's run", job.id)
        raise ValueError("job payload does not match its run")


def _check_trial_of_run(trial: Trial, run: Run) -> None:
    """Refuse a trial of another run, so a payload never touches it."""
    if trial.run_id != run.id:
        _log.warning("trial %s is not a trial of run %s", trial.id, run.id)
        raise ValueError("job payload does not match its run")


def execute_trial_job(job_id: str) -> None:
    """Execute one ``kind="trial"`` Job within its plan's training time."""
    run_trial_job_limited(job_id, _execute_trial_job, whole_run=True)


def _execute_trial_job(job_id: str) -> None:
    """Phase 0-v2: execute a single ``kind="trial"`` Job.

    This is the new per-Trial worker entrypoint — runs
    ``create_model(model_id)`` for ONE algorithm, stamps the matching
    Trial row, then calls :func:`reconcile_run_status` so the parent
    Run flips state when its last Trial finishes.

    Called from both the in-process executor (via
    ``orchestrator.submit_trial_job``) and the redis worker (via the
    ``trial`` handler registered in ``worker.py``).
    """
    session = get_session()
    try:
        job = session.get(Job, job_id)
        if job is None:
            return
        payload = job.payload or {}
        trial_id = payload.get("trial_id")
        run_id = payload.get("run_id")
        if not trial_id or not run_id:
            return
        _check_job_run(job, run_id)
        trial = session.get(Trial, trial_id)
        run = session.get(Run, run_id)
        if trial is None or run is None:
            return
        _check_trial_of_run(trial, run)
        if trial.status in ("cancelled", "failed", "succeeded"):
            # Cancelled (or reaped) before a worker got to it.
            return
        if _automl_skip(session, run, trial, payload):
            return

        # Mark Trial running + bump Run to running on first Trial.
        now = datetime.now(UTC)
        trial.status = "running"
        trial.started_at = trial.started_at or now
        if run.status == "queued":
            run.status = "running"
            run.started_at = run.started_at or now
        session.commit()
        _fire_run_event(run_id, "trial.running")
        try:
            # Where this trial runs: the worker's own environment (best-effort provenance).
            from pycaret_server.repro.service import record_trial_start

            record_trial_start(session, trial, run)
        except Exception:  # noqa: BLE001 - provenance never blocks training
            session.rollback()
            _log.warning("could not record trial provenance %s", trial_id, exc_info=True)

        orchestrator = get_orchestrator()
        explain_args: tuple[Any, ...] | None = None
        fitted_data = False  # a failure before this is the data's / a step's
        try:
            # Optuna was checked when the spec was saved, but this worker may run
            # a different install: fail fast, before any training, with the same
            # message as the 422.
            if (
                (payload.get("tuning") or {}).get("method") == "optuna"
                and not payload.get("is_baseline")
                and not optuna_available()
            ):
                raise RuntimeError(OPTUNA_MISSING)
            if _is_panel_payload(payload, run):
                panel, panel_spec = _load_panel(payload, run)
                fitted_data = True
                values = _panel_trial_values(payload, trial, panel, panel_spec, run_id)
                finished = datetime.now(UTC)
                values["finished_at"] = finished
                values["duration_ms"] = _duration_ms(trial.started_at, finished)
                if _finish_trial_if_active(session, trial_id, values):
                    _fire_run_event(run_id, "trial.succeeded")
                else:
                    _discard_artifact(values["stored_path"])
            else:
                exp, spec = _fit_experiment_from_payload(payload, run)
                fitted_data = True
                from pycaret_server.automl import imbalance as imbalance_mod

                imbalance_block = None if payload.get("is_baseline") else payload.get("imbalance")
                to_train, create_params, imbalance_record = imbalance_mod.prepare(
                    exp,
                    str(spec.model_id or trial.model_id),
                    dict(spec.plan_params or {}),
                    imbalance_block if isinstance(imbalance_block, dict) else None,
                )
                outcome = execute_plan(
                    exp,
                    "create",
                    model_id=to_train,
                    plan_params=create_params,
                )
                # ``create`` always returns one model in outcome.models[0].
                model = (outcome.models or [None])[0]
                if model is None and outcome.best_model is not None:
                    model = outcome.best_model
                if model is None:
                    raise RuntimeError("engine returned no fitted model")

                # Optional tuning step: manual params stay fixed, the catalogue's
                # search space is searched. Baseline trials are never tuned.
                tuning = payload.get("tuning") or {}
                tuned_info: dict[str, Any] | None = None
                tuning_skipped: str | None = None
                cv_history: dict[str, list] | None = None
                tuned_metrics: dict[str, Any] | None = None
                if (
                    tuning.get("method") in ("random", "grid", "optuna", "hpo")
                    and imbalance_mod.is_resampling(imbalance_block)
                    and not payload.get("is_baseline")
                ):
                    # The search space belongs to the wrapped algorithm (see automl.imbalance).
                    tuning_skipped = "resampling"
                elif tuning.get("method") == "hpo" and not payload.get("is_baseline"):
                    from pycaret_server.hpo import inline as _hpo_inline

                    model, tuned_info, tuned_metrics = _hpo_inline.apply(
                        exp,
                        model,
                        {**tuning, "fixed_params": list(payload.get("fixed_params") or [])},
                        optimize=_configured_metric((run.snapshot or {}).get("plan_params"), spec.plan_params),
                        task=spec.task.value,
                    )
                elif tuning.get("method") in ("random", "grid", "optuna") and not payload.get(
                    "is_baseline"
                ):
                    tune_kwargs: dict[str, Any] = {
                        "search_algorithm": tuning["method"],
                        "fold": _tuning_folds(tuning, spec),
                        "fixed_params": list(payload.get("fixed_params") or []),
                        "max_grid_size": MAX_GRID_COMBINATIONS,
                        "optimize": _configured_metric(
                            (run.snapshot or {}).get("plan_params"), spec.plan_params
                        ),
                    }
                    if tuning["method"] == "random":
                        tune_kwargs["n_iter"] = int(tuning.get("n_iter") or DEFAULT_TUNING_ITER)
                    elif tuning["method"] == "optuna":
                        # The engine's ``n_iter`` is optuna's trial budget.
                        tune_kwargs["n_iter"] = int(tuning.get("n_trials") or DEFAULT_TUNING_TRIALS)
                        tune_kwargs["timeout"] = float(
                            tuning.get("timeout") or DEFAULT_TUNING_TIMEOUT_S
                        )
                    tune_result = exp.tune_model(model, **tune_kwargs)
                    if getattr(tune_result, "search", None) is None:
                        # The engine found nothing to search and just refit: do not
                        # present this trial as tuned.
                        tuning_skipped = "no search space"
                    else:
                        model = tune_result.pipeline
                        tuned_info = {
                            "method": tuning["method"],
                            "folds": tune_kwargs["fold"],
                            "n_iter": tune_kwargs.get("n_iter"),
                            "fixed_params": tune_kwargs["fixed_params"],
                            "best_params": _jsonable_dict(tune_result.best_params),
                        }
                        if isinstance(tuning.get("fallback"), dict):
                            tuned_info["fallback"] = tuning["fallback"]
                        if tuning["method"] == "optuna":
                            search = tune_result.search
                            tuned_info["n_iter"] = None
                            tuned_info["n_trials"] = tune_kwargs["n_iter"]
                            tuned_info["timeout"] = tune_kwargs["timeout"]
                            tuned_info["trials_run"] = len(getattr(search, "history", []) or [])
                            tuned_info["stopped_by_timeout"] = bool(
                                getattr(search, "stopped_by_timeout", False)
                            )
                        cv_results = getattr(tune_result, "cv_results", None)
                        if cv_results is not None:
                            cv_history = _shrink_cv_history(cv_results)
                        tm = getattr(tune_result, "metrics", None)
                        if tm is not None and hasattr(tm, "index") and "Mean" in tm.index:
                            tuned_metrics = {
                                k: (float(v) if isinstance(v, (int, float)) else v)
                                for k, v in tm.loc["Mean"].to_dict().items()
                            }

                # The trial's leaderboard metrics are the CV mean of its fold table.
                # An empty or fully undefined table fails the trial (coded) instead
                # of "succeeding" with nothing to rank; partly undefined ones are
                # nulled and flagged.
                cv_warnings = list(outcome.extra.get("warnings") or [])
                raw_metrics = tuned_metrics or _cv_mean_metrics(outcome.leaderboard)
                if not raw_metrics and cv_warnings:
                    # No validation fold worked: the model's own reason says more
                    # than "no metrics".
                    raise ValueError(str(cv_warnings[0].get("params", {}).get("reason") or ""))
                metrics_dict, metric_notes = sanitize_metrics(raw_metrics, spec.task.value)
                metrics_dict, absurd = drop_absurd_metrics(metrics_dict)
                metric_notes = [
                    *metric_notes,
                    *absurd,
                    *cv_warnings,
                    *result_notes(
                        exp,
                        model,
                        spec.task.value,
                        metrics_dict,
                        is_baseline=bool(trial.is_baseline),
                    ),
                ]

                # The baseline shares model_id "dummy" with a user-selected dummy
                # trial; key its artifact on "baseline" so they never collide.
                artifact = orchestrator._save_trial_artifact(  # noqa: SLF001
                    run_id,
                    "baseline" if trial.is_baseline else trial.model_id,
                    with_original_labels(model, exp),
                )

                trial_params = dict(artifact["params"] or {})
                if spec.preflight_notes or metric_notes:
                    trial_params["_notes"] = [*spec.preflight_notes, *metric_notes]
                if tuning_skipped is not None:
                    trial_params["_tuning_skipped"] = tuning_skipped
                if imbalance_record is not None:
                    trial_params["_imbalance"] = imbalance_record
                if isinstance(payload.get("automl"), dict):
                    from pycaret_server.automl.search import record as automl_record

                    trial_params["_automl"] = automl_record(payload)
                if isinstance(payload.get("recipe"), dict):
                    # What this model's data went through (its own recipe).
                    trial_params["_recipe"] = _recipe_record(payload["recipe"], model)
                if isinstance(tuning.get("fallback"), dict):
                    # The submitted grid was too big, so a random search ran; the
                    # web renders this as a localised note from code + params.
                    trial_params["_tuning_fallback"] = {
                        "code": "tuning_grid_fallback_random",
                        "params": tuning["fallback"],
                    }
                if tuned_info is not None:
                    trial_params["_tuning"] = tuned_info
                    # Same keys the follow-on tune action writes, so the existing
                    # optimisation-history panel on Trial detail renders them.
                    trial_params["_best_params"] = tuned_info["best_params"]
                    if cv_history:
                        trial_params["_cv_history"] = cv_history
                finished = datetime.now(UTC)
                if _finish_trial_if_active(
                    session,
                    trial_id,
                    {
                        "metrics": metrics_dict,
                        "stored_path": artifact["stored_path"],
                        "sha256": artifact["sha256"],
                        "size_bytes": artifact["size_bytes"],
                        "params": trial_params,
                        "status": "succeeded",
                        "finished_at": finished,
                        "duration_ms": _duration_ms(trial.started_at, finished),
                    },
                ):
                    _fire_run_event(run_id, "trial.succeeded")
                    explain_args = (
                        exp,
                        model,
                        spec.task,
                        _configured_metric(
                            (run.snapshot or {}).get("plan_params"), spec.plan_params
                        ),
                    )
                else:
                    # Cancelled during the fit: not a result, so drop the artifact.
                    _discard_artifact(artifact["stored_path"])
        except Exception as exc:  # noqa: BLE001
            _log.exception("trial job %s failed", job_id)
            session.rollback()
            finished = datetime.now(UTC)
            failure: dict[str, Any] = {
                "status": "failed",
                "error": f"{type(exc).__name__}: {exc}",
                "finished_at": finished,
                "duration_ms": _duration_ms(trial.started_at, finished),
            }
            # A step's or an algorithm's own failure is coded like any engine error.
            coded = coded_model_failure(
                exc if fitted_data else coded_step_failure(exc),
                model_id=trial.model_id,
                rows=_payload_rows(payload),
                time_series=(payload.get("task") or payload.get("task_type")) == "time_series"
                or (run.snapshot or {}).get("task") == "time_series",
            )
            err_code, err_params = coded_params(coded)
            if err_code is not None:
                # Machine-readable twin of ``error``; the web shows it translated.
                # Merge, don't replace: keep e.g. an ensemble's ``_ensemble`` record.
                failure["params"] = {
                    **(trial.params or {}),
                    "_error": {"code": err_code, "params": err_params},
                }
            if _finish_trial_if_active(session, trial_id, failure):
                _fire_run_event(run_id, "trial.failed")

        # Last Trial standing? Flip the Run.
        reconcile_run_status(session, run_id)

        # Explainability runs AFTER the trial result is durable and the Run has
        # been reconciled, so a slow or failing computation can never delay or
        # endanger either. Stored with its own commit.
        if explain_args is not None:
            try:
                explained = dict(_safe_explain(*explain_args) or {})
                from pycaret_server.automl.latency import from_experiment as _latency

                speed = _latency(explain_args[0], explain_args[1])
                if speed is not None:
                    explained["latency"] = speed
                trial.explain = explained
                session.commit()
            except Exception:  # noqa: BLE001
                session.rollback()
                _log.exception("could not persist explainability for trial %s", trial_id)
    finally:
        session.close()


TERMINAL_TRIAL_STATES = ("succeeded", "failed", "cancelled")


def _automl_skip(session, run: Run, trial: Trial, payload: dict[str, Any]) -> bool:
    """End a queued trial the AutoML budget or early stopping rules out.

    The trial is ``cancelled`` with ``params["_automl"]["decision"]`` saying why;
    the run is then reconciled like after any other trial. True when skipped.
    """
    try:
        reason = automl_search.skip_reason(session, run, trial, payload)
    except Exception:  # noqa: BLE001 - when in doubt, train
        _log.exception("AutoML skip check failed for trial %s", trial.id)
        session.rollback()
        return False
    if reason is None:
        return False
    now = datetime.now(UTC)
    values = {
        "status": "cancelled",
        "finished_at": now,
        "params": {
            **(trial.params or {}),
            "_automl": automl_search.record(payload, decision=reason),
        },
    }
    if _finish_trial_if_active(session, trial.id, values):
        _fire_run_event(run.id, "trial.cancelled")
    reconcile_run_status(session, run.id)
    return True


def _source_recipe(trial_ids: list[str]) -> dict[str, Any] | None:
    """The recipe a follow-on trial (tune / ensemble of one model) inherits.

    The saved source pipeline already carries its recipe, so the follow-on
    model is fitted on it; this only copies the description.
    """
    if not trial_ids:
        return None
    session = get_session()
    try:
        src = session.get(Trial, trial_ids[0])
        recipe = (src.params or {}).get("_recipe") if src is not None else None
        return dict(recipe) if isinstance(recipe, dict) else None
    finally:
        session.close()


def _recipe_record(recipe: dict[str, Any], model: Any) -> dict[str, Any]:
    """``recipe`` plus, when it can be read off the fitted model, what was applied."""
    record = dict(recipe)
    try:
        import json

        from pycaret.steps.recipes import describe_fitted

        applied = describe_fitted(model, list(recipe.get("steps") or []))
        record["applied"] = json.loads(json.dumps(applied, default=str))
    except Exception:  # noqa: BLE001 - the description never fails a trial
        _log.warning("could not describe the fitted recipe", exc_info=True)
    return record


def _payload_rows(payload: dict[str, Any]) -> int:
    """Rows of the job's data when they travel with it (0 when unknown)."""
    rows = payload.get("data_inline")
    return len(rows) if isinstance(rows, list) else 0


def _tuning_folds(tuning: dict[str, Any], spec: RunSpec) -> int:
    """Tuning folds, never more than the preflight allowed for this data."""
    folds = int(tuning.get("folds") or DEFAULT_TUNING_FOLDS)
    if any(
        str(n.get("code", "")).startswith("preflight_folds_reduced") for n in spec.preflight_notes
    ):
        folds = min(folds, int(spec.setup_params.get("fold") or folds))
    return folds


def _finish_trial_if_active(session, trial_id: str, values: dict[str, Any]) -> bool:
    """Write a trial's terminal state unless it already has one.

    A trial cancelled while its fit was running must stay ``cancelled``; the
    conditional UPDATE makes that race-free. Commits either way and returns
    True only when this call wrote the row (the caller then runs side
    effects such as events and explainability).
    """
    result = session.execute(
        update(Trial)
        .where(Trial.id == trial_id, Trial.status.notin_(TERMINAL_TRIAL_STATES))
        .values(**values)
        .execution_options(synchronize_session=False)
    )
    session.commit()
    trial = session.get(Trial, trial_id)
    if trial is not None:
        session.refresh(trial)
    if result.rowcount and trial is not None:
        try:
            # Compute used by this trial, priced with the workspace's own unit prices.
            from pycaret_server.costs.usage import record_trial_usage

            record_trial_usage(session, trial)
        except Exception:  # noqa: BLE001 - cost tracking never blocks training
            session.rollback()
            _log.warning("could not record usage of trial %s", trial_id, exc_info=True)
    return bool(result.rowcount)


def _discard_artifact(uri: str | None) -> None:
    """Best-effort delete of an artifact whose trial was cancelled mid-fit."""
    if not uri:
        return
    try:
        from pycaret_server.storage import get_object_store

        get_object_store().delete(uri)
    except Exception:  # noqa: BLE001
        _log.warning("could not delete artifact of cancelled trial: %s", uri)


def _ranked_leaderboard(
    session, run: Run, trials: list[Trial]
) -> tuple[list[dict[str, Any]], dict[int, Trial], str | None]:
    """Best-first leaderboard rows of the succeeded Trials, the Trial behind each
    row (keyed by ``id(row)``) and the metric they were ranked by.

    Search-plan trials are named ``variant-<idx>-<model>``; the variant index
    is a column so legacy callers can keep grouping by Variant. Ranking uses
    the user's chosen metric, else the task default (see ``runs.ranking``).
    """
    succeeded = [t for t in trials if t.status == "succeeded" and t.metrics]
    leaderboard: list[dict[str, Any]] = []
    row_trials: dict[int, Trial] = {}
    for t in succeeded:
        row: dict[str, Any] = {"Model": t.model_id}
        if t.is_baseline:
            row["Baseline"] = True
        row_trials[id(row)] = t
        if t.name and t.name.startswith("variant-"):
            parts = t.name.split("-", 2)
            if len(parts) >= 2 and parts[1].isdigit():
                row["Variant"] = int(parts[1])
        row.update(t.metrics or {})
        leaderboard.append(row)
    exp_row = session.get(Experiment, run.experiment_id)
    task_value = (exp_row.task if exp_row is not None else None) or (run.snapshot or {}).get("task")
    order, ranked_by = rank_metrics(
        str(task_value) if task_value else None,
        list(leaderboard),
        ((run.snapshot or {}).get("plan_params"),),
    )
    ranked = automl_search.screening_last([leaderboard[i] for i in order], row_trials, run)
    return ranked, row_trials, ranked_by


def _stamp_ranks(leaderboard: list[dict[str, Any]], row_trials: dict[int, Trial]) -> None:
    """Write rank / is_best on the Trial rows. The baseline appears in the
    leaderboard but is never ranked / best."""
    rank = 0
    for row in leaderboard:
        t = row_trials[id(row)]
        if t.is_baseline:
            t.rank = None
            t.is_best = False
            continue
        rank += 1
        t.rank = rank
        t.is_best = rank == 1


def _rerank_finished_run(session, run: Run) -> None:
    """Re-rank a finished Run after a trial was added to it (ensemble / tuned).

    The Run keeps its status; only the cached leaderboard, ``ranked_by`` and
    the Trials' rank / is_best are refreshed, so a late trial that beats the
    current best becomes the best everywhere. Waits while any trial is still
    in flight (the last one to finish re-ranks).
    """
    if run.status != "succeeded":
        return

    def read() -> list[Trial]:
        return list(
            session.scalars(
                select(Trial)
                .where(Trial.run_id == run.id)
                .order_by(Trial.rank.is_(None), Trial.rank, Trial.created_at, Trial.id)
            ).all()
        )

    def needs_ranking(trials: list[Trial]) -> bool:
        # Nothing in flight, and a trial that has no place yet; otherwise the
        # stored ranks (also those of runs finished before ``ranked_by``) stay.
        if not trials or {t.status for t in trials} & {"queued", "running"}:
            return False
        return any(
            t.status == "succeeded" and t.metrics and not t.is_baseline and t.rank is None
            for t in trials
        )

    # Cheap checks first, without a lock.
    if not needs_ranking(read()):
        return
    # One re-ranker at a time per run (no-op on SQLite); key-share so readers
    # and trial updates are not blocked. Re-read under the lock and re-check.
    session.execute(select(Run.id).where(Run.id == run.id).with_for_update(key_share=True))
    session.expire_all()
    trials = read()
    if not needs_ranking(trials):
        session.rollback()
        return
    leaderboard, row_trials, ranked_by = _ranked_leaderboard(session, run, trials)
    if not leaderboard:
        session.rollback()
        return
    run.leaderboard = leaderboard
    if ranked_by is not None:
        run.metrics_summary = {**(run.metrics_summary or {}), "ranked_by": ranked_by}
    _stamp_ranks(leaderboard, row_trials)
    session.commit()


def reconcile_run_status(session, run_id: str) -> None:
    """Recompute a Run's status from its Trials' statuses.

    Rules:

    - Any Trial still ``queued`` or ``running`` → Run is ``running``.
    - Otherwise (all terminal), Run is ``succeeded`` if every Trial
      succeeded; ``failed`` if any failed; ``cancelled`` if any
      cancelled (and none failed); otherwise ``succeeded``.
    - When the Run flips terminal, we cache an aggregate leaderboard
      JSON on it for legacy UI surfaces.
    - The terminal flip is a conditional UPDATE (:func:`_claim_run_status`):
      when several workers finalise the same Run at once, only the one that
      wins it stamps ranks and fires webhooks / emails / auto-publish.

    Force-refreshes the session's identity map first so concurrent
    workers' commits become visible — without this, a worker who
    finished after the others might still see their Trial rows in
    their pre-commit state and never flip the Run.
    """
    # Drop cached state so we see the latest committed Trial rows
    # written by sibling workers.
    session.expire_all()
    run: Run | None = session.get(Run, run_id)
    if run is None:
        return
    if run.status in TERMINAL_RUN_STATUSES:
        _rerank_finished_run(session, run)
        return
    trials = session.scalars(select(Trial).where(Trial.run_id == run_id)).all()
    if not trials:
        return
    statuses = {t.status for t in trials}
    if statuses & {"queued", "running"}:
        # Some still in flight — keep Run as running. Guarded, so a stale
        # view can't pull a Run another worker just finalised back to running.
        if run.status != "running":
            _claim_run_status(session, run_id, "running")
            session.commit()
        return
    # AutoML: when the screening stage is over, the retrain stage starts and
    # the run keeps running (``automl.search.advance`` spawns it once).
    try:
        if automl_search.advance(session, run, list(trials)):
            return
    except Exception:  # noqa: BLE001 - a failed stage 2 must not leave the run hanging
        session.rollback()
        _log.exception("AutoML stage 2 could not start for run %s", run_id)
        session.expire_all()
        trials = session.scalars(select(Trial).where(Trial.run_id == run_id)).all()
    # All terminal. Work out the outcome without touching the ORM row: the
    # conditional UPDATE below decides whether this caller finalises at all.
    error: str | None = None
    if "failed" in statuses and "succeeded" not in statuses:
        new_status = "failed"
        texts = {t.error for t in trials if t.status == "failed" and t.error}
        # One reason for all: it is the run's reason. Several: how many failed.
        n_failed = sum(1 for t in trials if t.status == "failed")
        error = texts.pop() if len(texts) == 1 else f"{n_failed} of {len(trials)} trials failed"
    elif "cancelled" in statuses and "succeeded" not in statuses:
        new_status = "cancelled"
    elif "failed" in statuses:
        # Mixed: some succeeded + some failed. Keep the Run as
        # ``succeeded`` so the user can still promote winners, but the
        # error column carries the failed-trial count for visibility.
        new_status = "succeeded"
        error = f"{sum(1 for t in trials if t.status == 'failed')} of {len(trials)} trials failed"
    else:
        new_status = "succeeded"
    finished_at = datetime.now(UTC)

    # Rank + leaderboard cache from succeeded Trials' metrics.
    # Search-plan trials are named ``variant-<idx>-<model>``; surface
    # the variant index as a column so legacy callers can keep
    # grouping by Variant the way ``execute_search_plan`` used to.
    leaderboard, row_trials, ranked_by = _ranked_leaderboard(session, run, trials)
    values: dict[str, Any] = {
        "finished_at": finished_at,
        "duration_ms": _duration_ms(run.started_at, finished_at),
        "leaderboard": leaderboard,
    }
    if error is not None:
        values["error"] = error
    if ranked_by is not None:
        values["metrics_summary"] = {**(run.metrics_summary or {}), "ranked_by": ranked_by}
    if not _claim_run_status(session, run_id, new_status, **values):
        # Another finaliser won: it owns ranks, events, emails, auto-publish.
        session.rollback()
        return
    _stamp_ranks(leaderboard, row_trials)
    session.commit()
    _fire_run_event(run_id, f"run.{new_status}")
    # Guarded scheduled retrain: settle its pending promotion decision now
    # instead of waiting for the schedule's next tick.
    if (run.snapshot or {}).get("triggered_by") == "retrain_schedule":
        try:
            from pycaret_server.retraining import finalize_for_run

            finalize_for_run(session, run_id)
        except Exception:  # noqa: BLE001
            _log.exception("retrain decision finalisation failed for run %s", run_id)
    # Phase 5 auto-publish: when a Run lands in ``succeeded``, enqueue
    # one ``git_publish`` Job per linked repo with ``auto_publish=True``.
    # Failures are swallowed so a flaky Git remote can't corrupt run
    # status — the per-repo error lives on the Job + GitRepository row.
    if new_status == "succeeded":
        try:
            _enqueue_auto_publish(session, run)
        except Exception:  # noqa: BLE001
            _log.exception("auto-publish enqueue failed for run %s", run_id)
    # Best-effort: close the WebSocket fan-out stream.
    try:
        from pycaret_server.runs.broker import event_broker

        event_broker.close_run(run_id)
    except Exception:  # noqa: BLE001
        pass


def _enqueue_auto_publish(session, run: Run) -> None:
    """Look up every enabled, auto-publish-on GitRepository linked to
    this Run's project and enqueue a ``git_publish`` Job for each.

    Same code path as the manual publish button — the worker handler
    calls ``publish_project`` against the same row. No new code in the
    publish service itself.
    """
    from pycaret_server.db import Experiment, GitRepository, Job, Project

    exp = session.get(Experiment, run.experiment_id)
    if exp is None or exp.project_id is None:
        return
    proj = session.get(Project, exp.project_id)
    if proj is None:
        return
    repos = session.scalars(
        select(GitRepository).where(
            GitRepository.project_id == exp.project_id,
            GitRepository.workspace_id == proj.workspace_id,
            GitRepository.enabled.is_(True),
            GitRepository.auto_publish.is_(True),
        )
    ).all()
    if not repos:
        return
    settings = get_settings()
    for repo in repos:
        job = Job(
            kind="git_publish",
            status="queued",
            queue="default",
            payload={
                "git_repository_id": repo.id,
                "project_id": exp.project_id,
                "commit_message": f"pycaret: auto-publish run {run.id}",
            },
            correlation_id=run.id,
        )
        session.add(job)
        session.flush()
        # Best-effort enqueue on redis backend; inprocess relies on the
        # worker poller seeing the row directly.
        if settings.runs_backend == "redis":
            try:
                from pycaret_server.runs.queue_redis import enqueue_job

                enqueue_job(job.id, queue=job.queue, redis_url=settings.redis_url)
            except Exception:  # noqa: BLE001
                _log.exception("git_publish: redis enqueue failed for job %s", job.id)
        else:
            # Inprocess: run synchronously via the worker handler
            # registry so the user sees the result without standing up
            # a separate worker container.
            try:
                from pycaret_server.worker import _HANDLERS  # noqa: PLC2701

                handler = _HANDLERS.get("git_publish")
                if handler is not None:
                    handler(job, session)
                    job.status = "succeeded"
                    job.finished_at = datetime.now(UTC)
            except Exception as exc:  # noqa: BLE001
                _log.exception("git_publish inprocess run failed")
                job.status = "failed"
                job.error = f"{type(exc).__name__}: {exc}"
                job.finished_at = datetime.now(UTC)
    session.commit()


def _extract_params(model: Any) -> dict[str, Any]:
    """Pull JSON-safe hyperparams off the final estimator of a Pipeline.

    Falls back to ``repr(value)`` for anything that isn't JSON-serializable
    (e.g. nested estimators, numpy types) so the model-detail UI can still
    render the field rather than 500ing on the column read.
    """
    estimator = model
    # Forecasting pipelines nest the model one level deeper
    # (ForecastingPipeline -> TransformedTargetForecaster -> model).
    while hasattr(estimator, "steps") and estimator.steps:
        estimator = estimator.steps[-1][1]
    try:
        raw = estimator.get_params(deep=False)
    except Exception:  # noqa: BLE001
        return {}
    import json

    out: dict[str, Any] = {}
    for k, v in raw.items():
        try:
            json.dumps(v)
            out[k] = v
        except Exception:  # noqa: BLE001
            out[k] = repr(v)
    return out


def _jsonable_dict(d: Any) -> dict[str, Any]:
    """Coerce a mapping to a JSON-safe dict (str / number / bool / None;
    everything else becomes repr). Used to stash tune ``best_params`` on a
    new trial without worrying about numpy scalars or non-serialisable
    estimator objects."""
    import json

    if not hasattr(d, "items"):
        return {}
    out: dict[str, Any] = {}
    for k, v in d.items():
        try:
            json.dumps(v)
            out[str(k)] = v
        except Exception:  # noqa: BLE001
            out[str(k)] = repr(v)
    return out


def _shrink_cv_history(cv_results: Any) -> dict[str, list]:
    """Reduce sklearn's ``cv_results_`` dict to plot-friendly columns.

    Tuning's search engine (RandomizedSearchCV / GridSearchCV) returns a
    rich dict keyed by the score / param / fold. We keep just the columns
    the UI needs: per-iteration mean score, std, and the params dict —
    bounded to 200 rows so a wild grid doesn't blow up the trial row.
    """
    if not hasattr(cv_results, "keys") and not isinstance(cv_results, dict):
        return {}

    def _num(x: Any) -> float | None:
        # NaN / inf (a failed candidate) are not JSON: store them as null.
        return float(x) if isinstance(x, (int, float)) and math.isfinite(x) else None

    try:
        mean = list(cv_results.get("mean_test_score", []))[:200]
        std = list(cv_results.get("std_test_score", []))[:200]
        # params is a list of dicts in sklearn's contract.
        raw_params = list(cv_results.get("params", []))[:200]
        params = [_jsonable_dict(p) for p in raw_params]
        # Bayesian (optuna) history also records each trial's outcome.
        states = cv_results.get("state") if "state" in cv_results else None
        state = [str(x) for x in list(states)[:200]] if states is not None else None
    except Exception:  # noqa: BLE001
        return {}
    out: dict[str, list] = {
        "mean_test_score": [_num(x) for x in mean],
        "std_test_score": [_num(x) for x in std],
        "params": params,
    }
    if state is not None:
        out["state"] = state
    return out


# ---------------------------------------------------------------- singleton

_orchestrator: RunOrchestrator | None = None
_orchestrator_lock = threading.Lock()


def get_orchestrator() -> RunOrchestrator:
    """Return the app-level orchestrator, lazily instantiated."""
    global _orchestrator
    with _orchestrator_lock:
        if _orchestrator is None:
            _orchestrator = RunOrchestrator()
        return _orchestrator


def reset_orchestrator() -> None:
    """Tear down the singleton. Tests use this between fixtures."""
    global _orchestrator
    # Detach under the lock but join OUTSIDE it: in-flight workers call
    # get_orchestrator() (needs this lock), so joining while holding it
    # deadlocks teardown whenever a job is still running.
    with _orchestrator_lock:
        orch, _orchestrator = _orchestrator, None
    if orch is not None:
        orch.shutdown()
