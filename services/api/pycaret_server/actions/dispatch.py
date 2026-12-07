"""Find the rules an event feeds, check the caps, send, and write the delivery log.

Nothing here raises to the caller: an action must never break a run, a drift
check or a retraining. Entry points:

- :func:`dispatch_event` - called by ``webhooks.fire_event`` for every event of a deployment;
- :func:`dispatch_prediction` - called after a scheduled run is committed (it has the result table);
- :func:`send_test` / :func:`retry` - the "send test event" and "retry" buttons.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from typing import Any

import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server.actions import catalog, conditions, limits, payload, senders
from pycaret_server.actions.destinations import resolve
from pycaret_server.actions.errors import ActionError
from pycaret_server.db import (
    ActionDelivery,
    ActionDestination,
    ActionRule,
    Deployment,
    PredictionRun,
    PredictionSchedule,
    get_session,
)

_log = logging.getLogger("pycaret.actions")


def _now() -> datetime:
    return datetime.now(UTC)


def _as_utc(v: datetime | None) -> datetime | None:
    return v.replace(tzinfo=UTC) if v is not None and v.tzinfo is None else v


def _store_payload(data: dict[str, Any], text: str, subject: str, event: str) -> dict[str, Any]:
    return {"event": event, "data": senders.cap_data(data), "text": text, "subject": subject}


def _record(
    db: Session,
    rule: ActionRule,
    dest: ActionDestination | None,
    *,
    event: str,
    status: str,
    stored: dict[str, Any] | None,
    is_test: bool,
    attempts: int = 0,
    http_status: int | None = None,
    error: ActionError | None = None,
) -> ActionDelivery:
    params = dict(error.params) if error else None
    row = ActionDelivery(
        rule_id=rule.id,
        workspace_id=rule.workspace_id,
        deployment_id=rule.deployment_id,
        destination_kind=dest.kind if dest else "webhook",
        event=event,
        status=status,
        attempts=attempts,
        http_status=http_status,
        error_code=error.code if error else None,
        error_params=params,
        payload=stored,
        is_test=is_test,
        finished_at=_now(),
    )
    db.add(row)
    return row


def _send(
    db: Session,
    rule: ActionRule,
    dest: ActionDestination,
    row: ActionDelivery | None,
    *,
    event: str,
    stored: dict[str, Any],
    is_test: bool,
) -> ActionDelivery:
    """Resolve, send with retries, and write the outcome on ``row`` (a new one when ``None``)."""
    if row is None:
        row = _record(db, rule, dest, event=event, status="failed", stored=stored, is_test=is_test)
        db.flush()
    attempts, http_status, err = 0, None, None
    try:
        out = senders.send(
            resolve(dest),
            event=event,
            delivery_id=row.id,
            fired_at=_now().isoformat(),
            data=stored["data"],
            text=stored["text"],
            subject=stored["subject"],
        )
        attempts, http_status = out.attempts, out.http_status
    except ActionError as exc:
        err = exc
        attempts = int(exc.params.get("attempts", 1) or 1)
        http_status = exc.params.get("status") if isinstance(exc.params.get("status"), int) else None
    except Exception:  # noqa: BLE001 - never leak the exception text (it may hold a URL)
        _log.exception("action delivery %s crashed", row.id)
        err = ActionError("the message could not be sent", code="action_failed")
        attempts = 1
    row.status = "failed" if err else "sent"
    row.attempts = (row.attempts or 0) + attempts
    row.http_status = http_status
    row.error_code = err.code if err else None
    row.error_params = {k: v for k, v in err.params.items() if k != "attempts"} if err else None
    row.finished_at = _now()
    if not is_test:
        rule.last_fired_at = _now()
        rule.last_status = row.status
    db.commit()
    return row


def _gate(db: Session, rule: ActionRule, dest: ActionDestination) -> None:
    """Refuse a manual send (test / retry) that an automatic one would not get.

    A disabled destination is a kill switch; the hourly caps and the daily
    email cap count manual sends too, so the buttons cannot be used to get
    around them.
    """
    if not dest.enabled:
        raise ActionError("this destination is turned off", code="action_destination_disabled")
    if limits.workspace_hour_exhausted(db, rule.workspace_id, include_tests=True) or limits.rule_hour_exhausted(
        db, rule.id, include_tests=True
    ):
        raise ActionError("too many messages in the last hour", code="action_rate_limited")
    if dest.kind == "email" and limits.emails_exhausted(db, rule.workspace_id, include_tests=True):
        raise ActionError("the daily email limit of this workspace is reached", code="action_email_limit")


def _fire(
    db: Session,
    rule: ActionRule,
    trigger: str,
    dep: Deployment,
    data: dict[str, Any],
) -> bool:
    """Caps, message, send. ``True`` when a delivery row was written."""
    dest = db.get(ActionDestination, rule.destination_id)
    if dest is None or dest.workspace_id != rule.workspace_id or not dest.enabled:
        return False
    last = _as_utc(rule.last_fired_at)
    if rule.cooldown_minutes and last and _now() - last < timedelta(minutes=rule.cooldown_minutes):
        return False
    text, subject = payload.message(rule, dep, trigger, data, dest.kind)
    stored = _store_payload(data, text, subject, trigger)
    blocked: ActionError | None = None
    if limits.workspace_hour_exhausted(db, rule.workspace_id) or limits.rule_hour_exhausted(db, rule.id):
        blocked = ActionError("too many messages in the last hour", code="action_rate_limited")
    elif dest.kind == "email" and limits.emails_exhausted(db, rule.workspace_id):
        blocked = ActionError("the daily email limit of this workspace is reached", code="action_email_limit")
    if blocked is not None:
        _record(db, rule, dest, event=trigger, status="skipped", stored=stored, is_test=False, error=blocked)
        db.commit()
        return True
    _send(db, rule, dest, None, event=trigger, stored=stored, is_test=False)
    return True


def _rules(db: Session, workspace_id: str, deployment_id: str, trigger: str) -> list[ActionRule]:
    return list(
        db.scalars(
            select(ActionRule).where(
                ActionRule.workspace_id == workspace_id,
                ActionRule.deployment_id == deployment_id,
                ActionRule.trigger == trigger,
                ActionRule.enabled.is_(True),
            )
        ).all()
    )


def dispatch_event(event: str, payload_in: dict[str, Any]) -> int:
    """Rules fed by a webhook event (drift alert, retraining, schedule / prediction failure)."""
    trigger = catalog.EVENT_TO_TRIGGER.get(event)
    ws = (payload_in or {}).get("workspace_id")
    dep_id = (payload_in or {}).get("deployment_id") or (payload_in or {}).get("target_id")
    if not trigger or not ws or not dep_id:
        return 0
    fired = 0
    try:
        with get_session() as db:
            rules = _rules(db, ws, str(dep_id), trigger)
            if not rules:
                return 0
            dep = db.get(Deployment, str(dep_id))
            if dep is None or dep.workspace_id != ws:
                return 0
            for rule in rules:
                try:
                    verdict = conditions.evaluate_event(trigger, dict(rule.condition or {}), payload_in)
                    if not verdict.fire:
                        continue
                    if trigger == "deployment.error":
                        data = payload.error_data(
                            rule,
                            dep,
                            error_code=payload_in.get("error_code"),
                            error=payload_in.get("error"),
                            extra={"source": event},
                        )
                    else:
                        data = payload.event_data(rule, dep, trigger, payload_in)
                    fired += int(_fire(db, rule, trigger, dep, data))
                except Exception:  # noqa: BLE001
                    db.rollback()
                    _log.exception("action rule %s failed", rule.id)
    except Exception:  # noqa: BLE001
        _log.exception("dispatching %s to action rules failed", event)
    return fired


def dispatch_prediction(run_id: str, table: pd.DataFrame | None) -> int:
    """Rules of a finished scheduled run: the result table decides whether they fire."""
    fired = 0
    try:
        with get_session() as db:
            run = db.get(PredictionRun, run_id)
            sched = db.get(PredictionSchedule, run.schedule_id) if run else None
            dep = db.get(Deployment, sched.deployment_id) if sched else None
            if run is None or sched is None or dep is None:
                return 0
            ok = run.status == "succeeded"
            trigger = "prediction.completed" if ok else "deployment.error"
            rules = _rules(db, sched.workspace_id, dep.id, trigger)
            for rule in rules:
                try:
                    cond = dict(rule.condition or {})
                    if ok:
                        if cond.get("schedule_id") and cond["schedule_id"] != sched.id:
                            continue
                        verdict = conditions.evaluate_prediction(cond, table, int(run.rows_out or 0))
                        data = payload.prediction_data(rule, dep, sched, run, table, verdict)
                        if verdict.error is not None:
                            stored = _store_payload(data, "", "", trigger)
                            dest = db.get(ActionDestination, rule.destination_id)
                            _record(
                                db, rule, dest, event=trigger, status="skipped",
                                stored=stored, is_test=False, error=verdict.error,
                            )
                            db.commit()
                            fired += 1
                            continue
                        if not verdict.fire:
                            continue
                    else:
                        data = payload.error_data(
                            rule,
                            dep,
                            error_code=run.error_code,
                            error=run.error,
                            extra={"source": "prediction.failed", "schedule": {"id": sched.id, "name": sched.name}},
                        )
                    fired += int(_fire(db, rule, trigger, dep, data))
                except Exception:  # noqa: BLE001
                    db.rollback()
                    _log.exception("action rule %s failed", rule.id)
    except Exception:  # noqa: BLE001
        _log.exception("dispatching run %s to action rules failed", run_id)
    return fired


def send_test(db: Session, rule: ActionRule) -> ActionDelivery:
    """Deliver a made-up event of the rule's trigger (flagged ``test``) to its destination."""
    dest = db.get(ActionDestination, rule.destination_id)
    dep = db.get(Deployment, rule.deployment_id)
    if dest is None or dep is None:
        raise ActionError("the destination of this rule is gone", code="action_destination_gone")
    _gate(db, rule, dest)
    data = catalog.sample_data(
        rule.trigger, rule_name=rule.name, deployment_id=dep.id, slug=dep.endpoint_slug
    )
    data["workspace_id"] = rule.workspace_id
    data["rule"] = {"id": rule.id, "name": rule.name}
    data["link"] = payload.app_link(dep)
    n = max(0, min(rule.sample_rows, len(data.get("sample") or [])))
    if "sample" in data:
        data["sample"] = data["sample"][:n]
    text, subject = payload.message(rule, dep, rule.trigger, data, dest.kind)
    text = "[TEST] " + text
    stored = _store_payload(data, text, "[TEST] " + subject, rule.trigger)
    return _send(db, rule, dest, None, event=rule.trigger, stored=stored, is_test=True)


