"""The fleet table: every endpoint of a workspace on one screen.

Built from what other modules already keep (no new measurement): the deployment row (traffic,
latency, errors), ``DeploymentServing`` (mode, SLO and its last state), :mod:`budget` (error budget,
one grouped query for the whole fleet), the newest closed ``MonitorWindow`` and open
``MonitorAlert`` rows (drift, incidents), ``CostUsage`` (30 day cost) and the runtime row.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from pycaret_server.db import Deployment, MonitorAlert, MonitorWindow, User
from pycaret_server.model_identity import deployment_model_block
from pycaret_server.ops_fleet import budget as B
from pycaret_server.ops_fleet.models import FleetRunbook, RuntimeAutoscale
from pycaret_server.serving_ops.models import DeploymentRollout, DeploymentServing, ServingRuntime

#: Deployments one fleet answer holds (the table is a screen, not an export).
MAX_ROWS = 500
HEALTH_ORDER = {"critical": 0, "degraded": 1, "healthy": 2, "idle": 3, "paused": 4}
SORT_KEYS = (
    "slug",
    "health",
    "p95",
    "p50",
    "error_rate",
    "budget",
    "cost",
    "drift",
    "requests",
    "last_inference",
    "owner",
)
#: Drift metrics shown in the fleet ``drift`` cell, in priority order.
DRIFT_METRICS = ("feature_psi_max", "prediction_psi", "embedding_mmd", "text_token_js")


def _iso(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    return (dt if dt.tzinfo else dt.replace(tzinfo=UTC)).isoformat()


def _aware(dt: datetime | None) -> datetime | None:
    return None if dt is None else (dt if dt.tzinfo else dt.replace(tzinfo=UTC))


def _owners(db: Session, ids: set[str]) -> dict[str, dict[str, Any]]:
    if not ids:
        return {}
    users = db.scalars(select(User).where(User.id.in_(ids))).all()
    return {u.id: {"id": u.id, "name": u.display_name or u.email, "email": u.email} for u in users}


def _costs(db: Session, workspace_id: str, now: datetime) -> dict[str, dict[str, Any]]:
    from pycaret_server.db import CostUsage

    since = (now - timedelta(days=30)).strftime("%Y-%m-%d")
    month = now.strftime("%Y-%m")
    rows = db.execute(
        select(
            CostUsage.subject_id, CostUsage.bucket, CostUsage.cost_micro, CostUsage.currency
        ).where(
            CostUsage.workspace_id == workspace_id,
            CostUsage.subject_kind == "deployment",
            CostUsage.bucket >= min(since, month + "-01"),
        )
    ).all()
    out: dict[str, dict[str, Any]] = {}
    for sid, bucket, micro, cur in rows:
        c = out.setdefault(
            sid, {"last_30_days": 0.0, "this_month": 0.0, "currency": cur or "USD", "priced": False}
        )
        if bucket >= since:
            c["last_30_days"] += micro / 1e6
        if bucket.startswith(month):
            c["this_month"] += micro / 1e6
        if micro:
            c["priced"] = True
    for c in out.values():
        c["last_30_days"] = round(c["last_30_days"], 4)
        c["this_month"] = round(c["this_month"], 4)
    return out


def _latest_windows(db: Session, ids: list[str]) -> dict[str, MonitorWindow]:
    if not ids:
        return {}
    newest = (
        select(
            MonitorWindow.deployment_id.label("d"), func.max(MonitorWindow.window_start).label("m")
        )
        .where(MonitorWindow.deployment_id.in_(ids), MonitorWindow.status == "closed")
        .group_by(MonitorWindow.deployment_id)
        .subquery()
    )
    rows = db.scalars(
        select(MonitorWindow).join(
            newest,
            (MonitorWindow.deployment_id == newest.c.d)
            & (MonitorWindow.window_start == newest.c.m),
        )
    ).all()
    out: dict[str, MonitorWindow] = {}
    for w in rows:
        out.setdefault(w.deployment_id, w)
    return out


def _open_alerts(db: Session, ids: list[str]) -> dict[str, list[MonitorAlert]]:
    if not ids:
        return {}
    rows = db.scalars(
        select(MonitorAlert)
        .where(
            MonitorAlert.deployment_id.in_(ids), MonitorAlert.status.in_(("open", "acknowledged"))
        )
        .order_by(MonitorAlert.last_seen_at.desc())
    ).all()
    out: dict[str, list[MonitorAlert]] = {}
    for a in rows:
        out.setdefault(a.deployment_id, []).append(a)
    return out


def _drift_cell(window: MonitorWindow | None) -> dict[str, Any]:
    if window is None:
        return {"state": "no_data", "metric": None, "value": None, "window_start": None}
    m = window.metrics or {}
    for name in DRIFT_METRICS:
        v = m.get(name)
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            # PSI rules of thumb: < 0.1 stable, < 0.25 moderate, above = significant shift.
            level = "stable" if v < 0.1 else "moderate" if v < 0.25 else "high"
            return {
                "state": level,
                "metric": name,
                "value": round(float(v), 4),
                "window_start": _iso(window.window_start),
            }
    return {
        "state": "no_data",
        "metric": None,
        "value": None,
        "window_start": _iso(window.window_start),
    }


def health_of(
    d: Deployment,
    slo_state: str | None,
    bud: dict[str, Any],
    alerts: int,
    runtime_state: str | None,
    requests_24h: int,
) -> str:
    """``critical`` | ``degraded`` | ``healthy`` | ``idle`` | ``paused``."""
    if d.status != "active":
        return "paused"
    if slo_state == "breach" or bud["state"] in ("exhausted", "critical"):
        return "critical"
    if alerts or bud["state"] == "warning" or runtime_state in ("unreachable", "stopped", "exited"):
        return "degraded"
    if requests_24h == 0 and not d.last_inference_at:
        return "idle"
    return "healthy"


def _workflow_counts(db: Session, workspace_id: str) -> dict[str | None, int]:
    """Enabled pipeline triggers on a monitor alert / SLO breach, by deployment (``None`` = any)."""
    from pycaret_server.pipedag.models import PipedagTrigger

    out: dict[str | None, int] = {}
    for t in db.scalars(
        select(PipedagTrigger).where(
            PipedagTrigger.workspace_id == workspace_id,
            PipedagTrigger.kind.in_(("monitor_alert", "slo_breach")),
            PipedagTrigger.enabled.is_(True),
        )
    ):
        key = (t.config or {}).get("deployment_id")
        out[key] = out.get(key, 0) + 1
    return out


def rows(db: Session, workspace_id: str) -> list[dict[str, Any]]:
    now = datetime.now(UTC)
    deps = db.scalars(
        select(Deployment)
        .where(Deployment.workspace_id == workspace_id, Deployment.status.in_(("active", "paused")))
        .order_by(Deployment.created_at.desc())
        .limit(MAX_ROWS)
    ).all()
    ids = [d.id for d in deps]
    cfgs = (
        {
            c.deployment_id: c
            for c in db.scalars(
                select(DeploymentServing).where(DeploymentServing.deployment_id.in_(ids))
            )
        }
        if ids
        else {}
    )
    rts = {
        r.id: r
        for r in db.scalars(
            select(ServingRuntime).where(ServingRuntime.workspace_id == workspace_id)
        )
    }
    pol = {
        p.runtime_id: p
        for p in db.scalars(
            select(RuntimeAutoscale).where(RuntimeAutoscale.workspace_id == workspace_id)
        )
    }
    counts = B.counts(db, ids, now=now)
    costs = _costs(db, workspace_id, now)
    windows = _latest_windows(db, ids)
    alerts = _open_alerts(db, ids)
    owners = _owners(db, {d.created_by for d in deps if d.created_by})
    rolling = (
        {
            r
            for (r,) in db.execute(
                select(DeploymentRollout.deployment_id).where(
                    DeploymentRollout.deployment_id.in_(ids),
                    DeploymentRollout.state.in_(("running", "paused", "verifying")),
                )
            ).all()
        }
        if ids
        else set()
    )
    rb_n = {
        k: v
        for k, v in db.execute(
            select(FleetRunbook.deployment_id, func.count())
            .where(FleetRunbook.workspace_id == workspace_id)
            .group_by(FleetRunbook.deployment_id)
        ).all()
    }
    wf_n = _workflow_counts(db, workspace_id)
    out: list[dict[str, Any]] = []
    for d in deps:
        cfg = cfgs.get(d.id)
        rt = rts.get(cfg.runtime_id) if cfg is not None and cfg.runtime_id else None
        p = pol.get(rt.id) if rt is not None else None
        c = counts.get(d.id, (0, 0, 0, 0, 0, 0))
        bud = B.compute(cfg.slo_error_rate if cfg is not None else None, *c)
        n24 = (
            int(d.inference_count or 0)
            if (d.last_inference_at and _aware(d.last_inference_at) >= now - timedelta(hours=24))
            else 0
        )
        rt_state = rt.status if rt is not None else None
        if rt is not None and p is not None and p.enabled and p.current_replicas == 0:
            rt_state = "scaled_to_zero"
        al = alerts.get(d.id, [])
        slo_state = cfg.slo_state if cfg is not None else "off"
        error_rate = (c[1] / c[0]) if c[0] else None
        out.append(
            {
                "id": d.id,
                "slug": d.endpoint_slug,
                "status": d.status,
                "model": deployment_model_block(db, d),
                "owner": owners.get(d.created_by),
                "mode": cfg.mode if cfg is not None else "in_process",
                "runtime": None
                if rt is None
                else {
                    "id": rt.id,
                    "name": rt.name,
                    "status": rt_state,
                    "min_replicas": rt.min_replicas,
                    "max_replicas": rt.max_replicas,
                    "replicas": p.current_replicas if p is not None else None,
                    "scale_to_zero": rt.scale_to_zero,
                    "on_pool": bool(rt.compute_pool_id),
                    "autoscale_controller": bool(p is not None and p.enabled),
                },
                "slo": {
                    "state": slo_state,
                    "p95_target_ms": cfg.slo_p95_ms if cfg is not None else None,
                    "error_target": cfg.slo_error_rate if cfg is not None else None,
                    "breached_at": _iso(cfg.slo_breached_at) if cfg is not None else None,
                },
                "budget": bud,
                "latency": {"p50_ms": d.p50_latency_ms, "p95_ms": d.p95_latency_ms},
                "traffic": {
                    "requests_30d": c[0],
                    "errors_30d": c[1],
                    "error_rate_30d": error_rate,
                    "requests_24h": n24,
                    "last_inference_at": _iso(d.last_inference_at),
                    "total_requests": int(d.inference_count or 0),
                    "total_errors": int(d.error_count or 0),
                },
                "drift": _drift_cell(windows.get(d.id)),
                "alerts": {
                    "open": len(al),
                    "latest": None
                    if not al
                    else {
                        "id": al[0].id,
                        "name": al[0].rule_name,
                        "metric": al[0].metric,
                        "since": _iso(al[0].first_seen_at),
                    },
                },
                "cost": costs.get(d.id)
                or {"last_30_days": 0.0, "this_month": 0.0, "currency": "USD", "priced": False},
                "rollout_active": d.id in rolling,
                "runbooks": int(rb_n.get(d.id, 0)),
                "workflows": int(wf_n.get(d.id, 0)) + int(wf_n.get(None, 0)),
                "health": health_of(d, slo_state, bud, len(al), rt_state, n24),
            }
        )
    return out


def _sort_value(row: dict[str, Any], key: str) -> Any:
    if key == "slug":
        return row["slug"].lower()
    if key == "health":
        return HEALTH_ORDER.get(row["health"], 9)
    if key == "p95":
        return row["latency"]["p95_ms"]
    if key == "p50":
        return row["latency"]["p50_ms"]
    if key == "error_rate":
        return row["traffic"]["error_rate_30d"]
    if key == "budget":
        return row["budget"]["remaining_pct"]
    if key == "cost":
        return row["cost"]["last_30_days"]
    if key == "drift":
        return row["drift"]["value"]
    if key == "requests":
        return row["traffic"]["requests_30d"]
    if key == "last_inference":
        return row["traffic"]["last_inference_at"]
    if key == "owner":
        return ((row["owner"] or {}).get("name") or "").lower()
    return row["slug"].lower()


def query(
    all_rows: list[dict[str, Any]],
    *,
    q: str | None = None,
    health: set[str] | None = None,
    mode: str | None = None,
    owner_id: str | None = None,
    only_alerting: bool = False,
    sort: str = "health",
    order: str = "asc",
    limit: int = 100,
    offset: int = 0,
) -> dict[str, Any]:
    """Filter, sort and page ``rows``; also returns the facets of the unfiltered fleet."""
    facets: dict[str, int] = {}
    for r in all_rows:
        facets[r["health"]] = facets.get(r["health"], 0) + 1
    needle = (q or "").strip().lower()
    sel = []
    for r in all_rows:
        if (
            needle
            and needle not in r["slug"].lower()
            and needle not in ((r["model"] or {}).get("name") or "").lower()
        ):
            continue
        if health and r["health"] not in health:
            continue
        if mode and r["mode"] != mode:
            continue
        if owner_id and (r["owner"] or {}).get("id") != owner_id:
            continue
        if only_alerting and not r["alerts"]["open"]:
            continue
        sel.append(r)
    key = sort if sort in SORT_KEYS else "health"
    present = [r for r in sel if _sort_value(r, key) is not None]
    absent = [r for r in sel if _sort_value(r, key) is None]
    present.sort(key=lambda r: _sort_value(r, key), reverse=order == "desc")
    sel = present + absent  # a missing value sorts last either way
    total = len(sel)
    page = sel[offset : offset + limit]
    return {
        "items": page,
        "total": total,
        "limit": limit,
        "offset": offset,
        "facets": {"health": facets},
        "summary": {
            "endpoints": len(all_rows),
            "requests_30d": sum(r["traffic"]["requests_30d"] for r in all_rows),
            "errors_30d": sum(r["traffic"]["errors_30d"] for r in all_rows),
            "cost_30d": round(sum(r["cost"]["last_30_days"] for r in all_rows), 4),
            "open_alerts": sum(r["alerts"]["open"] for r in all_rows),
            "slo_breaches": sum(1 for r in all_rows if r["slo"]["state"] == "breach"),
        },
    }
