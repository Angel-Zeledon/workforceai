"""The platform autoscaler of pool-hosted serving runtimes.

Operator opt-in (``PYCARET_FLEET_AUTOSCALER_ENABLED``) and a per-runtime switch
(:class:`RuntimeAutoscale`). Every serving tick, for each enabled runtime that runs on a compute
pool, it reads the traffic the gateway logged (requests per second, p95 latency, time since the last
request) and patches ``spec.replicas`` of the runtime's Kubernetes Deployment:

- ``rps``: replicas = ceil(requests per second / target per replica);
- ``latency``: one replica more when p95 is over the target, one less when it is under half of it;
- scale to zero: after ``idle_seconds`` without a request the runtime goes to 0 replicas; the first
  request that finds no pod calls :func:`request_wake`, and the next tick brings it back (cold start
  10-60 s; keep ``fallback_in_process`` on so callers are answered meanwhile);
- ``cpu`` targets are the cluster HPA's job (the platform does not read pod metrics): such a runtime
  keeps its generated HPA and the controller only handles scale to zero for it.

Scaling up is immediate (bounded by ``max_step``), scaling down waits for a cooldown and moves one
step at a time. A controller-managed runtime is deployed without an HPA / KEDA object, so the two
never fight over the replica count. KEDA stays the alternative: the manifests endpoint still returns
the ``ScaledObject`` for operators that run KEDA.
"""

from __future__ import annotations

import logging
import math
import threading
import time
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from pycaret_server.config import get_settings
from pycaret_server.db import Deployment, PredictionLog
from pycaret_server.ops_fleet.models import RuntimeAutoscale
from pycaret_server.serving_ops.models import DeploymentServing, ServingRuntime

_log = logging.getLogger("pycaret.ops_fleet.autoscale")

#: Seconds of traffic the controller averages.
WINDOW_SECONDS = 120
_SOURCES = ("async", "stream", "runtime")


def _now() -> datetime:
    return datetime.now(UTC)


def _aware(dt: datetime | None) -> datetime | None:
    return None if dt is None else (dt if dt.tzinfo else dt.replace(tzinfo=UTC))


def enabled() -> bool:
    return bool(get_settings().fleet_autoscaler_enabled)


# ------------------------------------------------------------------ decision (pure)


@dataclass(frozen=True)
class Observed:
    current: int
    rps: float
    p95_ms: float | None
    idle_seconds: float | None  # None = never any traffic
    wake: bool = False


@dataclass(frozen=True)
class Decision:
    desired: int
    reason: str  # wake | idle | rps | latency_up | latency_down | hold | cooldown | unsupported_metric | at_bounds

    def as_dict(self) -> dict[str, Any]:
        return {"desired": self.desired, "reason": self.reason}


def decide(
    *,
    min_replicas: int,
    max_replicas: int,
    scale_to_zero: bool,
    metric: str,
    target: float | None,
    idle_seconds_limit: int,
    max_step: int,
    up_cooldown: int,
    down_cooldown: int,
    seconds_since_scaled: float | None,
    obs: Observed,
) -> Decision:
    """The replica count to ask for. Pure: no database, no cluster."""
    floor = 0 if scale_to_zero else max(0, min_replicas)
    awake_floor = max(1, min_replicas)
    cur = max(0, obs.current)

    if cur == 0:
        if obs.wake or obs.rps > 0:
            return Decision(min(max_replicas, awake_floor), "wake")
        return (
            Decision(0, "hold")
            if scale_to_zero
            else Decision(min(max_replicas, awake_floor), "wake")
        )

    cooled_up = seconds_since_scaled is None or seconds_since_scaled >= up_cooldown
    cooled_down = seconds_since_scaled is None or seconds_since_scaled >= down_cooldown

    if (
        scale_to_zero
        and obs.rps == 0
        and obs.idle_seconds is not None
        and obs.idle_seconds >= idle_seconds_limit
    ):
        return Decision(0, "idle") if cooled_down else Decision(cur, "cooldown")

    want = cur
    reason = "hold"
    if metric == "rps" and target and target > 0:
        want = max(1, math.ceil(obs.rps / target)) if obs.rps > 0 else cur
        reason = "rps"
        if obs.rps == 0:
            want, reason = max(awake_floor, cur - 1), "rps"
    elif metric == "latency" and target and target > 0 and obs.p95_ms is not None:
        if obs.p95_ms > target:
            want, reason = cur + 1, "latency_up"
        elif obs.p95_ms < target * 0.5:
            want, reason = cur - 1, "latency_down"
    elif metric == "cpu":
        return Decision(cur, "unsupported_metric")

    want = max(awake_floor if cur > 0 else floor, min(max_replicas, want))
    if want > cur:
        if not cooled_up:
            return Decision(cur, "cooldown")
        return Decision(min(want, cur + max(1, max_step)), reason)
    if want < cur:
        if not cooled_down:
            return Decision(cur, "cooldown")
        return Decision(max(want, cur - 1), reason)
    return Decision(cur, "hold" if reason == "hold" else "at_bounds")


