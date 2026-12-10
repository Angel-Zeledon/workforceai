"""Guarded scheduled retraining of a deployment.

A ``deployment_retrain`` schedule (target = deployment id) re-runs the
deployed model's Pipeline Studio recipe (latest live version of its
``PipelineSpec`` family) on the latest ``Dataset`` version of the recipe's
data source, then promotes the best candidate **only if** it beats the
deployment's current model on the primary metric by the configured margin.

Both models are scored on the **same** rows, the retrain run's own holdout
(the newest rows when the recipe tests on the most recent dates), right
before the decision; the score stored for the current model when it was
trained (on older data, maybe another split) is never compared with the
candidate's. When the two can't be scored on the same rows the current
model is kept. The margin defaults to 1 % of the current value, so noise
alone never swaps the model.

Two phases, because runs are asynchronous:

1. :func:`start_retrain` (a schedule tick) settles any pending decision,
   dispatches the Run and records a ``pending`` :class:`RetrainDecision`.
2. :func:`finalize_retrain_decision` settles it once the Run is terminal.
   It is called from ``reconcile_run_status`` when the Run finishes and
   again on the next tick as a fallback.

Promotion never touches existing artifacts: it writes a new ``Pipeline`` row
(next version in the current pipeline's family, plus a matching
``RegisteredModelVersion`` when the deployment is registry-backed) and
repoints the deployment at it — the same mechanism rollback uses, so the
previous version stays one click away. Every outcome, including skips and
failures, is a ``RetrainDecision`` row with a human-readable ``reason``.
"""

from __future__ import annotations

import logging
import math
import re
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from pycaret_server.db import (
    Dataset,
    Deployment,
    Experiment,
    Pipeline,
    PipelineSpec,
    Project,
    RegisteredModel,
    RegisteredModelVersion,
    RetrainDecision,
    Run,
    ScheduledJob,
    Trial,
)

_log = logging.getLogger(__name__)

TRIGGERED_BY = "retrain_schedule"
TERMINAL_RUN_STATUSES = ("succeeded", "failed", "cancelled")
# Fallback direction for metrics the engine catalogue cannot describe (task
# extras not installed, custom metrics). Lower is better. Every entry the
# engine does describe must agree with it (Davies-Bouldin included, since its
# container says greater_is_better=False); a test checks that.
KNOWN_LOWER_IS_BETTER = {
    "mae",
    "mse",
    "rmse",
    "rmsle",
    "mape",
    "smape",
    "mase",
    "rmsse",
    "medae",
    "log loss",
    "logloss",
    "davies-bouldin",
    "tt (sec)",
}
# Default primary metric: first of these the current model reports.
PREFERRED_METRICS = ("PR-AUC", "AUC", "Accuracy", "F1", "R2", "MAE", "RMSE", "MSE")
MARGIN_TYPES = ("absolute", "relative")
#: Margin used when none is set: a candidate must be
#: at least 1 % better than the current model on the same rows.
DEFAULT_MARGIN = 0.01
DEFAULT_MARGIN_TYPE = "relative"
DEFAULT_TIMEOUT_HOURS = 6.0
# A ``deciding`` row older than this crashed mid-decision.
DECIDING_STALE_AFTER = timedelta(hours=1)
# A ``pending`` row is committed before its run is dispatched; give that
# window a grace period before treating a missing run as orphaned.
DISPATCH_GRACE = timedelta(minutes=5)


# ----------------------------------------------------------------- config


def retrain_config(spec: dict[str, Any] | None) -> dict[str, Any]:
    """Normalise a ``deployment_retrain`` schedule spec with defaults."""
    spec = dict(spec or {})
    if spec.get("margin") is None:
        # Nothing chosen: 1 % of the current value, so noise alone never swaps the
        # model. A margin saved on purpose, 0 included, is kept as chosen.
        margin, margin_type = DEFAULT_MARGIN, DEFAULT_MARGIN_TYPE
    else:
        try:
            margin = max(0.0, float(spec["margin"]))
        except (TypeError, ValueError):
            margin = DEFAULT_MARGIN
        margin_type = spec.get("margin_type") or "absolute"
        if margin_type not in MARGIN_TYPES:
            margin_type = "absolute"
    metric = spec.get("primary_metric")
    try:
        timeout = float(spec.get("timeout_hours", DEFAULT_TIMEOUT_HOURS))
    except (TypeError, ValueError):
        timeout = DEFAULT_TIMEOUT_HOURS
    return {
        "pipeline_spec_id": spec.get("pipeline_spec_id") or None,
        "primary_metric": str(metric) if metric else None,
        "margin": margin,
        "margin_type": margin_type,
        "timeout_hours": timeout if timeout > 0 else DEFAULT_TIMEOUT_HOURS,
        # Leave out the rows of customers the action rule had you act on
        # (their outcome is ours, not the model's); see ``action_monitor``.
        "exclude_acted": spec.get("exclude_acted") is not False,
    }


