"""Registry events: a version created, a stage or alias moved, an approval, as webhooks.

One place sees every way the registry changes: mapper events on the version, alias and approval
rows (the UI, the tracking-compatible API, training jobs, retraining and imports all write the
same tables). A change is queued on its session and delivered after the session commits, on a
background thread, so a rolled-back change tells nobody and a slow subscriber never holds a request.

Event names (payload always carries ``workspace_id``, ``model_id``, ``model_name``):

* ``registry.version_created``    -- ``version``, ``version_id``, ``status``, ``source``
* ``registry.stage_changed``      -- ``version``, ``version_id``, ``from_status``, ``to_status``
* ``registry.alias_moved``        -- ``alias``, ``version``, ``from_version`` (None when new)
* ``registry.alias_removed``      -- ``alias``, ``from_version``
* ``registry.approval_requested`` / ``registry.approval_decided`` -- ``approval_id``, ``version``,
  ``decision`` (pending | approved | rejected | executed)
* ``registry.version_imported``   -- a version that came in through a copy or a bundle

Each also feeds the commit-status links (:mod:`pycaret_server.govern2.ci`).
"""

from __future__ import annotations

import logging
import threading
from typing import Any

from sqlalchemy import event, inspect, select
from sqlalchemy.orm import Session, object_session

from pycaret_server.db import (
    ApprovalWorkflow,
    RegisteredModel,
    RegisteredModelAlias,
    RegisteredModelVersion,
)

_log = logging.getLogger(__name__)

EVENTS = (
    "registry.version_created",
    "registry.stage_changed",
    "registry.alias_moved",
    "registry.alias_removed",
    "registry.approval_requested",
    "registry.approval_decided",
    "registry.version_imported",
)
_KEY = "govern2_registry_events"

_threads: list[threading.Thread] = []
_threads_lock = threading.Lock()
_enabled = True


def set_enabled(value: bool) -> None:
    """Switch the whole mechanism (tests that need a quiet registry)."""
    global _enabled
    _enabled = value


def drain(timeout: float = 10.0) -> None:
    """Wait for the deliveries started so far (tests, shutdown)."""
    with _threads_lock:
        pending = list(_threads)
        _threads.clear()
    for t in pending:
        t.join(timeout)


def _queue(target: Any, item: dict[str, Any]) -> None:
    if not _enabled:
        return
    session = object_session(target)
    if session is None:
        return
    session.info.setdefault(_KEY, []).append(item)


# ------------------------------------------------------------------ mapper hooks


def _version_inserted(_mapper: Any, _conn: Any, v: RegisteredModelVersion) -> None:
    kind = "registry.version_imported" if (v.source or "").startswith("transfer:") else "registry.version_created"
    _queue(v, {"event": kind, "model_id": v.registered_model_id, "version_id": v.id})


def _version_updated(_mapper: Any, _conn: Any, v: RegisteredModelVersion) -> None:
    hist = inspect(v).attrs.status.history
    if hist.has_changes() and hist.deleted:
        _queue(
            v,
            {
                "event": "registry.stage_changed",
                "model_id": v.registered_model_id,
                "version_id": v.id,
                "from_status": hist.deleted[0],
                "to_status": v.status,
            },
        )


def _alias_inserted(_mapper: Any, _conn: Any, a: RegisteredModelAlias) -> None:
    _queue(
        a,
        {
            "event": "registry.alias_moved",
            "model_id": a.registered_model_id,
            "alias": a.alias,
            "version_id": a.version_id,
            "from_version_id": None,
        },
    )


def _alias_updated(_mapper: Any, _conn: Any, a: RegisteredModelAlias) -> None:
    hist = inspect(a).attrs.version_id.history
    if hist.has_changes() and hist.deleted:
        _queue(
            a,
            {
                "event": "registry.alias_moved",
                "model_id": a.registered_model_id,
                "alias": a.alias,
                "version_id": a.version_id,
                "from_version_id": hist.deleted[0],
            },
        )


def _alias_deleted(_mapper: Any, _conn: Any, a: RegisteredModelAlias) -> None:
    _queue(
        a,
        {
            "event": "registry.alias_removed",
            "model_id": a.registered_model_id,
            "alias": a.alias,
            "from_version_id": a.version_id,
        },
    )


