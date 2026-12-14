"""Notifications: the drift/retrain fan-out seam and per-user email switches.

Drift alerts and retrain decisions
----------------------------------
Webhooks always fire (the workspace's ``WebhookSubscription`` rows decide who
listens). Email is optional at runtime: a mail module registers itself with
:func:`register_email_notifier`; until one does, email delivery reports
``"not_configured"``. Nothing here raises — a notification outage must never
break the drift check or the retrain that triggered it.

Email hook contract: ``notifier(db, kind, payload) -> str`` where ``kind`` is
``"drift_alert"`` or ``"retrain_decision"`` and ``payload`` is the same JSON
dict sent to webhooks. Return a short status (``"sent"``, ``"skipped"``, ...).
Raising is caught and reported as ``"failed: <error>"``.

Per-user email switches
-----------------------
Defaults: only **run failed** is on; run finished and drift alert are opt-in
so a new user is never emailed about routine success. Every entry point is
best-effort: a lookup or send failure is logged and swallowed so it can never
affect a run.
"""

from __future__ import annotations

import importlib
import logging
from collections.abc import Callable
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server import mailer
from pycaret_server.db import (
    Deployment,
    DriftAlert,
    DriftReport,
    Experiment,
    NotificationPreference,
    RetrainDecision,
    Run,
    User,
    get_session,
)

_log = logging.getLogger(__name__)

# ----------------------------------------------------------- fan-out seam

EmailNotifier = Callable[[Session, str, dict[str, Any]], str]

_email_notifier: EmailNotifier | None = None


def register_email_notifier(fn: EmailNotifier | None) -> None:
    """Install (or clear, with ``None``) the email delivery hook."""
    global _email_notifier
    _email_notifier = fn


def _resolve_email_notifier() -> EmailNotifier | None:
    """Return the registered hook, else one exported by an email module.

    The fallback lets a mail module that exposes ``notify(db, kind, payload)``
    work without an explicit registration call.
    """
    if _email_notifier is not None:
        return _email_notifier
    for name in ("pycaret_server.email", "pycaret_server.emails"):
        try:
            mod = importlib.import_module(name)
        except ImportError:
            continue
        fn = getattr(mod, "notify", None)
        if callable(fn):
            return fn  # type: ignore[return-value]
    return None


def _send_email(db: Session, kind: str, payload: dict[str, Any]) -> str:
    notifier = _resolve_email_notifier()
    if notifier is None:
        return "not_configured"
    try:
        return str(notifier(db, kind, payload) or "sent")
    except Exception as exc:  # noqa: BLE001 — best-effort channel
        _log.exception("email notification %s failed", kind)
        return f"failed: {type(exc).__name__}: {exc}"


def _fire_webhook(event_type: str, payload: dict[str, Any]) -> str:
    try:
        from pycaret_server.webhooks import fire_event_async

        fire_event_async(event_type, payload)
        return "queued"
    except Exception as exc:  # noqa: BLE001
        _log.exception("webhook %s fan-out failed", event_type)
        return f"failed: {type(exc).__name__}: {exc}"


def drift_alert_payload(alert: DriftAlert, report: DriftReport | None = None) -> dict[str, Any]:
    """JSON body shared by the ``drift.alert`` webhook and the email hook.

    A superset of the pre-threshold payload (``workspace_id``,
    ``deployment_id``, ``drift_score``, ``drift_status``, ``report_id``) so
    existing subscribers keep working; the per-feature fields are new.
    """
    return {
        "event": "opened",
        "workspace_id": alert.workspace_id,
        "deployment_id": alert.deployment_id,
        "drift_score": report.drift_score if report is not None else None,
        "drift_status": report.drift_status if report is not None else None,
        "alert_id": alert.id,
        "report_id": alert.drift_report_id,
        "status": alert.status,
        "psi_threshold": alert.psi_threshold,
        "max_psi": alert.max_psi,
        "breached_features": list(alert.breached_features or []),
    }


def notify_drift_alert(
    db: Session, alert: DriftAlert, report: DriftReport | None = None
) -> dict[str, str]:
    """Fan a new drift alert out to webhooks and (if configured) email.

    Returns the per-channel outcome, also stamped on ``alert.notifications``
    (the caller commits).
    """
    if report is None and alert.drift_report_id:
        report = db.get(DriftReport, alert.drift_report_id)
    payload = drift_alert_payload(alert, report)
    outcome = {
        "webhook": _fire_webhook("drift.alert", payload),
        "email": _send_email(db, "drift_alert", payload),
    }
    alert.notifications = outcome
    return outcome