def engine_metric_directions(task: str | None) -> dict[str, bool]:
    """``{metric display name: greater_is_better}`` from the engine catalogue.

    Empty when the task is unknown or its metric containers cannot be loaded
    (e.g. time-series extras not installed).
    """
    if not task:
        return {}
    try:
        from pycaret.api.catalogue import metric_cards
        from pycaret.core.tasks import TaskType

        return {c.id: bool(c.greater_is_better) for c in metric_cards(TaskType(task))}
    except Exception:  # noqa: BLE001 — direction falls back to the known set
        _log.debug("metric catalogue unavailable for task %r", task, exc_info=True)
        return {}


def higher_is_better(metric: str, task: str | None = None) -> bool:
    """Metric direction, from the engine's metric containers when possible.

    A metric in ``KNOWN_LOWER_IS_BETTER`` is always lower-is-better (that set
    only grows the engine's answer, it never flips a lower-is-better metric).
    """
    name = metric.strip()
    if name.lower() in KNOWN_LOWER_IS_BETTER:
        return False
    directions = engine_metric_directions(task)
    for key, greater in directions.items():
        if key.lower() == name.lower():
            return greater
    return True


def deployment_task(db: Session, dep: Deployment) -> str | None:
    """Engine task of the model behind ``dep`` (via its run's experiment)."""
    run_id: str | None = None
    pipe = current_pipeline(db, dep)
    if pipe is not None and pipe.origin_run_id:
        run_id = pipe.origin_run_id
    run_id = run_id or dep.run_id
    run = db.get(Run, run_id) if run_id else None
    exp = db.get(Experiment, run.experiment_id) if run is not None else None
    if exp is None and pipe is not None and pipe.pipeline_spec_id:
        spec = db.get(PipelineSpec, pipe.pipeline_spec_id)
        exp = db.get(Experiment, spec.experiment_id) if spec is not None else None
    return exp.task if exp is not None else None


def _numeric(value: Any) -> float | None:
    """A finite number (a NaN or infinite metric never wins a retrain)."""
    v = float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None
    return v if v is not None and math.isfinite(v) else None


# ------------------------------------------------------------- resolution


def current_pipeline(db: Session, dep: Deployment) -> Pipeline | None:
    return db.get(Pipeline, dep.pipeline_id) if dep.pipeline_id else None


def current_model_metrics(db: Session, dep: Deployment) -> dict[str, Any] | None:
    """Metrics recorded for the model the deployment serves right now.

    Resolved through the current Pipeline (the Trial it was promoted from),
    so a rollback or an earlier retrain promotion is respected; falls back to
    the deployment's Trial / registry version only when no pipeline is set.
    """
    pipe = current_pipeline(db, dep)
    trial: Trial | None = None
    if pipe is not None:
        trial = db.scalars(
            select(Trial).where(Trial.fitted_pipeline_id == pipe.id).limit(1)
        ).first()
    elif dep.trial_id:
        trial = db.get(Trial, dep.trial_id)
    if trial is not None and trial.metrics:
        return dict(trial.metrics)
    if pipe is None and dep.registered_model_version_id:
        rmv = db.get(RegisteredModelVersion, dep.registered_model_version_id)
        if rmv is not None and rmv.metrics:
            return dict(rmv.metrics)
    return None


def resolve_pipeline_spec(
    db: Session, dep: Deployment, configured_id: str | None
) -> PipelineSpec | None:
    """Latest live version of the recipe behind the deployment (or the configured one)."""
    spec_id = configured_id
    if not spec_id:
        pipe = current_pipeline(db, dep)
        spec_id = pipe.pipeline_spec_id if pipe is not None else None
    if not spec_id and dep.run_id:
        run = db.get(Run, dep.run_id)
        spec_id = run.pipeline_spec_id if run is not None else None
    if not spec_id:
        return None
    base = db.get(PipelineSpec, spec_id)
    if base is None:
        return None
    exp = db.get(Experiment, base.experiment_id)
    proj = db.get(Project, exp.project_id) if exp is not None else None
    if proj is None or proj.workspace_id != dep.workspace_id:
        return None
    return db.scalars(
        select(PipelineSpec)
        .where(PipelineSpec.family_id == base.family_id, PipelineSpec.deleted_at.is_(None))
        .order_by(PipelineSpec.version.desc())
        .limit(1)
    ).first()


