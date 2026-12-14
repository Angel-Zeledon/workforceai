"""Scheduled-job CRUD.

Routes (under ``/api/v1``):

  GET    /workspaces/{ws_id}/schedules
  POST   /workspaces/{ws_id}/schedules
  GET    /schedules/{id}
  PATCH  /schedules/{id}    (toggle enabled, update cron, update spec)
  DELETE /schedules/{id}
  POST   /schedules/{id}/run-now    (fire the handler immediately, out-of-band)

Two ``kind`` values supported in v1:

  * ``"drift_monitor"`` — schedule.target_id = deployment_id
  * ``"retrain"``       — schedule.target_id = experiment_id; spec carries
                          run-creation params (data_source_id, plan, model_id)
  * ``"deployment_retrain"`` — schedule.target_id = deployment_id; spec
                          carries ``{pipeline_spec_id?, primary_metric?,
                          margin, margin_type, timeout_hours?}`` (guarded
                          promotion; a ``relative`` margin is a fraction of
                          the current value, 0.05 = 5%)

``drift_monitor`` specs may carry ``{psi_threshold, feature_thresholds,
min_samples, reference_rows, window_rows, resolve_ratio, resolve_after}``
(per-feature PSI alert thresholds, default 0.2; ``min_samples`` may not exceed
either window; see ``drift_monitor.DriftConfig``).
At most one ``drift_monitor`` / ``deployment_retrain`` row per deployment.

Admin-only writes; any workspace member can read.
"""

from __future__ import annotations

from typing import Annotated, Any

from apscheduler.triggers.cron import CronTrigger
from fastapi import APIRouter, Depends, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server.api.workspaces import _require_access, _require_admin
from pycaret_server.auth import CurrentUser
from pycaret_server.billing.account_limits import check_schedule
from pycaret_server.db import Deployment, Experiment, Project, ScheduledJob, get_db
from pycaret_server.errors import ApiError
from pycaret_server.scheduler import classify_last_error, schedule_job, unschedule_job

router = APIRouter(tags=["schedules"])


_VALID_KINDS = {
    "drift_monitor",
    "retrain",
    # Phase 9 — workers handle these via the Job table; the scheduler
    # just emits a Job row on each tick.
    "drift_check",
    "batch_predict",
    "dataset_refresh",
    # Task 24 — guarded retrain + promotion of a deployment.
    "deployment_retrain",
    # Fairness of recent decisions (pycaret_server.fairness.monitor).
    "fairness_check",

    # Data validation suite run (own endpoints: /validation/suites/{id}/schedule).
    "data_validation",

    # Stored data contract check (own endpoints: /data-sources/{id}/contract/schedule).
    "data_contract_check",

    # Wave 13 — a parameterised notebook run on a compute agent.
    "notebook_run",
}


class ScheduleCreate(BaseModel):
    kind: str
    target_id: str
    schedule: dict[str, Any] = Field(
        description=('One of: {"interval_seconds": int} or {"cron": "0 */6 * * *"} (UTC).')
    )
    spec: dict[str, Any] | None = None
    enabled: bool = True


class SchedulePatch(BaseModel):
    schedule: dict[str, Any] | None = None
    spec: dict[str, Any] | None = None
    enabled: bool | None = None


class ScheduleRead(BaseModel):
    id: str
    workspace_id: str
    kind: str
    target_id: str | None
    schedule: dict[str, Any]
    spec: dict[str, Any] | None
    enabled: bool
    last_run_at: str | None
    last_status: str | None
    last_error: str | None
    #: Stable code for the last failure/skip (``scheduler.classify_last_error``);
    #: ``last_error`` stays the English technical text.
    last_error_code: str | None = None
    last_error_params: dict[str, Any] = Field(default_factory=dict)
    last_run_run_id: str | None


def _serialise(row: ScheduledJob) -> ScheduleRead:
    code, params = classify_last_error(row.last_status, row.last_error)
    return ScheduleRead(
        id=row.id,
        workspace_id=row.workspace_id,
        kind=row.kind,
        target_id=row.target_id,
        schedule=dict(row.schedule or {}),
        spec=dict(row.spec) if row.spec else None,
        enabled=row.enabled,
        last_run_at=row.last_run_at.isoformat() if row.last_run_at else None,
        last_status=row.last_status,
        last_error=row.last_error,
        last_error_code=code,
        last_error_params=params,
        last_run_run_id=row.last_run_run_id,
    )


