"""Threshold conditions on a metric value, evaluated at each scheduled run.

``{"op": "gt" | "gte" | "lt" | "lte" | "rises_pct" | "falls_pct", "value": x,
"cooldown_minutes": n}``. ``rises_pct`` / ``falls_pct`` compare with the value
of the previous scheduled run (percent change). An alert fires once per breach:
it fires when the condition turns true, not again while it stays true, and
after it turned false it needs ``cooldown_minutes`` since the last firing.
"""

from __future__ import annotations

import math
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import status

from pycaret_server.errors import ApiError

OPS = ("gt", "gte", "lt", "lte", "rises_pct", "falls_pct")
PCT_OPS = ("rises_pct", "falls_pct")
MAX_COOLDOWN_MINUTES = 60 * 24 * 30


def _bad(code: str, message: str, **params: Any) -> ApiError:
    return ApiError(status.HTTP_422_UNPROCESSABLE_ENTITY, code, message, **params)


def normalise(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise _bad("report_alert_invalid", "the alert must be an object")
    op = raw.get("op")
    if op not in OPS:
        raise _bad("report_alert_invalid", "op must be one of " + ", ".join(OPS), field="op")
    value = raw.get("value")
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise _bad("report_alert_invalid", "value must be a number", field="value")
    if op in PCT_OPS and value <= 0:
        raise _bad("report_alert_invalid", "a percent change must be above 0", field="value")
    cooldown = raw.get("cooldown_minutes", 60)
    if isinstance(cooldown, bool) or not isinstance(cooldown, int) or not 0 <= cooldown <= MAX_COOLDOWN_MINUTES:
        raise _bad("report_alert_invalid", "cooldown_minutes must be a whole number", field="cooldown_minutes")
    return {"op": op, "value": float(value), "cooldown_minutes": cooldown}


def change_pct(current: float, previous: float | None) -> float | None:
    """Percent change from ``previous`` (``None`` when there is no usable baseline)."""
    if previous is None or not math.isfinite(previous) or previous == 0:
        return None
    return (current - previous) / abs(previous) * 100.0


def breached(cond: dict[str, Any], value: float | None, previous: float | None) -> bool | None:
    """``True`` / ``False``, or ``None`` when the condition cannot be evaluated now."""
    if value is None or not math.isfinite(value):
        return None
    op, x = cond["op"], float(cond["value"])
    if op == "gt":
        return value > x
    if op == "gte":
        return value >= x
    if op == "lt":
        return value < x
    if op == "lte":
        return value <= x
    pct = change_pct(value, previous)
    if pct is None:
        return None
    return pct >= x if op == "rises_pct" else pct <= -x


def decide(
    cond: dict[str, Any],
    state: dict[str, Any],
    value: float | None,
    previous: float | None,
    now: datetime | None = None,
) -> tuple[bool, dict[str, Any], str]:
    """``(fire, new_state, why)`` for one scheduled run.

    ``why`` is ``fired`` | ``ok`` | ``still_breached`` | ``cooldown`` | ``not_evaluable``.
    """
    now = now or datetime.now(UTC)
    new = dict(state)
    hit = breached(cond, value, previous)
    if hit is None:
        return False, new, "not_evaluable"
    if not hit:
        new["breached"] = False
        return False, new, "ok"
    if state.get("breached"):
        return False, new, "still_breached"
    last = state.get("last_fired_at")
    if last:
        try:
            when = datetime.fromisoformat(last)
            if when.tzinfo is None:
                when = when.replace(tzinfo=UTC)
            if now < when + timedelta(minutes=int(cond.get("cooldown_minutes", 0))):
                return False, new, "cooldown"
        except ValueError:
            pass
    new["breached"] = True
    new["last_fired_at"] = now.isoformat()
    return True, new, "fired"
