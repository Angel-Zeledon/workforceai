"""Threshold alerts on the metrics of live runs.

A rule watches one metric key (of every run of a workspace, one project or one experiment) and trips
when ``consecutive`` points in a row are past the threshold (``gt``, ``gte``, ``lt``, ``lte``). A trip
opens one event for that run and notifies the rule's channels (email, Slack, webhook) once; the event
resolves when a later point is back inside the threshold, after which the rule can trip again. Logging
a metric never fails because of an alert: every error here is caught and logged.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Iterable
from datetime import UTC, datetime
from typing import Any

from fastapi import status
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from pycaret_server.db import (
    Experiment,
    Run,
    TrackingAlertEvent,
    TrackingAlertRule,
    TrackingMetric,
    TrackingRun,
    get_session,
)
from pycaret_server.errors import ApiError

_log = logging.getLogger("pycaret.tracking.alerts")

OPS = ("gt", "gte", "lt", "lte")
CHANNEL_KINDS = ("email", "slack", "webhook")
MAX_CONSECUTIVE = 1000
MAX_CHANNELS = 5
#: Tests set this to deliver inside the logging call instead of a background thread.
SYNC = False


def trips(value: float, op: str, threshold: float) -> bool:
    if op == "gt":
        return value > threshold
    if op == "gte":
        return value >= threshold
    if op == "lt":
        return value < threshold
    return value <= threshold


def _bad(code: str, message: str, **params: Any) -> ApiError:
    return ApiError(status.HTTP_422_UNPROCESSABLE_CONTENT, code, message, **params)


def clean_channels(raw: Any) -> list[dict[str, Any]]:
    """Validate ``[{kind, config}]``; a webhook or Slack URL must be http(s)."""
    if raw is None:
        return []
    if not isinstance(raw, list) or len(raw) > MAX_CHANNELS:
        raise _bad("tracking_alert_channels_invalid", "channels must be a list of at most 5", max=MAX_CHANNELS)
    out: list[dict[str, Any]] = []
    for ch in raw:
        kind = ch.get("kind") if isinstance(ch, dict) else None
        cfg = ch.get("config") if isinstance(ch, dict) else None
        if kind not in CHANNEL_KINDS or not isinstance(cfg, dict):
            raise _bad("tracking_alert_channels_invalid", "each channel needs a kind and a config object")
        if kind == "email":
            to = cfg.get("to")
            if not isinstance(to, list) or not to or len(to) > 10 or not all(
                isinstance(a, str) and "@" in a and len(a) <= 254 for a in to
            ):
                raise _bad("tracking_alert_channels_invalid", "an email channel needs 1 to 10 addresses in `to`")
            out.append({"kind": kind, "config": {"to": [a.strip() for a in to]}})
        else:
            url = cfg.get("webhook_url" if kind == "slack" else "url")
            if not isinstance(url, str) or not url.startswith(("https://", "http://")) or len(url) > 2000:
                raise _bad("tracking_alert_channels_invalid", "a Slack or webhook channel needs an http(s) URL")
            key = "webhook_url" if kind == "slack" else "url"
            out.append({"kind": kind, "config": {key: url}})
    return out


def rule_view(r: TrackingAlertRule) -> dict[str, Any]:
    def iso(dt: datetime | None) -> str | None:
        if dt is None:
            return None
        return (dt if dt.tzinfo else dt.replace(tzinfo=UTC)).isoformat()

    return {
        "id": r.id,
        "workspace_id": r.workspace_id,
        "project_id": r.project_id,
        "experiment_id": r.experiment_id,
        "name": r.name,
        "metric_key": r.metric_key,
        "op": r.op,
        "threshold": r.threshold,
        "consecutive": r.consecutive,
        "channels": [{"kind": c["kind"]} for c in (r.channels or [])],
        "enabled": r.enabled,
        "last_fired_at": iso(r.last_fired_at),
        "created_at": iso(r.created_at),
    }


def event_view(e: TrackingAlertEvent, rule_name: str | None = None) -> dict[str, Any]:
    def iso(dt: datetime | None) -> str | None:
        if dt is None:
            return None
        return (dt if dt.tzinfo else dt.replace(tzinfo=UTC)).isoformat()

    return {
        "id": e.id,
        "rule_id": e.rule_id,
        "rule_name": rule_name,
        "run_id": e.run_id,
        "metric_key": e.metric_key,
        "value": e.value,
        "step": e.step,
        "status": e.status,
        "opened_at": iso(e.opened_at),
        "resolved_at": iso(e.resolved_at),
        "delivery": e.delivery or {},
    }


def _rules_for(db: Session, workspace_id: str, experiment_id: str, project_id: str | None, keys: set[str]) -> list[TrackingAlertRule]:
    scope = [TrackingAlertRule.project_id.is_(None) & TrackingAlertRule.experiment_id.is_(None)]
    scope.append(TrackingAlertRule.experiment_id == experiment_id)
    if project_id:
        scope.append(TrackingAlertRule.project_id == project_id)
    return list(
        db.scalars(
            select(TrackingAlertRule).where(
                TrackingAlertRule.workspace_id == workspace_id,
                TrackingAlertRule.enabled.is_(True),
                TrackingAlertRule.metric_key.in_(sorted(keys)),
                or_(*scope),
            )
        )
    )


def evaluate(run_id: str, keys: Iterable[str]) -> None:
    """Check the rules on the metrics ``keys`` just logged to ``run_id``. Never raises."""
    try:
        wanted = set(keys)
        if not wanted:
            return
        pending: list[tuple[TrackingAlertRule, TrackingAlertEvent, dict[str, Any]]] = []
        with get_session() as db:
            run = db.get(Run, run_id)
            if run is None:
                return
            exp = db.get(Experiment, run.experiment_id)
            tr = db.get(TrackingRun, run_id)
            if tr is None:
                return
            ws = tr.workspace_id
            rules = _rules_for(db, ws, run.experiment_id, getattr(exp, "project_id", None), wanted)
            for rule in rules:
                opened = _check_rule(db, rule, run_id, ws)
                if opened is not None:
                    pending.append((rule, opened, {"workspace_id": ws}))
            db.commit()
            payloads = [
                (r.id, e.id, _payload(r, e, run_id, ws), list(r.channels or [])) for r, e, _ in pending
            ]
        if payloads and SYNC:
            _deliver_all(payloads)
        elif payloads:
            threading.Thread(target=_deliver_all, args=(payloads,), daemon=True, name="tracking-alerts").start()
    except Exception:  # noqa: BLE001 - logging a metric must never fail because of an alert
        _log.exception("alert evaluation failed for run %s", run_id)


def _check_rule(db: Session, rule: TrackingAlertRule, run_id: str, ws: str) -> TrackingAlertEvent | None:
    """Update the event of (rule, run); returns it when it was just opened."""
    pts = list(
        db.scalars(
            select(TrackingMetric)
            .where(TrackingMetric.run_id == run_id, TrackingMetric.key == rule.metric_key)
            .order_by(TrackingMetric.step.desc(), TrackingMetric.id.desc())
            .limit(max(1, rule.consecutive))
        )
    )
    if not pts:
        return None
    event = db.scalar(
        select(TrackingAlertEvent)
        .where(TrackingAlertEvent.rule_id == rule.id, TrackingAlertEvent.run_id == run_id)
        .order_by(TrackingAlertEvent.opened_at.desc())
        .limit(1)
    )
    newest = pts[0]
    streak_hit = len(pts) >= rule.consecutive and all(trips(p.value, rule.op, rule.threshold) for p in pts)
    now = datetime.now(UTC)
    if streak_hit:
        if event is not None and event.status == "open":
            event.value, event.step = newest.value, newest.step
            return None
        ev = TrackingAlertEvent(
            rule_id=rule.id,
            run_id=run_id,
            workspace_id=ws,
            metric_key=rule.metric_key,
            value=newest.value,
            step=newest.step,
            status="open",
            opened_at=now,
            breach_streak=len(pts),
        )
        db.add(ev)
        rule.last_fired_at = now
        db.flush()
        return ev
    if event is not None and event.status == "open" and not trips(newest.value, rule.op, rule.threshold):
        event.status = "resolved"
        event.resolved_at = now
    return None


_SYMBOL = {"gt": ">", "gte": ">=", "lt": "<", "lte": "<="}


def _payload(rule: TrackingAlertRule, ev: TrackingAlertEvent, run_id: str, ws: str) -> dict[str, Any]:
    return {
        "name": rule.name,
        "metric": rule.metric_key,
        "agg_value": ev.value,
        "comparator": _SYMBOL[rule.op],
        "threshold": rule.threshold,
        "workspace_id": ws,
        "run_id": run_id,
        "step": ev.step,
        "event": "tracking.metric_alert",
    }


def _deliver_all(items: list[tuple[str, str, dict[str, Any], list[dict[str, Any]]]]) -> None:
    from pycaret_server.monitoring.delivery import deliver_fired_rule

    for _rule_id, event_id, body, channels in items:
        result: dict[str, str] = {}
        for i, ch in enumerate(channels):
            fired = {**body, "destination_kind": ch["kind"], "destination_config": ch.get("config") or {}}
            try:
                ok, err = deliver_fired_rule(fired)
            except Exception as exc:  # noqa: BLE001
                ok, err = False, f"{type(exc).__name__}: {exc}"
            result[f"{ch['kind']}_{i}"] = "sent" if ok else f"error: {err}"[:300]
        try:
            with get_session() as db:
                ev = db.get(TrackingAlertEvent, event_id)
                if ev is not None:
                    ev.delivery = result
                    db.commit()
        except Exception:  # noqa: BLE001
            _log.exception("could not record the delivery of alert event %s", event_id)