def _validate_target(db: Session, kind: str, target_id: str, workspace_id: str) -> None:
    if kind in ("drift_monitor", "fairness_check"):
        d = db.get(Deployment, target_id)
        if d is None or d.workspace_id != workspace_id:
            raise ApiError(
                status.HTTP_400_BAD_REQUEST,
                "deployment_target_id_not_in_workspace_workspace",
                f"deployment {target_id!r} not in workspace {workspace_id!r}",
                target_id=target_id,
                workspace_id=workspace_id,
            )
    elif kind == "retrain":
        e = db.get(Experiment, target_id)
        if e is None:
            raise ApiError(
                status.HTTP_400_BAD_REQUEST,
                "experiment_target_id_not_found",
                f"experiment {target_id!r} not found",
                target_id=target_id,
            )
        proj = db.get(Project, e.project_id)
        if proj is None or proj.workspace_id != workspace_id:
            raise ApiError(
                status.HTTP_400_BAD_REQUEST,
                "experiment_target_id_not_in_workspace_workspace",
                f"experiment {target_id!r} not in workspace {workspace_id!r}",
                target_id=target_id,
                workspace_id=workspace_id,
            )
    elif kind == "drift_check":
        # ``target_id`` is the workspace id itself — drift_check
        # evaluates every rule in the workspace.
        if target_id != workspace_id:
            raise ApiError(
                status.HTTP_400_BAD_REQUEST,
                "drift_check_target_id_must_equal_workspace",
                "drift_check target_id must equal workspace_id",
            )
    elif kind == "batch_predict":
        d = db.get(Deployment, target_id)
        if d is None or d.workspace_id != workspace_id:
            raise ApiError(
                status.HTTP_400_BAD_REQUEST,
                "deployment_target_id_not_in_workspace_workspace",
                f"deployment {target_id!r} not in workspace {workspace_id!r}",
                target_id=target_id,
                workspace_id=workspace_id,
            )
    elif kind == "deployment_retrain":
        d = db.get(Deployment, target_id)
        if d is None or d.workspace_id != workspace_id:
            raise ApiError(
                status.HTTP_400_BAD_REQUEST,
                "deployment_target_id_not_in_workspace_workspace",
                f"deployment {target_id!r} not in workspace {workspace_id!r}",
                target_id=target_id,
                workspace_id=workspace_id,
            )
        if d.status == "external":
            raise ApiError(
                status.HTTP_400_BAD_REQUEST,
                "external_deployments_cannot_be_retrained_and_pro",
                "external deployments cannot be retrained and promoted from Studio",
            )
    elif kind == "data_validation":
        from pycaret_server.dataval.models import DataSuite

        suite = db.get(DataSuite, target_id)
        if suite is None or suite.workspace_id != workspace_id:
            raise ApiError(
                status.HTTP_400_BAD_REQUEST,
                "validation_suite_target_not_in_workspace",
                f"validation suite {target_id!r} not in workspace {workspace_id!r}",
                target_id=target_id,
                workspace_id=workspace_id,
            )
    elif kind == "data_contract_check":
        from pycaret_server.contracts.models import DataContract

        contract = db.get(DataContract, target_id)
        if contract is None or contract.workspace_id != workspace_id:
            raise ApiError(
                status.HTTP_400_BAD_REQUEST,
                "data_source_target_id_not_in_workspace",
                f"data contract {target_id!r} not in workspace {workspace_id!r}",
                target_id=target_id,
                workspace_id=workspace_id,
            )
    elif kind == "dataset_refresh":
        from pycaret_server.db import DataSource

        ds = db.get(DataSource, target_id)
        if ds is None or ds.workspace_id != workspace_id:
            raise ApiError(
                status.HTTP_400_BAD_REQUEST,
                "data_source_target_id_not_in_workspace",
                f"data source {target_id!r} not in workspace {workspace_id!r}",
                target_id=target_id,
                workspace_id=workspace_id,
            )
    elif kind == "notebook_run":
        from pycaret_server.db import Notebook

        nb = db.get(Notebook, target_id)
        if nb is None or nb.workspace_id != workspace_id:
            raise ApiError(
                status.HTTP_400_BAD_REQUEST,
                "notebook_target_id_not_in_workspace",
                f"notebook {target_id!r} not in workspace {workspace_id!r}",
                target_id=target_id,
                workspace_id=workspace_id,
            )
    else:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "unknown_kind_kind_must_be_one_of",
            f"unknown kind {kind!r}; must be one of {sorted(_VALID_KINDS)}",
            kind=kind,
            valid_kinds=sorted(_VALID_KINDS),
        )


