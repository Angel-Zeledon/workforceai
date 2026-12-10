"""Fairness at the decision: approval and error rates per group at the deployment's cut-off.

  GET  /runs/{run}/trials/{trial}/fairness/decision   stored result + the cut-off now in force
  POST /runs/{run}/trials/{trial}/fairness/decision   compute on the labelled holdout and store
  GET  /runs/{run}/trials/{trial}/fairness/summary    stable summary (schema mymlflow.fairness.summary)
  GET  /deployments/{id}/fairness-monitor             scheduled check settings + last state
  PUT  /deployments/{id}/fairness-monitor             create / update the scheduled check (admin)
  POST /deployments/{id}/fairness-check               check recent decisions now (admin)
  GET  /deployments/{id}/fairness-checks              history of checks

Protected columns may come from a separate "test-only" uploaded data source joined
by id after scoring; they never reach the model. Nothing here changes a model, a
cut-off or a decision: mitigations are advice.
"""

from __future__ import annotations

from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from pycaret_server.api.fairness import _context
from pycaret_server.api.schedules import _validate_schedule
from pycaret_server.api.workspaces import _require_access, _require_admin
from pycaret_server.auth import CurrentUser
from pycaret_server.billing.account_limits import check_schedule
from pycaret_server.config import get_settings
from pycaret_server.db import Deployment, FairnessCheck, ScheduledJob, get_db
from pycaret_server.errors import ApiError
from pycaret_server.fairness import analysis as A
from pycaret_server.fairness import decision_level as D
from pycaret_server.fairness import lending as L
from pycaret_server.fairness import monitor as MON
from pycaret_server.fairness.cutoff import resolve_cutoff
from pycaret_server.fairness.summary import build_summary
from pycaret_server.ratelimit import enforce_limit
from pycaret_server.scheduler import schedule_job

router = APIRouter(tags=["fairness"])


class TestOnlySource(BaseModel):
    data_source_id: str = Field(max_length=64, description="An uploaded data source of this workspace.")
    id_column: str = Field(min_length=1, max_length=200, description="Column of that source that names each person.")
    join_column: str | None = Field(
        None,
        max_length=200,
        description="Column of the scored data that holds the same id (default: the same name).",
    )
    columns: list[str] = Field(
        min_length=1, max_length=5, description="Protected columns to take from it (never used to train)."
    )


class CustomRule(BaseModel):
    column: str = Field(max_length=200)
    op: Literal["eq", "ne", "lt", "le", "gt", "ge", "in"]
    value: Any = None


class CustomGroup(BaseModel):
    label: str = Field(min_length=1, max_length=80)
    all: list[CustomRule] = Field(min_length=1, max_length=6, description="Every rule must hold.")


class CustomAttribute(BaseModel):
    name: str = Field(min_length=1, max_length=80, description="Name of this user-defined grouping.")
    groups: list[CustomGroup] = Field(
        min_length=1, max_length=D.MAX_CUSTOM_GROUPS, description="First matching group wins; the rest is (other)."
    )


class AttributeColumn(BaseModel):
    column: str = Field(min_length=1, max_length=200)
    bins: list[float] | None = Field(None, max_length=11, description="Cut points for a numeric column.")


class DecisionRequest(BaseModel):
    columns: list[AttributeColumn] = Field(default_factory=list, max_length=A.MAX_ATTRIBUTES)
    custom_groups: list[CustomAttribute] = Field(default_factory=list, max_length=A.MAX_ATTRIBUTES)
    test_only: TestOnlySource | None = None
    favourable: Literal["yes", "no"] = Field(
        "yes", description="Which answer is the good outcome for the person (yes = approved)."
    )
    threshold: float | None = Field(None, ge=0, le=1, description="Cut-off; omit to use the deployment's rule.")
    use_deployment_rule: bool = True
    positive_class: str | None = Field(None, max_length=200)
    reference_group: str | None = Field(None, max_length=200)
    min_group_rows: int = Field(D.MIN_GROUP_ROWS, ge=10, le=1000)


def _dump(model: Any) -> Any:
    return model.model_dump(mode="json") if hasattr(model, "model_dump") else model


