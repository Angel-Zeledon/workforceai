"""Guarded scheduled retraining: settings + decision log.

Routes (under ``/api/v1``):

  GET  /deployments/{id}/retrain-settings    schedule + resolved recipe/dataset
  PUT  /deployments/{id}/retrain-settings    upsert the ``deployment_retrain`` schedule
  GET  /deployments/{id}/retrain-decisions   paginated decision log

"Run now" reuses ``POST /schedules/{id}/run-now``. The promotion logic lives
in ``pycaret_server.retraining``.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from pycaret_server.api.schedules import _validate_schedule, validate_spec
from pycaret_server.api.workspaces import _require_access, _require_admin
from pycaret_server.auth import CurrentUser
from pycaret_server.billing.account_limits import check_schedule
from pycaret_server.db import (
    Deployment,
    Pipeline,
    RetrainDecision,
    ScheduledJob,
    Trial,
    get_db,
)
from pycaret_server.errors import ApiError
from pycaret_server.retraining import (
    DEFAULT_MARGIN,
    DEFAULT_MARGIN_TYPE,
    DEFAULT_TIMEOUT_HOURS,
    classify_decision_reason,
    current_model_metrics,
    current_pipeline,
    deployment_task,
    engine_metric_directions,
    higher_is_better,
    pick_primary_metric,
    resolve_latest_dataset,
    resolve_pipeline_spec,
    retrain_config,
)
from pycaret_server.scheduler import schedule_job

router = APIRouter(tags=["retraining"])

DEFAULT_INTERVAL_SECONDS = 7 * 24 * 3600


class RetrainSettingsUpdate(BaseModel):
    enabled: bool = True
    interval_seconds: int | None = Field(default=None, ge=30)
    cron: str | None = None
    pipeline_spec_id: str | None = None
    primary_metric: str | None = None
    margin: float = Field(
        default=DEFAULT_MARGIN,
        ge=0,
        description=(
            "Required improvement of the candidate over the current model, both scored "
            "on the same held-out rows of the retrain run. Metric units when margin_type "
            "is 'absolute'; a fraction of the current value when 'relative' (0.05 = 5%, "
            "at most 1). Default 1% relative when no margin is given; 0, sent on purpose, "
            "promotes on any improvement."
        ),
    )
    margin_type: str = Field(
        default=DEFAULT_MARGIN_TYPE,
        description="'relative' (default) or 'absolute'.",
    )
    timeout_hours: float = Field(
        default=DEFAULT_TIMEOUT_HOURS,
        gt=0,
        description="A retrain still running after this long is settled as failed.",
    )
    exclude_acted: bool = Field(
        default=True,
        description=(
            "Leave out of the retrain data the rows of ids the action rule had you act on "
            "(kept by batch files and scheduled lists with an id column), so the model does "
            "not learn from your own actions. Never more than half the rows."
        ),
    )


def _deployment(db: Session, deployment_id: str) -> Deployment:
    dep = db.get(Deployment, deployment_id)
    if dep is None or dep.status == "external":
        raise ApiError(status.HTTP_404_NOT_FOUND, "deployment_not_found", "deployment not found")
    return dep


def _schedule_for(db: Session, deployment_id: str) -> ScheduledJob | None:
    return db.scalars(
        select(ScheduledJob)
        .where(
            ScheduledJob.kind == "deployment_retrain",
            ScheduledJob.target_id == deployment_id,
        )
        .order_by(ScheduledJob.created_at.desc())
        .limit(1)
    ).first()


def _iso(dt: datetime | None) -> str | None:
    return dt.isoformat() if dt else None


def _numeric_metrics(metrics: dict[str, Any] | None) -> dict[str, float]:
    out: dict[str, float] = {}
    for k, v in (metrics or {}).items():
        if isinstance(v, (int, float)) and not isinstance(v, bool) and k != "TT (Sec)":
            out[k] = float(v)
    return out


def _settings_payload(db: Session, dep: Deployment, sched: ScheduledJob | None) -> dict[str, Any]:
    cfg = retrain_config(sched.spec if sched else None)
    spec = resolve_pipeline_spec(db, dep, cfg["pipeline_spec_id"])
    dataset = resolve_latest_dataset(db, spec) if spec is not None else None
    current = _numeric_metrics(current_model_metrics(db, dep))
    pipe = current_pipeline(db, dep)
    effective = pick_primary_metric(cfg["primary_metric"], current, deployment_task(db, dep))
    schedule = dict(sched.schedule or {}) if sched else {}
    problems: list[str] = []
    if pipe is None:
        problems.append("The deployment has no current pipeline.")
    if spec is None:
        problems.append(
            "No Pipeline Studio recipe is linked to the deployed model; pick one to retrain."
        )
    elif dataset is None:
        problems.append("The recipe has no dataset to retrain on.")
    if not current:
        problems.append("The deployed model has no recorded metrics to compare against.")
    return {
        "deployment_id": dep.id,
        "schedule_id": sched.id if sched else None,
        "enabled": bool(sched.enabled) if sched else False,
        "interval_seconds": schedule.get("interval_seconds"),
        "cron": schedule.get("cron"),
        "pipeline_spec_id": cfg["pipeline_spec_id"],
        "primary_metric": cfg["primary_metric"],
        "effective_primary_metric": effective,
        "higher_is_better": (
            higher_is_better(effective, deployment_task(db, dep)) if effective else None
        ),
        "timeout_hours": cfg["timeout_hours"],
        "exclude_acted": cfg["exclude_acted"],
        "margin": cfg["margin"],
        "margin_type": cfg["margin_type"],
        "current_pipeline": (
            {"id": pipe.id, "name": pipe.name, "version": pipe.version} if pipe else None
        ),
        "resolved_pipeline_spec": (
            {"id": spec.id, "name": spec.name, "version": spec.version} if spec else None
        ),
        "resolved_dataset": (
            {"id": dataset.id, "name": dataset.name, "version": dataset.version}
            if dataset
            else None
        ),
        "current_metrics": current,
        "problems": problems,
        "last_run_at": _iso(sched.last_run_at) if sched else None,
        "last_status": sched.last_status if sched else None,
        "last_error": sched.last_error if sched else None,
    }


@router.get("/deployments/{deployment_id}/retrain-settings")
def get_retrain_settings(
    deployment_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    dep = _deployment(db, deployment_id)
    _require_access(user, db, dep.workspace_id)
    return _settings_payload(db, dep, _schedule_for(db, dep.id))


@router.put("/deployments/{deployment_id}/retrain-settings")
def put_retrain_settings(
    deployment_id: str,
    payload: RetrainSettingsUpdate,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    """Create or update the deployment's ``deployment_retrain`` schedule."""
    dep = _deployment(db, deployment_id)
    _require_admin(user, db, dep.workspace_id)
    if payload.cron:
        schedule: dict[str, Any] = {"cron": payload.cron}
    else:
        schedule = {"interval_seconds": payload.interval_seconds or DEFAULT_INTERVAL_SECONDS}
    _validate_schedule(schedule)
    check_schedule(db, dep.workspace_id, schedule)
    spec = {
        "pipeline_spec_id": payload.pipeline_spec_id or None,
        "primary_metric": (payload.primary_metric or "").strip() or None,
        "margin": payload.margin,
        "margin_type": payload.margin_type,
        "timeout_hours": payload.timeout_hours,
        "exclude_acted": payload.exclude_acted,
    }
    validate_spec("deployment_retrain", spec)
    if spec["primary_metric"]:
        # The metric must be one the deployed model reports (or, before it
        # reports any, one the engine knows for its task): a typo would
        # otherwise log "kept" on every retrain.
        known = set(_numeric_metrics(current_model_metrics(db, dep)))
        source = "the deployed model reports"
        if not known:
            task = deployment_task(db, dep)
            known = set(engine_metric_directions(task))
            source = (
                f"the deployed model reports no metrics; the engine's {task} metrics are"
                if task
                else "the deployed model reports no metrics; the engine's metrics are"
            )
        if known and spec["primary_metric"] not in known:
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                "unknown_primary_metric_spec_source_known",
                f"unknown primary_metric {spec['primary_metric']!r}; {source} {sorted(known)}",
                spec=spec["primary_metric"],
                source=source,
                known=sorted(known),
            )
    if (
        spec["pipeline_spec_id"]
        and resolve_pipeline_spec(db, dep, spec["pipeline_spec_id"]) is None
    ):
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "pipeline_spec_id_is_not_a_live",
            "pipeline_spec_id is not a live pipeline in this workspace",
        )

    sched = _schedule_for(db, dep.id)
    if sched is None:
        sched = ScheduledJob(
            workspace_id=dep.workspace_id,
            kind="deployment_retrain",
            target_id=dep.id,
            created_by=user.id,
        )
        db.add(sched)
    sched.schedule = schedule
    sched.spec = spec
    sched.enabled = payload.enabled
    db.commit()
    db.refresh(sched)
    schedule_job(sched)
    return _settings_payload(db, dep, sched)