def _approval_inserted(_mapper: Any, _conn: Any, w: ApprovalWorkflow) -> None:
    if w.target_kind == "registered_model_version":
        _queue(
            w,
            {
                "event": "registry.approval_requested",
                "version_id": w.target_id,
                "approval_id": w.id,
                "decision": "pending",
            },
        )


def _approval_updated(_mapper: Any, _conn: Any, w: ApprovalWorkflow) -> None:
    if w.target_kind != "registered_model_version":
        return
    hist = inspect(w).attrs.status.history
    if hist.has_changes() and w.status in ("approved", "rejected", "executed"):
        _queue(
            w,
            {
                "event": "registry.approval_decided",
                "version_id": w.target_id,
                "approval_id": w.id,
                "decision": w.status,
            },
        )


def _commit(session: Session) -> None:
    items = session.info.pop(_KEY, None)
    if not items:
        return
    t = threading.Thread(target=_deliver_all, args=(items,), name="registry-events", daemon=True)
    with _threads_lock:
        _threads[:] = [x for x in _threads if x.is_alive()]
        _threads.append(t)
    t.start()


def _rollback(session: Session) -> None:
    session.info.pop(_KEY, None)


_installed = False


def install() -> None:
    """Attach the hooks (idempotent; ``db`` imports this module so every process has them)."""
    global _installed
    if _installed:
        return
    _installed = True
    event.listen(RegisteredModelVersion, "after_insert", _version_inserted)
    event.listen(RegisteredModelVersion, "after_update", _version_updated)
    event.listen(RegisteredModelAlias, "after_insert", _alias_inserted)
    event.listen(RegisteredModelAlias, "after_update", _alias_updated)
    event.listen(RegisteredModelAlias, "after_delete", _alias_deleted)
    event.listen(ApprovalWorkflow, "after_insert", _approval_inserted)
    event.listen(ApprovalWorkflow, "after_update", _approval_updated)
    event.listen(Session, "after_commit", _commit)
    event.listen(Session, "after_rollback", _rollback)


# ------------------------------------------------------------------ delivery


def _deliver_all(items: list[dict[str, Any]]) -> None:
    from pycaret_server.db import session as _sess

    try:
        with _sess.session_factory() as db:
            for item in items:
                try:
                    payload = enrich(db, item)
                    if payload is not None:
                        dispatch(db, item["event"], payload)
                except Exception:  # noqa: BLE001 - one bad event must not stop the others
                    _log.exception("registry event %s failed", item.get("event"))
    except Exception:  # noqa: BLE001
        _log.exception("registry events failed")


def _number(db: Session, version_id: str | None) -> int | None:
    if not version_id:
        return None
    return db.scalar(select(RegisteredModelVersion.version).where(RegisteredModelVersion.id == version_id))


def enrich(db: Session, item: dict[str, Any]) -> dict[str, Any] | None:
    """The webhook payload of a queued change (names and numbers, no bytes), or ``None``."""
    vid = item.get("version_id")
    version = db.get(RegisteredModelVersion, vid) if vid else None
    model_id = item.get("model_id") or (version.registered_model_id if version else None)
    model = db.get(RegisteredModel, model_id) if model_id else None
    if model is None:
        return None
    payload: dict[str, Any] = {
        "workspace_id": model.workspace_id,
        "model_id": model.id,
        "model_name": model.name,
    }
    if version is not None:
        payload.update(version=version.version, version_id=version.id, status=version.status)
        payload["source"] = version.source
        payload["sha256"] = version.sha256
        if version.promoted_by:
            payload["actor_id"] = version.promoted_by
    for key in ("alias", "from_status", "to_status", "approval_id", "decision"):
        if key in item:
            payload[key] = item[key]
    if "from_version_id" in item:
        payload["from_version"] = _number(db, item["from_version_id"])
        if item["event"] == "registry.alias_removed":
            payload["version"] = payload["from_version"]
    return payload


def dispatch(db: Session, event_name: str, payload: dict[str, Any]) -> None:
    from pycaret_server import webhooks
    from pycaret_server.govern2 import ci

    webhooks.fire_event(event_name, payload)
    try:
        ci.report(db, event_name, payload)
    except Exception:  # noqa: BLE001 - CI feedback never breaks the registry
        _log.exception("commit status for %s failed", event_name)