def resolve_latest_dataset(db: Session, spec: PipelineSpec) -> Dataset | None:
    """Newest active ``Dataset`` version (a held one is not trained on) of the recipe's data source."""
    if not spec.dataset_id:
        return None
    ds = db.get(Dataset, spec.dataset_id)
    if ds is None:
        return None
    return db.scalars(
        select(Dataset)
        .where(Dataset.data_source_id == ds.data_source_id, Dataset.status != "held")
        .order_by(Dataset.version.desc(), Dataset.created_at.desc())
        .limit(1)
    ).first()


def pick_primary_metric(
    configured: str | None,
    current: dict[str, Any] | None,
    task: str | None = None,
) -> str | None:
    """Metric to compare on: configured, else the task default, else the legacy order."""
    if configured:
        return configured
    if not current:
        return None
    from pycaret_server.runs.ranking import default_metric

    default = default_metric(task)
    if default and _numeric(current.get(default)) is not None:
        return default
    for name in PREFERRED_METRICS:
        if _numeric(current.get(name)) is not None:
            return name
    for name, value in current.items():
        if name != "TT (Sec)" and _numeric(value) is not None:
            return name
    return None


# --------------------------------------------------------------- decisions


def _now() -> datetime:
    return datetime.now(UTC)


_N = r"-?[0-9][0-9.]*(?:e[+-]?[0-9]+)?"
#: (code, regex over ``RetrainDecision.reason``). First match wins.
_REASON_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = tuple(
    (code, re.compile(rx, re.DOTALL))
    for code, rx in (
        ("retrain_in_flight", r"^A previous retrain \(run (?P<run_id>[^)]+)\) is still running\.$"),
        ("retrain_waiting_for_stop", r"^The timed-out retrain run (?P<run_id>\S+) has not stopped"),
        ("retrain_external", r"^External deployments are served outside Studio"),
        ("retrain_no_pipeline", r"^The deployment has no current pipeline"),
        ("retrain_no_recipe", r"^No Pipeline Studio recipe found"),
        (
            "retrain_no_dataset",
            r"^Pipeline ['\"]?(?P<name>.+?)['\"]? has no dataset to train on\.$",
        ),
        ("retrain_start_failed", r"^Could not start the retrain run: (?P<detail>.*)$"),
        (
            "retrain_timed_out",
            r"^Timed out: the retrain run did not finish within (?P<hours>\S+) h;",
        ),
        ("retrain_decide_timed_out", r"^Timed out while deciding"),
        ("retrain_decision_failed", r"^Decision step failed: (?P<error>.*)$"),
        ("retrain_run_missing", r"^The retrain run no longer exists\.$"),
        ("retrain_run_ended", r"^The retrain run (?P<run_status>\w+)(?:: (?P<detail>.*?))?\.$"),
        ("retrain_deployment_missing", r"^The deployment no longer exists\.$"),
        ("retrain_no_candidate", r"^The retrain run produced no usable"),
        ("retrain_no_current_metrics", r"^The current model has no recorded metrics"),
        ("retrain_metric_missing", r"^(?P<metric>\S+) is not recorded for the current model"),
        ("retrain_no_candidate_metric", r"^No retrained candidate reported (?P<metric>\S+);"),
        (
            "retrain_not_comparable",
            r"^The current model and the candidate could not be scored "
            r"on the same rows \((?P<detail>.*)\); kept the current model\.$",
        ),
        (
            "retrain_promoted_same_rows",
            rf"^Candidate (?P<metric>\S+) (?P<candidate>{_N}) beats current (?P<current>{_N}) "
            rf"by (?P<improvement>{_N}) on the same (?P<rows>\d+) held-out rows "
            rf"\((?P<direction>higher|lower) is better; required margin (?P<margin>{_N})\)\. "
            r"Deployment now serves (?P<name>.+) v(?P<version>\d+)\.$",
        ),
        (
            "retrain_kept_same_rows",
            rf"^Candidate (?P<metric>\S+) (?P<candidate>{_N}) vs current (?P<current>{_N}) "
            rf"on the same (?P<rows>\d+) held-out rows: improvement (?P<improvement>{_N}) "
            rf"does not reach the required margin (?P<margin>{_N}) "
            rf"\((?P<direction>higher|lower) is better\)",
        ),
        (
            "retrain_promoted",
            rf"^Candidate (?P<metric>\S+) (?P<candidate>{_N}) beats current (?P<current>{_N}) "
            rf"by (?P<improvement>{_N}) \((?P<direction>higher|lower) is better; "
            rf"required margin (?P<margin>{_N})\)\. "
            r"Deployment now serves (?P<name>.+) v(?P<version>\d+)\.$",
        ),
        (
            "retrain_kept",
            rf"^Candidate (?P<metric>\S+) (?P<candidate>{_N}) vs current (?P<current>{_N}): "
            rf"improvement (?P<improvement>{_N}) does not reach the required margin "
            rf"(?P<margin>{_N}) \((?P<direction>higher|lower) is better\)",
        ),
    )
)


