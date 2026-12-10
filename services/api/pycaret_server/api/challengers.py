"""Challenger models on a deployment: shadow copies, A/B split, comparison, promotion.

Route surface (all under ``/api/v1``, ``{id}`` is the deployment id):

- ``GET    /deployments/{id}/challengers``               list + plan limits (member)
- ``POST   /deployments/{id}/challengers``               add a challenger (writer)
- ``PATCH  /deployments/{id}/challengers/{cid}``         change mode / share / label (writer)
- ``DELETE /deployments/{id}/challengers/{cid}``         remove (writer)
- ``GET    /deployments/{id}/challengers/comparison``    champion vs challengers (member)
- ``POST   /deployments/{id}/challengers/{cid}/promote`` make it the champion (admin, or an
  approval request for other writers)
- ``POST   /deployments/{id}/actuals``                   attach the true outcome to past predictions
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server import body_fields, challengers, model_approvals, validation
from pycaret_server.api.deployments import (
    _emit_deployment_event,
    _get_internal_deployment,
    _serialise_deployment,
)
from pycaret_server.api.governance import min_production_approvals
from pycaret_server.api.project_access import is_workspace_admin, require_workspace_writer
from pycaret_server.api.workspaces import _require_access
from pycaret_server.auth import CurrentUser
from pycaret_server.db import (
    ApprovalWorkflow,
    Deployment,
    DeploymentChallenger,
    Pipeline,
    PredictionLog,
    RegisteredModelVersion,
    Trial,
    get_db,
)
from pycaret_server.errors import ApiError
from pycaret_server.ratelimit import enforce_limit
from pycaret_server.serving import get_registry

router = APIRouter(tags=["challengers"])

PROMOTE_KIND = "deployment_challenger"
PROMOTE_CHALLENGER = "promote_challenger"
MAX_ACTUALS_PER_CALL = 1000


def _get_challenger(db: Session, d: Deployment, cid: str) -> DeploymentChallenger:
    c = db.get(DeploymentChallenger, cid)
    if c is None or c.deployment_id != d.id:
        raise ApiError(status.HTTP_404_NOT_FOUND, "challenger_not_found", "challenger not found")
    return c


def _percent(raw: Any) -> int:
    if isinstance(raw, bool) or not isinstance(raw, int | float) or raw != int(raw):
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "split_percent_must_be_a_whole_number_0_100",
            "split_percent must be a whole number from 1 to 100",
        )
    value = int(raw)
    if value < 1 or value > 100:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "split_percent_must_be_a_whole_number_0_100",
            "split_percent must be a whole number from 1 to 100",
        )
    return value


def _mode(raw: Any) -> str:
    if raw not in challengers.MODES:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "challenger_mode_must_be_shadow_split_or_paused",
            "mode must be one of shadow | split | paused",
        )
    return raw


def _limits_block(db: Session, d: Deployment) -> dict[str, Any]:
    max_ch, max_split = challengers.plan_caps(db, d.workspace_id)
    return {
        "max_challengers": max_ch,
        "max_split_percent": max_split,
        "challengers": challengers.active_count(db, d.id),
        "split_used": challengers.split_used(db, d.id),
    }


@router.get("/deployments/{deployment_id}/challengers", summary="List the challengers")
def list_challengers(
    deployment_id: str, user: CurrentUser, db: Annotated[Session, Depends(get_db)]
) -> dict:
    """Challengers of a deployment, the champion's model block and the usage limits."""
    d = _get_internal_deployment(db, deployment_id)
    _require_access(user, db, d.workspace_id)
    rows = db.scalars(
        select(DeploymentChallenger)
        .where(DeploymentChallenger.deployment_id == d.id)
        .order_by(DeploymentChallenger.created_at, DeploymentChallenger.id)
    ).all()
    return {
        "champion": challengers._champion_block(db, d),
        "items": [challengers.serialise_challenger(db, c) for c in rows],
        "limits": _limits_block(db, d),
    }


