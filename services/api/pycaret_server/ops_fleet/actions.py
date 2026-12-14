"""Batch fleet actions: rollback, scale, pause, resume over many deployments / runtimes.

Nothing here re-implements a verb: rollback calls the deployment rollback route's own function
(validation gate, decision-rule recalculation, registry eviction included), scale edits the runtime
row and re-applies it on its pool through ``compute.workloads``, pause / resume flip the deployment
status and evict it from the in-process registry.

Safety:

- ``dry_run`` returns the plan (what would change, what is skipped and why) and stores nothing;
- rollback and pause always, and any batch over one target, wait for a decision by another
  approver (the requester decides only when nobody else can: a one-admin workspace);
- each target runs on its own: one failing never stops the others, the batch ends ``done``,
  ``partial`` or ``failed`` with a result line per target;
- every step is written to the audit log.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import Any

from fastapi import status
from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server import model_approvals
from pycaret_server.db import AuditLog, Deployment, DeploymentChallenger, Pipeline, User
from pycaret_server.errors import ApiError
from pycaret_server.ops_fleet import limits
from pycaret_server.ops_fleet.models import ACTIONS, FleetAction
from pycaret_server.serving_ops.models import DeploymentServing, ServingRuntime

_log = logging.getLogger("pycaret.ops_fleet.actions")

ALWAYS_APPROVED = ("rollback", "pause")
MAX_TARGETS = 100


def _now() -> datetime:
    return datetime.now(UTC)


def _iso(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    return (dt if dt.tzinfo else dt.replace(tzinfo=UTC)).isoformat()


# ------------------------------------------------------------------ targets


def resolve_targets(db: Session, workspace_id: str, raw: Any) -> list[dict[str, str]]:
    if not isinstance(raw, list) or not raw:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "fleet_targets_required",
            "pick at least one deployment or runtime",
        )
    if len(raw) > MAX_TARGETS:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "fleet_too_many_targets",
            f"at most {MAX_TARGETS} targets per batch",
            max=MAX_TARGETS,
        )
    out: list[dict[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for t in raw:
        if isinstance(t, str):
            t = {"kind": "deployment", "id": t}
        kind, ident = str((t or {}).get("kind") or "deployment"), str((t or {}).get("id") or "")
        if kind not in ("deployment", "runtime") or not ident:
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "fleet_target_invalid",
                "a target needs kind (deployment or runtime) and id",
            )
        if (kind, ident) in seen:
            continue
        seen.add((kind, ident))
        if kind == "deployment":
            d = db.get(Deployment, ident)
            if d is None or d.workspace_id != workspace_id or d.status == "external":
                raise ApiError(
                    status.HTTP_404_NOT_FOUND, "deployment_not_found", "deployment not found"
                )
            out.append({"kind": kind, "id": ident, "label": d.endpoint_slug})
        else:
            rt = db.get(ServingRuntime, ident)
            if rt is None or rt.workspace_id != workspace_id:
                raise ApiError(
                    status.HTTP_404_NOT_FOUND,
                    "serving_runtime_not_found",
                    "serving runtime not found",
                )
            out.append({"kind": kind, "id": ident, "label": rt.name})
    return out


def _previous_pipeline(db: Session, d: Deployment) -> str | None:
    return db.scalar(
        select(DeploymentChallenger.pipeline_id)
        .where(
            DeploymentChallenger.deployment_id == d.id,
            DeploymentChallenger.former_champion.is_(True),
        )
        .order_by(DeploymentChallenger.created_at.desc())
        .limit(1)
    )


def _runtime_of(db: Session, t: dict[str, str]) -> ServingRuntime | None:
    if t["kind"] == "runtime":
        return db.get(ServingRuntime, t["id"])
    cfg = db.scalar(select(DeploymentServing).where(DeploymentServing.deployment_id == t["id"]))
    if cfg is None or cfg.mode != "dedicated" or not cfg.runtime_id:
        return None
    return db.get(ServingRuntime, cfg.runtime_id)


def clean_params(
    db: Session, workspace_id: str, action: str, params: Any, n_targets: int
) -> dict[str, Any]:
    p = dict(params or {})
    if action == "rollback":
        pid = p.get("pipeline_id")
        if pid is not None and (not isinstance(pid, str) or n_targets != 1):
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "fleet_rollback_target_single",
                "a specific model can only be named when the batch has one deployment; otherwise each goes back to its previous model",
            )
        return {"pipeline_id": pid} if pid else {}
    if action == "scale":
        out: dict[str, int] = {}
        cap = limits.cap(db, workspace_id, "max_runtime_replicas")
        for key in ("min_replicas", "max_replicas", "replicas"):
            if p.get(key) is None:
                continue
            v = p[key]
            if isinstance(v, bool) or not isinstance(v, int) or v < 0 or v > 1000:
                raise ApiError(
                    status.HTTP_422_UNPROCESSABLE_CONTENT,
                    "fleet_scale_invalid",
                    f"{key} must be a whole number from 0 to 1000",
                    field=key,
                )
            if cap is not None and key != "min_replicas" and v > cap:
                raise ApiError(
                    status.HTTP_402_PAYMENT_REQUIRED,
                    "serving_replicas_limit",
                    f"The evaluation allows up to {cap} replica(s) per serving runtime. "
                    "Lower the replicas, or see the Usage page for your evaluation limits.",
                    max=cap,
                )
            out[key] = v
        if not out:
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "fleet_scale_invalid",
                "give min_replicas, max_replicas or replicas",
                field="replicas",
            )
        if (
            "min_replicas" in out
            and "max_replicas" in out
            and out["min_replicas"] > out["max_replicas"]
        ):
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "fleet_scale_invalid",
                "min_replicas cannot be above max_replicas",
                field="min_replicas",
            )
        return out
    return {}


def plan(
    db: Session, action: str, targets: list[dict[str, str]], params: dict[str, Any]
) -> list[dict[str, Any]]:
    """What each target would do: ``{..., "will": str | None, "skip": code | None}``."""
    out = []
    seen_rt: set[str] = set()
    for t in targets:
        line: dict[str, Any] = {**t, "will": None, "skip": None}
        if action == "rollback":
            d = db.get(Deployment, t["id"]) if t["kind"] == "deployment" else None
            if d is None:
                line["skip"] = "fleet_target_not_deployment"
            else:
                prev = params.get("pipeline_id") or _previous_pipeline(db, d)
                pipe = db.get(Pipeline, prev) if prev else None
                if pipe is None:
                    line["skip"] = "fleet_no_previous_model"
                else:
                    line["will"] = (
                        f"{pipe.name} v{pipe.version}"
                        if getattr(pipe, "version", None)
                        else pipe.name
                    )
                    line["pipeline_id"] = pipe.id
        elif action in ("pause", "resume"):
            d = db.get(Deployment, t["id"]) if t["kind"] == "deployment" else None
            want, now_is = ("paused", "active") if action == "pause" else ("active", "paused")
            if d is None:
                line["skip"] = "fleet_target_not_deployment"
            elif d.status != now_is:
                line["skip"] = "fleet_already_" + ("paused" if action == "pause" else "active")
            else:
                line["will"] = want
        elif action == "scale":
            rt = _runtime_of(db, t)
            if rt is None:
                line["skip"] = "fleet_not_dedicated"
            elif rt.id in seen_rt:
                line["skip"] = "fleet_runtime_already_in_batch"
            else:
                seen_rt.add(rt.id)
                line["runtime_id"] = rt.id
                line["will"] = ", ".join(f"{k}={v}" for k, v in params.items())
        out.append(line)
    return out


# ------------------------------------------------------------------ request / decide


def _other_approvers(db: Session, workspace_id: str, user_id: str) -> set[str]:
    return model_approvals.approver_ids(db, workspace_id) - {user_id}


def needs_approval(action: str, n_targets: int) -> bool:
    return action in ALWAYS_APPROVED or n_targets > 1


def _audit(
    db: Session, row: FleetAction, kind: str, user: Any, payload: dict[str, Any] | None = None
) -> None:
    db.add(
        AuditLog(
            workspace_id=row.workspace_id,
            user_id=getattr(user, "id", None),
            action=f"fleet.{kind}"[:64],
            method="SYSTEM" if user is None else "API",
            path=f"fleet/actions/{row.id}"[:512],
            target_type="fleet_action",
            target_id=row.id,
            status_code=200,
            payload={"action": row.action, "targets": len(row.targets or []), **(payload or {})},
        )
    )


def create(
    db: Session,
    user: Any,
    workspace_id: str,
    action: str,
    raw_targets: Any,
    params: Any,
    reason: str | None,
    *,
    dry_run: bool,
) -> dict[str, Any]:
    if action not in ACTIONS:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "fleet_action_invalid",
            f"action must be one of {', '.join(ACTIONS)}",
            action=action,
        )
    targets = resolve_targets(db, workspace_id, raw_targets)
    clean = clean_params(db, workspace_id, action, params, len(targets))
    lines = plan(db, action, targets, clean)
    runnable = sum(1 for ln in lines if not ln["skip"])
    if dry_run:
        return {
            "dry_run": True,
            "action": action,
            "needs_approval": needs_approval(action, len(targets)),
            "runnable": runnable,
            "plan": lines,
        }
    if runnable == 0:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "fleet_nothing_to_do",
            "no target can take this action right now",
            plan=lines,
        )
    limits.check_action_quota(db, workspace_id, len(targets))
    row = FleetAction(
        workspace_id=workspace_id,
        action=action,
        targets=targets,
        params={**clean, "_plan": lines},
        reason=(reason or "").strip()[:500] or None,
        needs_approval=needs_approval(action, len(targets)),
        requested_by=user.id,
        state="pending_approval",
    )
    db.add(row)
    db.flush()
    _audit(db, row, "requested", user)
    if not row.needs_approval:
        _run(db, row, user)
    db.commit()
    db.refresh(row)
    return serialise(db, row)


def can_decide(db: Session, user: Any, row: FleetAction) -> bool:
    if row.state != "pending_approval":
        return False
    if not model_approvals.can_decide(db, user, row.workspace_id):
        return False
    return user.id != row.requested_by or not _other_approvers(
        db, row.workspace_id, row.requested_by or ""
    )


def decide(
    db: Session, user: Any, row: FleetAction, approve: bool, note: str | None
) -> dict[str, Any]:
    if row.state != "pending_approval":
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "fleet_action_not_pending",
            "this batch was already decided",
            state=row.state,
        )
    if not model_approvals.can_decide(db, user, row.workspace_id):
        raise ApiError(
            status.HTTP_403_FORBIDDEN, "workspace_admin_required", "workspace admin required"
        )
    if user.id == row.requested_by and _other_approvers(db, row.workspace_id, user.id):
        raise ApiError(
            status.HTTP_403_FORBIDDEN,
            "fleet_self_approval",
            "another approver must decide a batch you requested",
        )
    row.decided_by, row.decided_at = user.id, _now()
    row.decision_note = (note or "").strip()[:500] or None
    if not approve:
        row.state, row.finished_at = "rejected", _now()
        _audit(db, row, "rejected", user)
        db.commit()
        return serialise(db, row)
    _audit(db, row, "approved", user)
    _run(db, row, user)
    db.commit()
    db.refresh(row)
    return serialise(db, row)


def cancel(db: Session, user: Any, row: FleetAction) -> dict[str, Any]:
    if row.state != "pending_approval":
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "fleet_action_not_pending",
            "this batch was already decided",
            state=row.state,
        )
    if user.id != row.requested_by and not model_approvals.can_decide(db, user, row.workspace_id):
        raise ApiError(
            status.HTTP_403_FORBIDDEN, "workspace_admin_required", "workspace admin required"
        )
    row.state, row.finished_at = "cancelled", _now()
    _audit(db, row, "cancelled", user)
    db.commit()
    return serialise(db, row)


# ------------------------------------------------------------------ execution


def _run(db: Session, row: FleetAction, actor: Any) -> None:
    row.state = "running"
    db.commit()  # each target commits on its own; the batch row must already be stored
    row_id, action, workspace_id = row.id, row.action, row.workspace_id
    targets = [{k: t[k] for k in ("kind", "id", "label")} for t in row.targets]
    params = {k: v for k, v in (row.params or {}).items() if not k.startswith("_")}
    results: list[dict[str, Any]] = []
    for line in plan(db, action, targets, params):
        res = {
            "kind": line["kind"],
            "id": line["id"],
            "label": line["label"],
            "ok": False,
            "code": None,
            "detail": None,
        }
        if line["skip"]:
            res.update(
                code=line["skip"], detail="skipped", ok=None
            )  # skipped: neither success nor failure
            results.append(res)
            continue
        try:
            res["detail"] = _EXEC[action](db, actor, line, params)
            db.commit()
            res["ok"] = True
        except ApiError as exc:
            db.rollback()
            res.update(code=exc.code, detail=str(exc.detail)[:300])
        except Exception as exc:  # noqa: BLE001 - one target never stops the batch
            db.rollback()
            _log.warning("fleet %s on %s failed", action, line["id"], exc_info=True)
            res.update(code="fleet_target_failed", detail=f"{type(exc).__name__}: {exc}"[:300])
        results.append(res)
    row = db.get(FleetAction, row_id)
    done = sum(1 for r in results if r["ok"] is True)
    failed = sum(1 for r in results if r["ok"] is False)
    row.results = results
    row.finished_at = _now()
    row.state = "done" if failed == 0 and done > 0 else "failed" if done == 0 else "partial"
    _audit(
        db,
        row,
        "executed",
        actor,
        {"ok": done, "failed": failed, "skipped": len(results) - done - failed},
    )
    del workspace_id


def _do_rollback(db: Session, actor: User, line: dict[str, Any], params: dict[str, Any]) -> str:
    from pycaret_server.api.deployments import rollback_deployment

    rollback_deployment(line["id"], {"pipeline_id": line["pipeline_id"]}, actor, db)
    return f"rolled back to {line['will']}"


def _do_status(db: Session, actor: User, line: dict[str, Any], params: dict[str, Any]) -> str:
    from pycaret_server.serving import get_registry

    d = db.get(Deployment, line["id"])
    d.status = line["will"]
    db.flush()
    get_registry().evict(d.endpoint_slug)
    return line["will"]


def _do_scale(db: Session, actor: User, line: dict[str, Any], params: dict[str, Any]) -> str:
    rt = db.get(ServingRuntime, line["runtime_id"])
    lo = params.get("min_replicas", rt.min_replicas)
    hi = params.get("max_replicas", rt.max_replicas)
    exact = params.get("replicas")
    if lo > hi:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "fleet_scale_invalid",
            "min_replicas cannot be above max_replicas",
            field="min_replicas",
        )
    if exact is not None and not (0 <= exact <= hi) or (exact == 0 and not rt.scale_to_zero):
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "fleet_scale_invalid",
            "replicas must be within the runtime's maximum (and 0 needs scale to zero)",
            field="replicas",
        )
    if rt.scale_to_zero:
        lo = 0
    elif lo < 1:
        lo = 1
    hi = max(hi, 1, lo)  # the same normalisation as the runtime's own settings
    if exact is not None and exact > hi:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "fleet_scale_invalid",
            "replicas cannot be above max_replicas",
            field="replicas",
        )
    rt.min_replicas, rt.max_replicas = int(lo), int(hi)
    note = "settings saved"
    if rt.compute_pool_id:
        from pycaret_server.compute import workloads
        from pycaret_server.ops_fleet import autoscale

        workloads.deploy_runtime(db, rt)
        if exact is not None:
            from pycaret_server.compute.models import ComputeCluster, ComputePool
            from pycaret_server.compute.service import client_for

            pool = db.get(ComputePool, rt.compute_pool_id)
            with client_for(db.get(ComputeCluster, pool.cluster_id)) as kc:
                autoscale.set_replicas(kc, rt, int(exact))
            pol = autoscale.policy_row(db, rt, create=False)
            if pol is not None:
                pol.current_replicas = pol.desired_replicas = int(exact)
                pol.last_scaled_at = _now()
        note = "applied on the pool" + (f", {exact} replicas now" if exact is not None else "")
    else:
        note = "settings saved; re-apply the runtime's manifests where it runs"
    return note


_EXEC = {"rollback": _do_rollback, "pause": _do_status, "resume": _do_status, "scale": _do_scale}


# ------------------------------------------------------------------ views


def _person(db: Session, uid: str | None) -> dict[str, Any] | None:
    u = db.get(User, uid) if uid else None
    return None if u is None else {"id": u.id, "name": u.display_name or u.email, "email": u.email}


def serialise(db: Session, row: FleetAction, *, user: Any | None = None) -> dict[str, Any]:
    plan_lines = (row.params or {}).get("_plan") or []
    return {
        "id": row.id,
        "workspace_id": row.workspace_id,
        "action": row.action,
        "state": row.state,
        "needs_approval": row.needs_approval,
        "targets": row.targets,
        "params": {k: v for k, v in (row.params or {}).items() if not k.startswith("_")},
        "plan": plan_lines,
        "reason": row.reason,
        "requested_by": _person(db, row.requested_by),
        "requested_at": _iso(row.created_at),
        "decided_by": _person(db, row.decided_by),
        "decided_at": _iso(row.decided_at),
        "decision_note": row.decision_note,
        "results": row.results,
        "finished_at": _iso(row.finished_at),
        "can_decide": can_decide(db, user, row) if user is not None else None,
    }
