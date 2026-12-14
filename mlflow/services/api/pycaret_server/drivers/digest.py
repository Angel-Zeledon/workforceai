"""Saved summaries ("digests"): run, deliver and schedule.

A digest re-reads its data source on every run, runs the key-driver analysis,
writes the summary (the workspace's LLM when asked and available, else the
template), keeps the newest result on the row and mails the chosen members.
Mail reuses the scheduled-prediction rules: only workspace members with a
verified address (``pred_schedules.recipients``), one message per person.

Runs happen in the scheduler thread (the analysis is bounded by row and time
caps), or in the request thread for "run now".
"""

from __future__ import annotations

import logging
import time
from datetime import UTC, datetime
from typing import Any

from fastapi import status
from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server import mailer
from pycaret_server.config import get_settings
from pycaret_server.db import DataSource, DriverDigest, User, WorkspaceMember, get_session
from pycaret_server.drivers import analysis, narrative
from pycaret_server.errors import ApiError
from pycaret_server.pred_schedules import recipients, timetable
from pycaret_server.pred_schedules.errors import RunError

_log = logging.getLogger("pycaret.drivers")

SCHEDULER_PREFIX = "drv:"
#: A digest that failed this many runs in a row is paused.
AUTO_PAUSE_AFTER = 5
PAUSE_NOW_CODES = {"drivers_owner_gone", "drivers_source_gone"}
FREQUENCIES = ("daily", "weekly", "monthly")


def _bad(code: str, message: str, **params: Any) -> ApiError:
    return ApiError(status.HTTP_422_UNPROCESSABLE_ENTITY, code, message, **params)


# ------------------------------------------------------------- validation


def normalise_timetable(raw: Any, tz_name: str) -> tuple[dict[str, Any], str]:
    tt, tz = timetable.normalise(raw, tz_name)
    if tt["frequency"] not in FREQUENCIES:
        raise _bad("drivers_timetable_invalid", "pick daily, weekly or monthly", field="frequency")
    return tt, tz


def normalise_delivery(db: Session, workspace_id: str, raw: Any) -> dict[str, Any]:
    if raw is None:
        raw = {}
    if not isinstance(raw, dict):
        raise _bad("drivers_delivery_invalid", "delivery must be an object")
    email = raw.get("email") or {}
    ids = email.get("user_ids") if isinstance(email, dict) else None
    if ids is None:
        ids = []
    if not isinstance(email, dict) or not isinstance(ids, list) or not all(isinstance(i, str) for i in ids):
        raise _bad("drivers_delivery_invalid", "delivery.email.user_ids must be a list of member ids")
    ids = list(dict.fromkeys(ids))
    cap = get_settings().pred_max_recipients
    if len(ids) > cap:
        raise _bad("drivers_too_many_recipients", f"at most {cap} people can get the mail", max=cap)
    ok = {u.id for u in recipients.eligible(db, workspace_id)}
    if any(i not in ok for i in ids):
        raise _bad(
            "drivers_recipient_not_allowed",
            "only workspace members with a verified email can receive the summary",
        )
    enabled = bool(email.get("enabled", bool(ids)))
    if enabled and not ids:
        raise _bad("drivers_recipient_required", "choose at least one workspace member to email")
    return {"email": {"enabled": enabled, "user_ids": ids}}


def check_count(db: Session, workspace_id: str) -> None:
    from sqlalchemy import func

    cap = get_settings().drivers_max_digests_per_workspace
    n = db.scalar(
        select(func.count()).select_from(DriverDigest).where(DriverDigest.workspace_id == workspace_id)
    )
    if (n or 0) >= cap:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "drivers_digest_limit",
            f"this workspace can have at most {cap} saved summaries",
            max=cap,
        )


# --------------------------------------------------------------- running


def _check_owner(db: Session, d: DriverDigest, ds: DataSource) -> None:
    from pycaret_server.api.connections import SQL_RUN_ROLES, SQL_SOURCE_KINDS
    from pycaret_server.api.project_access import READ_ONLY_WORKSPACE_ROLES

    user = db.get(User, d.created_by) if d.created_by else None
    if user is None or not user.is_active:
        raise RunError("the person who created this summary is gone", code="drivers_owner_gone")
    if user.is_superuser:
        return
    m = db.scalar(
        select(WorkspaceMember).where(
            WorkspaceMember.workspace_id == d.workspace_id, WorkspaceMember.user_id == user.id
        )
    )
    if m is None or m.role in READ_ONLY_WORKSPACE_ROLES:
        raise RunError(
            "the person who created this summary can no longer edit this workspace",
            code="drivers_owner_gone",
        )
    if ds.kind in SQL_SOURCE_KINDS and m.role not in SQL_RUN_ROLES:
        raise RunError(
            "the person who created this summary can no longer run queries on this source",
            code="drivers_owner_gone",
        )


