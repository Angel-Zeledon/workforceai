"""When a report runs: daily / weekly / monthly / cron (as predictions) or every N minutes."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from apscheduler.triggers.interval import IntervalTrigger
from fastapi import status

from pycaret_server.config import get_settings
from pycaret_server.errors import ApiError
from pycaret_server.pred_schedules import timetable as pred_timetable

MAX_INTERVAL_MINUTES = 7 * 24 * 60


def _bad(code: str, message: str, **params: Any) -> ApiError:
    return ApiError(status.HTTP_422_UNPROCESSABLE_ENTITY, code, message, **params)


def normalise(raw: Any, tz_name: str) -> tuple[dict[str, Any], str]:
    """Validate a timetable and zone; return them in canonical form."""
    if isinstance(raw, dict) and raw.get("frequency") == "interval":
        pred_timetable.zone(tz_name.strip() if isinstance(tz_name, str) else "")
        minutes = raw.get("every_minutes")
        lo = get_settings().report_min_interval_minutes
        if isinstance(minutes, bool) or not isinstance(minutes, int) or not lo <= minutes <= MAX_INTERVAL_MINUTES:
            raise _bad(
                "report_timetable_invalid",
                f"every_minutes must be a whole number from {lo} to {MAX_INTERVAL_MINUTES}",
                lo=lo,
                hi=MAX_INTERVAL_MINUTES,
            )
        return {"frequency": "interval", "every_minutes": minutes}, tz_name.strip()
    return pred_timetable.normalise(raw, tz_name)


def trigger_for(tt: dict[str, Any], tz_name: str):
    if tt["frequency"] == "interval":
        return IntervalTrigger(minutes=int(tt["every_minutes"]), timezone=pred_timetable.zone(tz_name))
    return pred_timetable.trigger_for(tt, tz_name)


def shortest_gap_seconds(tt: dict[str, Any]) -> float | None:
    if tt["frequency"] == "interval":
        return float(tt["every_minutes"]) * 60
    from pycaret_server.billing.account_limits import _shortest_gap

    return _shortest_gap({"cron": pred_timetable.crontab(tt)})


def next_fire(tt: dict[str, Any], tz_name: str, now: datetime | None = None):
    now = now or datetime.now(UTC)
    return trigger_for(tt, tz_name).get_next_fire_time(None, now)
