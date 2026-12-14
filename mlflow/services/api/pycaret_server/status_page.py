"""Public service status: a 5-minute prober, 90 days of daily samples, incidents, an Atom feed.

Components (``COMPONENT_ORDER``): ``web`` (the app answers at its public URL), ``api`` (the
database answers), ``predictions`` (the object store the models load from answers),
``training`` (queued jobs are not stuck) and ``email`` (the SMTP server accepts a
connection). ``web`` and ``email`` are only listed when they are configured.

Every probe is read-only and creates no user data. A probe returns ``"up"``,
``"degraded"`` or ``"down"`` (a bool is accepted: True is up, False is down, None is "not
monitored"); the runner measures its latency. One row per component per UTC day keeps
the table tiny; rows older than 90 days are deleted on every probe. Only component ids,
percentages, latencies and incident text written by an admin leave the server.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from xml.sax.saxutils import escape

from sqlalchemy import select, text

from pycaret_server.db import Job, StatusIncident, StatusSample, get_session

_log = logging.getLogger(__name__)

COMPONENT_ORDER = ("web", "api", "predictions", "training", "email")
DAYS = 90
#: Oldest queued job age (minutes) before training is degraded / down.
QUEUE_DEGRADED_MINUTES = 5
QUEUE_DOWN_MINUTES = 15
#: Latency (ms) above which an answering component is "degraded".
SLOW_MS = {"web": 3000, "api": 1000, "predictions": 2000, "email": 5000}
#: A "now" older than this means the prober itself stalled.
STALE_MINUTES = 15
INCIDENT_DAYS = 30
INCIDENT_LIMIT = 20
INCIDENT_STATUSES = ("investigating", "identified", "monitoring", "resolved")
INCIDENT_IMPACTS = ("minor", "major")

_cache: tuple[float, dict] | None = None
_probe_lock = threading.Lock()


# ─────────────────────────────────────────────────────────────── probes


def _probe_api(db) -> str:
    db.execute(text("SELECT 1"))
    return "up"


def _probe_web(db) -> str | None:
    import urllib.request

    from pycaret_server import mailer

    url = mailer.web_base_url()
    if not url:
        return None
    req = urllib.request.Request(url, headers={"User-Agent": "mymlflow-status-probe"})
    with urllib.request.urlopen(req, timeout=3) as resp:  # noqa: S310 - admin-set base URL
        resp.read(1)
        return "up" if resp.status < 500 else "down"


def _probe_predictions(db) -> str:
    from pycaret_server import serving
    from pycaret_server.storage import get_object_store

    serving.get_registry()
    # Read-only: the answer (even "not found") shows the store is reachable.
    get_object_store().exists("status-probe/none")
    return "up"


def _probe_training(db) -> str:
    oldest = db.scalar(
        select(Job.created_at).where(Job.status == "queued").order_by(Job.created_at).limit(1)
    )
    if oldest is None:
        return "up"
    if oldest.tzinfo is None:
        oldest = oldest.replace(tzinfo=UTC)
    age = datetime.now(UTC) - oldest
    if age >= timedelta(minutes=QUEUE_DOWN_MINUTES):
        return "down"
    return "degraded" if age >= timedelta(minutes=QUEUE_DEGRADED_MINUTES) else "up"


def _probe_email(db) -> str | None:
    import smtplib

    from pycaret_server.config import get_settings

    s = get_settings()
    if not s.smtp_host:
        return None
    cls = smtplib.SMTP_SSL if s.smtp_ssl else smtplib.SMTP
    client = cls(s.smtp_host, s.smtp_port, timeout=5)
    try:
        client.ehlo()
    finally:
        try:
            client.quit()
        except Exception:  # noqa: BLE001
            client.close()
    return "up"


#: name -> probe(db). Tests replace entries with fakes.
PROBES: dict[str, Callable] = {
    "web": _probe_web,
    "api": _probe_api,
    "predictions": _probe_predictions,
    "training": _probe_training,
    "email": _probe_email,
}


def _normalise(raw) -> str | None:
    if raw is None:
        return None
    if raw is True:
        return "up"
    if raw is False:
        return "down"
    return raw if raw in ("up", "degraded", "down") else "down"


def _run_one(name: str, fn: Callable, db) -> tuple[str | None, int]:
    t0 = time.perf_counter()
    try:
        state = _normalise(fn(db))
    except Exception:  # noqa: BLE001 - a failing check is the answer
        state = "down"
    ms = int((time.perf_counter() - t0) * 1000)
    if state == "up" and ms > SLOW_MS.get(name, 10**9):
        state = "degraded"
    return state, ms


def run_probe() -> dict[str, str]:
    """Check every component once, add it to today's sample, prune past 90 days."""
    results: dict[str, tuple[str, int]] = {}
    with _probe_lock:
        db = get_session()
        try:
            for name in COMPONENT_ORDER:
                state, ms = _run_one(name, PROBES[name], db)
                if state is not None:
                    results[name] = (state, ms)
            try:
                _record(db, results)
            except Exception:  # noqa: BLE001 - the database being down is itself a result
                db.rollback()
        finally:
            db.close()
    reset()
    return {k: v[0] for k, v in results.items()}


