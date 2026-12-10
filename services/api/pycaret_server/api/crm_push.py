"""Write a deployment's scored list to HubSpot, Shopify or WooCommerce, under the usual rules.

  POST /deployments/{deployment_id}/crm-push    preview (default) or real push (workspace writer)
  GET  /deployments/{deployment_id}/crm-pushes  history of real pushes (viewer)

Same order as batch files and scheduled lists: opt-out list first, then the deployment's
decision rule, then the stable control group, then the run is logged in the monitoring.
See ``pycaret_server.crm_push``.
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server import action_monitor, crm_push
from pycaret_server.api.project_access import require_workspace_writer
from pycaret_server.api.workspaces import _require_access
from pycaret_server.auth import CurrentUser
from pycaret_server.config import get_settings
from pycaret_server.db import CrmPushRun, get_db
from pycaret_server.errors import ApiError, from_exception
from pycaret_server.pred_schedules.errors import RunError
from pycaret_server.ratelimit import enforce_limit

router = APIRouter(tags=["deployments"])

DEFAULT_SCORE_FIELD = "mymlflow_score"
DEFAULT_DECISION_FIELD = "mymlflow_decision"


class CrmPushIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    connection_id: str = Field(description="A HubSpot, Shopify or WooCommerce connection.")
    data_source_id: str = Field(description="The people to score (one row each).")
    target: str = Field(max_length=32, description="contacts (HubSpot) or customers (Shopify, WooCommerce).")
    id_column: str = Field(
        min_length=1,
        max_length=128,
        description="Column with the id in the destination (HubSpot contact id or email, Shopify/WooCommerce customer number).",
    )
    id_property: str | None = Field(default=None, max_length=32, description='HubSpot only: "email" when the id column holds emails.')
    score_field: str = Field(default=DEFAULT_SCORE_FIELD, max_length=64)
    decision_field: str = Field(default=DEFAULT_DECISION_FIELD, max_length=64)
    reasons_field: str | None = Field(
        default=None,
        max_length=64,
        description="Optional field for the reasons of a 'no' decision (deployments with reason codes on); emptied for everyone else.",
    )
    control_pct: int = Field(
        default=0,
        ge=0,
        le=action_monitor.CONTROL_PCT_MAX,
        description="Percent of the people the rule says yes to that are held out (written as 'control', no score).",
    )
    dry_run: bool = Field(default=True, description="Count only: nothing is written and nothing is logged.")
    confirm_write: int | None = Field(
        default=None,
        description="Real push only: the `to_write` number shown by the preview. Protects against writing a list nobody looked at.",
    )


def _deployment(db: Session, deployment_id: str):
    from pycaret_server.api.deployments import _get_internal_deployment

    return _get_internal_deployment(db, deployment_id)


def _public_plan(plan: crm_push.Plan, spec: crm_push.PushSpec, suggested: int) -> dict[str, Any]:
    return {
        "counts": plan.counts,
        "sample": plan.sample,
        "warnings": plan.warnings,
        "fields": {"score": spec.score_field, "decision": spec.decision_field, "reasons": spec.reasons_field},
        "control_pct": spec.control_pct,
        "suggested_control_pct": suggested,
        "has_rule": plan.has_rule,
    }


@router.post("/deployments/{deployment_id}/crm-push", status_code=200, summary="Write a scored list to a CRM or store")
def crm_push_route(
    deployment_id: str,
    body: CrmPushIn,
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Score ``data_source_id`` and write each person's score and decision to the destination.

    People on the workspace opt-out list are never written. The deployment's decision rule gives
    ``yes`` / ``no``; the stable control group (``control_pct``) is written as ``control`` with no
    score, so nobody contacts them by mistake. ``dry_run`` (the default) returns the counts and
    ten sample rows; a real push needs ``confirm_write`` equal to the preview's ``to_write``.
    A real push answers at once with a ``run_id`` and runs as a background job, in batches with
    retries; follow it with ``GET /deployments/{id}/crm-pushes``. It is logged as a run and its ids
    join the monitoring (real outcomes by id). Anyone on the opt-out list who was written before
    gets both fields emptied (``cleared``).
    """
    from pycaret_server.api.connections import (
        PUSH_FIELD_PREFIX,
        _get_connection,
        _require_sql_role,
    )
    from pycaret_server.api.prediction_schedules import _check_data_source
    from pycaret_server.datasources import get_driver
    from pycaret_server.datasources.sql_guard import InvalidNameError
    from pycaret_server.datasources.store_common import check_field

    d = _deployment(db, deployment_id)
    require_workspace_writer(user, db, d.workspace_id)
    _require_sql_role(user, db, d.workspace_id)
    s = get_settings()
    c = _get_connection(db, d.workspace_id, body.connection_id)
    driver = get_driver(c.kind)
    targets = tuple(getattr(driver, "push_tables", ()))
    if body.target not in targets:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "connector_push_unsupported",
            f"{c.kind} cannot write {body.target!r} back; allowed: {list(targets)}",
            kind=c.kind,
            target=body.target,
        )
    names: dict[str, str] = {}
    wanted = [("score", body.score_field), ("decision", body.decision_field)]
    if body.reasons_field:
        wanted.append(("reasons", body.reasons_field))
    for key, raw in wanted:
        try:
            names[key] = check_field(raw)
        except InvalidNameError as exc:
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                "connector_push_invalid_field",
                "the field name must start with a letter and use only letters, digits and _",
            ) from exc
        if not names[key].startswith(PUSH_FIELD_PREFIX):
            raise ApiError(
                status.HTTP_400_BAD_REQUEST,
                "connector_push_field_not_allowed",
                f"the field name must start with {PUSH_FIELD_PREFIX!r} so core properties stay untouched",
                prefix=PUSH_FIELD_PREFIX,
            )
    if len(set(names.values())) != len(names):
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "connector_push_invalid_field",
            "the score, the decision and the reasons need different fields",
        )
    if body.id_property not in (None, "", "email"):
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "connector_push_invalid_field",
            'the id property can only be "email"',
        )
    ds = _check_data_source(db, user, d.workspace_id, body.data_source_id)
    spec = crm_push.PushSpec(
        id_column=body.id_column,
        target=body.target,
        id_property=body.id_property or None,
        score_field=names["score"],
        decision_field=names["decision"],
        control_pct=int(body.control_pct),
        reasons_field=names.get("reasons"),
    )
    enforce_limit(
        request,
        "crm-push:preview" if body.dry_run else "connector-push:user",
        str(user.id),
        s.rate_limit_connector_push_user if not body.dry_run else 60,
        s.rate_limit_connector_push_window_seconds if not body.dry_run else 3600,
    )
    try:
        plan = crm_push.build_plan(db, d, ds, user.id, spec, dry=True)
    except RunError as exc:
        db.rollback()
        raise from_exception(status.HTTP_422_UNPROCESSABLE_ENTITY, exc) from exc
    db.rollback()  # the checks change nothing
    suggested = action_monitor.default_control_pct(db, d)
    out = _public_plan(plan, spec, suggested)
    from pycaret_server.pred_schedules import limits as pred_limits

    cap = min(s.crm_push_max_people, pred_limits.rows_limit(db, d.workspace_id))
    out["max_people"] = cap
    if body.dry_run:
        return {"dry_run": True, "run_id": None, **out}
    if plan.to_write > cap:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "crm_push_too_many_rows",
            f"at most {cap} people per push; narrow the list",
            max=cap,
            rows=plan.to_write,
        )
    if plan.to_write == 0 and plan.counts["opted_out"] == 0:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "crm_push_nothing_to_write",
            "after the skipped rows there is nobody to write",
        )
    if body.confirm_write is None:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "crm_push_confirm_required",
            "run a preview first and send its to_write number as confirm_write",
            to_write=plan.to_write,
        )
    if body.confirm_write != plan.to_write:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "crm_push_counts_changed",
            "the list changed since the preview; check the new counts and confirm again",
            to_write=plan.to_write,
            confirmed=body.confirm_write,
        )
    run = CrmPushRun(
        workspace_id=d.workspace_id,
        deployment_id=d.id,
        connection_id=c.id,
        data_source_id=ds.id,
        kind=c.kind,
        target=spec.target,
        id_column=spec.id_column,
        fields={
            "score": spec.score_field,
            "decision": spec.decision_field,
            "reasons": spec.reasons_field,
            "id_property": spec.id_property,
            "confirmed": body.confirm_write,
        },
        control_pct=spec.control_pct,
        status="queued",
        counts=plan.counts,
        created_by=user.id,
    )
    db.add(run)
    db.commit()
    crm_push.queue(db, run)
    return {"dry_run": False, "run_id": run.id, "status": "queued", **out}