@router.get(
    "/runs/{run_id}/trials/{trial_id}/fairness/decision",
    summary="Stored fairness-at-the-decision result and the cut-off in force",
)
def get_fairness_decision(
    run_id: str,
    trial_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    from pycaret_server.api.runs import _trial_access

    run, trial = _trial_access(run_id, trial_id, user, db, "viewer")
    df, target, task, _snap, _inputs = _context(run, trial, db)
    classes = sorted({str(c) for c in df[target].dropna().unique()}) if task == "classification" else []
    if task != "classification" or len(classes) != 2:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "fairness_needs_yes_no_model",
            "the decision-level analysis is for yes/no models",
        )
    cut = resolve_cutoff(db, trial)
    return {
        "task": task,
        "target": target,
        "classes": classes,
        "default_positive_class": cut.get("positive_class") or A.default_positive(classes, df[target]),
        "candidates": A.candidates(df, target),
        "analysis": dict(trial.fairness_decision) if trial.fairness_decision else None,
        "cutoff": {"source": cut["source"], "threshold": cut["threshold"]},
        "four_fifths_limit": D.FOUR_FIFTHS,
        "gap_limit": D.GAP_LIMIT,
        "min_group_rows": D.MIN_GROUP_ROWS,
        "max_attributes": A.MAX_ATTRIBUTES,
    }


@router.post(
    "/runs/{run_id}/trials/{trial_id}/fairness/decision",
    summary="Fairness at the decision on the labelled holdout",
)
def run_fairness_decision(
    run_id: str,
    trial_id: str,
    payload: DecisionRequest,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Approval rate, adverse impact ratio (four-fifths rule) and error-rate parity per group.

    Computed at the deployment's cut-off (or the saved decision threshold, or the
    value you send). A group is flagged only when its confidence interval excludes
    parity. Stored on the model; replaces the previous result.
    """
    import joblib

    from pycaret_server.api.runs import _trial_access, _trial_stored_path, _uri_to_local_path

    settings = get_settings()
    enforce_limit(
        request,
        "fairness",
        str(getattr(user, "id", "anon")),
        settings.rate_limit_fairness,
        settings.rate_limit_fairness_window_seconds,
    )
    run, trial = _trial_access(run_id, trial_id, user, db, "editor")
    stored = _trial_stored_path(trial)
    if not stored:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "trial_has_no_stored_pipeline_artifact",
            "trial has no stored pipeline artifact",
        )
    df, target, task, snap, inputs = _context(run, trial, db)
    classes = sorted({str(c) for c in df[target].dropna().unique()}) if task == "classification" else []
    if task != "classification" or len(classes) != 2:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "fairness_needs_yes_no_model",
            "the decision-level analysis is for yes/no models",
        )
    test_cols: set[str] = set()
    ext = None
    test_spec = None
    if payload.test_only is not None:
        test_spec = _dump(payload.test_only)
        ext = L.load_test_only(db, test_spec, trial.workspace_id)
        test_cols = set(test_spec["columns"])
    allowed = {str(c) for c in df.columns} | test_cols
    for c in payload.columns:
        if c.column == target:
            raise ApiError(
                status.HTTP_400_BAD_REQUEST,
                "fairness_column_cannot_be_the_target",
                "the protected attribute cannot be the target column",
            )
        if c.column not in allowed:
            raise ApiError(
                status.HTTP_400_BAD_REQUEST,
                "unknown_column_column",
                f"unknown column {c.column!r}",
                column=c.column,
            )
    custom = [_dump(c) for c in payload.custom_groups]
    bad = D.validate_custom_groups(custom, allowed)
    if bad:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "fairness_custom_group_invalid",
            f"custom group definition is not valid: {bad}",
            reason=bad,
        )
    if not payload.columns and not custom:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "fairness_monitor_needs_columns",
            "choose at least one protected column or group",
        )
    cutoff = resolve_cutoff(
        db, trial, explicit=payload.threshold, use_deployment_rule=payload.use_deployment_rule
    )
    positive = payload.positive_class or cutoff.get("positive_class") or A.default_positive(classes, df[target])
    if positive not in classes:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "fairness_unknown_class",
            f"{positive!r} is not a class of this model",
            positive_class=str(positive),
        )
    try:
        pipe = joblib.load(_uri_to_local_path(stored))
    except Exception as exc:  # noqa: BLE001
        raise ApiError(
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            "could_not_reload_pipeline_exc",
            f"could not reload pipeline: {exc}",
            exc=exc,
        ) from exc
    names = getattr(pipe, "feature_names_in_", None)
    if names is not None:
        from pycaret_server.model_report.facts_other import dropped_columns

        inputs = {str(c) for c in names} - dropped_columns(snap)
    specs = L.attribute_specs([_dump(c) for c in payload.columns], custom, test_cols)
    try:
        result = L.holdout_decision(
            pipe,
            df,
            target,
            snap,
            specs,
            positive_class=str(positive),
            cutoff=cutoff,
            favourable=payload.favourable,
            inputs=inputs,
            ext=ext,
            test_spec=test_spec,
            min_rows=payload.min_group_rows,
            reference_group=payload.reference_group,
        )
    except ApiError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "pipeline_predict_failed_exc",
            f"pipeline.predict failed: {exc}",
            exc=exc,
        ) from exc
    result["request"] = {
        "columns": [_dump(c) for c in payload.columns],
        "custom_groups": custom,
        "test_only": test_spec,
        "reference_group": payload.reference_group,
    }
    trial.fairness_decision = result
    db.commit()
    return result


class GroupsPreviewRequest(BaseModel):
    custom_groups: list[CustomAttribute] = Field(min_length=1, max_length=A.MAX_ATTRIBUTES)
    test_only: TestOnlySource | None = None
    min_group_rows: int = Field(D.MIN_GROUP_ROWS, ge=10, le=1000)


@router.post(
    "/runs/{run_id}/trials/{trial_id}/fairness/groups-preview",
    summary="Preview the size of user-defined fairness groups",
)
def preview_fairness_groups(
    run_id: str,
    trial_id: str,
    payload: GroupsPreviewRequest,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Counts the test rows that fall in each rule-defined group. Nothing is stored."""
    from pycaret_server.api.runs import _trial_access

    run, trial = _trial_access(run_id, trial_id, user, db, "viewer")
    df, target, _task, snap, _inputs = _context(run, trial, db)
    test_spec = _dump(payload.test_only) if payload.test_only is not None else None
    ext = L.load_test_only(db, test_spec, trial.workspace_id) if test_spec else None
    allowed = {str(c) for c in df.columns} | (set(test_spec["columns"]) if test_spec else set())
    custom = [_dump(c) for c in payload.custom_groups]
    bad = D.validate_custom_groups(custom, allowed)
    if bad:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "fairness_custom_group_invalid",
            f"custom group definition is not valid: {bad}",
            reason=bad,
        )
    return {
        "min_group_rows": payload.min_group_rows,
        "attributes": L.preview_custom_groups(
            df, target, snap, custom, ext=ext, test_spec=test_spec, min_rows=payload.min_group_rows
        ),
    }