def _record(db, results: dict[str, tuple[str, int]]) -> None:
    now = datetime.now(UTC)
    day = now.strftime("%Y-%m-%d")
    for name, (state, ms) in results.items():
        row = db.scalar(
            select(StatusSample).where(StatusSample.component == name, StatusSample.day == day)
        )
        if row is None:
            row = StatusSample(component=name, day=day, checks=0, failures=0)
            db.add(row)
        row.checks = (row.checks or 0) + 1
        row.failures = (row.failures or 0) + (state == "down")
        row.degraded = (row.degraded or 0) + (state == "degraded")
        row.latency_ms_sum = (row.latency_ms_sum or 0) + ms
        row.latency_ms_max = max(row.latency_ms_max or 0, ms)
        row.last_state, row.last_latency_ms, row.last_at = state, ms, now
    prune(db)
    db.commit()


def prune(db, *, today: datetime | None = None) -> int:
    """Delete samples older than the 90 days the page shows."""
    today = today or datetime.now(UTC)
    oldest = (today - timedelta(days=DAYS - 1)).strftime("%Y-%m-%d")
    n = 0
    for old in db.scalars(select(StatusSample).where(StatusSample.day < oldest)):
        db.delete(old)
        n += 1
    return n


# ─────────────────────────────────────────────────────────────── report


def _day_state(row: StatusSample | None) -> str | None:
    if row is None or not row.checks:
        return None
    if row.failures:
        return "down"
    return "degraded" if row.degraded else "up"


def _incident_doc(inc: StatusIncident) -> dict:
    return {
        "id": inc.id,
        "title": {"en": inc.title_en, "es": inc.title_es},
        "impact": inc.impact,
        "status": inc.status,
        "components": list(inc.components or []),
        "created_at": _aware(inc.created_at).isoformat(),
        "resolved_at": _aware(inc.resolved_at).isoformat() if inc.resolved_at else None,
        "updates": [
            {
                "status": u.status,
                "message": {"en": u.message_en, "es": u.message_es},
                "at": _aware(u.created_at).isoformat(),
            }
            for u in inc.updates
        ],
    }


def recent_incidents(db) -> list[StatusIncident]:
    """Open incidents plus the ones resolved in the last 30 days, newest first."""
    since = datetime.now(UTC) - timedelta(days=INCIDENT_DAYS)
    rows = db.scalars(select(StatusIncident).order_by(StatusIncident.created_at.desc()))
    out = []
    for inc in rows:
        when = inc.resolved_at or inc.created_at
        if when.tzinfo is None:
            when = when.replace(tzinfo=UTC)
        if inc.status != "resolved" or when >= since:
            out.append(inc)
        if len(out) >= INCIDENT_LIMIT:
            break
    return out


def _stale(now_at: datetime | None) -> bool:
    if now_at is None:
        return True
    if now_at.tzinfo is None:
        now_at = now_at.replace(tzinfo=UTC)
    return datetime.now(UTC) - now_at > timedelta(minutes=STALE_MINUTES)