def notify_retrain_decision(db: Session, decision: RetrainDecision) -> dict[str, str]:
    """Announce a settled retrain decision (``retrain.decision`` webhook + email)."""
    payload = {
        "workspace_id": decision.workspace_id,
        "deployment_id": decision.deployment_id,
        "decision_id": decision.id,
        "status": decision.status,
        "run_id": decision.run_id,
        "primary_metric": decision.primary_metric,
        "current_value": decision.current_value,
        "candidate_value": decision.candidate_value,
        "margin": decision.margin,
        "margin_type": decision.margin_type,
        "new_pipeline_id": decision.new_pipeline_id,
        "reason": decision.reason,
        "action_notes": decision.action_notes,
    }
    return {
        "webhook": _fire_webhook("retrain.decision", payload),
        "email": _send_email(db, "retrain_decision", payload),
    }


def notify_fairness_flag(db: Session, check: Any) -> dict[str, str]:
    """Announce new fairness flags of a check (`fairness.flag` webhook + email hook)."""
    payload = {
        "workspace_id": check.workspace_id,
        "deployment_id": check.deployment_id,
        "trial_id": check.trial_id,
        "check_id": check.id,
        "status": check.status,
        "rows_scored": check.rows_scored,
        "new_flags": list(check.new_flags or []),
    }
    outcome = {
        "webhook": _fire_webhook("fairness.flag", payload),
        "email": _send_email(db, "fairness_flag", payload),
    }
    check.notifications = outcome
    return outcome


def notify_validation_monitoring(db: Session, payload: dict[str, Any]) -> dict[str, str]:
    """Announce an amber / red monitoring report (``validation.monitoring`` webhook + email)."""
    return {
        "webhook": _fire_webhook("validation.monitoring", payload),
        "email": _send_email(db, "validation_monitoring", payload),
    }


# ------------------------------------------------------- per-user switches

DEFAULT_PREFS: dict[str, bool] = {
    "run_finished": False,
    "run_failed": True,
    "drift_alert": False,
    "cost_alert": True,
}


def get_prefs(db: Session, user_id: str) -> dict[str, bool]:
    """Return the user's switches, falling back to :data:`DEFAULT_PREFS`."""
    row = db.scalar(select(NotificationPreference).where(NotificationPreference.user_id == user_id))
    if row is None:
        return dict(DEFAULT_PREFS)
    return {k: bool(getattr(row, k)) for k in DEFAULT_PREFS}


def set_prefs(db: Session, user_id: str, prefs: dict[str, bool]) -> dict[str, bool]:
    """Upsert the user's switches and commit."""
    row = db.scalar(select(NotificationPreference).where(NotificationPreference.user_id == user_id))
    if row is None:
        row = NotificationPreference(user_id=user_id)
        db.add(row)
    for key in DEFAULT_PREFS:
        if prefs.get(key) is not None:
            setattr(row, key, bool(prefs[key]))
    db.commit()
    return get_prefs(db, user_id)


def _recipient(db: Session, user_id: str | None, pref: str) -> User | None:
    if not user_id:
        return None
    user = db.get(User, user_id)
    if user is None or not user.is_active or user.email.endswith("@invalid"):
        return None
    return user if get_prefs(db, user.id).get(pref) else None