def classify_decision_reason(reason: str | None) -> tuple[str | None, dict[str, Any]]:
    """Stable ``(code, params)`` for a decision's English ``reason``, else ``(None, {})``.

    The web app shows a translated sentence for the code
    (``monitoring:retrain.reasons.*``) and keeps ``reason`` as the technical
    text. Codes are ``retrain_*``; params hold the values the sentence needs
    (run ids, metric name, numbers as printed in the reason).
    """
    text = (reason or "").strip()
    for code, rx in _REASON_PATTERNS:
        m = rx.match(text)
        if m is not None:
            return code, {k: v for k, v in m.groupdict().items() if v is not None}
    return None, {}


def _settle(db: Session, decision: RetrainDecision, status: str, reason: str) -> RetrainDecision:
    decision.status = status
    decision.reason = reason
    decision.decided_at = _now()
    db.commit()
    db.refresh(decision)
    _log.info("retrain decision %s: %s (%s)", decision.id, status, reason)
    if status in ("promoted", "kept", "failed"):
        try:
            from pycaret_server.notifications import notify_retrain_decision

            notify_retrain_decision(db, decision)
        except Exception:  # noqa: BLE001
            _log.exception("retrain decision notification failed")
    return decision


def start_retrain(db: Session, schedule: ScheduledJob) -> RetrainDecision:
    """One tick of a ``deployment_retrain`` schedule. Always logs a decision."""
    dep = db.get(Deployment, (schedule.target_id or "").strip())
    if dep is None:
        raise ValueError(f"deployment {schedule.target_id!r} not found")
    cfg = retrain_config(schedule.spec)

    def _new(status: str = "pending") -> RetrainDecision:
        row = RetrainDecision(
            workspace_id=dep.workspace_id,
            deployment_id=dep.id,
            schedule_id=schedule.id,
            status=status,
            primary_metric=cfg["primary_metric"],
            higher_is_better=(
                higher_is_better(cfg["primary_metric"], deployment_task(db, dep))
                if cfg["primary_metric"]
                else None
            ),
            margin=cfg["margin"],
            margin_type=cfg["margin_type"],
            previous_pipeline_id=dep.pipeline_id,
            created_by=schedule.created_by or dep.created_by,
        )
        db.add(row)
        db.flush()
        return row

    pending = db.scalars(
        select(RetrainDecision).where(
            RetrainDecision.deployment_id == dep.id,
            RetrainDecision.status.in_(("pending", "deciding")),
        )
    ).all()
    for row in pending:
        if not finalize_retrain_decision(db, row):
            expire_stale_decision(db, row, timeout_hours=cfg["timeout_hours"])
    in_flight = [r for r in pending if r.status in ("pending", "deciding")]
    if in_flight:
        return _settle(
            db,
            _new("skipped"),
            "skipped",
            f"A previous retrain (run {in_flight[0].run_id}) is still running.",
        )
    stopping = timed_out_run_still_active(db, dep.id, timeout_hours=cfg["timeout_hours"])
    if stopping:
        reason = (
            f"The timed-out retrain run {stopping} has not stopped yet; a new retrain "
            "starts once it has, so two never train at the same time."
        )
        # Log the wait once, not on every tick until the run stops.
        last = db.scalars(
            select(RetrainDecision)
            .where(RetrainDecision.deployment_id == dep.id)
            .order_by(RetrainDecision.created_at.desc())
            .limit(1)
        ).first()
        if last is not None and last.status == "skipped" and last.reason == reason:
            return last
        return _settle(db, _new("skipped"), "skipped", reason)

    if dep.status == "external":
        return _settle(
            db,
            _new("skipped"),
            "skipped",
            "External deployments are served outside Studio, so a retrained model "
            "cannot be promoted to them.",
        )

    decision = _new()
    if current_pipeline(db, dep) is None:
        return _settle(db, decision, "failed", "The deployment has no current pipeline to replace.")
    spec = resolve_pipeline_spec(db, dep, cfg["pipeline_spec_id"])
    if spec is None:
        return _settle(
            db,
            decision,
            "failed",
            "No Pipeline Studio recipe found for this deployment; set pipeline_spec_id.",
        )
    decision.pipeline_spec_id = spec.id
    decision.pipeline_spec_version = spec.version
    dataset = resolve_latest_dataset(db, spec)
    if dataset is None:
        return _settle(
            db, decision, "failed", f"Pipeline {spec.name!r} has no dataset to train on."
        )
    decision.dataset_id = dataset.id
    decision.dataset_version = dataset.version
    db.commit()  # persist the pending decision before the run can finish

    try:
        run = _dispatch(db, spec, dataset, schedule, decision)
    except Exception as exc:  # noqa: BLE001 — every failure becomes a logged decision
        db.rollback()
        detail = getattr(exc, "detail", None) or f"{type(exc).__name__}: {exc}"
        decision = db.get(RetrainDecision, decision.id) or decision
        return _settle(db, decision, "failed", f"Could not start the retrain run: {detail}")
    decision.run_id = run.id
    db.commit()
    db.refresh(decision)
    finalize_retrain_decision(db, decision)
    return decision


