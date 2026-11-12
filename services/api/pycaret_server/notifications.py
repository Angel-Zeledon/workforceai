"""Notification seam for drift alerts and retrain decisions.

Webhooks always fire (the workspace's ``WebhookSubscription`` rows decide who
listens). Email is optional at runtime: a mail module registers itself with
:func:`register_email_notifier`; until one does, email delivery reports
``"not_configured"``. Nothing here raises — a notification outage must never
break the drift check or the retrain that triggered it.

Email hook contract
-------------------
``notifier(db, kind, payload) -> str`` where ``kind`` is ``"drift_alert"`` or
``"retrain_decision"`` and ``payload`` is the same JSON dict sent to webhooks.
Return a short status (``"sent"``, ``"skipped"``, ...). Raising is caught and
reported as ``"failed: <error>"``.
"""

from __future__ import annotations

import importlib
import logging
from collections.abc import Callable
from typing import Any

from sqlalchemy.orm import Session

from pycaret_server.db import DriftAlert, DriftReport, RetrainDecision

_log = logging.getLogger(__name__)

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
    }
    return {
        "webhook": _fire_webhook("retrain.decision", payload),
        "email": _send_email(db, "retrain_decision", payload),
    }