def compute(db: Session, d: DriverDigest) -> dict[str, Any]:
    """Read the data, analyse and write the summary. Raises ``RunError`` / ``ApiError``."""
    from pycaret_server.pred_schedules import runner

    ds = db.get(DataSource, d.data_source_id)
    if ds is None or ds.workspace_id != d.workspace_id:
        raise RunError("the data source was deleted", code="drivers_source_gone")
    _check_owner(db, d, ds)
    settings = get_settings()
    df = runner.read_fresh_source(db, ds, d.created_by)
    if len(df) > settings.drivers_max_rows:
        raise RunError(
            "the data has too many rows to analyse",
            code="drivers_too_many_rows",
            max=settings.drivers_max_rows,
        )
    from pycaret_server.metrics import drivers_bridge
    from pycaret_server.metrics.spec import MetricError

    try:
        df, run_cfg, info = drivers_bridge.apply(db, d.workspace_id, d.data_source_id, df, d.config)
    except MetricError as exc:
        slug = str(exc.params.get("slug", ""))[:48]
        if exc.kind == "unsupported":
            raise RunError(
                "the metric of this summary cannot be broken down", code="drivers_metric_unsupported", slug=slug
            ) from exc
        raise RunError(
            "the metric of this summary is not available", code="drivers_metric_unavailable", slug=slug
        ) from exc
    result = analysis.analyze(df, run_cfg, deadline_seconds=settings.drivers_time_limit_seconds)
    if info is not None:
        result["metric_definition"] = info
    fallback = None
    if d.use_llm:
        text, fallback = narrative.llm_narrative(
            db,
            analysis=result,
            lang=d.language,
            workspace_id=d.workspace_id,
            user_id=d.created_by or "",
        )
    else:
        text = narrative.template_narrative(result, d.language)
    return {
        "generated_at": datetime.now(UTC).isoformat(),
        "analysis": result,
        "narrative": text,
        "llm_fallback": fallback,
    }


def app_url(d: DriverDigest) -> str | None:
    base = mailer.web_base_url()
    return f"{base}/workspaces/{d.workspace_id}/datasets/{d.data_source_id}/profile?tab=why" if base else None


_MAIL = {
    "en": {"link": "Open the full analysis in mlflow", "period": "Compared: {cur} against {base}."},
    "es": {"link": "Abre el análisis completo en mlflow", "period": "Comparado: {cur} frente a {base}."},
}


def send_summary(db: Session, d: DriverDigest, latest: dict[str, Any]) -> dict[str, Any]:
    cfg = (d.delivery or {}).get("email") or {}
    if not cfg.get("enabled"):
        return {"status": "off", "sent": 0}
    if not mailer.email_enabled():
        return {"status": "not_configured", "sent": 0}
    users = recipients.resolve(db, d.workspace_id, list(cfg.get("user_ids") or []))
    if not users:
        return {"status": "no_recipients", "sent": 0}
    lang = narrative.norm_lang(d.language)
    a = latest["analysis"]
    lines = [s["text"] for s in latest["narrative"]["sentences"]]
    lines.append(_MAIL[lang]["period"].format(cur=a["current"]["label"], base=a["baseline"]["label"]))
    text, page = mailer.notification_message(
        heading=d.name, lines=lines, link=app_url(d), link_label=_MAIL[lang]["link"]
    )
    sent = sum(1 for u in users if mailer.send_email(u.email, d.name[:150], text, page))
    return {"status": "sent" if sent else "failed", "sent": sent}


