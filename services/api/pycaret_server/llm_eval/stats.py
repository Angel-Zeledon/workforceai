"""Aggregates of live traffic for one endpoint (monitoring charts and alerts).

Only ``source == "api"`` rows count: evaluation and LLM-vs runs call the same gateway
path but are not live traffic. Quality rates are computed over the calls that were
inspected (non-stream chat calls), so a stream never lowers them.
"""

from __future__ import annotations

import time
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from pycaret_server.llm_endpoints.models import LlmUsage
from pycaret_server.llm_endpoints.prices import micro_to_usd

#: Percentiles come from the newest rows only, never the whole window.
PCT_WINDOW_ROWS = 20_000
_PCT_TTL = 60.0
ALL = "*"
_cache: dict[tuple[str, int], tuple[float, dict[str, tuple[int, int]]]] = {}


def day_expr(db: Session) -> Any:
    name = db.get_bind().dialect.name
    if name == "postgresql":
        return func.to_char(func.timezone("UTC", LlmUsage.created_at), "YYYY-MM-DD")
    if name == "sqlite":
        return func.strftime("%Y-%m-%d", LlmUsage.created_at)
    return func.date_format(LlmUsage.created_at, "%Y-%m-%d")


def _flag_sum(col: Any) -> Any:
    return func.coalesce(func.sum(case((col.is_(True), 1), else_=0)), 0)


def _inspected(col: Any) -> Any:
    return func.coalesce(func.sum(case((col.is_(None), 0), else_=1)), 0)


def _rate(num: int, den: int) -> float | None:
    return round(100.0 * num / den, 2) if den else None


def _pct(sorted_vals: list[int], q: float) -> int:
    return sorted_vals[min(int(len(sorted_vals) * q), len(sorted_vals) - 1)]


def _daily_percentiles(
    db: Session, endpoint_id: str, days: int, since: datetime, day: Any, use_cache: bool
) -> dict[str, tuple[int, int]]:
    hit = _cache.get((endpoint_id, days)) if use_cache else None
    if hit and time.monotonic() - hit[0] < _PCT_TTL:
        return hit[1]
    rows = db.execute(
        select(day.label("d"), LlmUsage.latency_ms)
        .where(
            LlmUsage.endpoint_id == endpoint_id,
            LlmUsage.source == "api",
            LlmUsage.created_at >= since,
            LlmUsage.status == "ok",
        )
        .order_by(LlmUsage.created_at.desc())
        .limit(PCT_WINDOW_ROWS)
    ).all()
    per: dict[str, list[int]] = {}
    for r in rows:
        per.setdefault(str(r.d), []).append(int(r.latency_ms or 0))
    out = {d: (_pct(sorted(v), 0.5), _pct(sorted(v), 0.95)) for d, v in per.items()}
    everything = sorted(x for v in per.values() for x in v)
    if everything:
        out[ALL] = (_pct(everything, 0.5), _pct(everything, 0.95))
    if use_cache:
        if len(_cache) > 512:
            _cache.clear()
        _cache[(endpoint_id, days)] = (time.monotonic(), out)
    return out


def counts_since(db: Session, endpoint_id: str, since: datetime) -> dict[str, Any]:
    """Totals and rates of live calls since ``since`` (used by the alert check)."""
    r = db.execute(
        select(
            func.count().label("calls"),
            func.coalesce(
                func.sum(case((LlmUsage.status.in_(("ok", "cancelled", "budget")), 0), else_=1)), 0
            ).label("errors"),
            _flag_sum(LlmUsage.empty).label("empty"),
            _inspected(LlmUsage.empty).label("n_empty"),
            _flag_sum(LlmUsage.refusal).label("refusal"),
            _flag_sum(LlmUsage.schema_failed).label("schema"),
            _inspected(LlmUsage.schema_failed).label("n_schema"),
        ).where(
            LlmUsage.endpoint_id == endpoint_id,
            LlmUsage.source == "api",
            LlmUsage.created_at >= since,
        )
    ).one()
    lat = sorted(
        int(v or 0)
        for v in db.scalars(
            select(LlmUsage.latency_ms)
            .where(
                LlmUsage.endpoint_id == endpoint_id,
                LlmUsage.source == "api",
                LlmUsage.created_at >= since,
                LlmUsage.status == "ok",
            )
            .order_by(LlmUsage.created_at.desc())
            .limit(PCT_WINDOW_ROWS)
        )
    )
    calls = int(r.calls)
    return {
        "calls": calls,
        "error_pct": _rate(int(r.errors), calls),
        "empty_pct": _rate(int(r.empty), int(r.n_empty)),
        "refusal_pct": _rate(int(r.refusal), int(r.n_empty)),
        "schema_fail_pct": _rate(int(r.schema), int(r.n_schema)),
        "p95_ms": _pct(lat, 0.95) if lat else None,
    }


