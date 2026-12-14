"""After a run: mail the recipients, fire the signed webhook event, tell the owner about failures.

Best effort and never raising: a mail outage must not turn a good run into a failed
one. Mail goes out one message per recipient, only to eligible workspace members
(``pred_schedules.recipients``), at most ``report_max_emails_per_day_per_workspace``
a day. The webhook goes through ``webhooks.fire_event`` to the workspace's
subscriptions (egress / SSRF checks, HMAC signature, retries live there).
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session

from pycaret_server import mailer
from pycaret_server.analyst_reports import limits, render
from pycaret_server.analyst_reports.sources import ReportContent
from pycaret_server.config import get_settings
from pycaret_server.db import ReportRun, ReportSchedule, User
from pycaret_server.pred_schedules import recipients

_log = logging.getLogger("pycaret.reports")

EVENT_DELIVERED = "report.delivered"
EVENT_ALERT = "report.alert"
EVENT_FAILED = "report.failed"
WEBHOOK_ROWS = 50


def webhook_payload(
    sched: ReportSchedule,
    run: ReportRun,
    content: ReportContent | None,
    *,
    alert_text: str | None = None,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "workspace_id": sched.workspace_id,
        "schedule_id": sched.id,
        "schedule_name": sched.name,
        "run_id": run.id,
        "status": run.status,
        "trigger": run.trigger,
        "mode": sched.mode,
        "app_url": render.app_url(sched.workspace_id),
    }
    if run.status == "succeeded" and content is not None:
        payload.update(
            {
                "title": content.title,
                "value": run.value,
                "previous_value": run.previous_value,
                "unit": content.unit,
                "currency": content.currency,
                "definition": content.definition,
                "columns": content.columns,
                "rows": content.rows[:WEBHOOK_ROWS],
                "row_count": len(content.rows),
                "alert": ({"condition": sched.alert, "text": alert_text} if alert_text else None),
            }
        )
    else:
        payload["error_code"] = run.error_code
        payload["error"] = run.error
    return payload


def send_email(
    db: Session,
    sched: ReportSchedule,
    content: ReportContent,
    *,
    alert_text: str | None,
) -> dict[str, Any]:
    cfg = ((sched.delivery or {}).get("email")) or {}
    if not cfg.get("enabled"):
        return {"status": "off", "sent": 0, "to": []}
    if not mailer.email_enabled():
        return {"status": "not_configured", "sent": 0, "to": []}
    users = recipients.resolve(db, sched.workspace_id, list(cfg.get("user_ids") or []))
    if not users:
        return {"status": "no_recipients", "sent": 0, "to": []}
    cap = get_settings().report_max_emails_per_day_per_workspace
    if limits.emails_today(db, sched.workspace_id) + len(users) > cap:
        return {"status": "limit", "sent": 0, "to": []}
    s = get_settings()
    csv = render.csv_bytes(content) if content.rows else None
    attach = csv is not None and len(csv) <= s.pred_email_attach_max_bytes
    subject, text, page = render.build_message(
        name=sched.name,
        workspace_id=sched.workspace_id,
        content=content,
        lang=sched.language,
        alert_text=alert_text,
        csv=csv,
        attached=attach,
        max_rows=s.report_email_rows,
    )
    day = datetime.now(UTC).date().isoformat()
    files = [(f"{render.slug(sched.name)}-{day}.csv", "text/csv", csv)] if attach and csv is not None else None
    sent: list[str] = []
    for u in users:
        if mailer.send_email(u.email, subject, text, page, attachments=files):
            sent.append(u.email)
    return {"status": "sent" if sent else "failed", "sent": len(sent), "to": sent, "attached": bool(files)}


def send_webhook(
    sched: ReportSchedule,
    run: ReportRun,
    content: ReportContent | None,
    event: str,
    alert_text: str | None = None,
) -> dict[str, Any]:
    if not ((sched.delivery or {}).get("webhook") or {}).get("enabled"):
        return {"status": "off", "fired": 0}
    try:
        from pycaret_server.webhooks import fire_event

        n = fire_event(event, webhook_payload(sched, run, content, alert_text=alert_text), actions=False)
        return {"status": "sent" if n else "no_subscribers", "fired": n, "event": event}
    except Exception:  # noqa: BLE001
        _log.exception("report webhook failed")
        return {"status": "failed", "fired": 0, "event": event}


def deliver_success(
    db: Session,
    sched: ReportSchedule,
    run: ReportRun,
    content: ReportContent,
    *,
    alert_text: str | None,
    event: str,
) -> dict[str, Any]:
    out: dict[str, Any] = {}
    try:
        out["email"] = send_email(db, sched, content, alert_text=alert_text)
    except Exception:  # noqa: BLE001
        _log.exception("report mail failed")
        out["email"] = {"status": "failed", "sent": 0, "to": []}
    out["webhook"] = send_webhook(sched, run, content, event, alert_text)
    return out


def notify_failure(db: Session, sched: ReportSchedule, run: ReportRun) -> bool:
    """Mail the owner once per streak of failures."""
    if sched.failure_notified_at is not None or not mailer.email_enabled():
        return False
    owner = db.get(User, sched.created_by) if sched.created_by else None
    if owner is None or not recipients.address_ok(owner):
        return False
    lang = sched.language
    lines = [
        render.tr(lang, "fail_l1", name=sched.name),
        render.tr(lang, "fail_l2", reason=(run.error or "unknown")[:300]),
        render.tr(lang, "fail_l3"),
    ]
    if not sched.enabled:
        lines.append(render.tr(lang, "fail_l4"))
    text, page = mailer.notification_message(
        heading=render.tr(lang, "fail_head"),
        lines=lines,
        link=render.app_url(sched.workspace_id),
        link_label=render.tr(lang, "open"),
    )
    ok = mailer.send_email(owner.email, render.tr(lang, "fail_subject", name=sched.name), text, page)
    if ok:
        sched.failure_notified_at = datetime.now(UTC)
    return ok