def _dispatch(
    db: Session,
    spec: PipelineSpec,
    dataset: Dataset,
    schedule: ScheduledJob,
    decision: RetrainDecision,
) -> Run:
    """Dispatch the recipe exactly like ``POST /pipeline-specs/{id}/execute``."""
    from pycaret_server.api.model_selection import (
        run_plan_from_selection,
        validate_model_selection,
    )
    from pycaret_server.api.schemas import RunCreate
    from pycaret_server.runs.dispatch import dispatch_run

    experiment = db.get(Experiment, spec.experiment_id)
    if experiment is None:
        raise ValueError("the pipeline's experiment no longer exists")
    selection = dict(spec.model_selection_json or {})
    validate_model_selection(experiment.task, selection)
    plan, model_id, plan_params = run_plan_from_selection(selection, experiment.task)
    body = RunCreate(
        plan=plan,
        model_id=model_id,
        plan_params=plan_params,
        data_source_id=dataset.data_source_id,
    )
    user_id = decision.created_by or experiment.created_by
    return dispatch_run(
        db,
        experiment,
        body,
        user_id=user_id,
        triggered_by=TRIGGERED_BY,
        triggered_by_id=schedule.id,
        pipeline_spec=spec,
    )


def _aware(dt: datetime | None) -> datetime | None:
    """SQLite hands datetimes back naive; they are stored as UTC."""
    if dt is None:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def expire_stale_decision(db: Session, decision: RetrainDecision, *, timeout_hours: float) -> bool:
    """Settle an in-flight decision that can no longer finish on its own.

    ``pending`` older than ``timeout_hours`` (the run never reached a terminal
    state, e.g. the server restarted mid-training) and ``deciding`` older than
    ``DECIDING_STALE_AFTER`` (crashed mid-decision) become ``failed`` so the
    schedule keeps working. Returns True when the row was settled.
    """
    db.refresh(decision)
    now = _now()
    if decision.status == "pending":
        started = _aware(decision.created_at)
        if started is None or now - started < timedelta(hours=timeout_hours):
            return False
        reason = (
            f"Timed out: the retrain run did not finish within {timeout_hours:g} h; "
            "kept the current model."
        )
    elif decision.status == "deciding":
        touched = _aware(decision.updated_at) or _aware(decision.created_at)
        if touched is None or now - touched < DECIDING_STALE_AFTER:
            return False
        reason = (
            "Timed out while deciding (the server stopped mid-decision); kept the current model."
        )
    else:
        return False
    claimed = db.execute(
        update(RetrainDecision)
        .where(RetrainDecision.id == decision.id, RetrainDecision.status == decision.status)
        .values(status="deciding")
    ).rowcount
    db.commit()
    if not claimed:
        return False
    db.refresh(decision)
    _settle(db, decision, "failed", reason)
    if decision.run_id:
        _request_cancel(decision.run_id)
    return True


def _request_cancel(run_id: str) -> None:
    """Best-effort cooperative cancel of a timed-out retrain run."""
    try:
        from pycaret_server.runs.orchestrator import get_orchestrator

        get_orchestrator().cancel(run_id)
    except Exception:  # noqa: BLE001 — the decision is already settled
        _log.warning("could not request cancel of retrain run %s", run_id, exc_info=True)


