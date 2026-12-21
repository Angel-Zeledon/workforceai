"""Phase 1 worker entrypoint.

Long-running process. Polls Redis for queued Job ids; for each one,
looks the Job up in the DB, dispatches it to the matching handler,
heartbeats while it runs, then marks it terminal.

Launch with:

    pycaret-server worker --queues default --worker-id my-host-1

Or run multiple workers on different hosts pointed at the same Redis +
Postgres. Each worker claims Jobs atomically via the ``locked_by`` /
``locked_at`` columns so two workers never run the same Job.

The handler registry is open: any future Job kind (drift_check, batch_predict)
adds itself to ``_HANDLERS`` without touching this loop.
"""

from __future__ import annotations

import logging
import signal
import threading
import time
import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from sqlalchemy import and_, or_, select, update

from pycaret_server.config import get_settings
from pycaret_server.db import Job, Run, get_session

_log = logging.getLogger("pycaret.worker")

# Job kind → handler function. Each handler receives the Job row +
# a DB session and is responsible for updating the Job's status.
JobHandler = Callable[[Job, "object"], None]
_HANDLERS: dict[str, JobHandler] = {}


def register_handler(kind: str, fn: JobHandler) -> None:
    """Register a handler for a Job kind. Idempotent — last registration wins."""
    _HANDLERS[kind] = fn


# -------------------------------------------------------- built-in handlers


def _handle_run(job: Job, session) -> None:
    """Run-kind Job: build the RunSpec from the snapshot, hand to the orchestrator,
    block until it finishes, then mark the Job terminal.

    The orchestrator already writes Trial/Run rows and emits events; the
    worker's job is just to wait + reflect status on the Job row.
    """
    from pycaret.core.tasks import TaskType

    from pycaret_server.runs.orchestrator import RunSpec, get_orchestrator

    if not job.run_id:
        raise ValueError(f"job {job.id} kind=run has no run_id")

    run = session.get(Run, job.run_id)
    if run is None:
        raise ValueError(f"run {job.run_id} not found for job {job.id}")

    p = job.payload or {}
    if p.get("data_source_path"):
        _check_run_data_path(session, run, str(p["data_source_path"]))
    spec = RunSpec(
        run_id=run.id,
        experiment_id=p.get("experiment_id") or run.experiment_id,
        task=TaskType(p.get("task") or (run.snapshot or {}).get("task")),
        target=p.get("target_override") or (run.snapshot or {}).get("target"),
        setup_params=dict(p.get("setup_params") or {}),
        plan=p.get("plan") or "compare",
        model_id=p.get("model_id"),
        plan_params=dict(p.get("plan_params") or {}),
        sklearn_dataset=p.get("sklearn_dataset"),
        data_source_path=p.get("data_source_path"),
        target_override=p.get("target_override"),
    )
    orch = get_orchestrator()
    orch.submit(spec)
    orch.wait_for(run.id)


register_handler("run", _handle_run)


def _check_run_data_path(session, run: Run, path: str) -> None:
    """Refuse a run whose dataset is not an upload of the run's own workspace.

    The orchestrator reads the path without a workspace, so the worker checks
    it against the run's project before handing it over (sdc2).
    """
    from pycaret_server.datasources.uploads import authorize_upload
    from pycaret_server.db import Experiment, Project

    exp = session.get(Experiment, run.experiment_id)
    proj = session.get(Project, exp.project_id) if exp is not None else None
    if proj is None or not authorize_upload(path, proj.workspace_id, db=session):
        raise ValueError("the dataset of this run could not be read; upload it again")


def _handle_trial(job: Job, session) -> None:
    """Phase 0-v2: execute one ``kind="trial"`` Job.

    Delegates to ``runs.orchestrator.execute_trial_job`` so the
    in-process executor and the redis worker share one code path.
    """
    from pycaret_server.runs.orchestrator import execute_trial_job

    execute_trial_job(job.id)


register_handler("trial", _handle_trial)


def _handle_ensemble(job: Job, session) -> None:
    """Blend / Stack trial built from a finished run's trials (Task 31)."""
    from pycaret_server.runs.ensembles import execute_ensemble_job

    execute_ensemble_job(job.id)


register_handler("ensemble", _handle_ensemble)