def email_notifier(db: Session, kind: str, payload: dict[str, Any]) -> str:
    """Account-email channel for the fan-out seam (installed by ``create_app``).

    Drift alerts mail the deployment's creator when their ``drift_alert``
    switch is on. The seam calls this once per incident (when the alert
    opens), so a persisting breach never re-mails. Retrain decisions have no
    per-user switch yet and are not emailed.

    Returns ``"sent"`` (queued to the mail pool), ``"skipped"`` (nobody opted
    in, or a kind without email) or ``"not_configured"`` (no SMTP / base URL).
    """
    if not mailer.email_enabled():
        return "not_configured"
    if kind in ("data_source_changed", "data_source_refresh_failed", "data_source_stale"):
        return _email_data_source(db, kind, payload)
    if kind in ("data_contract_breached", "data_contract_recovered"):
        return _email_data_contract(db, kind, payload)
    if kind == "validation_monitoring":
        return _email_validation_monitoring(db, payload)
    if kind == "data_validation_failed":
        return _email_data_validation(db, payload)
    if kind != "drift_alert":
        return "skipped"
    dep = db.get(Deployment, payload.get("deployment_id") or "")
    if dep is None:
        return "skipped"
    user = _recipient(db, dep.created_by, "drift_alert")
    if user is None:
        return "skipped"
    breached = [b for b in payload.get("breached_features") or [] if isinstance(b, dict)]
    subject = f"Drift alert: {dep.endpoint_slug}"
    lines = [
        f"{len(breached)} feature(s) on deployment {dep.endpoint_slug} crossed their "
        "PSI drift threshold."
    ]
    for b in breached[:5]:
        lines.append(f"{b.get('feature')}: PSI {b.get('psi')} (threshold {b.get('threshold')})")
    if len(breached) > 5:
        lines.append(f"... and {len(breached) - 5} more.")
    base = mailer.web_base_url()
    link = f"{base}/deployments/{dep.id}" if base else None
    text, page = mailer.notification_message(
        heading=subject, lines=lines, link=link, link_label="View the deployment"
    )
    mailer.send_async(user.email, subject, text, page)
    return "sent"


def _email_validation_monitoring(db: Session, payload: dict[str, Any]) -> str:
    """Mail the deployment's owner (drift-alert switch) when a monitoring report turns amber or red."""
    dep = db.get(Deployment, payload.get("deployment_id") or "")
    if dep is None:
        return "skipped"
    user = _recipient(db, dep.created_by, "drift_alert")
    if user is None:
        return "skipped"
    overall = str(payload.get("overall") or "")
    subject = f"Model monitoring report: {dep.endpoint_slug} is {overall}"
    lines = [
        f"Monitoring report v{payload.get('version')} of {dep.endpoint_slug} has an overall {overall} light.",
    ]
    for t in (payload.get("tests") or [])[:8]:
        if isinstance(t, dict):
            lines.append(f"{t.get('key')}: {t.get('light')} ({t.get('value')})")
    base = mailer.web_base_url()
    link = f"{base}/deployments/{dep.id}?tab=validation" if base else None
    text, page = mailer.notification_message(
        heading=subject, lines=lines, link=link, link_label="Open the validation tab"
    )
    mailer.send_async(user.email, subject, text, page)
    return "sent"


def _email_data_validation(db: Session, payload: dict[str, Any]) -> str:
    """Mail the person who made a validation suite when new data breaks (or only worries) it."""
    user = db.get(User, payload.get("notify_user_id") or "")
    if user is None or not user.is_active or user.email.endswith("@invalid"):
        return "skipped"
    name = str(payload.get("name") or "data source")
    suite = str(payload.get("suite") or "validation suite")
    failed = payload.get("status") == "fail"
    subject = f"{'Data check failed' if failed else 'Data check warning'}: {name}"
    lines = [
        f"The data of {name} {'does not pass' if failed else 'passes with warnings'} the suite {suite} "
        f"({payload.get('failed', 0)} failed, {payload.get('warned', 0)} warnings; stage "
        f"{str(payload.get('stage') or '').replace('_', ' ')})."
    ]
    for r in [r for r in payload.get("rules") or [] if isinstance(r, dict)][:6]:
        lines.append(f"{r.get('status')}: {r.get('message')}")
    if payload.get("blocked"):
        lines.append("The step that needed this data was not started.")
    base = mailer.web_base_url()
    link = (
        f"{base}/workspaces/{payload.get('workspace_id')}/datasets/{payload.get('data_source_id')}/profile?tab=checks"
        if base
        else None
    )
    text, page = mailer.notification_message(
        heading=subject, lines=lines, link=link, link_label="View the results"
    )
    mailer.send_async(user.email, subject, text, page)
    return "sent"