# ------------------------------------------------------------------ traffic


def runtime_deployments(db: Session, runtime_id: str) -> list[str]:
    return list(
        db.scalars(
            select(DeploymentServing.deployment_id)
            .join(Deployment, Deployment.id == DeploymentServing.deployment_id)
            .where(
                DeploymentServing.runtime_id == runtime_id,
                DeploymentServing.mode == "dedicated",
                Deployment.status == "active",
            )
        ).all()
    )


def observe(
    db: Session, rt: ServingRuntime, current: int, wake: bool, *, now: datetime | None = None
) -> Observed:
    """Requests per second, p95 and idle time of the deployments served by ``rt``."""
    from pycaret_server.serving_ops import slo

    now = now or _now()
    ids = runtime_deployments(db, rt.id)
    if not ids:
        return Observed(current=current, rps=0.0, p95_ms=None, idle_seconds=None, wake=wake)
    since = now - timedelta(seconds=WINDOW_SECONDS)
    base = (
        PredictionLog.deployment_id.in_(ids),
        or_(PredictionLog.source.is_(None), PredictionLog.source.in_(_SOURCES)),
    )
    n = int(
        db.scalar(
            select(func.count())
            .select_from(PredictionLog)
            .where(*base, PredictionLog.created_at >= since)
        )
        or 0
    )
    last = _aware(db.scalar(select(func.max(PredictionLog.created_at)).where(*base)))
    p95s = []
    for did in ids[:20]:
        s = slo.window_stats(db, did, WINDOW_SECONDS)
        if s["p95_ms"] is not None:
            p95s.append(s["p95_ms"])
    return Observed(
        current=current,
        rps=round(n / WINDOW_SECONDS, 4),
        p95_ms=max(p95s) if p95s else None,
        idle_seconds=None if last is None else max(0.0, (now - last).total_seconds()),
        wake=wake,
    )


# ------------------------------------------------------------------ wake on demand

_wake_lock = threading.Lock()
_wake_seen: dict[str, float] = {}


def request_wake(runtime_id: str | None) -> None:
    """A request found a scale-to-zero runtime without a pod. Cheap, throttled, never raises."""
    if not runtime_id or not enabled():
        return
    mono = time.monotonic()
    with _wake_lock:
        if mono - _wake_seen.get(runtime_id, -1e9) < 5.0:
            return
        _wake_seen[runtime_id] = mono
    try:
        from pycaret_server.db.session import get_session

        with get_session() as db:
            pol = db.scalar(
                select(RuntimeAutoscale).where(
                    RuntimeAutoscale.runtime_id == runtime_id, RuntimeAutoscale.enabled.is_(True)
                )
            )
            if pol is not None and (pol.current_replicas or 0) == 0:
                pol.wake_requested_at = _now()
                db.commit()
    except Exception:  # noqa: BLE001 - the request is answered anyway (fallback or 503)
        _log.debug("wake request of runtime %s was not stored", runtime_id, exc_info=True)


# ------------------------------------------------------------------ controller


def _k8s_name(rt: ServingRuntime) -> str:
    from pycaret_server.serving_ops.manifests import k8s_name

    return k8s_name(rt)


def _client(db: Session, rt: ServingRuntime):  # noqa: ANN202
    from pycaret_server.compute.models import ComputeCluster, ComputePool
    from pycaret_server.compute.service import client_for

    pool = db.get(ComputePool, rt.compute_pool_id) if rt.compute_pool_id else None
    cluster = db.get(ComputeCluster, pool.cluster_id) if pool is not None else None
    if cluster is None:
        return None
    return client_for(cluster)


def current_replicas(kc: Any, rt: ServingRuntime) -> int | None:
    obj = kc.get("Deployment", _k8s_name(rt))
    if obj is None:
        return None
    return int((obj.get("spec") or {}).get("replicas") or 0)


def set_replicas(kc: Any, rt: ServingRuntime, n: int) -> None:
    kc.patch_merge("Deployment", _k8s_name(rt), {"spec": {"replicas": int(n)}})


def policy_row(db: Session, rt: ServingRuntime, *, create: bool = True) -> RuntimeAutoscale | None:
    p = db.scalar(select(RuntimeAutoscale).where(RuntimeAutoscale.runtime_id == rt.id))
    if p is None and create:
        p = RuntimeAutoscale(workspace_id=rt.workspace_id, runtime_id=rt.id)
        db.add(p)
        db.flush()
    return p