@router.post(
    "/deployments/{deployment_id}/challengers",
    status_code=status.HTTP_201_CREATED,
    summary="Add a challenger",
)
def add_challenger(
    deployment_id: str,
    payload: dict[str, Any],
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    """Add a model next to the deployment's champion.

    Body: ``{pipeline_id | registered_model_version_id, mode?, split_percent?, label?}``.
    ``mode`` is ``shadow`` (default: scored on a copy of every request, never
    returned) or ``split`` (answers ``split_percent`` percent of the requests).
    The model must take the same input columns as the champion (422
    ``challenger_schema_mismatch``). Plan limits: 402 ``challenger_limit_reached``,
    ``challenger_split_limit``.
    """
    d = _get_internal_deployment(db, deployment_id)
    require_workspace_writer(user, db, d.workspace_id)
    payload = payload or {}

    mode = _mode(payload.get("mode", "shadow"))
    percent = _percent(payload.get("split_percent")) if mode == "split" else 0
    pipe: Pipeline | None = None
    version_id = body_fields.text(payload, "registered_model_version_id", max_length=36)
    pipeline_id = body_fields.text(payload, "pipeline_id", max_length=36)
    if version_id:
        v = db.get(RegisteredModelVersion, version_id)
        if v is not None and not v.deployable:
            v = None  # files logged from code are never served
        trial = db.get(Trial, v.trial_id) if v is not None and v.trial_id else None
        if trial is not None and trial.fitted_pipeline_id:
            pipe = db.get(Pipeline, trial.fitted_pipeline_id)
    elif pipeline_id:
        pipe = db.get(Pipeline, pipeline_id)
    else:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "challenger_model_required",
            "send pipeline_id or registered_model_version_id",
        )
    if pipe is None or pipe.workspace_id != d.workspace_id:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "target_pipeline_not_in_this_workspace",
            "target pipeline not in this workspace",
        )
    if pipe.id == d.pipeline_id:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "challenger_is_the_champion",
            "this model already answers on this deployment",
        )
    if db.scalar(
        select(DeploymentChallenger.id).where(
            DeploymentChallenger.deployment_id == d.id,
            DeploymentChallenger.pipeline_id == pipe.id,
        )
    ):
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "challenger_already_added",
            "this model is already a challenger of this deployment",
        )

    champion = db.get(Pipeline, d.pipeline_id) if d.pipeline_id else None
    challengers.check_can_add(db, d)
    if mode == "split":
        model_approvals.require_approved_for_traffic(db, d, pipe.id)
        validation.require_validated(
            db,
            workspace_id=d.workspace_id,
            pipeline_id=pipe.id,
            actor=user,
            deployment=d,
            action="split",
            override=validation.override_from(payload),
            label=pipe.name,
        )
        challengers.check_split(db, d, percent)
    if champion is not None:
        challengers.check_same_schema(champion, pipe, d.endpoint_slug)

    trial = db.scalar(select(Trial).where(Trial.fitted_pipeline_id == pipe.id).limit(1))
    rmv = (
        db.scalar(select(RegisteredModelVersion).where(RegisteredModelVersion.trial_id == trial.id))
        if trial is not None
        else None
    )
    c = DeploymentChallenger(
        deployment_id=d.id,
        workspace_id=d.workspace_id,
        pipeline_id=pipe.id,
        registered_model_version_id=rmv.id if rmv is not None else None,
        trial_id=trial.id if trial is not None else None,
        run_id=pipe.origin_run_id,
        label=body_fields.text(payload, "label", max_length=80),
        mode=mode,
        split_percent=percent,
        created_by=user.id,
    )
    db.add(c)
    db.commit()
    db.refresh(c)
    return challengers.serialise_challenger(db, c)