def _handle_drift_check(job: Job, session) -> None:
    """Phase 9 + 10: evaluate alert rules for a workspace and deliver
    every fired one to its destination.

    ``payload`` carries ``{workspace_id}``. Optionally
    ``{auto_retrain_trial_ids: [...]}`` to chain into Phase 9 retrains.
    """
    from pycaret_server.api.monitoring import evaluate_rules_for_workspace
    from pycaret_server.db import AlertRule
    from pycaret_server.monitoring import deliver_fired_rule

    p = job.payload or {}
    workspace_id = p.get("workspace_id")
    if not workspace_id:
        raise ValueError("drift_check payload missing workspace_id")
    fired = evaluate_rules_for_workspace(session, workspace_id)
    delivery_log: list[dict] = []
    for f in fired:
        ok, err = deliver_fired_rule(f)
        delivery_log.append({"rule_id": f["rule_id"], "ok": ok, "error": err})
        rule = session.get(AlertRule, f["rule_id"])
        if rule is not None:
            rule.last_status = "delivered" if ok else "delivery_failed"
            rule.last_error = err
    if fired:
        session.commit()
    job.payload = {**p, "fired": fired, "deliveries": delivery_log}


register_handler("drift_check", _handle_drift_check)


def _handle_retrain(job: Job, session) -> None:
    """Phase 9 / Phase 0-v2: scheduled retrain — fires a new Run that
    contains one Trial of the same ``model_id`` as the source.

    ``payload`` carries ``{trial_id, triggered_by, triggered_by_id?}``.
    The new Run inherits the source Run's snapshot (data source,
    target, etc.); the resulting Trial back-links via
    ``parent_trial_ids`` so lineage is preserved.
    """
    from pycaret_server.api.schemas import RunCreate
    from pycaret_server.db import Experiment, Run, Trial
    from pycaret_server.runs.dispatch import dispatch_run

    p = job.payload or {}
    trial_id = p.get("trial_id")
    if not trial_id:
        raise ValueError("retrain payload missing trial_id")
    trial = session.get(Trial, trial_id)
    if trial is None or trial.experiment_id is None:
        raise ValueError(f"trial {trial_id} not found or unbound")
    exp = session.get(Experiment, trial.experiment_id)
    if exp is None:
        raise ValueError(f"experiment for trial {trial_id} missing")
    src_run = session.get(Run, trial.run_id) if trial.run_id else None
    snap = dict((src_run.snapshot if src_run else None) or {})
    # A trial trained with a recipe retrains with the same recipe: the source
    # run's steps and variants travel on its snapshot.
    plan_params: dict = {}
    recipe_source = None
    old = (trial.params or {}).get("_recipe")
    if (
        snap.get("pipeline_spec_steps") is not None
        and isinstance(old, dict)
        and old.get("mode") in ("base", "auto", "custom")
    ):
        ref = {"mode": old["mode"]}
        if old["mode"] == "custom":
            ref["variant_id"] = old.get("variant_id")
        plan_params["trial_entries"] = [
            {
                "key": trial.name or trial.model_id,
                "id": trial.model_id,
                "recipe": ref,
                "params": {},
                "tuning": None,
            }
        ]
        recipe_source = {
            "pipeline_spec_steps": snap.get("pipeline_spec_steps"),
            "recipe_variants": snap.get("recipe_variants"),
        }
    create_payload = RunCreate(
        plan="create",
        model_id=trial.model_id,
        plan_params=plan_params,
        sklearn_dataset=snap.get("sklearn_dataset"),
        data_source_id=snap.get("data_source_id"),
        target=snap.get("target"),
    )
    # Resolve the actual user to credit on the audit trail. Order of
    # preference: schedule's creator → source Run's creator → source
    # Trial's experiment creator. The Run row's ``triggered_by`` /
    # ``triggered_by_id`` still records that this was an automated fire,
    # so the audit log can render "compare run by alice @ 2026-05-12 —
    # triggered by drift rule X".
    from pycaret_server.db import ScheduledJob

    actor_user_id: str | None = None
    tb_id = p.get("triggered_by_id")
    if tb_id:
        sched = session.get(ScheduledJob, tb_id)
        if sched is not None and sched.created_by:
            actor_user_id = sched.created_by
    if actor_user_id is None and src_run is not None and src_run.created_by:
        actor_user_id = src_run.created_by
    if actor_user_id is None:
        actor_user_id = exp.created_by
    dispatch_run(
        session,
        exp,
        create_payload,
        user_id=actor_user_id,
        triggered_by=str(p.get("triggered_by") or "drift"),
        triggered_by_id=tb_id,
        recipe_source=recipe_source,
    )