@router.get(
    "/runs/{run_id}/trials/{trial_id}/fairness/summary",
    summary="Stable fairness summary of a model version",
)
def get_fairness_summary(
    run_id: str,
    trial_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Schema `mymlflow.fairness.summary` v1: what is stored, never recomputed.

    Read by the validation report and the evidence pack. Screening evidence, not a
    legal determination.
    """
    from pycaret_server.api.runs import _trial_access

    _run, trial = _trial_access(run_id, trial_id, user, db, "viewer")
    return build_summary(db, trial)


# --------------------------------------------------------------- monitoring


class MonitorUpdate(BaseModel):
    enabled: bool = True
    interval_seconds: int | None = Field(default=None, ge=3600)
    cron: str | None = None
    columns: list[AttributeColumn] = Field(default_factory=list, max_length=A.MAX_ATTRIBUTES)
    custom_groups: list[CustomAttribute] = Field(default_factory=list, max_length=A.MAX_ATTRIBUTES)
    test_only: TestOnlySource
    favourable: Literal["yes", "no"] = "yes"
    window_days: int = Field(MON.DEFAULT_WINDOW_DAYS, ge=1, le=365)
    min_rows: int = Field(MON.DEFAULT_MIN_ROWS, ge=20, le=MON.MAX_ROWS)
    min_group_rows: int = Field(D.MIN_GROUP_ROWS, ge=10, le=1000)
    reference_group: str | None = Field(None, max_length=200)


def _deployment(db: Session, deployment_id: str) -> Deployment:
    dep = db.get(Deployment, deployment_id)
    if dep is None or dep.status == "external":
        raise ApiError(status.HTTP_404_NOT_FOUND, "deployment_not_found", "deployment not found")
    return dep


def _iso(dt: Any) -> str | None:
    return dt.isoformat() if dt else None


def _monitor_payload(db: Session, dep: Deployment, sched: ScheduledJob | None) -> dict[str, Any]:
    schedule = dict(sched.schedule or {}) if sched else {}
    latest = db.scalars(
        select(FairnessCheck)
        .where(FairnessCheck.deployment_id == dep.id)
        .order_by(FairnessCheck.created_at.desc())
        .limit(1)
    ).first()
    return {
        "deployment_id": dep.id,
        "schedule_id": sched.id if sched else None,
        "enabled": bool(sched.enabled) if sched else False,
        "interval_seconds": schedule.get("interval_seconds"),
        "cron": schedule.get("cron"),
        "settings": MON.config(sched.spec if sched else None),
        "has_decision_rule": bool(dep.decision_rule),
        "last_run_at": _iso(sched.last_run_at) if sched else None,
        "last_status": sched.last_status if sched else None,
        "last_error": sched.last_error if sched else None,
        "latest_check": MON.serialise(latest) if latest else None,
    }


@router.get("/deployments/{deployment_id}/fairness-monitor", summary="Scheduled fairness check settings")
def get_fairness_monitor(
    deployment_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> dict[str, Any]:
    dep = _deployment(db, deployment_id)
    _require_access(user, db, dep.workspace_id)
    return _monitor_payload(db, dep, MON.schedule_for(db, dep.id))


@router.put("/deployments/{deployment_id}/fairness-monitor", summary="Set up the scheduled fairness check")
def put_fairness_monitor(
    deployment_id: str,
    payload: MonitorUpdate,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Create or update the deployment's `fairness_check` schedule (admin).

    Each run scores the recent decisions per group and raises the `fairness.flag`
    webhook when a flag appears that the previous check did not have.
    """
    dep = _deployment(db, deployment_id)
    _require_admin(user, db, dep.workspace_id)
    if not payload.columns and not payload.custom_groups:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "fairness_monitor_needs_columns",
            "choose at least one protected column or group",
        )
    test_spec = _dump(payload.test_only)
    L.load_test_only(db, test_spec, dep.workspace_id)  # fail early, with a coded error
    custom = [_dump(c) for c in payload.custom_groups]
    bad = D.validate_custom_groups(custom, set(test_spec["columns"]))
    if bad:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "fairness_custom_group_invalid",
            f"custom group definition is not valid: {bad}",
            reason=bad,
        )
    schedule: dict[str, Any] = (
        {"cron": payload.cron}
        if payload.cron
        else {"interval_seconds": payload.interval_seconds or MON.DEFAULT_INTERVAL_SECONDS}
    )
    _validate_schedule(schedule)
    check_schedule(db, dep.workspace_id, schedule)
    spec = {
        "columns": [_dump(c) for c in payload.columns],
        "custom_groups": custom,
        "test_only": test_spec,
        "favourable": payload.favourable,
        "window_days": payload.window_days,
        "min_rows": payload.min_rows,
        "min_group_rows": payload.min_group_rows,
        "reference_group": payload.reference_group,
    }
    sched = MON.schedule_for(db, dep.id)
    if sched is None:
        sched = ScheduledJob(
            workspace_id=dep.workspace_id, kind=MON.KIND, target_id=dep.id, created_by=user.id
        )
        db.add(sched)
    sched.schedule = schedule
    sched.spec = spec
    sched.enabled = payload.enabled
    db.commit()
    db.refresh(sched)
    schedule_job(sched)
    return _monitor_payload(db, dep, sched)