def _positive_number(value: Any, field: str) -> float:
    if isinstance(value, bool):
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "field_must_be_a_number",
            f"{field} must be a number",
            field=field,
        )
    try:
        n = float(value)
    except (TypeError, ValueError) as exc:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "field_must_be_a_number",
            f"{field} must be a number",
            field=field,
        ) from exc
    if not n > 0 or n == float("inf"):
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "field_must_be_greater_than_0",
            f"{field} must be greater than 0",
            field=field,
        )
    return n


def _validate_refresh_spec(spec: dict[str, Any]) -> None:
    """Shape of a ``dataset_refresh`` spec (``keep``, ``schema_policy``, ``on_change``)."""
    from pycaret_server.data_refresh import MAX_KEEP, SCHEMA_POLICIES

    keep = spec.get("keep")
    if keep is not None and (
        isinstance(keep, bool) or not isinstance(keep, int) or not 1 <= keep <= MAX_KEEP
    ):
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "spec_keep_out_of_range",
            "spec.keep must be a whole number from 1 to 20",
        )
    policy = spec.get("schema_policy")
    if policy is not None and policy not in SCHEMA_POLICIES:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "spec_schema_policy_invalid",
            "spec.schema_policy must be 'pause' or 'accept'",
        )
    on = spec.get("on_change")
    if on is not None:
        ok = isinstance(on, dict) and all(
            isinstance(on.get(k, []), list) and all(isinstance(i, str) for i in on.get(k, []))
            for k in ("retrain_deployment_ids", "rerun_pipeline_ids")
        )
        if not ok or not isinstance(on.get("drift_check", False), bool):
            raise ApiError(
                status.HTTP_400_BAD_REQUEST,
                "spec_on_change_invalid",
                "spec.on_change must list retrain_deployment_ids and rerun_pipeline_ids "
                "(ids) and a drift_check yes / no",
            )


def validate_spec(kind: str, spec: dict[str, Any] | None) -> None:
    """Reject malformed drift-threshold / guarded-retrain knobs up front."""
    if not spec:
        return
    if kind == "dataset_refresh":
        _validate_refresh_spec(spec)
        return
    if kind == "notebook_run":
        from pycaret_server.notebooks import content as _nbc

        try:
            _nbc.clean_parameters(spec.get("parameters"))
        except _nbc.NotebookContentError as exc:
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "notebook_parameters_invalid",
                f"the parameters are not valid: {exc}",
                reason=str(exc),
            ) from exc
        return
    if kind == "drift_monitor":
        if "psi_threshold" in spec:
            _positive_number(spec["psi_threshold"], "spec.psi_threshold")
        overrides = spec.get("feature_thresholds")
        if overrides is not None:
            if not isinstance(overrides, dict):
                raise ApiError(
                    status.HTTP_400_BAD_REQUEST,
                    "spec_feature_thresholds_must_be_an_object",
                    "spec.feature_thresholds must be an object",
                )
            for name, value in overrides.items():
                _positive_number(value, f"spec.feature_thresholds.{name}")
        for key in ("min_samples", "reference_rows", "window_rows", "resolve_after"):
            if key in spec:
                value = spec[key]
                if isinstance(value, bool) or not isinstance(value, int) or value < 1:
                    raise ApiError(
                        status.HTTP_400_BAD_REQUEST,
                        "spec_key_must_be_an_integer_1",
                        f"spec.{key} must be an integer >= 1",
                        key=key,
                    )
        _check_window_sizes(spec)
        if "resolve_ratio" in spec:
            ratio = _positive_number(spec["resolve_ratio"], "spec.resolve_ratio")
            if ratio > 1:
                raise ApiError(
                    status.HTTP_400_BAD_REQUEST,
                    "spec_resolve_ratio_must_be_in_0",
                    "spec.resolve_ratio must be in (0, 1]",
                )
    elif kind == "deployment_retrain":
        if "margin" in spec:
            margin = spec["margin"]
            if isinstance(margin, bool) or not isinstance(margin, (int, float)) or margin < 0:
                raise ApiError(
                    status.HTTP_400_BAD_REQUEST,
                    "spec_margin_must_be_a_number_0",
                    "spec.margin must be a number >= 0",
                )
        if spec.get("margin_type", "absolute") not in ("absolute", "relative"):
            raise ApiError(
                status.HTTP_400_BAD_REQUEST,
                "spec_margin_type_must_be_absolute_or",
                "spec.margin_type must be 'absolute' or 'relative'",
            )
        if spec.get("margin_type") == "relative" and float(spec.get("margin") or 0) > 1:
            raise ApiError(
                status.HTTP_400_BAD_REQUEST,
                "a_relative_spec_margin_is_a_fraction",
                "a relative spec.margin is a fraction of the current value (0.05 = 5%); "
                "it must be <= 1",
            )
        if "timeout_hours" in spec:
            _positive_number(spec["timeout_hours"], "spec.timeout_hours")
        for key in ("primary_metric", "pipeline_spec_id"):
            if spec.get(key) is not None and not isinstance(spec[key], str):
                raise ApiError(
                    status.HTTP_400_BAD_REQUEST,
                    "spec_key_must_be_a_string",
                    f"spec.{key} must be a string",
                    key=key,
                )