register_handler("retrain", _handle_retrain)


def _handle_batch_predict(job: Job, session) -> None:
    """Phase 9: batch-predict.

    ``payload`` carries ``{deployment_id, input_data_source_id}``.
    Steps:

    1. Resolve the deployment + its referenced Pipeline (or
       RegisteredModelVersion).
    2. Load the input dataset via its driver's ``read_full``.
    3. Run ``pipeline.predict`` on the frame.
    4. Stream the predictions as a CSV to the ObjectStore under
       ``runs/batch_predict/<job_id>.csv``.
    5. Write a lineage edge ``data_source → deployment`` plus a
       follow-on ``deployment → predictions_uri`` annotation.
    """
    import csv
    import io

    from pycaret_server.api.connections import record_lineage
    from pycaret_server.datasources import get_driver
    from pycaret_server.db import (
        DataSource,
        Deployment,
        Pipeline,
        RegisteredModelVersion,
    )
    from pycaret_server.storage import get_object_store

    p = job.payload or {}
    deployment_id = p.get("deployment_id")
    input_ds_id = p.get("input_dataset_id") or p.get("input_data_source_id")
    if not deployment_id or not input_ds_id:
        raise ValueError("batch_predict payload requires deployment_id + input_data_source_id")
    d = session.get(Deployment, deployment_id)
    if d is None:
        raise ValueError(f"deployment {deployment_id} not found")
    ds = session.get(DataSource, input_ds_id)
    # The payload carries a schedule's spec, which the caller wrote: the input
    # must be a data source of the deployment's own workspace. Same message
    # either way, so the payload cannot probe another workspace's ids.
    if ds is None or ds.workspace_id != d.workspace_id:
        raise ValueError(f"input data source {input_ds_id} not found")

    # Resolve the artifact URI to load. Phase 7 RegisteredModelVersion
    # wins when set; otherwise fall back to the legacy Pipeline.
    artifact_uri: str | None = None
    if d.registered_model_version_id:
        v = session.get(RegisteredModelVersion, d.registered_model_version_id)
        artifact_uri = v.stored_path if v else None
    if artifact_uri is None and d.pipeline_id:
        pipe = session.get(Pipeline, d.pipeline_id)
        artifact_uri = pipe.stored_path if pipe else None
    if artifact_uri is None:
        raise ValueError(f"deployment {deployment_id} has no resolvable artifact")

    # Load the model into memory.
    from pycaret_server.agents.trust import refuse_quarantine

    refuse_quarantine(artifact_uri)
    store = get_object_store()
    try:
        blob = store.get_bytes(artifact_uri)
    except Exception as exc:  # noqa: BLE001
        raise ValueError(f"could not fetch artifact: {exc}") from exc
    try:
        import cloudpickle as _pkl
    except ImportError:
        import pickle as _pkl  # type: ignore[no-redef]
    model = _pkl.loads(blob)

    # Read the input data. Resolve secrets via the back-linked
    # Connection (if any) so credentialed sources work in the worker.
    from pycaret_server.api.connections import resolve_datasource_read

    driver = get_driver(ds.kind)
    read_config, secret_value = resolve_datasource_read(session, ds)
    df = driver.read_full(config=read_config, secret_value=secret_value)
    if df is None or getattr(df, "empty", False):
        raise ValueError("input data source returned no rows")

    # Validation suites with a `block` policy for batch scoring stop the run here.
    from pycaret_server.dataval import service as dataval

    dataval.enforce(session, ds, stage="batch_score", df=df)

    preds = model.predict(df)

    # Write predictions as CSV to object storage.
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["row_index", "prediction"])
    for i, p_value in enumerate(preds):
        writer.writerow([i, p_value])
    out_uri = store.put_bytes(
        f"batch_predict/{job.id}.csv",
        buf.getvalue().encode("utf-8"),
    )

    # Lineage: data_source → deployment, deployment → predictions URI.
    record_lineage(
        session,
        workspace_id=d.workspace_id,
        source_kind="data_source",
        source_id=input_ds_id,
        target_kind="deployment",
        target_id=deployment_id,
        relation="batch_predict_input",
        metadata={"job_id": job.id, "n_rows": int(len(df))},
    )
    record_lineage(
        session,
        workspace_id=d.workspace_id,
        source_kind="deployment",
        source_id=deployment_id,
        target_kind="batch_prediction",
        target_id=job.id,
        relation="batch_predict_output",
        metadata={"output_uri": out_uri, "n_predictions": int(len(preds))},
    )

    # Stamp the Job payload so the UI can render a download link.
    job.payload = {
        **p,
        "output_uri": out_uri,
        "n_rows": int(len(df)),
        "n_predictions": int(len(preds)),
    }