@router.post(
    "/deployments/{deployment_id}/crm-pushes/{run_id}/cancel",
    summary="Cancel a push that is waiting or running",
)
def cancel_crm_push(
    deployment_id: str,
    run_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    """Stop a push: at once while it waits, after the current batch of 100 people while it runs.

    What was already written stays written (and is in the history); nobody is emptied.
    """
    d = _deployment(db, deployment_id)
    require_workspace_writer(user, db, d.workspace_id)
    run = db.get(CrmPushRun, run_id)
    if run is None or run.deployment_id != d.id:
        raise ApiError(status.HTTP_404_NOT_FOUND, "crm_push_not_found", "push not found")
    new = crm_push.request_cancel(db, run)
    if new is None:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "crm_push_not_cancellable",
            "this push is already over, so there is nothing to cancel",
        )
    return {"id": run.id, "status": new}


@router.get("/deployments/{deployment_id}/crm-pushes", summary="Writes to CRMs and stores, newest first")
def list_crm_pushes(
    deployment_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, Any]:
    d = _deployment(db, deployment_id)
    _require_access(user, db, d.workspace_id)
    rows = db.scalars(
        select(CrmPushRun)
        .where(CrmPushRun.deployment_id == d.id)
        .order_by(CrmPushRun.created_at.desc())
        .limit(20)
    ).all()
    return {
        "runs": [
            {
                "id": r.id,
                "kind": r.kind,
                "target": r.target,
                "connection_id": r.connection_id,
                "status": r.status,
                "fields": r.fields,
                "control_pct": r.control_pct,
                "counts": r.counts,
                "errors": r.errors,
                "error_code": r.error_code,
                "monitoring": r.monitoring,
                "created_at": r.created_at.isoformat() if r.created_at else None,
                "finished_at": r.finished_at.isoformat() if r.finished_at else None,
            }
            for r in rows
        ]
    }