def timed_out_run_still_active(
    db: Session, deployment_id: str, *, timeout_hours: float
) -> str | None:
    """Run id of a timed-out retrain that is still queued or running, if any.

    A timeout settles the decision and requests a cooperative cancel, but the
    run only stops at its next stage boundary. Until it does, the schedule
    must not start a second, concurrent retrain. Runs orphaned by a server
    restart never reach a terminal state, so the wait is bounded: decisions
    older than ``2 x timeout_hours`` no longer block.
    """
    horizon = _now() - timedelta(hours=2 * timeout_hours)
    rows = db.scalars(
        select(RetrainDecision)
        .where(
            RetrainDecision.deployment_id == deployment_id,
            RetrainDecision.status == "failed",
            RetrainDecision.run_id.isnot(None),
        )
        .order_by(RetrainDecision.created_at.desc())
        .limit(5)
    ).all()
    for row in rows:
        created = _aware(row.created_at)
        if created is None or created < horizon:
            continue
        run = db.get(Run, row.run_id)
        if run is not None:
            db.refresh(run)
        if run is not None and run.status not in TERMINAL_RUN_STATUSES:
            return run.id
    return None


def finalize_retrain_decision(db: Session, decision: RetrainDecision) -> bool:
    """Settle ``decision`` if its run is terminal. Returns True once settled.

    The ``pending -> deciding`` transition is a conditional UPDATE so the
    run-completion hook and a schedule tick can never both promote.
    """
    db.refresh(decision)
    if decision.status not in ("pending", "deciding"):
        return True
    run = db.get(Run, decision.run_id) if decision.run_id else None
    if run is not None:
        db.refresh(run)
    if run is not None and run.status not in TERMINAL_RUN_STATUSES:
        return False
    if run is None and decision.run_id is None:
        created = _aware(decision.created_at)
        if created is not None and _now() - created < DISPATCH_GRACE:
            return False  # still being dispatched by another tick
    claimed = db.execute(
        update(RetrainDecision)
        .where(RetrainDecision.id == decision.id, RetrainDecision.status == "pending")
        .values(status="deciding")
    ).rowcount
    db.commit()
    if not claimed:
        return False
    db.refresh(decision)
    try:
        _decide(db, decision, run)
    except Exception as exc:  # noqa: BLE001
        _log.exception("retrain decision %s crashed", decision.id)
        db.rollback()
        decision = db.get(RetrainDecision, decision.id) or decision
        _settle(db, decision, "failed", f"Decision step failed: {type(exc).__name__}: {exc}")
    return True


