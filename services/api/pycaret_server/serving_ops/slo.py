"""Latency / error SLOs of a deployment and their alerts.

A deployment's SLO is a p95 latency target (ms) and/or an error-rate target (0..1)
over a rolling window. The serving tick evaluates it; on a change of state it

- writes a ``slo_breach`` metric point (1 on breach, 0 on recovery), so any existing
  alert rule on that metric (Slack, email, webhook) can page on it, and
- fires the webhooks ``deployment.slo_breached`` / ``deployment.slo_recovered``.

Only online, async, stream and runtime calls count (batch files and scheduled runs have
their own run logs and are not latency-sensitive).
"""

from __future__ import annotations

import logging
import math
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from pycaret_server.db import Deployment, MetricPoint, PredictionLog
from pycaret_server.serving_ops.models import DeploymentServing

_log = logging.getLogger("pycaret.serving_ops.slo")

#: Newest logs read for one evaluation (bounds the work on busy deployments).
MAX_LOGS = 20_000
#: Requests a window needs before a breach can be declared.
MIN_REQUESTS = 20


def percentile(values: list[float], q: float) -> float | None:
    """Nearest-rank percentile (``q`` in 0..1); ``None`` for no values."""
    if not values:
        return None
    s = sorted(values)
    idx = max(0, min(len(s) - 1, math.ceil(q * len(s)) - 1))
    return float(s[idx])


def window_stats(db: Session, deployment_id: str, seconds: int) -> dict[str, Any]:
    """Requests, error rate and p50 / p95 / p99 latency of the last ``seconds``."""
    since = datetime.now(UTC) - timedelta(seconds=seconds)
    rows = db.execute(
        select(PredictionLog.status, PredictionLog.latency_ms)
        .where(
            PredictionLog.deployment_id == deployment_id,
            PredictionLog.created_at >= since,
            or_(PredictionLog.source.is_(None), PredictionLog.source.in_(("async", "stream", "runtime"))),
        )
        .order_by(PredictionLog.created_at.desc())
        .limit(MAX_LOGS)
    ).all()
    n = len(rows)
    errors = sum(1 for st, _ in rows if st != "ok")
    lat = [float(ms) for st, ms in rows if st == "ok" and ms is not None]
    return {
        "requests": n,
        "errors": errors,
        "error_rate": (errors / n) if n else None,
        "p50_ms": percentile(lat, 0.50),
        "p95_ms": percentile(lat, 0.95),
        "p99_ms": percentile(lat, 0.99),
    }


def evaluate(stats: dict[str, Any], p95_target: float | None, error_target: float | None) -> str:
    """``off`` | ``no_data`` | ``ok`` | ``breach``."""
    if p95_target is None and error_target is None:
        return "off"
    if (stats.get("requests") or 0) < MIN_REQUESTS:
        return "no_data"
    p95 = stats.get("p95_ms")
    err = stats.get("error_rate")
    if p95_target is not None and p95 is not None and p95 > p95_target:
        return "breach"
    if error_target is not None and err is not None and err > error_target:
        return "breach"
    return "ok"


def status_block(db: Session, cfg: DeploymentServing | None, deployment_id: str) -> dict[str, Any]:
    """The ``slo`` block of ``GET /deployments/{id}/serving`` (computed live)."""
    window = cfg.slo_window_seconds if cfg is not None else 900
    p95_t = cfg.slo_p95_ms if cfg is not None else None
    err_t = cfg.slo_error_rate if cfg is not None else None
    stats = window_stats(db, deployment_id, window)
    return {
        "state": evaluate(stats, p95_t, err_t),
        "window_seconds": window,
        "requests": stats["requests"],
        "error_rate": stats["error_rate"],
        "p50_ms": stats["p50_ms"],
        "p95_ms": stats["p95_ms"],
        "p99_ms": stats["p99_ms"],
        "targets": {"p95_ms": p95_t, "error_rate": err_t},
        "breached_at": cfg.slo_breached_at.isoformat() if cfg is not None and cfg.slo_breached_at else None,
    }


