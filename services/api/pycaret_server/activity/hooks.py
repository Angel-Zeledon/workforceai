"""The bridge from the platform's event stream: every webhook event also becomes activity.

``webhooks.fire_event`` calls :func:`on_event` once per event, so every existing producer (runs,
deployments, approvals, validations, drift, schedules, pipelines, registry ...) shows up in the feed
and the inbox with no change of its own. The mapping is by payload keys, not by a list of events,
so events added later are picked up too.
"""

from __future__ import annotations

import logging
import threading
from typing import Any

from pycaret_server.activity import catalog, service

_log = logging.getLogger(__name__)

#: High-volume events that are not "something changed" (a feed full of them is noise).
SKIP_EVENTS = frozenset({"prediction.completed", "async_prediction.finished", "prediction.failed"})

#: payload key -> entity kind, in priority order (the first present wins).
ENTITY_KEYS: tuple[tuple[str, str], ...] = (
    ("run_id", "run"),
    ("pipeline_run_id", "pipeline_run"),
    ("validation_id", "model_validation"),
    ("deployment_id", "deployment"),
    ("model_id", "registered_model"),
    ("budget_id", "cost_budget"),
    ("schedule_id", "schedule"),
    ("data_source_id", "data_source"),
    ("experiment_id", "experiment"),
    ("pipeline_id", "pipeline"),
)

_threads: set[threading.Thread] = set()
_threads_lock = threading.Lock()


def _entity(payload: dict[str, Any]) -> tuple[str | None, str | None]:
    for key, kind in ENTITY_KEYS:
        v = payload.get(key)
        if v:
            return kind, str(v)
    return None, None


def _people(event: str, payload: dict[str, Any], ws: str) -> tuple[list[str], str | None]:
    """``(notify, category)``: who must hear about this event whether or not they follow the entity."""
    from pycaret_server.db import get_session

    requested_by = payload.get("requested_by")
    try:
        if event == "approval.requested":
            from pycaret_server import model_approvals

            with get_session() as db:
                ids = model_approvals.approver_ids(db, ws)
            return sorted(ids - {requested_by}), "approval"
        if event == "validation.requested":
            from pycaret_server import validation
            from pycaret_server.db import ModelValidation

            with get_session() as db:
                v = db.get(ModelValidation, payload.get("validation_id") or "")
                ids = validation.validator_ids(db, ws) - {requested_by}
                if v is not None:
                    ids -= set(v.builder_ids or [])
            return sorted(ids), "approval"
        if event in ("approval.approved", "approval.rejected") and requested_by:
            return [requested_by], "request"
        if event == "validation.decided":
            from pycaret_server.db import ModelValidation

            with get_session() as db:
                v = db.get(ModelValidation, payload.get("validation_id") or "")
                to = [v.requested_by] if v is not None and v.requested_by else []
            return to, "request"
    except Exception:  # noqa: BLE001
        _log.debug("could not work out who to notify for %s", event, exc_info=True)
    return [], None


def _summary(event: str, payload: dict[str, Any], name: str | None) -> str:
    what = event.replace(".", " ").replace("_", " ")
    what = what[:1].upper() + what[1:]
    label = name or payload.get("endpoint_slug") or payload.get("model") or payload.get("model_name")
    return f"{what}: {label}" if label else what


def handle(event: str, payload: dict[str, Any]) -> str | None:
    """Turn one webhook event into activity (inline; never raises)."""
    try:
        ws = payload.get("workspace_id")
        if not ws or event in SKIP_EVENTS:
            return None
        kind, eid = _entity(payload)
        notify, notify_cat = _people(event, payload, ws)
        actor = (
            payload.get("actor_user_id")
            or payload.get("actor_id")
            or payload.get("decided_by")
            or payload.get("requested_by")
        )
        name = payload.get("endpoint_slug") or payload.get("model_name") or payload.get("model") or payload.get("name")
        sev = catalog.infer_severity(event)
        if event == "validation.decided" and payload.get("state") == "rejected":
            sev = "warning"
        return service.emit(
            event,
            workspace_id=ws,
            entity_kind=kind,
            entity_id=eid,
            entity_name=str(name) if name else None,
            actor_id=actor if isinstance(actor, str) else None,
            summary=_summary(event, payload, str(name) if name else None),
            severity=sev,
            payload={k: v for k, v in payload.items() if k != "workspace_id" and not isinstance(v, (dict, list))},
            notify=notify,
            notify_category=notify_cat,
        )
    except Exception:  # noqa: BLE001
        _log.exception("activity hook for %s failed", event)
        return None


def on_event(event: str, payload: dict[str, Any]) -> None:
    """Called by ``webhooks.fire_event``. Runs inline on the webhook worker thread, else on its own thread.

    A synchronous producer may hold an open write transaction (SQLite takes one writer at a time),
    so the work never runs in the producer's thread.
    """
    if threading.current_thread().name.startswith("webhook-"):
        handle(event, payload)
        return
    t = threading.Thread(target=_run, args=(event, payload), name="activity-hook", daemon=True)
    with _threads_lock:
        _threads.add(t)
    t.start()


def _run(event: str, payload: dict[str, Any]) -> None:
    try:
        handle(event, payload)
    finally:
        with _threads_lock:
            _threads.discard(threading.current_thread())


def drain(timeout: float = 10.0) -> None:
    """Wait for the hook threads in flight (tests; a clean shutdown)."""
    with _threads_lock:
        pending = list(_threads)
    for t in pending:
        t.join(timeout)