def _email_data_source(db: Session, kind: str, payload: dict[str, Any]) -> str:
    """Mail the person who set up a data source's auto-refresh when it breaks or its columns change."""
    user = db.get(User, payload.get("notify_user_id") or "")
    if user is None or not user.is_active or user.email.endswith("@invalid"):
        return "skipped"
    name = str(payload.get("name") or "data source")
    if kind == "data_source_stale":
        subject = f"Data is out of date: {name}"
        lines = [
            f"{name} has not been refreshed for {payload.get('age_hours')} hours (its limit is {payload.get('limit_hours')}).",
            "Dashboards that use it show a stale-data badge until it is refreshed.",
        ]
    elif kind == "data_source_refresh_failed":
        subject = f"Data refresh failed: {name}"
        lines = [
            f"The automatic refresh of {name} failed ({payload.get('code') or 'unknown'}).",
            "Your pipelines keep using the last copy until it works again.",
        ]
    else:
        changes = [c for c in payload.get("schema_changes") or [] if isinstance(c, dict)]
        held = payload.get("event") == "held"
        subject = f"Columns changed in {name}"
        lines = [f"The columns of {name} changed ({len(changes)} change(s))."]
        for c in changes[:8]:
            extra = f" -> {c['to_column']}" if c.get("to_column") else ""
            lines.append(f"{c.get('kind')}: {c.get('column')}{extra}")
        if held:
            lines.append("The new data is on hold: nothing trains on it until you accept it.")
    base = mailer.web_base_url()
    link = (
        f"{base}/workspaces/{payload.get('workspace_id')}/datasets/{payload.get('data_source_id')}"
        if base
        else None
    )
    text, page = mailer.notification_message(
        heading=subject, lines=lines, link=link, link_label="Open the data source"
    )
    mailer.send_async(user.email, subject, text, page)
    return "sent"


def _email_data_contract(db: Session, kind: str, payload: dict[str, Any]) -> str:
    """Mail the author of a data contract when it is breached or back to normal."""
    user = db.get(User, payload.get("notify_user_id") or "")
    if user is None or not user.is_active or user.email.endswith("@invalid"):
        return "skipped"
    name = str(payload.get("name") or "dataset")
    if kind == "data_contract_breached":
        subject = f"Data contract breached: {name}"
        lines = [f"The data contract of {name} is not met."]
        for v in [v for v in payload.get("violations") or [] if isinstance(v, dict)][:6]:
            lines.append(f"{v.get('code')}: {v.get('message')}")
    else:
        subject = f"Data contract met again: {name}"
        lines = [f"The data contract of {name} is met again."]
    base = mailer.web_base_url()
    link = (
        f"{base}/workspaces/{payload.get('workspace_id')}/datasets/{payload.get('data_source_id')}" if base else None
    )
    text, page = mailer.notification_message(heading=subject, lines=lines, link=link, link_label="Open the dataset")
    mailer.send_async(user.email, subject, text, page)
    return "sent"


def notify_run_finished(run_id: str) -> None:
    """Email the run's creator when it succeeded/failed, per their switches."""
    if not mailer.email_enabled():
        return
    try:
        with get_session() as db:
            run = db.get(Run, run_id)
            if run is None or run.status not in ("succeeded", "failed"):
                return
            failed = run.status == "failed"
            user = _recipient(db, run.created_by, "run_failed" if failed else "run_finished")
            if user is None:
                return
            exp = db.get(Experiment, run.experiment_id)
            exp_name = exp.name if exp is not None else "your experiment"
            base = mailer.web_base_url()
            link = f"{base}/runs/{run.id}" if base else None
            if failed:
                subject = f"Run failed: {exp_name}"
                lines = [f"A run of {exp_name} failed."]
                if run.error:
                    lines.append(f"Error: {run.error[:300]}")
            else:
                subject = f"Run finished: {exp_name}"
                lines = [f"A run of {exp_name} finished successfully."]
            text, page = mailer.notification_message(
                heading=subject, lines=lines, link=link, link_label="View the run"
            )
            to = user.email
        mailer.send_async(to, subject, text, page)
    except Exception:  # noqa: BLE001 - never let a notification affect the run
        _log.exception("run notification failed for run %s", run_id)


# ------------------------------------------------------- inbox email (inbox-activity)


def send_inbox_email(user: User, heading: str, lines: list[str], link_path: str | None) -> bool:
    """Mail one person an inbox message (instant item or daily digest) through the shared mailer.

    The address rules are the same as for run emails (active account, real address); the
    caller decides whether the person asked for it (inbox preferences). Never raises.
    """
    try:
        if not mailer.email_enabled() or not user.is_active or user.email.endswith("@invalid"):
            return False
        base = mailer.web_base_url()
        link = f"{base}{link_path}" if base and link_path else (base or None)
        text, page = mailer.notification_message(heading=heading, lines=lines, link=link, link_label="Open the inbox")
        mailer.send_async(user.email, heading, text, page)
        return True
    except Exception:  # noqa: BLE001 - email is best effort
        _log.exception("inbox email failed")
        return False