def check_all(db: Session) -> list[dict[str, Any]]:
    """Evaluate every deployment with an SLO; returns the state changes (and commits)."""
    cfgs = db.scalars(
        select(DeploymentServing).where(
            or_(DeploymentServing.slo_p95_ms.is_not(None), DeploymentServing.slo_error_rate.is_not(None))
        )
    ).all()
    changes: list[dict[str, Any]] = []
    now = datetime.now(UTC)
    for cfg in cfgs:
        d = db.get(Deployment, cfg.deployment_id)
        if d is None or d.status != "active":
            continue
        stats = window_stats(db, d.id, cfg.slo_window_seconds)
        state = evaluate(stats, cfg.slo_p95_ms, cfg.slo_error_rate)
        previous = cfg.slo_state
        cfg.slo_state = state
        cfg.slo_checked_at = now
        if state == "breach" and previous != "breach":
            cfg.slo_breached_at = now
            changes.append(_alert(db, d, cfg, stats, "deployment.slo_breached", 1.0))
        elif previous == "breach" and state == "ok":
            changes.append(_alert(db, d, cfg, stats, "deployment.slo_recovered", 0.0))
    db.commit()
    for ch in changes:
        ch["payload"]["runbooks"] = _runbooks(db, ch["payload"])
        _fire(ch["event"], ch["payload"])
        if ch["event"] == "deployment.slo_breached":
            _start_workflows(db, ch["payload"])
    return changes


def _runbooks(db: Session, payload: dict[str, Any]) -> list[dict[str, Any]]:
    """ops-fleet: the runbooks to open for this breach (rides in the webhook payload)."""
    try:
        from pycaret_server.ops_fleet.runbooks import links_for

        return links_for(db, payload["workspace_id"], payload["deployment_id"], "slo_breach")
    except Exception:  # noqa: BLE001
        _log.debug("runbook lookup failed", exc_info=True)
        return []


def _start_workflows(db: Session, payload: dict[str, Any]) -> None:
    """ops-fleet: pipelines wired to an SLO breach. Never raises."""
    try:
        from pycaret_server.pipedag import triggers as pipedag_triggers

        pipedag_triggers.on_slo_breach(db, payload["workspace_id"], payload["deployment_id"], payload.get("observed"))
    except Exception:  # noqa: BLE001
        db.rollback()
        _log.warning("slo breach workflow hook failed", exc_info=True)


def _alert(
    db: Session, d: Deployment, cfg: DeploymentServing, stats: dict[str, Any], event: str, value: float
) -> dict[str, Any]:
    db.add(
        MetricPoint(
            workspace_id=d.workspace_id,
            deployment_id=d.id,
            metric="slo_breach",
            ts_bucket=datetime.now(UTC).replace(microsecond=0, second=0),
            value=value,
            count=1,
        )
    )
    payload = {
        "workspace_id": d.workspace_id,
        "deployment_id": d.id,
        "endpoint_slug": d.endpoint_slug,
        "window_seconds": cfg.slo_window_seconds,
        "targets": {"p95_ms": cfg.slo_p95_ms, "error_rate": cfg.slo_error_rate},
        "observed": {
            "requests": stats["requests"],
            "error_rate": stats["error_rate"],
            "p50_ms": stats["p50_ms"],
            "p95_ms": stats["p95_ms"],
            "p99_ms": stats["p99_ms"],
        },
    }
    return {"event": event, "payload": payload}


def _fire(event: str, payload: dict[str, Any]) -> None:
    try:
        from pycaret_server.webhooks import fire_event_async

        fire_event_async(event, payload)
    except Exception:  # noqa: BLE001 - alerts are best effort
        _log.warning("webhook %s failed", event, exc_info=True)
