"""Fleet operations for ML engineers.

GET    /workspaces/{ws}/fleet                          any member: every endpoint (sort, filter, page)
POST   /workspaces/{ws}/fleet/actions                  member: plan (dry_run) or request a batch action
GET    /workspaces/{ws}/fleet/actions                  any member: batches, newest first
GET    /fleet/actions/{id}                             any member
POST   /fleet/actions/{id}/approve | reject            approver (not the requester when another exists)
POST   /fleet/actions/{id}/cancel                      requester or approver
GET    /serving-runtimes/{id}/autoscale                any member: policy and last decision
PUT    /serving-runtimes/{id}/autoscale                admin: switch the platform autoscaler on / off
POST   /serving-runtimes/{id}/autoscale/reconcile      admin: one controller step now
GET    /workspaces/{ws}/fleet/pods                     admin: pods of a runtime / pool node / notebook server
GET    /workspaces/{ws}/fleet/pods/{pod}/logs          admin: the last lines of a pod's log (secrets masked)
GET    /workspaces/{ws}/runbooks                       any member; POST member; PATCH / DELETE /runbooks/{id}
GET    /deployments/{id}/breach-workflows              any member: pipelines wired to its alerts / SLO
GET    /deployments/{id}/embedding-drift               any member: text and embedding drift series
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server.api.deployments import _get_internal_deployment
from pycaret_server.api.project_access import require_workspace_writer
from pycaret_server.api.workspaces import _require_access, _require_admin
from pycaret_server.auth import CurrentUser
from pycaret_server.compute.service import client_for
from pycaret_server.config import get_settings
from pycaret_server.db import get_db
from pycaret_server.errors import ApiError
from pycaret_server.ops_fleet import actions as A
from pycaret_server.ops_fleet import autoscale as AS
from pycaret_server.ops_fleet import embeddrift, fleet, limits, podlogs, runbooks
from pycaret_server.ops_fleet.models import FleetAction, FleetRunbook
from pycaret_server.serving_ops.models import ServingRuntime

router = APIRouter(tags=["fleet-ops"])
DbDep = Annotated[Session, Depends(get_db)]


# ------------------------------------------------------------------ fleet table


@router.get(
    "/workspaces/{workspace_id}/fleet", summary="Every endpoint of the workspace on one screen"
)
def get_fleet(
    workspace_id: str,
    user: CurrentUser,
    db: DbDep,
    q: Annotated[str | None, Query(max_length=120)] = None,
    health: Annotated[
        str | None, Query(description="comma list: critical,degraded,healthy,idle,paused")
    ] = None,
    mode: Annotated[str | None, Query(pattern="^(in_process|dedicated)$")] = None,
    owner_id: str | None = None,
    alerting: bool = False,
    sort: Annotated[str, Query(max_length=24)] = "health",
    order: Annotated[str, Query(pattern="^(asc|desc)$")] = "asc",
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> dict:
    _require_access(user, db, workspace_id)
    from pycaret_server.api.costs import _fresh

    _fresh(db, workspace_id)
    rows = fleet.rows(db, workspace_id)
    out = fleet.query(
        rows,
        q=q,
        health={h for h in (health or "").split(",") if h} or None,
        mode=mode,
        owner_id=owner_id,
        only_alerting=alerting,
        sort=sort,
        order=order,
        limit=limit,
        offset=offset,
    )
    out["operator"] = {"autoscaler": AS.enabled()}
    out["limits"] = {
        "fleet_actions_per_day": limits.cap(db, workspace_id, "max_fleet_actions_per_day"),
        "fleet_actions_today": limits.actions_today(db, workspace_id),
        "action_targets": limits.cap(db, workspace_id, "max_fleet_action_targets"),
    }
    return out


# ------------------------------------------------------------------ batch actions


class ActionBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: str = Field(max_length=12)
    targets: list[dict[str, Any] | str] = Field(min_length=1, max_length=A.MAX_TARGETS)
    params: dict[str, Any] = Field(default_factory=dict)
    reason: str | None = Field(default=None, max_length=500)
    dry_run: bool = False


class DecisionBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: str | None = Field(default=None, max_length=500)


def _action(db: Session, action_id: str) -> FleetAction:
    row = db.get(FleetAction, action_id)
    if row is None:
        raise ApiError(
            status.HTTP_404_NOT_FOUND, "fleet_action_not_found", "batch action not found"
        )
    return row


@router.post(
    "/workspaces/{workspace_id}/fleet/actions",
    summary="Plan or request a batch action",
    status_code=status.HTTP_200_OK,
)
def request_action(workspace_id: str, body: ActionBody, user: CurrentUser, db: DbDep) -> dict:
    require_workspace_writer(user, db, workspace_id)
    out = A.create(
        db,
        user,
        workspace_id,
        body.action,
        body.targets,
        body.params,
        body.reason,
        dry_run=body.dry_run,
    )
    return out


@router.get("/workspaces/{workspace_id}/fleet/actions", summary="List the batch actions")
def list_actions(
    workspace_id: str,
    user: CurrentUser,
    db: DbDep,
    state: str | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> dict:
    _require_access(user, db, workspace_id)
    q = select(FleetAction).where(FleetAction.workspace_id == workspace_id)
    if state:
        q = q.where(FleetAction.state == state)
    rows = db.scalars(q.order_by(FleetAction.created_at.desc()).limit(limit)).all()
    return {"items": [A.serialise(db, r, user=user) for r in rows]}


@router.get("/fleet/actions/{action_id}", summary="Get a batch action")
def get_action(action_id: str, user: CurrentUser, db: DbDep) -> dict:
    row = _action(db, action_id)
    _require_access(user, db, row.workspace_id)
    return A.serialise(db, row, user=user)


@router.post("/fleet/actions/{action_id}/approve", summary="Approve and run a batch action")
def approve_action(action_id: str, body: DecisionBody, user: CurrentUser, db: DbDep) -> dict:
    row = _action(db, action_id)
    _require_access(user, db, row.workspace_id)
    return A.decide(db, user, row, True, body.reason)


@router.post("/fleet/actions/{action_id}/reject", summary="Reject a batch action")
def reject_action(action_id: str, body: DecisionBody, user: CurrentUser, db: DbDep) -> dict:
    row = _action(db, action_id)
    _require_access(user, db, row.workspace_id)
    return A.decide(db, user, row, False, body.reason)


@router.post(
    "/fleet/actions/{action_id}/cancel", summary="Cancel a batch action that waits for approval"
)
def cancel_action(action_id: str, user: CurrentUser, db: DbDep) -> dict:
    row = _action(db, action_id)
    _require_access(user, db, row.workspace_id)
    return A.cancel(db, user, row)


# ------------------------------------------------------------------ autoscale


class AutoscaleBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: bool | None = None
    idle_seconds: int | None = Field(default=None, ge=30, le=86_400)
    scale_up_cooldown_seconds: int | None = Field(default=None, ge=10, le=3600)
    scale_down_cooldown_seconds: int | None = Field(default=None, ge=10, le=7200)
    max_step: int | None = Field(default=None, ge=1, le=10)


def _runtime(db: Session, runtime_id: str) -> ServingRuntime:
    rt = db.get(ServingRuntime, runtime_id)
    if rt is None:
        raise ApiError(
            status.HTTP_404_NOT_FOUND, "serving_runtime_not_found", "serving runtime not found"
        )
    return rt


@router.get(
    "/serving-runtimes/{runtime_id}/autoscale",
    tags=["serving"],
    summary="Get the autoscaler policy of a runtime",
)
def get_autoscale(runtime_id: str, user: CurrentUser, db: DbDep) -> dict:
    rt = _runtime(db, runtime_id)
    _require_access(user, db, rt.workspace_id)
    return AS.policy_json(rt, AS.policy_row(db, rt, create=False))


@router.put(
    "/serving-runtimes/{runtime_id}/autoscale",
    tags=["serving"],
    summary="Change the autoscaler policy of a runtime",
)
def put_autoscale(runtime_id: str, body: AutoscaleBody, user: CurrentUser, db: DbDep) -> dict:
    rt = _runtime(db, runtime_id)
    _require_admin(user, db, rt.workspace_id)
    pol = AS.policy_row(db, rt)
    was = pol.enabled
    if body.enabled:
        if not rt.compute_pool_id:
            raise ApiError(
                status.HTTP_409_CONFLICT,
                "fleet_autoscale_needs_pool",
                "the platform autoscaler drives runtimes that run on a compute pool; deploy this runtime on one first",
            )
        limits.check_policy_quota(db, rt.workspace_id, rt.id)
    for k in (
        "enabled",
        "idle_seconds",
        "scale_up_cooldown_seconds",
        "scale_down_cooldown_seconds",
        "max_step",
    ):
        v = getattr(body, k)
        if v is not None:
            setattr(pol, k, v)
    out_warning = None
    db.commit()
    if pol.enabled != was and rt.compute_pool_id and AS.enabled():
        # Re-apply so the HPA / KEDA object goes away (or comes back) with the switch.
        from pycaret_server.compute import workloads

        try:
            workloads.deploy_runtime(db, rt)
        except ApiError as exc:
            db.rollback()
            out_warning = exc.code
        except Exception:  # noqa: BLE001 - the policy is saved; the next deploy applies it
            db.rollback()
            out_warning = "fleet_cluster_unreachable"
    db.refresh(pol)
    out = AS.policy_json(rt, pol)
    out["warning"] = out_warning
    return out


@router.post(
    "/serving-runtimes/{runtime_id}/autoscale/reconcile",
    tags=["serving"],
    summary="Run one autoscaler step now",
)
def reconcile_now(runtime_id: str, user: CurrentUser, db: DbDep) -> dict:
    rt = _runtime(db, runtime_id)
    _require_admin(user, db, rt.workspace_id)
    if not AS.enabled():
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "fleet_autoscaler_off",
            "the operator has not switched the platform autoscaler on",
        )
    pol = AS.policy_row(db, rt, create=False)
    if pol is None or not pol.enabled or not rt.compute_pool_id:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "fleet_autoscale_not_enabled",
            "enable the autoscaler for this runtime first",
        )
    step = AS.reconcile(db, rt, pol)
    db.commit()
    return {"step": step, "policy": AS.policy_json(rt, pol)}


# ------------------------------------------------------------------ pods and logs


def _open(db: Session):  # noqa: ANN202
    opened: list[Any] = []

    def open_client(cluster: Any) -> Any:
        kc = client_for(cluster)
        opened.append(kc)
        return kc

    return open_client, opened


@router.get(
    "/workspaces/{workspace_id}/fleet/pods",
    summary="Pods of a runtime, pool node or notebook server",
)
def list_pods(
    workspace_id: str,
    user: CurrentUser,
    db: DbDep,
    scope: Annotated[str, Query(pattern="^(runtime|node|notebook)$")],
    id: Annotated[str, Query(min_length=1, max_length=200)],  # noqa: A002
) -> dict:
    _require_admin(user, db, workspace_id)
    open_client, opened = _open(db)
    try:
        target = podlogs.target_for(db, workspace_id, scope, id, open_client=open_client)
        pods = [podlogs.pod_summary(p) for p in target.pods()]
    finally:
        for kc in opened:
            kc.close()
    return {"scope": scope, "id": id, "items": pods}


@router.get("/workspaces/{workspace_id}/fleet/pods/{pod}/logs", summary="Last lines of a pod's log")
def pod_logs(
    workspace_id: str,
    pod: str,
    user: CurrentUser,
    db: DbDep,
    scope: Annotated[str, Query(pattern="^(runtime|node|notebook)$")],
    id: Annotated[str, Query(min_length=1, max_length=200)],  # noqa: A002
    tail: Annotated[int, Query(ge=1, le=20_000)] = 200,
    container: Annotated[str | None, Query(max_length=63)] = None,
    previous: bool = False,
) -> dict:
    _require_admin(user, db, workspace_id)
    open_client, opened = _open(db)
    try:
        target = podlogs.target_for(db, workspace_id, scope, id, open_client=open_client)
        out = podlogs.read_logs(target, pod, tail=tail, container=container, previous=previous)
    finally:
        for kc in opened:
            kc.close()
    out["max_lines"] = get_settings().fleet_pod_log_max_lines
    return out


# ------------------------------------------------------------------ runbooks


class RunbookBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str | None = Field(default=None, max_length=160)
    match: str | None = Field(default=None, max_length=80)
    steps: list[str] | None = None
    url: str | None = Field(default=None, max_length=500)
    owner: str | None = Field(default=None, max_length=160)
    deployment_id: str | None = None


def _runbook(db: Session, runbook_id: str) -> FleetRunbook:
    row = db.get(FleetRunbook, runbook_id)
    if row is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "runbook_not_found", "runbook not found")
    return row


@router.get("/workspaces/{workspace_id}/runbooks", summary="List the on-call runbooks")
def list_runbooks(
    workspace_id: str,
    user: CurrentUser,
    db: DbDep,
    deployment_id: str | None = None,
    event: Annotated[str | None, Query(max_length=80)] = None,
) -> dict:
    _require_access(user, db, workspace_id)
    if event:
        rows = runbooks.for_event(db, workspace_id, deployment_id, event)
    else:
        q = select(FleetRunbook).where(FleetRunbook.workspace_id == workspace_id)
        if deployment_id:
            q = q.where(
                (FleetRunbook.deployment_id == deployment_id) | FleetRunbook.deployment_id.is_(None)
            )
        rows = list(db.scalars(q.order_by(FleetRunbook.created_at.asc())).all())
    return {
        "items": [runbooks.serialise(r) for r in rows],
        "limit": limits.cap(db, workspace_id, "max_runbooks"),
    }


@router.post(
    "/workspaces/{workspace_id}/runbooks",
    summary="Add a runbook",
    status_code=status.HTTP_201_CREATED,
)
def create_runbook(workspace_id: str, body: RunbookBody, user: CurrentUser, db: DbDep) -> dict:
    require_workspace_writer(user, db, workspace_id)
    row = runbooks.create(db, workspace_id, user.id, body.model_dump(exclude_unset=True))
    return runbooks.serialise(row)


@router.patch("/runbooks/{runbook_id}", summary="Change a runbook")
def patch_runbook(runbook_id: str, body: RunbookBody, user: CurrentUser, db: DbDep) -> dict:
    row = _runbook(db, runbook_id)
    require_workspace_writer(user, db, row.workspace_id)
    return runbooks.serialise(runbooks.update(db, row, body.model_dump(exclude_unset=True)))


@router.delete(
    "/runbooks/{runbook_id}", summary="Delete a runbook", status_code=status.HTTP_204_NO_CONTENT
)
def delete_runbook(runbook_id: str, user: CurrentUser, db: DbDep) -> None:
    row = _runbook(db, runbook_id)
    require_workspace_writer(user, db, row.workspace_id)
    db.delete(row)
    db.commit()


# ------------------------------------------------------------------ alert -> pipeline, drift


@router.get(
    "/deployments/{deployment_id}/breach-workflows",
    summary="Pipelines wired to a deployment's alerts and SLO",
)
def breach_workflows(deployment_id: str, user: CurrentUser, db: DbDep) -> dict:
    d = _get_internal_deployment(db, deployment_id)
    _require_access(user, db, d.workspace_id)
    from pycaret_server.pipedag.models import PipedagPipeline, PipedagTrigger

    rows = db.scalars(
        select(PipedagTrigger)
        .where(
            PipedagTrigger.workspace_id == d.workspace_id,
            PipedagTrigger.kind.in_(("monitor_alert", "slo_breach")),
        )
        .order_by(PipedagTrigger.created_at.asc())
    ).all()
    items = []
    for t in rows:
        want = (t.config or {}).get("deployment_id")
        if want and want != d.id:
            continue
        p = db.get(PipedagPipeline, t.pipeline_id)
        items.append(
            {
                "trigger_id": t.id,
                "kind": t.kind,
                "pipeline_id": t.pipeline_id,
                "pipeline": p.name if p is not None else None,
                "rule_id": (t.config or {}).get("rule_id"),
                "scope": "deployment" if want else "workspace",
                "enabled": t.enabled,
                "min_interval_seconds": t.min_interval_seconds,
                "last_status": t.last_status,
                "last_run_id": t.last_run_id,
                "last_fired_at": t.last_fired_at.isoformat() if t.last_fired_at else None,
            }
        )
    return {"items": items, "limit": limits.cap(db, d.workspace_id, "max_breach_workflows")}


@router.get(
    "/deployments/{deployment_id}/embedding-drift",
    summary="Text and embedding drift of a deployment",
)
def embedding_drift(
    deployment_id: str, user: CurrentUser, db: DbDep, days: Annotated[int, Query(ge=1, le=365)] = 30
) -> dict:
    d = _get_internal_deployment(db, deployment_id)
    _require_access(user, db, d.workspace_id)
    return embeddrift.view(db, d, days=days)