@router.patch(
    "/deployments/{deployment_id}/challengers/{challenger_id}", summary="Change a challenger"
)
def update_challenger(
    deployment_id: str,
    challenger_id: str,
    payload: dict[str, Any],
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    """Change ``mode`` (``shadow`` | ``split`` | ``paused``), ``split_percent`` or ``label``."""
    d = _get_internal_deployment(db, deployment_id)
    require_workspace_writer(user, db, d.workspace_id)
    c = _get_challenger(db, d, challenger_id)
    payload = payload or {}
    mode = _mode(payload["mode"]) if "mode" in payload else c.mode
    if mode != "paused" and c.former_champion and c.mode == "paused":
        challengers.check_can_add(db, d)
    percent = c.split_percent
    if mode == "split":
        percent = _percent(payload["split_percent"]) if "split_percent" in payload else percent
        if not percent:
            raise ApiError(
                status.HTTP_400_BAD_REQUEST,
                "split_percent_must_be_a_whole_number_0_100",
                "split_percent must be a whole number from 1 to 100",
            )
        if not c.former_champion:
            model_approvals.require_approved_for_traffic(db, d, c.pipeline_id)
            validation.require_validated(
                db,
                workspace_id=d.workspace_id,
                pipeline_id=c.pipeline_id,
                actor=user,
                deployment=d,
                action="split",
                override=validation.override_from(payload),
            )
        challengers.check_split(db, d, percent, excluding=c.id)
    c.mode = mode
    c.split_percent = percent if mode == "split" else 0
    if "label" in payload:
        c.label = body_fields.text(payload, "label", max_length=80)
    db.commit()
    db.refresh(c)
    return challengers.serialise_challenger(db, c)


@router.delete(
    "/deployments/{deployment_id}/challengers/{challenger_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Remove a challenger",
)
def delete_challenger(
    deployment_id: str,
    challenger_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> None:
    d = _get_internal_deployment(db, deployment_id)
    require_workspace_writer(user, db, d.workspace_id)
    c = _get_challenger(db, d, challenger_id)
    get_registry().evict(challengers.challenger_key(d.endpoint_slug, c.id))
    db.delete(c)
    db.commit()


@router.get(
    "/deployments/{deployment_id}/challengers/comparison", summary="Compare champion and challengers"
)
def compare_challengers(
    deployment_id: str,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    days: Annotated[int, Query(ge=1, le=90)] = 30,
) -> dict:
    """Agreement with the champion, latency, error rate and, once actuals arrive
    (``POST /deployments/{id}/actuals``), the accuracy (classification) or mean
    absolute error (regression) of each model."""
    from pycaret_server.retraining import deployment_task

    d = _get_internal_deployment(db, deployment_id)
    _require_access(user, db, d.workspace_id)
    return challengers.comparison(db, d, days=days, task=deployment_task(db, d))


@router.post(
    "/deployments/{deployment_id}/challengers/{challenger_id}/promote",
    summary="Promote a challenger to champion",
)
def promote_challenger(
    deployment_id: str,
    challenger_id: str,
    payload: dict[str, Any],
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    """Make a challenger the deployment's champion.

    A workspace admin promotes directly. Any other writer opens an approval
    request (``ApprovalWorkflow``: target ``deployment_challenger``, action
    ``promote_challenger``) that an admin other than the requester signs and
    anyone with write access executes through ``/approvals/{id}/execute``;
    the answer then has ``promoted: false`` and the ``approval``. The model
    that was serving stays as a paused ``former_champion``: promoting it again is
    the rollback. Comment: optional ``comment``.
    """
    d = _get_internal_deployment(db, deployment_id)
    require_workspace_writer(user, db, d.workspace_id)
    c = _get_challenger(db, d, challenger_id)
    comment = body_fields.text(payload or {}, "comment", max_length=500)
    # Independent validation: a former champion coming back is a rollback (validated before).
    validation.require_validated(
        db,
        workspace_id=d.workspace_id,
        pipeline_id=c.pipeline_id,
        version_id=c.registered_model_version_id,
        actor=user,
        deployment=d,
        action="rollback" if c.former_champion else "promote_challenger",
        rollback=bool(c.former_champion),
        override=validation.override_from(payload),
        label=c.label,
    )

    if model_approvals.is_required(db, d.workspace_id):
        # The workspace wants a second pair of eyes on every champion change.
        row = model_approvals.open_request(
            db, d, model_approvals.PROMOTE_CHALLENGER, user, note=comment, challenger=c
        )
        return {
            "promoted": False,
            "approval": {
                "id": row.id,
                "status": row.state,
                "kind": row.kind,
                "model_approval": True,
            },
        }

    if is_workspace_admin(db, user, d.workspace_id):
        return promote_and_report(db, d, c, user)

    pending = db.scalar(
        select(ApprovalWorkflow).where(
            ApprovalWorkflow.target_kind == PROMOTE_KIND,
            ApprovalWorkflow.target_id == c.id,
            ApprovalWorkflow.action == PROMOTE_CHALLENGER,
            ApprovalWorkflow.status == "pending",
        )
    )
    if pending is not None:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "challenger_promotion_already_requested",
            "a promotion request for this challenger is already waiting for approval",
            approval_id=pending.id,
        )
    wf = ApprovalWorkflow(
        workspace_id=d.workspace_id,
        target_kind=PROMOTE_KIND,
        target_id=c.id,
        action=PROMOTE_CHALLENGER,
        status="pending",
        required_approvals=min_production_approvals(db, d.workspace_id),
        approvals=[],
        request_payload={
            "deployment_id": d.id,
            "endpoint_slug": d.endpoint_slug,
            "pipeline_id": c.pipeline_id,
            "comment": comment,
        },
        requested_by=user.id,
    )
    db.add(wf)
    db.commit()
    db.refresh(wf)
    return {
        "promoted": False,
        "approval": {
            "id": wf.id,
            "status": wf.status,
            "required_approvals": wf.required_approvals,
            "target_kind": wf.target_kind,
            "target_id": wf.target_id,
            "action": wf.action,
        },
    }


def promote_and_report(db: Session, d: Deployment, c: DeploymentChallenger, user) -> dict:
    """Promote and tell the webhooks how the two models compared."""
    from pycaret_server.retraining import deployment_task

    summary = None
    try:
        cmp = challengers.comparison(db, d, task=deployment_task(db, d))
        mine = next((i for i in cmp["challengers"] if i["id"] == c.id), None)
        if mine is not None:
            summary = {
                "metric": cmp["metric"],
                "challenger": mine["with_actuals"],
                "champion_same_requests": mine["champion_same_requests"],
                "agreement_rate": mine["agreement_rate"],
            }
    except Exception:  # noqa: BLE001 - the summary is decoration
        summary = None
    previous = d.pipeline_id
    challengers.promote_now(db, d, c, user.id)
    _emit_deployment_event(
        "deployment.challenger_promoted",
        d,
        user,
        extra={"previous_pipeline_id": previous, "comparison": summary},
    )
    return {
        "promoted": True,
        "deployment": _serialise_deployment(d, get_registry().latency_percentiles(d.endpoint_slug), db),
    }


@router.post("/deployments/{deployment_id}/actuals", summary="Attach actual outcomes")
def ingest_actuals(
    deployment_id: str,
    payload: dict[str, Any],
    request: Request,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    """Attach the true outcome to predictions already served.

    Body: ``{"records": [{"request_id": "...", "actual": <value>, "index": 0}]}``
    (``index`` is the row of that request, default 0; at most 1000 records per
    call). ``request_id`` is the one the predict response returned. The values
    feed the accuracy shown in the challenger comparison.
    """
    d = _get_internal_deployment(db, deployment_id)
    require_workspace_writer(user, db, d.workspace_id)
    enforce_limit(request, "deployment-actuals", user.id, 60, 60)
    records = (payload or {}).get("records")
    if not isinstance(records, list) or not records:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "actuals_records_required",
            "send a non-empty 'records' list of {request_id, actual, index?}",
        )
    if len(records) > MAX_ACTUALS_PER_CALL:
        raise ApiError(
            413,
            "too_many_actuals",
            f"at most {MAX_ACTUALS_PER_CALL} records per call",
            max=MAX_ACTUALS_PER_CALL,
        )
    wanted: dict[str, dict[int, Any]] = {}
    rejected = 0
    for rec in records:
        rid = rec.get("request_id") if isinstance(rec, dict) else None
        idx = rec.get("index", 0) if isinstance(rec, dict) else None
        ok = (
            isinstance(rid, str)
            and rid
            and rec.get("actual") is not None
            and isinstance(idx, int)
            and not isinstance(idx, bool)
            and 0 <= idx < 10_000
            and isinstance(rec["actual"], str | int | float | bool)
            and rec["actual"] == rec["actual"]
        )
        if not ok:
            rejected += 1
            continue
        wanted.setdefault(rid, {})[idx] = rec["actual"]
    updated = 0
    found: set[str] = set()
    if wanted:
        for row in db.scalars(
            select(PredictionLog).where(
                PredictionLog.deployment_id == d.id,
                PredictionLog.request_id.in_(list(wanted)),
            )
        ).all():
            meta = dict(row.meta or {})
            actuals = dict(meta.get("actuals") or {})
            actuals.update({str(i): v for i, v in wanted[row.request_id].items()})
            meta["actuals"] = actuals  # reassigned: JSON columns do not track mutation
            row.meta = meta
            found.add(row.request_id)
            updated += 1
    db.commit()
    return {"updated": updated, "not_found": sorted(set(wanted) - found), "rejected": rejected}
