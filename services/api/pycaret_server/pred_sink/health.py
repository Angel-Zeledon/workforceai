"""Daily model health of a deployment: volume, latency, errors, drift, cost, business outcomes."""

from __future__ import annotations

from collections import defaultdict
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server.db import Deployment, DriftReport, PredictionLog, PredictionOutcome
from pycaret_server.pred_sink.service import HEALTH_COLUMNS

MAX_LOGS = 200_000
SEVERITY = {"none": 0, "mild": 1, "moderate": 2, "severe": 3}
#: What the dashboards and reports can ask for (``measure``) and the column each one reads.
MEASURES = {
    "volume": "rows_scored",
    "requests": "requests",
    "errors": "errors",
    "error_rate": "error_rate",
    "latency_p50": "latency_p50_ms",
    "latency_p95": "latency_p95_ms",
    "drift_score": "drift_score",
    "drift_status": "drift_status",
    "cost": "cost",
    "outcomes": "outcomes",
    "outcome_positive_rate": "outcome_positive_rate",
}


def _pct(values: list[float], q: float) -> float | None:
    if not values:
        return None
    v = sorted(values)
    k = (len(v) - 1) * q
    lo, hi = int(k), min(int(k) + 1, len(v) - 1)
    return round(v[lo] + (v[hi] - v[lo]) * (k - lo), 2)


def _day(dt: datetime) -> str:
    return (dt if dt.tzinfo else dt.replace(tzinfo=UTC)).date().isoformat()


def health_rows(db: Session, d: Deployment, days: int = 90, *, now: datetime | None = None) -> list[dict[str, Any]]:
    """One dict per day (oldest first) with the ``HEALTH_COLUMNS`` keys; days without traffic are kept."""
    now = now or datetime.now(UTC)
    since = now - timedelta(days=days - 1)
    since_day = since.replace(hour=0, minute=0, second=0, microsecond=0)
    per: dict[str, dict[str, Any]] = {}
    for i in range(days):
        day = (since_day + timedelta(days=i)).date().isoformat()
        per[day] = {"requests": 0, "rows": 0, "errors": 0, "lat": [], "drift": [], "status": "none", "cost": None, "out": 0, "pos": 0}
    logs = db.execute(
        select(PredictionLog.created_at, PredictionLog.latency_ms, PredictionLog.status, PredictionLog.n_rows)
        .where(PredictionLog.deployment_id == d.id, PredictionLog.created_at >= since_day)
        .limit(MAX_LOGS)
    ).all()
    for created, latency, st, n in logs:
        p = per.get(_day(created))
        if p is None:
            continue
        p["requests"] += 1
        p["rows"] += int(n or 0)
        if st != "ok":
            p["errors"] += 1
        elif latency is not None:
            p["lat"].append(float(latency))
    for created, score, st in db.execute(
        select(DriftReport.created_at, DriftReport.drift_score, DriftReport.drift_status).where(
            DriftReport.deployment_id == d.id, DriftReport.created_at >= since_day
        )
    ).all():
        p = per.get(_day(created))
        if p is None:
            continue
        p["drift"].append(float(score))
        if SEVERITY.get(st, 0) >= SEVERITY.get(p["status"], 0):
            p["status"] = st
    currency = "USD"
    try:
        from pycaret_server.costs import report as cost_report

        c = cost_report.deployment_cost(db, d.id, now=now)
        currency = c.get("currency") or "USD"
        for row in c.get("days", []):
            if row["date"] in per:
                per[row["date"]]["cost"] = row["cost"]
    except Exception:  # noqa: BLE001 - cost is optional health detail
        pass
    positive = (d.decision_rule or {}).get("positive_class")
    for observed, value in db.execute(
        select(PredictionOutcome.observed_at, PredictionOutcome.value).where(
            PredictionOutcome.deployment_id == d.id, PredictionOutcome.observed_at >= since_day
        )
    ).all():
        p = per.get(_day(observed))
        if p is None:
            continue
        p["out"] += 1
        if positive is not None and str(value) == str(positive):
            p["pos"] += 1
    out = []
    for day, p in per.items():
        out.append(
            {
                "date": day,
                "day": day[5:],
                "requests": p["requests"],
                "rows_scored": p["rows"],
                "errors": p["errors"],
                "error_rate": round(p["errors"] / p["requests"], 4) if p["requests"] else None,
                "latency_p50_ms": _pct(p["lat"], 0.5),
                "latency_p95_ms": _pct(p["lat"], 0.95),
                "drift_score": round(max(p["drift"]), 4) if p["drift"] else None,
                "drift_status": p["status"] if p["drift"] else None,
                "cost": p["cost"],
                "currency": currency,
                "outcomes": p["out"],
                "outcome_positive_rate": round(p["pos"] / p["out"], 4) if p["out"] and positive is not None else None,
            }
        )
    return out


def health_frame(db: Session, d: Deployment, days: int = 90) -> Any:
    import pandas as pd

    return pd.DataFrame(health_rows(db, d, days), columns=HEALTH_COLUMNS)


def kpi(db: Session, d: Deployment, measure: str, days: int = 30) -> dict[str, Any]:
    """The headline number of one measure over the last ``days`` days, plus its daily series."""
    col = MEASURES[measure]
    rows = health_rows(db, d, days)
    series = [{"date": r["date"], "value": r[col]} for r in rows]
    vals = [r[col] for r in rows if r[col] is not None]
    if measure in ("volume", "requests", "errors", "cost", "outcomes"):
        value: Any = round(sum(vals), 4) if vals else 0
    elif measure == "drift_status":
        worst = max((r[col] for r in rows if r[col]), key=lambda s: SEVERITY.get(s, 0), default=None)
        value = worst
    elif measure == "error_rate":
        req = sum(r["requests"] for r in rows)
        value = round(sum(r["errors"] for r in rows) / req, 4) if req else None
    elif measure in ("latency_p50", "latency_p95"):
        value = _pct([float(v) for v in vals], 0.95 if measure == "latency_p95" else 0.5)
    else:
        value = round(sum(vals) / len(vals), 4) if vals else None
    return {"measure": measure, "value": value, "series": series, "days": days}