def report(*, max_age: float = 30.0) -> dict:
    """The public document: now, 90 days of daily uptime per component, incidents."""
    global _cache
    if _cache is not None and time.time() - _cache[0] < max_age:
        return _cache[1]
    start = (datetime.now(UTC) - timedelta(days=DAYS - 1)).strftime("%Y-%m-%d")
    db = get_session()
    try:
        rows = list(db.scalars(select(StatusSample).where(StatusSample.day >= start)))
        newest = max((r.last_at for r in rows if r.last_at), default=None, key=_aware)
        if _stale(newest):
            db.close()
            run_probe()
            db = get_session()
            rows = list(db.scalars(select(StatusSample).where(StatusSample.day >= start)))
        incidents = [_incident_doc(i) for i in recent_incidents(db)]
    finally:
        db.close()
    by: dict[str, dict[str, StatusSample]] = {c: {} for c in COMPONENT_ORDER}
    for r in rows:
        if r.component in by:
            by[r.component][r.day] = r
    days = [
        (datetime.now(UTC) - timedelta(days=i)).strftime("%Y-%m-%d") for i in range(DAYS - 1, -1, -1)
    ]
    comps = []
    for c in COMPONENT_ORDER:
        if not by[c]:
            continue  # not monitored (web without a public URL, email without SMTP)
        series, checks, down = [], 0, 0
        for day in days:
            s = by[c].get(day)
            if s is None or not s.checks:
                series.append({"day": day, "uptime": None, "state": None})
            else:
                series.append(
                    {
                        "day": day,
                        "uptime": round(100 * (1 - s.failures / s.checks), 2),
                        "state": _day_state(s),
                    }
                )
                checks += s.checks
                down += s.failures
        latest = max(by[c].values(), key=lambda r: _aware(r.last_at))
        fresh = not _stale(latest.last_at)
        comps.append(
            {
                "id": c,
                "state": _public_state(latest.last_state if fresh and latest.last_state else "unknown"),
                "latency_ms": latest.last_latency_ms if fresh else None,
                "uptime_90d": round(100 * (1 - down / checks), 2) if checks else None,
                "days": series,
            }
        )
    doc = {
        "state": _overall([c["state"] for c in comps]),
        "updated_at": datetime.now(UTC).isoformat(),
        "components": comps,
        "incidents": incidents,
    }
    _cache = (time.time(), doc)
    return doc


def _aware(dt: datetime | None) -> datetime:
    if dt is None:
        return datetime.min.replace(tzinfo=UTC)
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def _overall(states: list[str]) -> str:
    s = set(states)
    if "down" in s:
        return "down"
    if "degraded" in s:
        return "degraded"
    if not s or s == {"unknown"}:
        return "unknown"
    return "operational"


def _public_state(state: str) -> str:
    return "operational" if state == "up" else state


def reset() -> None:
    """Drop the cached document (after a probe or an incident change)."""
    global _cache
    _cache = None


# ─────────────────────────────────────────────────────────────── feed

_FEED_TEXT = {
    "en": ("Service status", "Impact", "Components"),
    "es": ("Estado del servicio", "Impacto", "Componentes"),
}


def atom_feed(base_url: str = "", lang: str = "en") -> str:
    """One entry per recent incident, with its update timeline (``lang`` en or es)."""
    lang = "es" if lang == "es" else "en"
    title, impact_label, comps_label = _FEED_TEXT[lang]
    doc = report()
    entries = []
    for inc in doc["incidents"]:
        last = inc["updates"][-1]["at"] if inc["updates"] else inc["created_at"]
        lines = [f"{u['at'][:16].replace('T', ' ')} UTC - {u['status']}: {u['message'][lang]}" for u in reversed(inc["updates"])]
        lines.append(f"{impact_label}: {inc['impact']}. {comps_label}: {', '.join(inc['components']) or '-'}")
        entries.append(
            "<entry>"
            f"<id>tag:status,incident,{escape(inc['id'])}</id>"
            f"<title>{escape(inc['title'][lang])} [{escape(inc['status'])}]</title>"
            f"<published>{escape(inc['created_at'])}</published>"
            f"<updated>{escape(last)}</updated>"
            f'<content type="text">{escape(chr(10).join(lines))}</content>'
            "</entry>"
        )
    link = f'<link href="{escape(base_url)}/status"/>' if base_url else ""
    return (
        '<?xml version="1.0" encoding="utf-8"?>'
        f'<feed xmlns="http://www.w3.org/2005/Atom" xml:lang="{lang}">'
        f"<id>tag:status,feed,{lang}</id><title>{title}</title>"
        f"{link}<updated>{doc['updated_at']}</updated>" + "".join(entries) + "</feed>"
    )