def _check_window_sizes(spec: dict[str, Any]) -> None:
    """``min_samples`` must fit in both windows, or drift checks never score.

    A window of N one-row prediction logs holds only N values per feature, so
    a larger minimum would silently mark every feature ``insufficient_data``.
    """
    from pycaret_server.drift_monitor import drift_config

    cfg = drift_config(spec)
    for key, size in (("reference_rows", cfg.reference_rows), ("window_rows", cfg.window_rows)):
        if cfg.min_samples > size:
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                "spec_min_samples_min_samples_cannot_exceed",
                f"spec.min_samples ({cfg.min_samples}) cannot exceed spec.{key} ({size}): "
                f"a window of {size} one-row predictions holds at most {size} values per "
                f"feature, so no feature would ever be scored. Raise {key} or lower "
                "min_samples.",
                min_samples=cfg.min_samples,
                key=key,
                size=size,
                size2=size,
                size3=size,
                key2=key,
            )


#: Longest interval between two runs of a schedule: ten years.
MAX_INTERVAL_SECONDS = 315_360_000


def _validate_schedule(schedule: dict[str, Any]) -> None:
    if not isinstance(schedule, dict):
        raise ApiError(
            status.HTTP_400_BAD_REQUEST, "schedule_must_be_an_object", "schedule must be an object"
        )
    if "interval_seconds" in schedule:
        try:
            n = int(schedule["interval_seconds"])
        except (TypeError, ValueError, OverflowError) as exc:
            raise ApiError(
                status.HTTP_400_BAD_REQUEST,
                "schedule_interval_seconds_must_be_an_integer",
                "schedule.interval_seconds must be an integer",
            ) from exc
        if n < 30:
            raise ApiError(
                status.HTTP_400_BAD_REQUEST,
                "schedule_interval_seconds_must_be_30",
                "schedule.interval_seconds must be >= 30",
            )
        if n > MAX_INTERVAL_SECONDS:
            # A larger interval overflows the scheduler's date arithmetic.
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "field_out_of_range",
                "'interval_seconds' is out of range",
                field="interval_seconds",
            )
    elif "cron" in schedule:
        if not isinstance(schedule["cron"], str) or not schedule["cron"].strip():
            raise ApiError(
                status.HTTP_400_BAD_REQUEST,
                "schedule_cron_must_be_a_non_empty",
                "schedule.cron must be a non-empty crontab string",
            )
        try:
            CronTrigger.from_crontab(schedule["cron"], timezone="UTC")
        except ValueError as exc:
            # Without this the row saved fine and scheduling it then raised a 500.
            raise ApiError(
                status.HTTP_400_BAD_REQUEST,
                "schedule_cron_is_not_a_valid_crontab_expression",
                f"schedule.cron is not a valid crontab expression: {exc}",
                cron=schedule["cron"],
            ) from exc
    else:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "schedule_must_contain_interval_seconds_or_cron",
            "schedule must contain interval_seconds or cron",
        )