def notify_failure(db: Session, d: DriverDigest, code: str | None, message: str) -> bool:
    if d.failure_notified_at is not None or not mailer.email_enabled():
        return False
    owner = db.get(User, d.created_by) if d.created_by else None
    if owner is None or not recipients.address_ok(owner):
        return False
    lines = [
        f"The saved summary '{d.name}' could not be refreshed.",
        f"Reason: {message[:300]}",
        "You will not get another email until it works again.",
    ]
    if not d.enabled:
        lines.append("It was paused so it does not keep failing. Fix it and turn it back on.")
    text, page = mailer.notification_message(
        heading="A saved summary failed", lines=lines, link=app_url(d), link_label="Open the analysis"
    )
    ok = mailer.send_email(owner.email, f"Summary failed: {d.name}"[:150], text, page)
    if ok:
        d.failure_notified_at = datetime.now(UTC)
    return ok


def run(db: Session, d: DriverDigest, trigger: str) -> dict[str, Any]:
    """One run with its bookkeeping (never raises). Returns ``{"status", "error_code"?}``."""
    t0 = time.perf_counter()
    try:
        latest = compute(db, d)
        latest["trigger"] = trigger
        latest["duration_ms"] = int((time.perf_counter() - t0) * 1000)
        d.consecutive_failures = 0
        d.failure_notified_at = None
        d.last_status, d.last_error_code, d.last_error_params = "succeeded", None, None
        latest["delivery"] = {"email": _safe(send_summary, db, d, latest)}
        d.latest = latest
        out = {"status": "succeeded"}
    except (RunError, ApiError) as exc:
        code, params, message = exc.code, dict(exc.params), (
            str(exc) if isinstance(exc, RunError) else str(exc.detail)
        )
        out = _failed(db, d, code, params, message)
    except Exception as exc:  # noqa: BLE001 - a run must never take the scheduler down
        _log.exception("summary %s failed", d.id)
        crash = RunError(f"{type(exc).__name__}", code="drivers_run_failed")
        out = _failed(db, d, crash.code, {}, str(crash))
    d.last_run_at = datetime.now(UTC)
    db.commit()
    return out


def _safe(fn, *args):
    try:
        return fn(*args)
    except Exception:  # noqa: BLE001 - mail trouble must not fail a good run
        _log.exception("delivery of a summary failed")
        return {"status": "failed", "sent": 0}


def _failed(db: Session, d: DriverDigest, code: str, params: dict, message: str) -> dict[str, Any]:
    d.last_status, d.last_error_code, d.last_error_params = "failed", code, params
    d.consecutive_failures = (d.consecutive_failures or 0) + 1
    if code in PAUSE_NOW_CODES or d.consecutive_failures >= AUTO_PAUSE_AFTER:
        d.enabled = False
        unschedule(d.id)
    _safe(notify_failure, db, d, code, message)
    return {"status": "failed", "error_code": code}


# -------------------------------------------------------------- scheduler


def fire(digest_id: str) -> None:
    """A tick of the timetable (never raises)."""
    try:
        with get_session() as db:
            d = db.get(DriverDigest, digest_id)
            if d is None or not d.enabled:
                return
            run(db, d, "schedule")
    except Exception:  # noqa: BLE001
        _log.exception("could not run saved summary %s", digest_id)


def schedule(d: DriverDigest) -> None:
    from pycaret_server.scheduler import get_scheduler

    sch = get_scheduler()
    job_id = SCHEDULER_PREFIX + d.id
    try:
        sch.remove_job(job_id)
    except Exception:  # noqa: BLE001 - not scheduled yet
        pass
    if d.enabled:
        sch.add_job(
            fire,
            trigger=timetable.trigger_for(d.timetable, d.timezone),
            id=job_id,
            kwargs={"digest_id": d.id},
            replace_existing=True,
            misfire_grace_time=3600,
            coalesce=True,
            max_instances=1,
        )


def unschedule(digest_id: str) -> None:
    from pycaret_server.scheduler import get_scheduler

    try:
        get_scheduler().remove_job(SCHEDULER_PREFIX + digest_id)
    except Exception:  # noqa: BLE001
        pass


def unschedule_where(db: Session, clause) -> int:
    """Remove the scheduler jobs of the digests matching ``clause`` (before their rows go)."""
    ids = db.scalars(select(DriverDigest.id).where(clause)).all()
    for i in ids:
        unschedule(i)
    return len(ids)


def register_from_db() -> int:
    n = 0
    with get_session() as s:
        for row in s.scalars(select(DriverDigest).where(DriverDigest.enabled.is_(True))).all():
            try:
                schedule(row)
                n += 1
            except Exception:  # noqa: BLE001
                _log.exception("failed to schedule saved summary %s", row.id)
    return n