def _serialise_decision(db: Session, d: RetrainDecision) -> dict[str, Any]:
    prev = db.get(Pipeline, d.previous_pipeline_id) if d.previous_pipeline_id else None
    new = db.get(Pipeline, d.new_pipeline_id) if d.new_pipeline_id else None
    cand = db.get(Trial, d.candidate_trial_id) if d.candidate_trial_id else None
    reason_code, reason_params = classify_decision_reason(d.reason)
    return {
        "id": d.id,
        "deployment_id": d.deployment_id,
        "schedule_id": d.schedule_id,
        "run_id": d.run_id,
        "status": d.status,
        "primary_metric": d.primary_metric,
        "higher_is_better": d.higher_is_better,
        "margin": d.margin,
        "margin_type": d.margin_type,
        "current_value": d.current_value,
        "candidate_value": d.candidate_value,
        "candidate_trial_id": d.candidate_trial_id,
        "candidate_model_id": cand.model_id if cand else None,
        "previous_pipeline": (
            {"id": prev.id, "name": prev.name, "version": prev.version} if prev else None
        ),
        "new_pipeline": ({"id": new.id, "name": new.name, "version": new.version} if new else None),
        "pipeline_spec_id": d.pipeline_spec_id,
        "pipeline_spec_version": d.pipeline_spec_version,
        "dataset_id": d.dataset_id,
        "dataset_version": d.dataset_version,
        "reason": d.reason,
        "reason_code": reason_code,
        "reason_params": reason_params,
        # What else the retrain did: rows left out because you acted on them
        # (``excluded_acted_rows``) and the action rule after a promotion.
        "action_notes": d.action_notes,
        "created_at": _iso(d.created_at),
        "decided_at": _iso(d.decided_at),
    }


@router.get("/deployments/{deployment_id}/retrain-decisions")
def list_retrain_decisions(
    deployment_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    limit: Annotated[int, Query(ge=1, le=200)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> dict:
    dep = _deployment(db, deployment_id)
    _require_access(user, db, dep.workspace_id)
    where = RetrainDecision.deployment_id == dep.id
    total = db.scalar(select(func.count()).select_from(RetrainDecision).where(where)) or 0
    rows = db.scalars(
        select(RetrainDecision)
        .where(where)
        .order_by(RetrainDecision.created_at.desc())
        .limit(limit)
        .offset(offset)
    ).all()
    return {"items": [_serialise_decision(db, r) for r in rows], "total": total}