@router.get("/workspaces/{workspace_id}/schedules")
def list_schedules(
    workspace_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    _require_access(user, db, workspace_id)
    rows = db.scalars(
        select(ScheduledJob)
        .where(ScheduledJob.workspace_id == workspace_id)
        .order_by(ScheduledJob.created_at.desc())
    ).all()
    return {"items": [_serialise(r).model_dump() for r in rows]}


@router.post(
    "/workspaces/{workspace_id}/schedules",
    status_code=status.HTTP_201_CREATED,
)
def create_schedule(
    workspace_id: str,
    payload: ScheduleCreate,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> ScheduleRead:
    _require_admin(user, db, workspace_id)
    if payload.kind not in _VALID_KINDS:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "unknown_kind_kind_must_be_one_of",
            f"unknown kind {payload.kind!r}; must be one of {sorted(_VALID_KINDS)}",
            kind=payload.kind,
            valid_kinds=sorted(_VALID_KINDS),
        )
    _validate_target(db, payload.kind, payload.target_id, workspace_id)
    _validate_schedule(payload.schedule)
    check_schedule(db, workspace_id, payload.schedule)
    validate_spec(payload.kind, payload.spec)
    if payload.kind in ("drift_monitor", "deployment_retrain", "fairness_check"):
        # One per deployment: its spec carries the deployment's thresholds /
        # retrain policy, so a second row would silently be ignored.
        dup = db.scalar(
            select(ScheduledJob.id).where(
                ScheduledJob.kind == payload.kind,
                ScheduledJob.target_id == payload.target_id,
            )
        )
        if dup:
            raise ApiError(
                status.HTTP_409_CONFLICT,
                "deployment_already_has_a_kind_schedule_dup",
                f"deployment already has a {payload.kind} schedule ({dup}); update it instead",
                kind=payload.kind,
                dup=dup,
            )

    if payload.kind == "dataset_refresh":
        dup = db.scalar(
            select(ScheduledJob.id).where(
                ScheduledJob.kind == "dataset_refresh", ScheduledJob.target_id == payload.target_id
            )
        )
        if dup:
            raise ApiError(
                status.HTTP_409_CONFLICT,
                "data_source_already_has_a_refresh_schedule",
                "this data source already has a refresh schedule; update it instead",
                dup=dup,
            )

    row = ScheduledJob(
        workspace_id=workspace_id,
        kind=payload.kind,
        target_id=payload.target_id,
        schedule=payload.schedule,
        spec=payload.spec,
        enabled=payload.enabled,
        created_by=user.id,
    )
    db.add(row)
    db.commit()
    db.refresh(row)

    schedule_job(row)
    return _serialise(row)


@router.get("/schedules/{job_id}")
def get_schedule(
    job_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> ScheduleRead:
    row = db.get(ScheduledJob, job_id)
    if row is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "schedule_not_found", "schedule not found")
    _require_access(user, db, row.workspace_id)
    return _serialise(row)


@router.patch("/schedules/{job_id}")
def patch_schedule(
    job_id: str,
    payload: SchedulePatch,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> ScheduleRead:
    row = db.get(ScheduledJob, job_id)
    if row is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "schedule_not_found", "schedule not found")
    _require_admin(user, db, row.workspace_id)

    if payload.schedule is not None:
        _validate_schedule(payload.schedule)
        check_schedule(db, row.workspace_id, payload.schedule)
        row.schedule = payload.schedule
    if payload.spec is not None:
        validate_spec(row.kind, payload.spec)
        row.spec = payload.spec
    if payload.enabled is not None:
        row.enabled = payload.enabled

    db.commit()
    db.refresh(row)
    schedule_job(row)
    return _serialise(row)


@router.delete("/schedules/{job_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_schedule(
    job_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> None:
    row = db.get(ScheduledJob, job_id)
    if row is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "schedule_not_found", "schedule not found")
    _require_admin(user, db, row.workspace_id)
    unschedule_job(row.id)
    db.delete(row)
    db.commit()


@router.post("/schedules/{job_id}/run-now")
def run_schedule_now(
    job_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> ScheduleRead:
    """Fire the handler synchronously (skipping the trigger). Admin-only."""
    from pycaret_server.scheduler import JOB_HANDLERS

    row = db.get(ScheduledJob, job_id)
    if row is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "schedule_not_found", "schedule not found")
    _require_admin(user, db, row.workspace_id)
    handler = JOB_HANDLERS.get(row.kind)
    if handler is None:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "no_handler_registered_for_kind_kind",
            f"no handler registered for kind={row.kind!r}",
            kind=row.kind,
        )
    handler(job_id=job_id)
    db.refresh(row)
    return _serialise(row)
