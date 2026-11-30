"""When a scheduled prediction runs: daily / weekly / monthly at an hour, or cron.

The timetable is stored as the user typed it plus an IANA time zone; the
trigger is built from both, so "every Monday at 08:00" stays at 08:00 local
time across daylight-saving changes.
"""

from __future__ import annotations

from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from apscheduler.triggers.cron import CronTrigger
from fastapi import status

from pycaret_server.errors import ApiError

FREQUENCIES = ("daily", "weekly", "monthly", "cron")
_DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
MAX_CRON_CHARS = 120


def _bad(code: str, message: str, **params: Any) -> ApiError:
    return ApiError(status.HTTP_422_UNPROCESSABLE_ENTITY, code, message, **params)


def _int(value: Any, lo: int, hi: int, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not lo <= value <= hi:
        raise _bad(
            "pred_timetable_invalid",
            f"{field} must be a whole number from {lo} to {hi}",
            field=field,
            lo=lo,
            hi=hi,
        )
    return value


def zone(name: str) -> ZoneInfo:
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError, OSError) as exc:
        raise _bad(
            "pred_timezone_unknown", f"unknown time zone {name!r}", timezone=str(name)[:64]
        ) from exc


def normalise(timetable: dict[str, Any], tz_name: str) -> tuple[dict[str, Any], str]:
    """Validate ``timetable`` and ``tz_name``; return them in canonical form."""
    if not isinstance(timetable, dict):
        raise _bad("pred_timetable_invalid", "the timetable must be an object", field="timetable")
    if not isinstance(tz_name, str) or not tz_name.strip() or len(tz_name) > 64:
        raise _bad("pred_timezone_unknown", "unknown time zone", timezone=str(tz_name)[:64])
    zone(tz_name.strip())
    freq = timetable.get("frequency")
    if freq not in FREQUENCIES:
        raise _bad(
            "pred_timetable_invalid",
            "frequency must be daily, weekly, monthly or cron",
            field="frequency",
        )
    if freq == "cron":
        expr = timetable.get("cron")
        if not isinstance(expr, str) or not expr.strip() or len(expr) > MAX_CRON_CHARS:
            raise _bad("pred_timetable_invalid", "cron must be a crontab text", field="cron")
        try:
            CronTrigger.from_crontab(expr.strip(), timezone=zone(tz_name))
        except ValueError as exc:
            raise _bad(
                "pred_cron_invalid", f"not a valid crontab expression: {exc}", cron=expr[:MAX_CRON_CHARS]
            ) from exc
        return {"frequency": "cron", "cron": expr.strip()}, tz_name.strip()
    out: dict[str, Any] = {
        "frequency": freq,
        "hour": _int(timetable.get("hour", 8), 0, 23, "hour"),
        "minute": _int(timetable.get("minute", 0), 0, 59, "minute"),
    }
    if freq == "weekly":
        out["weekday"] = _int(timetable.get("weekday", 0), 0, 6, "weekday")
    if freq == "monthly":
        # Up to 28 so every month has the day.
        out["day"] = _int(timetable.get("day", 1), 1, 28, "day")
    return out, tz_name.strip()


def crontab(timetable: dict[str, Any]) -> str:
    """The crontab text of a canonical timetable."""
    if timetable["frequency"] == "cron":
        return str(timetable["cron"])
    m, h = timetable["minute"], timetable["hour"]
    if timetable["frequency"] == "daily":
        return f"{m} {h} * * *"
    if timetable["frequency"] == "weekly":
        return f"{m} {h} * * {_DAYS[timetable['weekday']]}"
    return f"{m} {h} {timetable['day']} * *"


def trigger_for(timetable: dict[str, Any], tz_name: str) -> CronTrigger:
    return CronTrigger.from_crontab(crontab(timetable), timezone=zone(tz_name))


def next_fire(timetable: dict[str, Any], tz_name: str, now=None):
    """The next run time (timezone-aware), or ``None``."""
    from datetime import UTC, datetime

    now = now or datetime.now(UTC)
    return trigger_for(timetable, tz_name).get_next_fire_time(None, now)
