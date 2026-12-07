"""Alerts on live traffic quality, and the maintenance of monitoring data.

Called from ``llm_endpoints.core.run_maintenance`` (every 5 minutes): old samples are
deleted and, at most every ``CHECK_EVERY`` seconds, the last 24 hours of every endpoint that
has alert thresholds are compared with them. A breach creates one ``LlmAlert`` per endpoint,
kind and UTC day and fires the ``llm.alert`` webhook event; nothing here raises.
"""

from __future__ import annotations

import logging
import time
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError

from pycaret_server.llm_eval import stats
from pycaret_server.llm_eval.models import LlmAlert, LlmCallSample, LlmMonitorSetting

_log = logging.getLogger(__name__)

CHECK_EVERY = 600.0
WINDOW = timedelta(hours=24)
DEFAULT_MIN_CALLS = 20
#: alert kind -> (threshold key in settings, stat key, label of the unit)
KINDS: dict[str, tuple[str, str]] = {
    "error_rate": ("error_pct", "error_pct"),
    "latency_p95": ("p95_ms", "p95_ms"),
    "refusal_rate": ("refusal_pct", "refusal_pct"),
    "empty_rate": ("empty_pct", "empty_pct"),
    "schema_fail_rate": ("schema_fail_pct", "schema_fail_pct"),
}
_last_check = 0.0


def _factory() -> Any:
    from pycaret_server.llm_endpoints.core import session_factory

    return session_factory()


def purge_expired_samples(batch: int = 2000, max_batches: int = 50) -> int:
    now = datetime.now(UTC)
    total = 0
    for _ in range(max_batches):
        with _factory()() as db:
            ids = db.scalars(
                select(LlmCallSample.id)
                .where(LlmCallSample.expires_at < now)
                .order_by(LlmCallSample.id)
                .limit(batch)
            ).all()
            if not ids:
                break
            db.execute(delete(LlmCallSample).where(LlmCallSample.id.in_(ids)))
            db.commit()
            total += len(ids)
        if len(ids) < batch:
            break
    return total


def breaches(values: dict[str, Any], thresholds: dict[str, Any]) -> list[tuple[str, float, float]]:
    """``[(kind, value, threshold)]`` of the thresholds the numbers exceed (min_calls applied)."""
    min_calls = int(thresholds.get("min_calls") or DEFAULT_MIN_CALLS)
    if int(values.get("calls") or 0) < min_calls:
        return []
    out: list[tuple[str, float, float]] = []
    for kind, (tkey, skey) in KINDS.items():
        limit, value = thresholds.get(tkey), values.get(skey)
        if limit is None or value is None:
            continue
        if float(value) > float(limit):
            out.append((kind, float(value), float(limit)))
    return out


def evaluate_endpoint(setting: LlmMonitorSetting, endpoint_name: str) -> list[LlmAlert]:
    """Check one endpoint now; returns the alerts that were newly created."""
    thresholds = setting.alerts or {}
    if not any(thresholds.get(t) is not None for t, _ in KINDS.values()):
        return []
    now = datetime.now(UTC)
    created: list[LlmAlert] = []
    with _factory()() as db:
        values = stats.counts_since(db, setting.endpoint_id, now - WINDOW)
        day = now.strftime("%Y-%m-%d")
        for kind, value, limit in breaches(values, thresholds):
            exists = db.scalar(
                select(LlmAlert.id).where(
                    LlmAlert.endpoint_id == setting.endpoint_id,
                    LlmAlert.day == day,
                    LlmAlert.kind == kind,
                )
            )
            if exists:
                continue
            alert = LlmAlert(
                workspace_id=setting.workspace_id,
                endpoint_id=setting.endpoint_id,
                endpoint_name=endpoint_name,
                day=day,
                kind=kind,
                value=value,
                threshold=limit,
                calls=int(values["calls"]),
                status="open",
                created_at=now,
            )
            db.add(alert)
            try:
                db.commit()
            except IntegrityError:  # another process raised it first
                db.rollback()
                continue
            db.refresh(alert)
            created.append(alert)
    for alert in created:
        _notify(alert)
    return created


def _notify(alert: LlmAlert) -> None:
    try:
        from pycaret_server.webhooks import fire_event_async

        fire_event_async(
            "llm.alert",
            {
                "workspace_id": alert.workspace_id,
                "alert_id": alert.id,
                "endpoint_id": alert.endpoint_id,
                "endpoint": alert.endpoint_name,
                "kind": alert.kind,
                "value": alert.value,
                "threshold": alert.threshold,
                "calls": alert.calls,
                "day": alert.day,
            },
        )
    except Exception:  # noqa: BLE001 - an outage of the webhook path never breaks maintenance
        _log.exception("llm alert webhook failed")


def evaluate_all() -> int:
    from pycaret_server.llm_endpoints.models import LlmEndpoint

    n = 0
    with _factory()() as db:
        rows = db.execute(
            select(LlmMonitorSetting, LlmEndpoint.name)
            .join(LlmEndpoint, LlmEndpoint.id == LlmMonitorSetting.endpoint_id)
            .where(LlmEndpoint.enabled.is_(True))
        ).all()
        todo = [(s, name) for s, name in rows if s.alerts]
        db.expunge_all()
    for setting, name in todo:
        try:
            n += len(evaluate_endpoint(setting, name))
        except Exception:  # noqa: BLE001 - one endpoint never stops the others
            _log.exception("llm alert check failed for endpoint %s", setting.endpoint_id)
    return n


def evaluate_if_due() -> int:
    global _last_check
    now = time.monotonic()
    if now - _last_check < CHECK_EVERY:
        return 0
    _last_check = now
    return evaluate_all()
