"""After a run: mail the members, fire the signed webhook, tell the owner about failures.

Everything here is best effort and never raises: a mail outage must not turn a
good run into a failed one. Mail goes out one message per recipient (nobody
sees the other addresses), only to eligible workspace members
(``recipients.resolve``), at most ``pred_max_emails_per_day_per_workspace`` a day.
"""

from __future__ import annotations

import logging
import re
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session

from pycaret_server import mailer
from pycaret_server.config import get_settings
from pycaret_server.db import Deployment, PredictionRun, PredictionSchedule, User
from pycaret_server.pred_schedules import limits, recipients

_log = logging.getLogger("pycaret.predsched")

#: A schedule that failed this many runs in a row is paused.
AUTO_PAUSE_AFTER = 10
#: Failures that cannot fix themselves: pause at once.
PAUSE_NOW_CODES = {"pred_owner_gone", "pred_schedule_gone"}


def _slug(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "-", name).strip("-")[:60] or "predictions"


def app_url(sched: PredictionSchedule) -> str | None:
    base = mailer.web_base_url()
    return f"{base}/deployments/{sched.deployment_id}?tab=schedule" if base else None


def webhook_payload(sched: PredictionSchedule, run: PredictionRun) -> dict[str, Any]:
    base = mailer.web_base_url()
    payload: dict[str, Any] = {
        "workspace_id": sched.workspace_id,
        "schedule_id": sched.id,
        "schedule_name": sched.name,
        "deployment_id": sched.deployment_id,
        "run_id": run.id,
        "status": run.status,
        "summary": (run.details or {}).get("summary"),
        "app_url": app_url(sched),
    }
    if run.status == "succeeded":
        # The private link's token is never kept (only its hash), so the payload
        # carries the authenticated download address: call it with an API key.
        payload["download_url"] = f"{base}/api/v1/prediction-runs/{run.id}/download" if base else None
        payload["has_private_link"] = bool(sched.link_token_hash)
    else:
        payload["error_code"] = run.error_code
        payload["error"] = run.error
    return payload


def _summary_lines(sched: PredictionSchedule, run: PredictionRun, dep_slug: str) -> list[str]:
    s = (run.details or {}).get("summary") or {}
    lines = [f"Scheduled prediction '{sched.name}' on {dep_slug} finished."]
    lines.append(f"{s.get('rows_in', 0):,} rows scored.")
    if s.get("filtered"):
        lines.append(f"{s.get('rows_matched', 0):,} rows match your filter.")
    lines.append(f"{s.get('rows_out', 0):,} rows in the attached list.")
    if s.get("change") is not None:
        ch = int(s["change"])
        sign = "+" if ch > 0 else ""
        lines.append(f"Change since the last run: {sign}{ch} (was {s.get('previous_matched')}).")
    if s.get("new_in_list") is not None:
        lines.append(f"{s['new_in_list']} new in the list since the last run.")
    return lines


