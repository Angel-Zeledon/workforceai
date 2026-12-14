"""Error budgets and burn rates of deployments with an error-rate SLO.

The SLO's ``slo_error_rate`` is the share of requests allowed to fail. Over a 30 day window the
*budget* is ``target * requests`` failures; ``consumed`` is the failures seen. The *burn rate* of a
shorter window is its error rate divided by the target (1.0 = spending exactly the budget; 14.4 for
an hour burns 2% of a 30 day budget). The state follows the multi-window rule: ``critical`` when both
the 1 h and 6 h burn are at least 14.4, ``warning`` when the 6 h burn is at least 6, ``exhausted``
when the budget is spent.

One grouped SQL query serves a whole fleet (rows are counted by the database, never loaded).
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import case, func, or_, select
from sqlalchemy.orm import Session

from pycaret_server.db import PredictionLog

BUDGET_DAYS = 30
FAST_BURN = 14.4
SLOW_BURN = 6.0
_SOURCES = ("async", "stream", "runtime")


def compute(
    target: float | None, n30: int, e30: int, n6: int, e6: int, n1: int, e1: int
) -> dict[str, Any]:
    """The budget block for one deployment from its request / error counts."""
    out: dict[str, Any] = {
        "window_days": BUDGET_DAYS,
        "target_error_rate": target,
        "requests": n30,
        "errors": e30,
        "allowed_errors": None,
        "remaining_pct": None,
        "burn_1h": None,
        "burn_6h": None,
        "state": "no_slo",
    }
    if target is None:
        return out
    if n30 == 0:
        out["state"] = "no_data"
        return out
    allowed = target * n30
    out["allowed_errors"] = round(allowed, 3)
    if allowed > 0:
        out["remaining_pct"] = round(max(-100.0, (1.0 - e30 / allowed) * 100.0), 2)
    else:
        out["remaining_pct"] = 100.0 if e30 == 0 else -100.0
    if target > 0:
        out["burn_1h"] = round((e1 / n1) / target, 3) if n1 else None
        out["burn_6h"] = round((e6 / n6) / target, 3) if n6 else None
    b1, b6 = out["burn_1h"], out["burn_6h"]
    if out["remaining_pct"] is not None and out["remaining_pct"] <= 0:
        out["state"] = "exhausted"
    elif b1 is not None and b6 is not None and b1 >= FAST_BURN and b6 >= FAST_BURN:
        out["state"] = "critical"
    elif b6 is not None and b6 >= SLOW_BURN:
        out["state"] = "warning"
    else:
        out["state"] = "ok"
    return out


def counts(
    db: Session, deployment_ids: list[str], *, now: datetime | None = None
) -> dict[str, tuple[int, int, int, int, int, int]]:
    """``deployment id -> (n30, e30, n6, e6, n1, e1)`` for the deployments that had traffic."""
    if not deployment_ids:
        return {}
    now = now or datetime.now(UTC)
    t30 = now - timedelta(days=BUDGET_DAYS)
    t6 = now - timedelta(hours=6)
    t1 = now - timedelta(hours=1)
    bad = PredictionLog.status != "ok"

    def n(since: datetime):  # noqa: ANN202
        return func.coalesce(func.sum(case((PredictionLog.created_at >= since, 1), else_=0)), 0)

    def e(since: datetime):  # noqa: ANN202
        return func.coalesce(
            func.sum(case(((PredictionLog.created_at >= since) & bad, 1), else_=0)), 0
        )

    rows = db.execute(
        select(PredictionLog.deployment_id, n(t30), e(t30), n(t6), e(t6), n(t1), e(t1))
        .where(
            PredictionLog.deployment_id.in_(deployment_ids),
            PredictionLog.created_at >= t30,
            or_(PredictionLog.source.is_(None), PredictionLog.source.in_(_SOURCES)),
        )
        .group_by(PredictionLog.deployment_id)
    ).all()
    return {r[0]: tuple(int(x) for x in r[1:]) for r in rows}  # type: ignore[misc]


def for_deployment(
    db: Session, deployment_id: str, target: float | None, *, now: datetime | None = None
) -> dict[str, Any]:
    c = counts(db, [deployment_id], now=now).get(deployment_id, (0, 0, 0, 0, 0, 0))
    return compute(target, *c)