def _decide(db: Session, decision: RetrainDecision, run: Run | None) -> None:
    if run is None:
        _settle(db, decision, "failed", "The retrain run no longer exists.")
        return
    if run.status != "succeeded":
        detail = f": {run.error}" if run.error else ""
        _settle(db, decision, "failed", f"The retrain run {run.status}{detail}.")
        return
    dep = db.get(Deployment, decision.deployment_id)
    if dep is None:
        _settle(db, decision, "failed", "The deployment no longer exists.")
        return

    trials = db.scalars(select(Trial).where(Trial.run_id == run.id)).all()
    candidates = [
        t
        for t in trials
        if t.status == "succeeded"
        and t.metrics
        and t.stored_path
        and not getattr(t, "is_baseline", False)
    ]
    if not candidates:
        _settle(db, decision, "failed", "The retrain run produced no usable (non-baseline) model.")
        return

    current = current_model_metrics(db, dep)
    experiment = db.get(Experiment, run.experiment_id)
    task = experiment.task if experiment is not None else None
    from pycaret_server.runs.ranking import default_metric, run_ranked_by

    # The configured metric, else the run's own ranking metric (what the user
    # chose), else what the current model reports, else the task default.
    metric = (
        decision.primary_metric
        or run_ranked_by(run)
        or pick_primary_metric(None, current, task)
        or default_metric(task)
    )
    if metric is None:
        _settle(
            db,
            decision,
            "kept",
            "The current model has no recorded metrics, so the candidate cannot be "
            "compared; kept the current model.",
        )
        return
    hib = higher_is_better(metric, task)
    decision.primary_metric = metric
    decision.higher_is_better = hib
    # The run's own (cross-validated) score picks the best candidate of the run.
    scored = [(t, _numeric((t.metrics or {}).get(metric))) for t in candidates]
    scored = [(t, v) for t, v in scored if v is not None]
    if not scored:
        _settle(
            db,
            decision,
            "kept",
            f"No retrained candidate reported {metric}; kept the current model.",
        )
        return
    winner, cv_value = (max if hib else min)(scored, key=lambda tv: tv[1])
    decision.candidate_trial_id = winner.id
    decision.candidate_value = cv_value

    # Then both models are scored on the same rows: never a stale stored score.
    from pycaret_server.runs.same_holdout import NotComparable

    try:
        same = score_same_holdout(db, run, dep, winner, metric, task)
    except NotComparable as exc:
        _settle(
            db,
            decision,
            "kept",
            "The current model and the candidate could not be scored on the same rows "
            f"({exc}); kept the current model.",
        )
        return
    cur, cand = same.current, same.candidate
    decision.current_value = cur
    decision.candidate_value = cand

    improvement = (cand - cur) if hib else (cur - cand)
    required = decision.margin * abs(cur) if decision.margin_type == "relative" else decision.margin
    direction = "higher is better" if hib else "lower is better"
    rows = f"on the same {same.rows} held-out rows"
    if improvement > 0 and improvement >= required:
        from pycaret_server import model_approvals, validation

        # A retrained model was never validated by anyone, so it never swaps in unattended
        # while independent validation is on (same parking as an approval requirement).
        gated = model_approvals.is_required(db, dep.workspace_id) or validation.is_active(
            db, dep.workspace_id, dep.pipeline_id
        )
        pipe = _promote(db, dep, winner, run, decision, gated=gated)
        beats = (
            f"Candidate {metric} {cand:.4f} beats current {cur:.4f} by {improvement:.4f} {rows} "
            f"({direction}; required margin {required:.4f})."
        )
        if gated:
            _settle(
                db,
                decision,
                "kept",
                f"{beats} This workspace requires approval or independent validation: "
                f"{pipe.name} v{pipe.version} waits as a paused challenger.",
            )
            return
        _settle(
            db,
            decision,
            "promoted",
            f"{beats} Deployment now serves {pipe.name} v{pipe.version}.",
        )
        return
    _settle(
        db,
        decision,
        "kept",
        f"Candidate {metric} {cand:.4f} vs current {cur:.4f} {rows}: improvement "
        f"{improvement:.4f} does not reach the required margin {required:.4f} ({direction}); "
        "kept the current model.",
    )


def score_same_holdout(
    db: Session, run: Run, dep: Deployment, winner: Trial, metric: str, task: str | None
) -> Any:
    """Current model and ``winner`` on the retrain run's holdout (a ``SameHoldout``).

    Raises ``NotComparable`` when they can't be scored on the same rows. A
    module-level function so tests can stand in for the model files.
    """
    from pycaret_server.runs.same_holdout import compare_on_run_holdout

    pipe = current_pipeline(db, dep)
    return compare_on_run_holdout(
        db,
        run,
        pipe.stored_path if pipe is not None else None,
        winner.stored_path,
        metric,
        task,
    )