def retry(db: Session, row: ActionDelivery) -> ActionDelivery:
    """Send a stored delivery again to the current destination of its rule."""
    rule = db.get(ActionRule, row.rule_id)
    dest = db.get(ActionDestination, rule.destination_id) if rule else None
    if rule is None or dest is None or not row.payload:
        raise ActionError("this delivery cannot be sent again", code="action_retry_impossible")
    if row.status == "skipped" and row.error_code in ("action_rate_limited", "action_email_limit"):
        raise ActionError("a message stopped by a limit is not sent again", code="action_retry_capped")
    _gate(db, rule, dest)
    stored = dict(row.payload)
    if not stored.get("text"):
        raise ActionError("this delivery has no message to send", code="action_retry_impossible")
    row.destination_kind = dest.kind
    return _send(db, rule, dest, row, event=row.event, stored=stored, is_test=bool(row.is_test))


def purge(now: datetime | None = None) -> int:
    """Delete delivery rows older than the retention; returns how many."""
    from pycaret_server.config import get_settings

    cut = (now or _now()) - timedelta(days=get_settings().actions_delivery_retention_days)
    with get_session() as db:
        rows = db.scalars(select(ActionDelivery).where(ActionDelivery.created_at < cut)).all()
        for r in rows:
            db.delete(r)
        db.commit()
        return len(rows)