@router.post("/deployments/{deployment_id}/fairness-check", summary="Check the fairness of recent decisions now")
def check_fairness_now(
    deployment_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> dict[str, Any]:
    """Run the configured check once (admin). Needs the monitor to be set up first."""
    dep = _deployment(db, deployment_id)
    _require_admin(user, db, dep.workspace_id)
    sched = MON.schedule_for(db, dep.id)
    if sched is None:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "fairness_monitor_needs_columns",
            "choose at least one protected column or group",
        )
    result = MON.run_check(db, dep.id, sched.spec, source="manual")
    if result.check is None:
        if result.reason_code == "fairness_custom_group_invalid":
            raise ApiError(
                status.HTTP_400_BAD_REQUEST,
                "fairness_custom_group_invalid",
                f"custom group definition is not valid: {result.reason}",
                reason=result.reason or "",
            )
        if result.reason_code == "fairness_monitor_needs_columns":
            raise ApiError(
                status.HTTP_400_BAD_REQUEST,
                "fairness_monitor_needs_columns",
                "choose at least one protected column or group",
            )
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "fairness_no_decision_data",
            result.reason or "not enough recent decisions to check",
        )
    return MON.serialise(result.check, full=True)


@router.get("/deployments/{deployment_id}/fairness-checks", summary="History of fairness checks")
def list_fairness_checks(
    deployment_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    limit: Annotated[int, Query(ge=1, le=200)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> dict[str, Any]:
    dep = _deployment(db, deployment_id)
    _require_access(user, db, dep.workspace_id)
    where = FairnessCheck.deployment_id == dep.id
    total = db.scalar(select(func.count()).select_from(FairnessCheck).where(where)) or 0
    rows = db.scalars(
        select(FairnessCheck).where(where).order_by(FairnessCheck.created_at.desc()).limit(limit).offset(offset)
    ).all()
    return {"items": [MON.serialise(r) for r in rows], "total": total}
