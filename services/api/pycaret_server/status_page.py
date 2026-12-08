"""Public service status: a 5-minute probe, 90 days of daily samples, an Atom feed.

Components: ``api`` (the probe itself ran), ``database`` (SELECT 1), ``predictions``
(the object store the models are loaded from answers) and ``training`` (no job has
waited more than 15 minutes in the queue). Only component names and daily
percentages leave the server.
"""

from __future__ import annotations

import logging
import threading
import time
import uuid
from datetime import UTC, datetime, timedelta
from xml.sax.saxutils import escape

from sqlalchemy import select, text

from pycaret_server.db import Job, StatusSample, get_session

_log = logging.getLogger(__name__)

COMPONENTS = ("api", "database", "predictions", "training")
DAYS = 90
QUEUE_WAIT_MINUTES = 15
_lock = threading.Lock()
_last: dict[str, bool] = {}
_last_at = 0.0
_cache: tuple[float, dict] | None = None


def _check_database(db) -> bool:
    db.execute(text("SELECT 1"))
    return True


def _check_predictions() -> bool:
    from pycaret_server.storage import get_object_store

    store = get_object_store()
    uri = store.put_bytes(f"status-probe/{uuid.uuid4().hex}", b"ok")
    try:
        return store.get_bytes(uri) == b"ok"
    finally:
        try:
            store.delete(uri)
        except Exception:  # noqa: BLE001
            _log.debug("status probe object not deleted", exc_info=True)


def _check_training(db) -> bool:
    cutoff = datetime.now(UTC) - timedelta(minutes=QUEUE_WAIT_MINUTES)
    stuck = db.scalar(
        select(Job.id).where(Job.status == "queued", Job.created_at < cutoff).limit(1)
    )
    return stuck is None


def run_probe() -> dict[str, bool]:
    """Check every component once and add the result to today's sample."""
    global _last_at
    results: dict[str, bool] = {"api": True}
    db = get_session()
    try:
        for name, fn in (
            ("database", lambda: _check_database(db)),
            ("predictions", _check_predictions),
            ("training", lambda: _check_training(db)),
        ):
            try:
                results[name] = bool(fn())
            except Exception:  # noqa: BLE001 - a failing check is the answer
                results[name] = False
        day = datetime.now(UTC).strftime("%Y-%m-%d")
        try:
            for name, ok in results.items():
                row = db.scalar(
                    select(StatusSample).where(
                        StatusSample.component == name, StatusSample.day == day
                    )
                )
                if row is None:
                    row = StatusSample(component=name, day=day, checks=0, failures=0)
                    db.add(row)
                row.checks = (row.checks or 0) + 1
                row.failures = (row.failures or 0) + (0 if ok else 1)
            keep = (datetime.now(UTC) - timedelta(days=DAYS + 5)).strftime("%Y-%m-%d")
            for old in db.scalars(select(StatusSample).where(StatusSample.day < keep)):
                db.delete(old)
            db.commit()
        except Exception:  # noqa: BLE001 - the database being down is itself a result
            db.rollback()
            results["database"] = False
    finally:
        db.close()
    with _lock:
        _last.clear()
        _last.update(results)
        _last_at = time.time()
    return results


def _state(ok: bool | None) -> str:
    return "unknown" if ok is None else ("operational" if ok else "degraded")


def report(*, max_age: float = 30.0) -> dict:
    """The public document: now, and 90 days of daily uptime per component."""
    global _cache
    if _cache is not None and time.time() - _cache[0] < max_age:
        return _cache[1]
    if not _last or time.time() - _last_at > 600:
        run_probe()
    start = (datetime.now(UTC) - timedelta(days=DAYS - 1)).strftime("%Y-%m-%d")
    db = get_session()
    try:
        rows = list(db.scalars(select(StatusSample).where(StatusSample.day >= start)))
    finally:
        db.close()
    by: dict[str, dict[str, StatusSample]] = {c: {} for c in COMPONENTS}
    for r in rows:
        if r.component in by:
            by[r.component][r.day] = r
    days = [
        (datetime.now(UTC) - timedelta(days=i)).strftime("%Y-%m-%d") for i in range(DAYS - 1, -1, -1)
    ]
    comps = []
    for c in COMPONENTS:
        series = []
        for day in days:
            s = by[c].get(day)
            if s is None or not s.checks:
                series.append({"day": day, "uptime": None})
            else:
                series.append({"day": day, "uptime": round(100 * (1 - s.failures / s.checks), 2)})
        known = [p["uptime"] for p in series if p["uptime"] is not None]
        comps.append(
            {
                "id": c,
                "state": _state(_last.get(c)),
                "uptime_90d": round(sum(known) / len(known), 2) if known else None,
                "days": series,
            }
        )
    states = {c["state"] for c in comps}
    overall = "degraded" if "degraded" in states else ("unknown" if states == {"unknown"} else "operational")
    doc = {
        "state": overall,
        "updated_at": datetime.now(UTC).isoformat(),
        "components": comps,
    }
    _cache = (time.time(), doc)
    return doc


def reset() -> None:
    global _cache, _last_at
    _cache = None
    _last_at = 0.0
    _last.clear()


def atom_feed(base_url: str = "") -> str:
    """One entry per day where a component failed a check."""
    doc = report()
    incidents: dict[str, list[str]] = {}
    for c in doc["components"]:
        for p in c["days"]:
            if p["uptime"] is not None and p["uptime"] < 100:
                incidents.setdefault(p["day"], []).append(f"{c['id']} ({p['uptime']}%)")
    entries = []
    for day in sorted(incidents, reverse=True)[:50]:
        entries.append(
            "<entry>"
            f"<id>tag:status,{day}</id>"
            f"<title>Degraded service on {day}</title>"
            f"<updated>{day}T23:59:59Z</updated>"
            f"<content type=\"text\">{escape('Some checks failed: ' + ', '.join(incidents[day]))}</content>"
            "</entry>"
        )
    link = f'<link href="{escape(base_url)}/status"/>' if base_url else ""
    return (
        '<?xml version="1.0" encoding="utf-8"?>'
        '<feed xmlns="http://www.w3.org/2005/Atom">'
        "<id>tag:status,feed</id><title>Service status</title>"
        f"{link}<updated>{doc['updated_at']}</updated>"
        + "".join(entries)
        + "</feed>"
    )