def _promote(
    db: Session,
    dep: Deployment,
    trial: Trial,
    run: Run,
    decision: RetrainDecision,
    *,
    gated: bool = False,
    existing_rmv_id: str | None = None,
) -> Pipeline:
    """Write a new Pipeline version (+ registry version) and repoint the deployment.

    ``gated``: the workspace requires approval, so the deployment keeps serving
    the current model; the new one becomes a paused challenger with a request.
    ``existing_rmv_id``: a registry version already written for this trial (a DAG
    pipeline's ``register`` step); it is used instead of creating a second one.
    """
    prev = current_pipeline(db, dep)
    if prev is None:
        raise ValueError("deployment lost its pipeline during the retrain")
    family_q = select(Pipeline).where(Pipeline.workspace_id == dep.workspace_id)
    family_q = (
        family_q.where(Pipeline.family_id == prev.family_id)
        if prev.family_id
        else family_q.where(Pipeline.name == prev.name)
    )
    latest = db.scalars(family_q.order_by(Pipeline.version.desc()).limit(1)).first()
    version = ((latest.version if latest else prev.version) or 1) + 1
    actor = decision.created_by or prev.created_by
    pipe = Pipeline(
        workspace_id=dep.workspace_id,
        name=prev.name,
        description=f"Scheduled retrain of {prev.name} v{prev.version}",
        tags=list(prev.tags or []),
        model_id=trial.model_id,
        origin_run_id=run.id,
        stored_path=trial.stored_path,
        sha256=trial.sha256,
        params=dict(trial.params or {}),
        family_id=prev.family_id,
        version=version,
        created_by=actor,
        pipeline_spec_id=run.pipeline_spec_id,
        pipeline_spec_version=run.pipeline_spec_version,
    )
    db.add(pipe)
    db.flush()
    trial.fitted_pipeline_id = pipe.id

    decision.previous_pipeline_id = prev.id
    rmv_id: str | None = existing_rmv_id
    if dep.registered_model_id and existing_rmv_id is None:
        rm = db.get(RegisteredModel, dep.registered_model_id)
        if rm is not None:
            # Only move the registry's "current" pointer (used by the
            # /inference alias route) when this deployment was serving it;
            # a canary or second-region deployment must not take it over.
            was_current = rm.current_version_id in (None, dep.registered_model_version_id)
            rmv = RegisteredModelVersion(
                registered_model_id=rm.id,
                version=version,
                run_id=run.id,
                trial_id=trial.id,
                stored_path=trial.stored_path,
                sha256=trial.sha256,
                size_bytes=trial.size_bytes,
                params=dict(trial.params or {}),
                metrics=dict(trial.metrics or {}),
                status="staging",
                promoted_by=actor,
                promoted_at=_now(),
                notes=f"Promoted by scheduled retrain (decision {decision.id}).",
            )
            db.add(rmv)
            db.flush()
            if was_current and not gated:
                rm.current_version_id = rmv.id
            rmv_id = rmv.id

    if gated:
        from pycaret_server import model_approvals
        from pycaret_server.db import DeploymentChallenger

        ch = DeploymentChallenger(
            deployment_id=dep.id,
            workspace_id=dep.workspace_id,
            pipeline_id=pipe.id,
            registered_model_version_id=rmv_id,
            trial_id=trial.id,
            run_id=run.id,
            label=f"{pipe.name} v{pipe.version} (retrain)"[:80],
            mode="paused",
            created_by=actor,
        )
        db.add(ch)
        db.flush()
        decision.new_pipeline_id = pipe.id
        if model_approvals.is_required(db, dep.workspace_id):
            model_approvals.open_request(
                db,
                dep,
                model_approvals.PROMOTE_CHALLENGER,
                None,
                note=f"Scheduled retrain (decision {decision.id}) beat the current model.",
                challenger=ch,
                label=ch.label,
                commit=False,
            )
        from pycaret_server import validation

        if validation.is_active(db, dep.workspace_id, dep.pipeline_id):
            validation.open_request(
                db,
                dep.workspace_id,
                pipe.id,
                rmv_id,
                None,
                note=f"Scheduled retrain (decision {decision.id}) beat the current model.",
                label=ch.label,
                commit=False,
            )
        db.commit()
        return pipe
    dep.pipeline_id = pipe.id
    dep.trial_id = trial.id
    dep.run_id = run.id
    if rmv_id:
        dep.registered_model_version_id = rmv_id
    dep.live_since = _now()
    decision.new_pipeline_id = pipe.id
    # The action rule follows the new model (recalculated, never dropped silently).
    from pycaret_server.api.decision import recalibrate_rule

    rule = recalibrate_rule(db, dep, actor_id=decision.created_by)
    if rule is not None:
        decision.action_notes = {**(decision.action_notes or {}), "decision_rule": rule}
    db.commit()
    try:
        from pycaret_server.api.connections import record_lineage

        record_lineage(
            db,
            workspace_id=dep.workspace_id,
            source_kind="run",
            source_id=run.id,
            target_kind="registered_model_version" if rmv_id else "pipeline",
            target_id=rmv_id or pipe.id,
            relation="produced",
            metadata={"trial_id": trial.id, "version": version, "retrain_decision": decision.id},
        )
    except Exception:  # noqa: BLE001 — lineage is decorative here
        _log.debug("lineage record failed for retrain %s", decision.id, exc_info=True)
    try:
        from pycaret_server.serving import get_registry

        get_registry().evict(dep.endpoint_slug)
    except Exception:  # noqa: BLE001
        _log.exception("registry eviction failed for %s", dep.endpoint_slug)
    return pipe


def finalize_for_run(db: Session, run_id: str) -> None:
    """Run-completion hook: settle every pending decision waiting on ``run_id``."""
    rows = db.scalars(
        select(RetrainDecision).where(
            RetrainDecision.run_id == run_id, RetrainDecision.status == "pending"
        )
    ).all()
    for row in rows:
        finalize_retrain_decision(db, row)