def monitor_series(
    db: Session, endpoint_id: str, days: int, *, use_cache: bool = True
) -> dict[str, Any]:
    now = datetime.now(UTC)
    since = (now - timedelta(days=days - 1)).replace(hour=0, minute=0, second=0, microsecond=0)
    day = day_expr(db)
    rows = db.execute(
        select(
            day.label("d"),
            func.count().label("calls"),
            func.coalesce(
                func.sum(case((LlmUsage.status.in_(("ok", "cancelled", "budget")), 0), else_=1)), 0
            ).label("errors"),
            func.coalesce(func.sum(LlmUsage.input_tokens), 0).label("tin"),
            func.coalesce(func.sum(LlmUsage.output_tokens), 0).label("tout"),
            func.coalesce(func.sum(LlmUsage.cost_micro), 0).label("cost"),
            _flag_sum(LlmUsage.empty).label("empty"),
            _inspected(LlmUsage.empty).label("n_empty"),
            _flag_sum(LlmUsage.refusal).label("refusal"),
            _flag_sum(LlmUsage.schema_failed).label("schema"),
            _inspected(LlmUsage.schema_failed).label("n_schema"),
        )
        .where(
            LlmUsage.endpoint_id == endpoint_id,
            LlmUsage.source == "api",
            LlmUsage.created_at >= since,
        )
        .group_by(day)
    ).all()
    pct = _daily_percentiles(db, endpoint_id, days, since, day, use_cache)
    by_day = {str(r.d): r for r in rows}
    series: list[dict[str, Any]] = []
    tot = dict.fromkeys(("calls", "errors", "tin", "tout", "cost", "empty", "n_empty", "refusal", "schema", "n_schema"), 0)
    for i in range(days):
        d = (now - timedelta(days=days - 1 - i)).strftime("%Y-%m-%d")
        r = by_day.get(d)
        p50, p95 = pct.get(d, (None, None))
        if r is None:
            series.append(
                {"day": d, "calls": 0, "errors": 0, "input_tokens": 0, "output_tokens": 0,
                 "cost_usd": 0.0, "p50_latency_ms": None, "p95_latency_ms": None,
                 "empty_rate": None, "refusal_rate": None, "schema_fail_rate": None}
            )  # fmt: skip
            continue
        for k in tot:
            tot[k] += int(getattr(r, k))
        series.append(
            {
                "day": d,
                "calls": int(r.calls),
                "errors": int(r.errors),
                "input_tokens": int(r.tin),
                "output_tokens": int(r.tout),
                "cost_usd": micro_to_usd(int(r.cost)),
                "p50_latency_ms": p50,
                "p95_latency_ms": p95,
                "empty_rate": _rate(int(r.empty), int(r.n_empty)),
                "refusal_rate": _rate(int(r.refusal), int(r.n_empty)),
                "schema_fail_rate": _rate(int(r.schema), int(r.n_schema)),
            }
        )
    p50_all, p95_all = pct.get(ALL, (None, None))
    return {
        "days": days,
        "daily": series,
        "totals": {
            "calls": tot["calls"],
            "errors": tot["errors"],
            "error_rate": _rate(tot["errors"], tot["calls"]),
            "input_tokens": tot["tin"],
            "output_tokens": tot["tout"],
            "cost_usd": micro_to_usd(tot["cost"]),
            "empty_rate": _rate(tot["empty"], tot["n_empty"]),
            "refusal_rate": _rate(tot["refusal"], tot["n_empty"]),
            "schema_fail_rate": _rate(tot["schema"], tot["n_schema"]),
            "inspected_calls": tot["n_empty"],
            "p50_latency_ms": p50_all,
            "p95_latency_ms": p95_all,
        },
    }