register_handler("batch_predict", _handle_batch_predict)


def _handle_batch_predict_file(job: Job, session) -> None:
    """File-upload batch predictions (``POST /deployments/{id}/batch``)."""
    from pycaret_server.batch_predictions import handle_job

    handle_job(job, session)


register_handler("batch_predict_file", _handle_batch_predict_file)


def _handle_image_embed(job: Job, session) -> None:
    """Vision: turn an image source into its feature table (ONNX embeddings)."""
    from pycaret_server.images.jobs import handle_job

    handle_job(job, session)


register_handler("image_embed", _handle_image_embed)


def _handle_text_embed(job: Job, session) -> None:
    """Text classification: turn a text column into its feature table (ONNX embeddings)."""
    from pycaret_server.texts.jobs import handle_job

    handle_job(job, session)


register_handler("text_embed", _handle_text_embed)


def _handle_async_predict(job: Job, session) -> None:
    """Queued predictions (``POST /deployments/{slug}/predict-async``)."""
    from pycaret_server.serving_ops.async_predict import handle_job

    handle_job(job, session)


register_handler("async_predict", _handle_async_predict)


def _handle_llm_extract(job: Job, session) -> None:
    """Zero-shot labeling / extraction of a text column (``pycaret_server.llm_extract``)."""
    from pycaret_server.llm_extract.runner import handle_job

    handle_job(job, session)


register_handler("llm_extract", _handle_llm_extract)


def _handle_hpo_study(job: Job, session) -> None:
    """Hyperparameter optimization study (``pycaret_server.hpo.runner``)."""
    from pycaret_server.hpo.runner import handle_job

    handle_job(job, session)


register_handler("hpo_study", _handle_hpo_study)


def _handle_evidence_pack(job: Job, session) -> None:
    """Build an evidence pack ZIP (``pycaret_server.evidence``)."""
    from pycaret_server.evidence.runner import handle_job

    handle_job(job, session)


register_handler("evidence_pack", _handle_evidence_pack)


def _handle_agent_run(job: Job, session) -> None:
    """Advance one agent run (``pycaret_server.agent_runtime``) until it ends or waits."""
    from pycaret_server.agent_runtime.dispatch import handle_job

    handle_job(job, session)


register_handler("agent_run", _handle_agent_run)


def _handle_share_render(job: Job, session) -> None:
    """Draw the charts of a public share link in a child process (killed at a deadline)."""
    from pycaret_server.sharing.jobs import handle_job

    handle_job(job, session)


register_handler("share_render", _handle_share_render)


def _handle_scale(job: Job, session) -> None:
    """Data at scale: materialize a source, run an out-of-core recipe, score a partition."""
    from pycaret_server.scale.service import handle_job

    handle_job(job, session)


for _scale_kind in ("scale_materialize", "scale_prepare", "scale_batch_partition", "scale_sample"):
    register_handler(_scale_kind, _handle_scale)


def _handle_scheduled_prediction(job: Job, session) -> None:
    """One run of a scheduled prediction (``pycaret_server.pred_schedules``)."""
    from pycaret_server.pred_schedules.jobs import handle_job

    handle_job(job, session)


register_handler("scheduled_prediction", _handle_scheduled_prediction)


def _handle_pipedag_step(job: Job, session) -> None:
    """One step of a DAG pipeline run (``pycaret_server.pipedag``): heartbeats and enforces its timeout."""
    from pycaret_server.pipedag.jobs import handle_job

    handle_job(job, session)


register_handler("pipedag_step", _handle_pipedag_step)


