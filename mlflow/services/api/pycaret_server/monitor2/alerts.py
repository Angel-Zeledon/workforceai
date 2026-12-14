"""Alert rules of monitoring v2: thresholds with hysteresis, notifications and the retrain hook.

Each rule walks the closed windows it has not seen yet, oldest first:

- a window past the threshold adds to the *breach* streak (and clears the *clean* streak);
- a window on the safe side of ``recovery_threshold`` (default: the threshold) adds to the
  clean streak; a window between the two resets both (no flapping around one number);
- a window without a value (too few rows, no labels) changes nothing;
- a performance metric of a window whose labels may still arrive stops the walk there (it is
  evaluated once final).

The rule opens an alert after ``breach_windows`` breaching windows in a row and resolves it
after ``clear_windows`` clean ones. Opening notifies each channel once (Slack, email, webhook
through the existing alert delivery), fires the ``monitor.alert`` webhook event and, when the
rule asks for it, starts a guarded retrain on the deployment's ``deployment_retrain`` schedule
(which only promotes a model that wins).
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server.db import Deployment, ModelMonitor, MonitorAlert, MonitorWindow, ScheduledJob
from pycaret_server.monitor2 import config as C
from pycaret_server.monitor2 import formula as F

_log = logging.getLogger(__name__)

OPEN = ("open", "acknowledged")


def trips(value: float, op: str, threshold: float) -> bool:
    if op == "gt":
        return value > threshold
    if op == "gte":
        return value >= threshold
    if op == "lt":
        return value < threshold
    return value <= threshold


def _aware(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def _needs_labels(rule: dict[str, Any], cfg: dict[str, Any]) -> bool:
    metric = rule["metric"]
    if metric in C.PERF_METRICS:
        return True
    if metric.startswith("custom:"):
        name = metric.split(":", 1)[1]
        for c in cfg.get("custom_metrics") or []:
            if c["name"] == name:
                try:
                    return F.uses_labels(F.parse(c["formula"]), C.PERF_METRICS)
                except F.FormulaError:
                    return False
    return False


def evaluate(
    db: Session, mon: ModelMonitor, dep: Deployment, cfg: dict[str, Any], *, now: datetime
) -> dict[str, int]:
    """Walk new closed windows for every enabled rule; open / update / resolve alerts."""
    state = dict(mon.state or {})
    rules_state: dict[str, Any] = dict(state.get("rules") or {})
    windows = db.scalars(
        select(MonitorWindow)
        .where(
            MonitorWindow.deployment_id == dep.id,
            MonitorWindow.granularity == cfg["granularity"],
            MonitorWindow.status == "closed",
        )
        .order_by(MonitorWindow.window_start.asc())
    ).all()
    opened = resolved = 0
    for rule in cfg.get("rules") or []:
        if not rule.get("enabled", True):
            continue
        st = dict(rules_state.get(rule["id"]) or {"breach": 0, "clean": 0, "last": None})
        last = datetime.fromisoformat(st["last"]) if st.get("last") else None
        labels = _needs_labels(rule, cfg)
        recovery = rule.get("recovery_threshold")
        recovery = rule["threshold"] if recovery is None else recovery
        for w in windows:
            ws = _aware(w.window_start)
            if last is not None and ws <= last:  # type: ignore[operator]
                continue
            if labels and w.perf_status == "provisional":
                break
            st["last"] = ws.isoformat()  # type: ignore[union-attr]
            value = (w.metrics or {}).get(rule["metric"])
            if not isinstance(value, (int, float)) or isinstance(value, bool):
                continue
            value = float(value)
            if trips(value, rule["comparator"], rule["threshold"]):
                st["breach"] = int(st.get("breach", 0)) + 1
                st["clean"] = 0
            elif not trips(value, rule["comparator"], recovery):
                st["clean"] = int(st.get("clean", 0)) + 1
                st["breach"] = 0
            else:
                st["breach"] = 0
                st["clean"] = 0
            alert = _open_alert(db, dep.id, rule["id"])
            if alert is None and st["breach"] >= rule["breach_windows"]:
                _open(db, dep, rule, w, value, now)
                opened += 1
            elif alert is not None and st["breach"] > 0:
                alert.occurrences = (alert.occurrences or 1) + 1
                alert.last_value = value
                alert.last_window_start = ws
                alert.last_seen_at = now
            elif alert is not None and st["clean"] >= rule["clear_windows"]:
                alert.status = "resolved"
                alert.resolved_at = now
                alert.last_value = value
                resolved += 1
            db.flush()
        rules_state[rule["id"]] = st
    known = {r["id"] for r in cfg.get("rules") or []}
    state["rules"] = {k: v for k, v in rules_state.items() if k in known}
    mon.state = state
    db.commit()
    return {"opened": opened, "resolved": resolved}


def _open_alert(db: Session, dep_id: str, rule_id: str) -> MonitorAlert | None:
    return db.scalars(
        select(MonitorAlert)
        .where(
            MonitorAlert.deployment_id == dep_id,
            MonitorAlert.rule_id == rule_id,
            MonitorAlert.status.in_(OPEN),
        )
        .order_by(MonitorAlert.created_at.desc())
        .limit(1)
    ).first()


def payload(alert: MonitorAlert, dep: Deployment) -> dict[str, Any]:
    return {
        "event": "opened",
        "alert_id": alert.id,
        "workspace_id": alert.workspace_id,
        "deployment_id": alert.deployment_id,
        "endpoint_slug": dep.endpoint_slug,
        "rule_id": alert.rule_id,
        "name": alert.rule_name,
        "metric": alert.metric,
        "comparator": alert.comparator,
        "threshold": alert.threshold,
        "value": alert.last_value,
        "window_start": alert.last_window_start.isoformat() if alert.last_window_start else None,
    }


def _open(
    db: Session,
    dep: Deployment,
    rule: dict[str, Any],
    w: MonitorWindow,
    value: float,
    now: datetime,
) -> MonitorAlert:
    ws = _aware(w.window_start)
    alert = MonitorAlert(
        workspace_id=dep.workspace_id,
        deployment_id=dep.id,
        rule_id=rule["id"],
        rule_name=rule["name"],
        metric=rule["metric"],
        comparator=rule["comparator"],
        threshold=rule["threshold"],
        status="open",
        last_value=value,
        occurrences=1,
        first_window_start=ws,
        last_window_start=ws,
        first_seen_at=now,
        last_seen_at=now,
    )
    db.add(alert)
    db.flush()
    alert.notifications = notify(db, alert, dep, rule)
    # Committed before the retrain hook: it commits and may roll back on its own.
    db.commit()
    if rule.get("retrain"):
        alert.retrain = trigger_retrain(db, dep)
    _run_workflows(db, alert)
    return alert


def _run_workflows(db: Session, alert: MonitorAlert) -> None:
    """ops-fleet: pipelines wired to monitor alerts ("on breach run workflow X"). Never raises."""
    try:
        from pycaret_server.pipedag import triggers as pipedag_triggers

        res = pipedag_triggers.on_monitor_alert(db, alert)
        if res:
            alert.notifications = {**(alert.notifications or {}), "workflows": [r.get("status") for r in res]}
            db.commit()
    except Exception:  # noqa: BLE001 - the alert stands even if a pipeline cannot start
        db.rollback()
        _log.warning("monitor alert workflow hook failed for %s", alert.id, exc_info=True)


def notify(
    db: Session, alert: MonitorAlert, dep: Deployment, rule: dict[str, Any]
) -> dict[str, str]:
    """Deliver an opened alert to the rule's channels and the ``monitor.alert`` webhook event."""
    from pycaret_server.monitoring.delivery import deliver_fired_rule
    from pycaret_server.notifications import _fire_webhook

    body = payload(alert, dep)
    try:
        from pycaret_server.ops_fleet.runbooks import links_for

        body["runbooks"] = links_for(db, alert.workspace_id, dep.id, f"monitor:{alert.metric}")
    except Exception:  # noqa: BLE001 - a missing runbook never blocks the page
        body["runbooks"] = []
    out: dict[str, str] = {"webhook_event": _fire_webhook("monitor.alert", body)}
    for i, ch in enumerate(rule.get("channels") or []):
        fired = {
            **body,
            "agg_value": alert.last_value,
            "destination_kind": ch["kind"],
            "destination_config": ch.get("config") or {},
        }
        try:
            ok, err = deliver_fired_rule(fired)
        except Exception as exc:  # noqa: BLE001 - one channel never blocks the others
            ok, err = False, f"{type(exc).__name__}: {exc}"
        out[f"{ch['kind']}_{i}"] = "sent" if ok else f"error: {err}"[:300]
    return out


def trigger_retrain(db: Session, dep: Deployment) -> dict[str, Any]:
    """Start a guarded retrain through the deployment's ``deployment_retrain`` schedule."""
    sched = db.scalars(
        select(ScheduledJob)
        .where(ScheduledJob.kind == "deployment_retrain", ScheduledJob.target_id == dep.id)
        .order_by(ScheduledJob.created_at.desc())
        .limit(1)
    ).first()
    if sched is None:
        return {"status": "no_schedule"}
    try:
        from pycaret_server.retraining import start_retrain

        decision = start_retrain(db, sched)
        return {"status": decision.status, "decision_id": decision.id, "schedule_id": sched.id}
    except Exception as exc:  # noqa: BLE001 - the alert stands even if the retrain cannot start
        _log.exception("monitor retrain hook failed for %s", dep.id)
        return {"status": "error", "error": f"{type(exc).__name__}: {exc}"[:300]}