def send_results(
    session: Session, sched: PredictionSchedule, run: PredictionRun, csv_bytes: bytes | None
) -> dict[str, Any]:
    cfg = ((sched.delivery or {}).get("email")) or {}
    if not cfg.get("enabled"):
        return {"status": "off", "sent": 0}
    if not mailer.email_enabled():
        return {"status": "not_configured", "sent": 0}
    users = recipients.resolve(session, sched.workspace_id, list(cfg.get("user_ids") or []))
    if not users:
        return {"status": "no_recipients", "sent": 0}
    cap = get_settings().pred_max_emails_per_day_per_workspace
    if limits.emails_today(session, sched.workspace_id) + len(users) > cap:
        return {"status": "limit", "sent": 0}
    dep = session.get(Deployment, sched.deployment_id)
    slug = dep.endpoint_slug if dep else "deployment"
    s = (run.details or {}).get("summary") or {}
    attach = (
        csv_bytes is not None
        and len(csv_bytes) <= get_settings().pred_email_attach_max_bytes
        and (run.rows_out or 0) > 0
    )
    lines = _summary_lines(sched, run, slug)
    link = app_url(sched)
    if csv_bytes is not None and not attach and (run.rows_out or 0) > 0:
        mb = len(csv_bytes) / (1024 * 1024)
        lines.append(f"The file ({mb:.1f} MB) is too big to attach: download it from mymlflow.")
    subject = f"{sched.name}: {s.get('rows_out', 0):,} rows"
    if s.get("filtered"):
        subject = f"{sched.name}: {s.get('rows_matched', 0):,} matching rows"
    text, page = mailer.notification_message(
        heading=sched.name, lines=lines, link=link, link_label="Open the results in mymlflow"
    )
    day = datetime.now(UTC).date().isoformat()
    files = [(f"{_slug(sched.name)}-{day}.csv", "text/csv", csv_bytes)] if attach else None
    sent = 0
    for u in users:
        if mailer.send_email(u.email, subject, text, page, attachments=files):
            sent += 1
    return {"status": "sent" if sent else "failed", "sent": sent, "attached": bool(attach)}


def notify_failure(session: Session, sched: PredictionSchedule, run: PredictionRun) -> bool:
    """Mail the owner once per streak of failures."""
    if sched.failure_notified_at is not None or not mailer.email_enabled():
        return False
    owner = session.get(User, sched.created_by) if sched.created_by else None
    if owner is None or not recipients.address_ok(owner):
        return False
    paused = not sched.enabled
    lines = [
        f"The scheduled prediction '{sched.name}' failed.",
        f"Reason: {(run.error or 'unknown')[:300]}",
        "You will not get another email until it works again.",
    ]
    if paused:
        lines.append("It was paused so it does not keep failing. Fix it and turn it back on.")
    text, page = mailer.notification_message(
        heading="A scheduled prediction failed",
        lines=lines,
        link=app_url(sched),
        link_label="Open the schedule",
    )
    ok = mailer.send_email(owner.email, f"Scheduled prediction failed: {sched.name}", text, page)
    if ok:
        sched.failure_notified_at = datetime.now(UTC)
    return ok


def after_run(
    session: Session,
    sched: PredictionSchedule,
    run: PredictionRun,
    csv_bytes: bytes | None,
) -> None:
    details = dict(run.details or {})
    try:
        if run.status == "succeeded":
            sched.consecutive_failures = 0
            sched.failure_notified_at = None
            delivery: dict[str, Any] = {"email": send_results(session, sched, run, csv_bytes)}
            event, wh_on = "prediction.completed", (sched.delivery or {}).get("webhook", {}).get(
                "enabled"
            )
        else:
            sched.consecutive_failures = (sched.consecutive_failures or 0) + 1
            if run.error_code in PAUSE_NOW_CODES or sched.consecutive_failures >= AUTO_PAUSE_AFTER:
                sched.enabled = False
                try:
                    from pycaret_server.pred_schedules import jobs

                    jobs.unschedule(sched.id)
                except Exception:  # noqa: BLE001
                    _log.exception("could not unschedule %s", sched.id)
            delivery = {"failure_email": notify_failure(session, sched, run)}
            event, wh_on = "prediction.failed", (sched.delivery or {}).get("webhook", {}).get(
                "enabled"
            )
        if wh_on:
            try:
                from pycaret_server.webhooks import fire_event

                delivery["webhook"] = {
                    "fired": fire_event(event, webhook_payload(sched, run), actions=False)
                }
            except Exception:  # noqa: BLE001
                _log.exception("prediction webhook failed")
                delivery["webhook"] = {"fired": 0, "error": True}
        details["delivery"] = delivery
    except Exception:  # noqa: BLE001 - delivery must never break the bookkeeping
        _log.exception("delivery of run %s failed", run.id)
    run.details = details