def _handle_crm_push(job: Job, session) -> None:
    """One write-back of a scored list to a CRM or store (``pycaret_server.crm_push``)."""
    from pycaret_server.crm_push import handle_job

    handle_job(job, session)


register_handler("crm_push", _handle_crm_push)


def _handle_dataset_refresh(job: Job, session) -> None:
    """Scheduled data refresh: copy the source's current data and react to a change.

    The same function the Refresh button uses (``data_refresh.refresh_data_source``), so a
    scheduled and a manual refresh leave the same history. ``payload`` is the schedule's
    spec plus ``data_source_id``; after a changed refresh it announces schema changes and
    starts what the spec asks for (guarded retrain, pipeline re-run, drift check).
    """
    from pycaret_server.data_refresh import (
        RefreshFailed,
        refresh_data_source,
        run_after_refresh,
        settings_from_spec,
    )
    from pycaret_server.db import DataSource, ScheduledJob

    p = job.payload or {}
    ds_id = p.get("data_source_id")
    if not ds_id:
        raise ValueError("dataset_refresh payload missing data_source_id")
    ds = session.get(DataSource, ds_id)
    if ds is None:
        raise ValueError(f"data source {ds_id} not found")
    sched = session.get(ScheduledJob, job.correlation_id) if job.correlation_id else None
    owner = (sched.created_by if sched is not None else None) or ds.created_by
    settings = settings_from_spec(p)
    try:
        result = refresh_data_source(
            session,
            ds,
            user_id=owner,
            trigger="schedule",
            schema_policy=settings["schema_policy"],
            keep=settings["keep"],
            notify=settings["notify"],
            notify_user_id=owner,
        )
    except RefreshFailed as exc:
        raise RuntimeError(f"{exc.code}: {exc.message}") from exc
    outcome = run_after_refresh(session, ds, result, p, owner)
    job.payload = {**p, "result": {**result.summary(), "follow_ups": outcome}}


register_handler("dataset_refresh", _handle_dataset_refresh)


def _handle_autofe(job: Job, session) -> None:
    """Automatic feature engineering search (``pycaret_server.autofe``)."""
    from pycaret_server.autofe.service import handle_job

    handle_job(job, session)


def _handle_transform_run(job: Job, session) -> None:
    """Run the SQL models of a transform run (``pycaret_server.transforms``)."""
    from pycaret_server.transforms.jobs import handle_job

    handle_job(job, session)


register_handler("transform_run", _handle_transform_run)


def _handle_dataprep_run(job: Job, session) -> None:
    """Build a derived dataset from its recipe (Prepare data)."""
    from pycaret_server.dataprep.service import handle_job

    handle_job(job, session)


register_handler("autofe", _handle_autofe)


def _handle_backtest(job: Job, session) -> None:
    """Check a model on new data (``pycaret_server.backtest``)."""
    from pycaret_server.backtest.service import handle_job

    handle_job(job, session)


register_handler("backtest", _handle_backtest)
register_handler("dataprep_run", _handle_dataprep_run)


def _handle_validation_report(job: Job, session) -> None:
    """Validation / monitoring report computation (``pycaret_server.valreport.jobs``)."""
    from pycaret_server.valreport.jobs import handle_job

    handle_job(job, session)


register_handler("validation_report", _handle_validation_report)


def _handle_git_publish(job: Job, session) -> None:
    """Phase 5: publish a project's experiments/trials/runs to a Git repo.

    ``payload`` carries ``{git_repository_id, project_id, commit_message?}``.
    Reuses ``git.service.publish_project`` so the manual button and the
    auto-publish-on-run-complete path go through identical code.
    """
    from pycaret_server.db import GitRepository
    from pycaret_server.git.service import publish_project

    p = job.payload or {}
    repo_id = p.get("git_repository_id")
    project_id = p.get("project_id")
    if not repo_id or not project_id:
        raise ValueError("git_publish payload requires git_repository_id + project_id")
    repo = session.get(GitRepository, repo_id)
    if repo is None:
        raise ValueError(f"git repository {repo_id!r} not found")
    if not repo.enabled:
        # Soft-skip: row was disabled between enqueue and execute.
        job.payload = {**p, "skipped": "repo disabled"}
        return
    result = publish_project(
        session,
        repo,
        project_id,
        commit_message=p.get("commit_message"),
    )
    job.payload = {**p, **result}
    if not result.get("ok"):
        raise RuntimeError(result.get("error") or "git publish failed")