def reconcile(
    db: Session,
    rt: ServingRuntime,
    pol: RuntimeAutoscale,
    *,
    kc: Any | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """One controller step for one runtime. Commits nothing (the caller does)."""
    now = now or _now()
    own = kc is None
    if own:
        kc = _client(db, rt)
    if kc is None:
        pol.last_error = "the runtime's compute pool or cluster is gone"
        pol.last_checked_at = now
        return {"runtime_id": rt.id, "error": "no_cluster"}
    try:
        cur = current_replicas(kc, rt)
        if cur is None:
            pol.last_error = "the runtime is not deployed on its pool yet"
            pol.last_checked_at = now
            return {"runtime_id": rt.id, "error": "not_deployed"}
        wake = pol.wake_requested_at is not None
        obs = observe(db, rt, cur, wake, now=now)
        since = (now - _aware(pol.last_scaled_at)).total_seconds() if pol.last_scaled_at else None
        dec = decide(
            min_replicas=rt.min_replicas,
            max_replicas=rt.max_replicas,
            scale_to_zero=rt.scale_to_zero,
            metric=rt.autoscale_metric or "cpu",
            target=rt.autoscale_target,
            idle_seconds_limit=pol.idle_seconds,
            max_step=pol.max_step,
            up_cooldown=pol.scale_up_cooldown_seconds,
            down_cooldown=pol.scale_down_cooldown_seconds,
            seconds_since_scaled=since,
            obs=obs,
        )
        changed = dec.desired != cur
        if changed:
            set_replicas(kc, rt, dec.desired)
            pol.last_scaled_at = now
        if dec.reason == "wake" or dec.desired > 0:
            pol.wake_requested_at = None
        pol.current_replicas = dec.desired
        pol.desired_replicas = dec.desired
        pol.last_rps = obs.rps
        pol.last_checked_at = now
        pol.last_error = None
        pol.last_decision = {
            **dec.as_dict(),
            "from": cur,
            "rps": obs.rps,
            "p95_ms": obs.p95_ms,
            "idle_seconds": obs.idle_seconds,
            "at": now.isoformat(),
            "changed": changed,
        }
        return {
            "runtime_id": rt.id,
            "from": cur,
            "to": dec.desired,
            "reason": dec.reason,
            "changed": changed,
        }
    except Exception as exc:  # noqa: BLE001 - one cluster error never stops the others
        pol.last_error = f"{type(exc).__name__}: {exc}"[:300]
        pol.last_checked_at = now
        _log.warning("autoscale of runtime %s failed", rt.id, exc_info=True)
        return {"runtime_id": rt.id, "error": type(exc).__name__}
    finally:
        if own and kc is not None:
            kc.close()


def run_tick(db: Session) -> dict[str, Any]:
    """Serving-tick step: reconcile every enabled, pool-hosted runtime. ``{"skipped": ...}`` when off."""
    if not enabled():
        return {"skipped": "operator_off"}
    pols = db.scalars(select(RuntimeAutoscale).where(RuntimeAutoscale.enabled.is_(True))).all()
    out = []
    for pol in pols:
        rt = db.get(ServingRuntime, pol.runtime_id)
        if rt is None or not rt.compute_pool_id:
            continue
        out.append(reconcile(db, rt, pol))
        db.commit()
    return {"runtimes": len(out), "changed": sum(1 for o in out if o.get("changed"))}


def is_controlled(db: Session, runtime_id: str) -> bool:
    """``True`` when the controller owns the replica count (so no HPA / KEDA object is generated)."""
    if not enabled():
        return False
    p = db.scalar(select(RuntimeAutoscale).where(RuntimeAutoscale.runtime_id == runtime_id))
    return bool(p is not None and p.enabled)


def policy_json(rt: ServingRuntime, p: RuntimeAutoscale | None) -> dict[str, Any]:
    p_enabled = bool(p is not None and p.enabled)
    return {
        "runtime_id": rt.id,
        "runtime": rt.name,
        "operator_enabled": enabled(),
        "enabled": p_enabled,
        "active": p_enabled and enabled() and bool(rt.compute_pool_id),
        "on_pool": bool(rt.compute_pool_id),
        "metric": rt.autoscale_metric,
        "target": rt.autoscale_target,
        "min_replicas": rt.min_replicas,
        "max_replicas": rt.max_replicas,
        "scale_to_zero": rt.scale_to_zero,
        "idle_seconds": p.idle_seconds if p else 600,
        "scale_up_cooldown_seconds": p.scale_up_cooldown_seconds if p else 60,
        "scale_down_cooldown_seconds": p.scale_down_cooldown_seconds if p else 300,
        "max_step": p.max_step if p else 2,
        "current_replicas": p.current_replicas if p else None,
        "last_rps": p.last_rps if p else None,
        "last_decision": p.last_decision if p else None,
        "last_scaled_at": p.last_scaled_at.isoformat() if p and p.last_scaled_at else None,
        "last_checked_at": p.last_checked_at.isoformat() if p and p.last_checked_at else None,
        "last_error": p.last_error if p else None,
    }
