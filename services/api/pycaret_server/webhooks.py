"""Outgoing webhook delivery.

Fires HTTP POSTs to ``WebhookSubscription.url`` rows whose ``event_types``
include the dispatched event AND whose ``filters`` are a subset of the
event payload.

Each delivery includes:

  * ``X-Mlflow-Event`` / ``X-PyCaret-Event`` — the event type
    (e.g. ``run.succeeded``)
  * ``X-Mlflow-Signature`` / ``X-PyCaret-Signature`` — HMAC-SHA256 of the
    body, hex-encoded, using the row's encrypted secret (decrypted at fire
    time). Subscribers verify by recomputing.
  * ``X-Mlflow-Delivery`` / ``X-PyCaret-Delivery`` — UUID per delivery
    (same value as ``delivery_id`` in the body), idempotency key.

The ``X-PyCaret-*`` headers are the legacy names, kept alongside.

Delivery is best-effort and synchronous (small platform). A transport error,
HTTP 429 or 5xx is retried with backoff, 3 attempts in total; other 4xx
answers are final. Failures update ``last_status_code`` / ``last_error`` on
the subscription row but do NOT raise — webhook delivery failures must never
break the originating action.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import threading
import time
import uuid
from datetime import UTC, datetime

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server.crypto import decrypt as _decrypt_secret
from pycaret_server.db import WebhookSubscription, get_session
from pycaret_server.security.egress import EgressBlockedError, guarded_http_client

_log = logging.getLogger(__name__)
_DEFAULT_TIMEOUT = 5.0
#: Total delivery attempts, and the pause before each retry (seconds).
MAX_ATTEMPTS = 3
RETRY_BACKOFF_SECONDS = (1.0, 3.0)


def fire_event(event_type: str, payload: dict, *, actions: bool = True) -> int:
    """Synchronously dispatch ``event_type`` to all matching subscriptions.

    Returns the number of subscriptions notified. Never raises on per-row
    delivery failures. The action rules of the deployment (Slack, Telegram,
    Zapier, ...) listening to this event are fed too, unless ``actions`` is
    off (the caller feeds them itself, with more data).
    """
    workspace_id = (payload or {}).get("workspace_id")
    if not workspace_id:
        return 0
    try:  # inbox-activity: the one hook that makes every event part of the feed and the inbox
        from pycaret_server.activity.hooks import on_event as _activity_event

        _activity_event(event_type, payload)
    except Exception:  # noqa: BLE001 - the feed must never break a webhook
        _log.debug("activity hook for %s failed", event_type, exc_info=True)

    notified = 0
    with get_session() as s:
        rows = s.scalars(
            select(WebhookSubscription).where(
                WebhookSubscription.workspace_id == workspace_id,
                WebhookSubscription.enabled.is_(True),
            )
        ).all()
        for row in rows:
            if event_type not in (row.event_types or []):
                continue
            if not _filters_match(row.filters, payload):
                continue
            _deliver(s, row, event_type, payload)
            notified += 1
        s.commit()
    if actions:
        try:
            from pycaret_server.actions.dispatch import dispatch_event

            dispatch_event(event_type, payload)
        except Exception:  # noqa: BLE001 - an action must never break the event
            _log.exception("action rules for %s failed", event_type)
    # agents-ship: agents with an event trigger on ``event_type`` (stub until the activity bus).
    try:
        from pycaret_server.agent_runtime.triggers import on_platform_event

        on_platform_event(event_type, payload)
    except Exception:  # noqa: BLE001 - an agent trigger must never break the event
        _log.exception("agent event triggers for %s failed", event_type)
    return notified


def fire_event_async(event_type: str, payload: dict) -> threading.Thread:
    """Fire-and-forget wrapper that schedules delivery on a daemon thread.

    Use this from request handlers so a slow webhook target doesn't pin
    the user's response.
    """
    t = threading.Thread(
        target=_safe_fire,
        args=(event_type, payload),
        name=f"webhook-{event_type}",
        daemon=True,
    )
    t.start()
    return t


def _safe_fire(event_type: str, payload: dict) -> None:
    try:
        fire_event(event_type, payload)
    except Exception:  # noqa: BLE001
        _log.exception("webhook fire_event(%s) failed", event_type)


def _filters_match(filters: dict | None, payload: dict) -> bool:
    if not filters:
        return True
    for k, v in filters.items():
        if payload.get(k) != v:
            return False
    return True


def _post(url: str, body: bytes, headers: dict[str, str]) -> httpx.Response:
    """POST through the egress guard: never to private or metadata addresses.

    Redirects are not followed, so a public host cannot bounce the signed
    body (or the request itself) anywhere else.
    """
    with guarded_http_client(timeout=_DEFAULT_TIMEOUT, follow_redirects=False) as client:
        return client.post(url, content=body, headers=headers)


def _deliver(
    s: Session,
    row: WebhookSubscription,
    event_type: str,
    payload: dict,
    *,
    attempts: int | None = None,
) -> None:
    delivery_id = str(uuid.uuid4())
    body = json.dumps(
        {
            "event": event_type,
            "delivery_id": delivery_id,
            "fired_at": datetime.now(UTC).isoformat(),
            "data": payload,
        },
        default=str,
    ).encode("utf-8")

    headers = {
        "Content-Type": "application/json",
        "X-Mlflow-Event": event_type,
        "X-Mlflow-Delivery": delivery_id,
        "X-PyCaret-Event": event_type,
        "X-PyCaret-Delivery": delivery_id,
        "User-Agent": "PyCaret-Server/0.1",
    }
    if row.secret_encrypted:
        try:
            secret = _decrypt_secret(row.secret_encrypted).encode("utf-8")
        except Exception:  # noqa: BLE001
            secret = row.secret_encrypted.encode("utf-8")  # legacy plaintext
        sig = hmac.new(secret, body, hashlib.sha256).hexdigest()
        headers["X-Mlflow-Signature"] = sig
        headers["X-PyCaret-Signature"] = sig

    total = MAX_ATTEMPTS if attempts is None else max(1, attempts)
    for attempt in range(total):
        retryable = True
        try:
            resp = _post(row.url, body, headers)
            row.last_status_code = resp.status_code
            row.last_error = None if resp.is_success else f"HTTP {resp.status_code}"
            if resp.is_success:
                break
            retryable = resp.status_code == 429 or resp.status_code >= 500
        except EgressBlockedError as exc:
            row.last_status_code = None
            row.last_error = f"{type(exc).__name__}: {exc}"
            retryable = False
        except Exception as exc:  # noqa: BLE001
            row.last_status_code = None
            row.last_error = f"{type(exc).__name__}: {exc}"
        if not retryable or attempt == total - 1:
            break
        time.sleep(RETRY_BACKOFF_SECONDS[min(attempt, len(RETRY_BACKOFF_SECONDS) - 1)])
    row.last_fired_at = datetime.now(UTC)