register_handler("git_publish", _handle_git_publish)


# --------------------------------------------- live, cancelled and lost jobs

#: Trainings: safe to run again from the start, and worth stopping on a cancel.
TRAINING_KINDS = frozenset({"trial", "ensemble"})
#: How often a running job shows it is alive and looks for a cancel.
WATCH_SECONDS = 5.0
#: What a cancelled training gets to stop by itself (one long native call may
#: not notice) before this process is replaced.
CANCEL_GRACE_SECONDS = 20.0
#: A job silent for this long lost its worker.
LOST_AFTER_SECONDS = 120.0
#: The same for a job with no heartbeat at all, started by a worker of a
#: version that did not send any: it may still be training.
LOST_AFTER_SECONDS_NO_HEARTBEAT = 3600.0
RECOVERY_INTERVAL_SECONDS = 30.0


def _replace_process() -> None:  # pragma: no cover - replaced in tests
    from pycaret_server.runs import time_limit

    time_limit._hard_exit()


class _Watch:
    """While a job runs: write its heartbeat, and stop a cancelled training."""

    def __init__(self, job_id: str, kind: str) -> None:
        self._job_id = job_id
        self._stoppable = kind in TRAINING_KINDS
        self._thread_id = threading.get_ident()
        self._done = threading.Event()
        self._lock = threading.Lock()
        self._raised = False
        self._thread = threading.Thread(target=self._loop, name="job-watch", daemon=True)

    @property
    def stopped(self) -> bool:
        return self._raised

    def __enter__(self) -> _Watch:
        self._thread.start()
        return self

    def __exit__(self, exc_type, exc, tb) -> bool:
        from pycaret_server.runs.time_limit import _clear_pending, _Interrupted

        with self._lock:
            self._done.set()
            if self._raised:
                _clear_pending(self._thread_id)
        return self._raised and exc_type is not None and issubclass(exc_type, _Interrupted)

    def _beat(self) -> str | None:
        with get_session() as s:
            s.execute(
                update(Job)
                .where(Job.id == self._job_id, Job.status == "running")
                .values(heartbeat_at=datetime.now(UTC))
                .execution_options(synchronize_session=False)
            )
            s.commit()
            return s.scalar(select(Job.status).where(Job.id == self._job_id))

    def _loop(self) -> None:
        from pycaret_server.runs.time_limit import _raise_in

        while not self._done.wait(WATCH_SECONDS):
            try:
                status = self._beat()
            except Exception:  # noqa: BLE001 - a busy database never stops a training
                _log.warning("could not write the heartbeat of job %s", self._job_id, exc_info=True)
                continue
            if status != "cancelled" or not self._stoppable:
                continue
            with self._lock:
                if self._done.is_set():
                    return
                self._raised = True
                _raise_in(self._thread_id)
            if not self._done.wait(CANCEL_GRACE_SECONDS):
                _log.warning("cancelled job %s did not stop; replacing this worker", self._job_id)
                _replace_process()
            return


def recover_lost_jobs(*, redis_url: str) -> int:
    """Requeue the trainings whose worker died, and close any other lost job.

    A restart in the middle of a job left it ``running`` for ever. Only
    trainings run again: other kinds may already have reached another system.
    Each job is taken with one conditional update, so two workers never both
    recover it.
    """
    from pycaret_server.runs import queue_redis

    now = datetime.now(UTC)
    lost = and_(
        Job.status == "running",
        Job.agent_id.is_(None),
        Job.locked_by.is_not(None),
        Job.locked_by != "inprocess",
        Job.locked_by.not_like("agent:%"),
        or_(
            Job.heartbeat_at < now - timedelta(seconds=LOST_AFTER_SECONDS),
            and_(
                Job.heartbeat_at.is_(None),
                Job.locked_at < now - timedelta(seconds=LOST_AFTER_SECONDS_NO_HEARTBEAT),
            ),
        ),
    )
    recovered = 0
    with get_session() as s:
        for job in s.scalars(select(Job).where(lost)).all():
            again = job.kind in TRAINING_KINDS and job.attempts < job.max_attempts
            job_id, queue, kind = job.id, job.queue, job.kind
            if again:
                values = {"status": "queued", "locked_by": None, "locked_at": None,
                          "started_at": None, "heartbeat_at": None}
                done = s.execute(
                    update(Job).where(Job.id == job_id, lost).values(**values)
                    .execution_options(synchronize_session=False)
                ).rowcount
                s.commit()
                if done:
                    queue_redis.enqueue_job(job_id, queue=queue, redis_url=redis_url, training=True)
            else:
                done = _close_lost(s, job, lost)
            if done:
                recovered += 1
                _log.warning("job %s (%s) lost its worker: %s", job_id, kind, "queued again" if again else "failed")
    return recovered


