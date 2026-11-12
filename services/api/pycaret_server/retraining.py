"""Guarded scheduled retraining of a deployment.

A ``deployment_retrain`` schedule (target = deployment id) re-runs the
deployed model's Pipeline Studio recipe (latest live version of its
``PipelineSpec`` family) on the latest ``Dataset`` version of the recipe's
data source, then promotes the best candidate **only if** it beats the
deployment's current model on the primary metric by the configured margin.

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
from datetime import UTC, datetime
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
LOWER_IS_BETTER = {"mae", "mse", "rmse", "rmsle", "mape", "log loss", "logloss", "tt (sec)"}
# Default primary metric: first of these the current model reports.
PREFERRED_METRICS = ("Accuracy", "AUC", "F1", "R2", "MAE", "RMSE", "MSE")
MARGIN_TYPES = ("absolute", "relative")


# ----------------------------------------------------------------- config


def retrain_config(spec: dict[str, Any] | None) -> dict[str, Any]:
    """Normalise a ``deployment_retrain`` schedule spec with defaults."""
    spec = dict(spec or {})
    try:
        margin = float(spec.get("margin", 0.0))
    except (TypeError, ValueError):
        margin = 0.0
    margin_type = spec.get("margin_type") or "absolute"
    if margin_type not in MARGIN_TYPES:
        margin_type = "absolute"
    metric = spec.get("primary_metric")
    return {
        "pipeline_spec_id": spec.get("pipeline_spec_id") or None,
        "primary_metric": str(metric) if metric else None,
        "margin": max(0.0, margin),
        "margin_type": margin_type,
    }


def higher_is_better(metric: str) -> bool:
    """Metric direction: errors (RMSE, MAE, ...) are lower-is-better."""
    return metric.strip().lower() not in LOWER_IS_BETTER


def _numeric(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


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
    """Newest ``Dataset`` version of the data source the recipe was built on."""
    if not spec.dataset_id:
        return None
    ds = db.get(Dataset, spec.dataset_id)
    if ds is None:
        return None
    return db.scalars(
        select(Dataset)
        .where(Dataset.data_source_id == ds.data_source_id)
        .order_by(Dataset.version.desc(), Dataset.created_at.desc())
        .limit(1)
    ).first()


def pick_primary_metric(configured: str | None, current: dict[str, Any] | None) -> str | None:
    if configured:
        return configured
    if not current:
        return None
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
                higher_is_better(cfg["primary_metric"]) if cfg["primary_metric"] else None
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
        finalize_retrain_decision(db, row)
    in_flight = [r for r in pending if r.status == "pending"]
    if in_flight:
        return _settle(
            db,
            _new("skipped"),
            "skipped",
            f"A previous retrain (run {in_flight[0].run_id}) is still running.",
        )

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
    plan, model_id, plan_params = run_plan_from_selection(selection)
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
    metric = pick_primary_metric(decision.primary_metric, current)
    if metric is None:
        _settle(
            db,
            decision,
            "kept",
            "The current model has no recorded metrics, so the candidate cannot be "
            "compared; kept the current model.",
        )
        return
    hib = higher_is_better(metric)
    decision.primary_metric = metric
    decision.higher_is_better = hib
    cur = _numeric((current or {}).get(metric))
    if cur is None:
        _settle(
            db,
            decision,
            "kept",
            f"{metric} is not recorded for the current model; kept the current model.",
        )
        return
    decision.current_value = cur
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
    winner, cand = (max if hib else min)(scored, key=lambda tv: tv[1])
    decision.candidate_trial_id = winner.id
    decision.candidate_value = cand

    improvement = (cand - cur) if hib else (cur - cand)
    required = decision.margin * abs(cur) if decision.margin_type == "relative" else decision.margin
    direction = "higher is better" if hib else "lower is better"
    if improvement > 0 and improvement >= required:
        pipe = _promote(db, dep, winner, run, decision)
        _settle(
            db,
            decision,
            "promoted",
            f"Candidate {metric} {cand:.4f} beats current {cur:.4f} by {improvement:.4f} "
            f"({direction}; required margin {required:.4f}). Deployment now serves "
            f"{pipe.name} v{pipe.version}.",
        )
        return
    _settle(
        db,
        decision,
        "kept",
        f"Candidate {metric} {cand:.4f} vs current {cur:.4f}: improvement {improvement:.4f} "
        f"does not reach the required margin {required:.4f} ({direction}); kept the current model.",
    )


def _promote(
    db: Session,
    dep: Deployment,
    trial: Trial,
    run: Run,
    decision: RetrainDecision,
) -> Pipeline:
    """Write a new Pipeline version (+ registry version) and repoint the deployment."""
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

    rmv_id: str | None = None
    if dep.registered_model_id:
        rm = db.get(RegisteredModel, dep.registered_model_id)
        if rm is not None:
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
            rm.current_version_id = rmv.id
            rmv_id = rmv.id

    dep.pipeline_id = pipe.id
    dep.trial_id = trial.id
    dep.run_id = run.id
    if rmv_id:
        dep.registered_model_version_id = rmv_id
    decision.new_pipeline_id = pipe.id
    db.commit()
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