def _close_lost(session, job: Job, lost) -> int:  # noqa: ANN001
    message = "worker lost: the process running this job stopped"
    if job.kind in TRAINING_KINDS and (job.payload or {}).get("trial_id"):
        from pycaret_server.agents.service import fail_job

        fail_job(session, job, "worker_lost", message)  # the trial, its job and its run
        return 1
    done = session.execute(
        update(Job)
        .where(Job.id == job.id, lost)
        .values(status="failed", error=message, finished_at=datetime.now(UTC), locked_by=None)
        .execution_options(synchronize_session=False)
    ).rowcount
    session.commit()
    return done


# -------------------------------------------------------- main loop


class _Stopped(Exception):
    """Raised when SIGINT/SIGTERM arrives."""


def serve(
    *,
    queues: list[str] | None = None,
    worker_id: str | None = None,
    redis_url: str | None = None,
    poll_interval: float = 5.0,
) -> int:
    """Run the worker forever (until SIGINT / SIGTERM).

    Returns the exit code. ``0`` for clean shutdown; non-zero only on
    catastrophic startup failure (e.g. Redis unreachable + no fallback).
    """
    settings = get_settings()
    queues = queues or settings.worker_queues.split(",")
    queues = [q.strip() for q in queues if q.strip()]
    worker_id = worker_id or settings.worker_id or f"worker-{uuid.uuid4().hex[:8]}"
    redis_url = redis_url or settings.redis_url

    stop_event = threading.Event()

    def _handle_signal(signum, _frame):  # noqa: ANN001
        _log.info("worker %s received signal %s, shutting down", worker_id, signum)
        stop_event.set()

    signal.signal(signal.SIGINT, _handle_signal)
    signal.signal(signal.SIGTERM, _handle_signal)

    from pycaret_server.redaction import redact_redis_url

    safe_url = redact_redis_url(redis_url)
    _log.info("worker %s starting; queues=%s redis=%s", worker_id, queues, safe_url)

    from pycaret_server.runs import queue_redis
    from pycaret_server.runs.time_limit import set_dedicated_worker

    # One job at a time: a training that ignores its time limit (one long
    # native call) may be stopped by replacing this process.
    set_dedicated_worker(True)

    if not queue_redis.is_healthy(redis_url):
        _log.error("Redis at %s is not reachable — refusing to start", safe_url)
        return 2

    next_recovery = 0.0
    while not stop_event.is_set():
        try:
            if time.monotonic() >= next_recovery:
                next_recovery = time.monotonic() + RECOVERY_INTERVAL_SECONDS
                recover_lost_jobs(redis_url=redis_url)
            job_id = queue_redis.dequeue_job(queues, redis_url=redis_url, timeout=poll_interval)
            if job_id is None:
                # Idle tick — surface a heartbeat in the DB so an admin
                # page can render "worker X last seen N seconds ago".
                continue
            _claim_and_run(job_id, worker_id=worker_id, redis_url=redis_url)
        except KeyboardInterrupt:
            break
        except Exception:  # noqa: BLE001
            _log.exception("worker loop iteration failed")
            time.sleep(1.0)

    _log.info("worker %s stopped", worker_id)
    return 0


def _can_run_job(job: Job) -> tuple[bool, str | None]:
    """Phase 14 GPU-routing gate.

    Refuses a Job whose ``requested_resources.gpu >= 1`` (or queue is
    ``gpu``) when the worker can't actually see a CUDA device. Avoids
    a CPU-only worker draining a GPU queue into permanent failures.
    """
    from pycaret_server.runtime import detect_gpus

    needs_gpu = ((job.requested_resources or {}).get("gpu", 0) or 0) >= 1 or job.queue == "gpu"
    if not needs_gpu:
        return True, None
    inv = detect_gpus()
    if inv.available:
        return True, None
    return False, (
        f"worker has no GPU available (probe={inv.source}, error={inv.error or 'no device'})"
    )


def _claim_and_run(job_id: str, *, worker_id: str, redis_url: str) -> None:
    """Mark a Job as running with our ``locked_by`` stamp, then execute.

    Atomically takes the lock: ``UPDATE jobs SET status='running',
    locked_by=:w WHERE id=:id AND status='queued'``. If 0 rows updated,
    another worker beat us — return silently.
    """
    from sqlalchemy import update

    from pycaret_server.runs import queue_redis as _q

    session = get_session()
    try:
        now = datetime.now(UTC)
        res = session.execute(
            update(Job)
            # A job assigned to a compute agent (training jobs, agent trials) never runs
            # on this server, whatever reached the queue.
            .where(Job.id == job_id, Job.status == "queued", Job.agent_id.is_(None))
            .values(
                status="running",
                locked_by=worker_id,
                locked_at=now,
                heartbeat_at=now,
                started_at=now,
                attempts=Job.attempts + 1,
            )
        )
        session.commit()
        if res.rowcount == 0:
            return

        job = session.get(Job, job_id)
        if job is None:
            return

        # GPU routing gate — if we can't satisfy the Job's hardware
        # ask, requeue it for another worker rather than failing it.
        can_run, reason = _can_run_job(job)
        if not can_run:
            job.status = "queued"
            job.locked_by = None
            job.locked_at = None
            job.started_at = None
            job.attempts = max(0, job.attempts - 1)
            _log.info("worker %s released job %s (%s)", worker_id, job.id, reason)
            session.commit()
            # Best-effort: put it back on the queue so a different
            # worker picks it up. Inprocess mode skips this — no queue.
            try:
                from pycaret_server.config import get_settings

                if get_settings().runs_backend == "redis":
                    _q.enqueue_job(job.id, queue=job.queue, redis_url=redis_url)
            except Exception:  # noqa: BLE001
                pass
            return

        handler = _HANDLERS.get(job.kind)
        if handler is None:
            _fail_job(session, job, f"no handler registered for kind={job.kind!r}")
            return

        try:
            _q.heartbeat(job.id, redis_url=redis_url)
            with _Watch(job.id, job.kind) as watch:
                handler(job, session)
            if watch.stopped:
                session.rollback()  # it may have been stopped inside a transaction
            _finish_job(session, job)
        except Exception as exc:  # noqa: BLE001
            if not session.is_active:
                session.rollback()
            if _fail_job(session, job, f"{type(exc).__name__}: {exc}"):
                _q.enqueue_job(job.id, queue=job.queue, redis_url=redis_url, training=True)
    finally:
        session.close()


def _settle_job(session, job: Job, values: dict) -> None:
    """Write the job's outcome unless it was cancelled meanwhile.

    A cancelled job keeps ``cancelled`` (and is never re-queued); its lock
    is released either way.
    """
    session.execute(
        update(Job)
        .where(Job.id == job.id, Job.status != "cancelled")
        .values(**values)
        .execution_options(synchronize_session=False)
    )
    session.execute(
        update(Job)
        .where(Job.id == job.id)
        .values(locked_by=None)
        .execution_options(synchronize_session=False)
    )
    session.commit()


def _finish_job(session, job: Job) -> None:
    _settle_job(session, job, {"status": "succeeded", "finished_at": datetime.now(UTC)})


def _fail_job(session, job: Job, error: str) -> bool:
    """Store the failure; ``True`` when the job is to run again.

    Only trainings are retried: other kinds may have reached another system.
    """
    # Job errors are shown in the UI; a driver error can quote a URL with
    # its credentials (``user:pass@`` or ``?token=``).
    from pycaret_server.datasources.redaction import redact_urls_in_text

    error = redact_urls_in_text(error)
    again = job.kind in TRAINING_KINDS and job.attempts < job.max_attempts
    _settle_job(
        session,
        job,
        {
            "status": "queued" if again else "failed",
            "error": error,
            "finished_at": None if again else datetime.now(UTC),
        },
    )
    session.refresh(job)
    return job.status == "queued"
