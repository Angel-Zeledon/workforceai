"""One send per destination kind. Every outbound HTTP call goes through the egress guard.

Errors are raised as :class:`ActionError` with a code and params; the text never
carries the URL, the token or the answer of the other side (an httpx message
would print the URL, a Telegram URL holds the bot token).
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import time
from dataclasses import dataclass
from typing import Any

import httpx

from pycaret_server.actions import catalog, templating
from pycaret_server.actions.destinations import Resolved
from pycaret_server.actions.errors import ActionError
from pycaret_server.config import get_settings
from pycaret_server.security.egress import EgressBlockedError, guarded_http_client

_log = logging.getLogger("pycaret.actions")

#: Total attempts and the pause before each retry (seconds).
MAX_ATTEMPTS = 3
BACKOFF_SECONDS = (1.0, 3.0)
TELEGRAM_API = "https://api.telegram.org"
PAGERDUTY_API = "https://events.pagerduty.com/v2/enqueue"

# httpx logs every request URL at INFO; a Telegram URL contains the bot token.
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)


@dataclass
class Outcome:
    attempts: int
    http_status: int | None


def sign(secret: str, body: bytes) -> str:
    return hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()


def envelope(event: str, delivery_id: str, fired_at: str, data: dict[str, Any]) -> bytes:
    """The signed body: same shape as the workspace webhooks (``event``, ``delivery_id``, ``data``)."""
    return json.dumps(
        {"event": event, "delivery_id": delivery_id, "fired_at": fired_at, "data": data},
        default=str,
        separators=(",", ":"),
    ).encode("utf-8")


def cap_data(data: dict[str, Any]) -> dict[str, Any]:
    """Keep the payload under the byte cap: the sample rows go first, then the long text."""
    limit = get_settings().actions_max_payload_bytes
    if len(json.dumps(data, default=str)) <= limit:
        return data
    slim = dict(data)
    slim["sample"] = []
    slim["sample_dropped"] = True
    if len(json.dumps(slim, default=str)) > limit:
        for k in ("columns", "reason", "error", "breached_features"):
            slim.pop(k, None)
    return slim


def teams_payload(text: str, subject: str) -> dict[str, Any]:
    """A Teams message: an Adaptive Card (Workflows) with the plain ``text`` kept for old connectors."""
    return {
        "type": "message",
        "text": text[:4000],
        "attachments": [
            {
                "contentType": "application/vnd.microsoft.card.adaptive",
                "content": {
                    "$schema": "http://adaptivecards.io/schemas/adaptive-card.json",
                    "type": "AdaptiveCard",
                    "version": "1.4",
                    "body": [
                        {"type": "TextBlock", "text": subject[:200], "weight": "Bolder", "wrap": True},
                        {"type": "TextBlock", "text": text[:4000], "wrap": True},
                    ],
                },
            }
        ],
    }


_PD_SEVERITY = {"error": "error", "warning": "warning", "info": "info", "critical": "critical"}


def pagerduty_payload(
    routing_key: str, text: str, subject: str, data: dict[str, Any], delivery_id: str
) -> dict[str, Any]:
    """An Events API v2 ``trigger``; ``dedup_key`` groups repeats of one entity into one incident."""
    entity = f"{data.get('entity_kind') or ''}:{data.get('entity_id') or ''}"
    body: dict[str, Any] = {
        "routing_key": routing_key,
        "event_action": "trigger",
        "dedup_key": (f"{data.get('event') or 'event'}:{entity}" if entity != ":" else delivery_id)[:255],
        "payload": {
            "summary": (subject or text)[:1024],
            "source": "mlflow.es",
            "severity": _PD_SEVERITY.get(str(data.get("severity") or "error"), "error"),
            "custom_details": {"message": text[:4000], "link": data.get("link")},
        },
    }
    if data.get("link"):
        body["links"] = [{"href": str(data["link"])[:1000], "text": "Open"}]
    return body


def _post(url: str, *, body: bytes, headers: dict[str, str]) -> httpx.Response:
    timeout = get_settings().actions_timeout_seconds
    with guarded_http_client(timeout=timeout, follow_redirects=False) as client:
        return client.post(url, content=body, headers=headers)


def _once(dest: Resolved, *, event: str, delivery_id: str, fired_at: str, data: dict[str, Any], text: str, subject: str) -> int | None:
    if dest.kind == "email":
        return _send_email(dest, subject=subject, text=text, data=data)
    headers = {"Content-Type": "application/json", "User-Agent": "mymlflow-actions/1"}
    if dest.kind in catalog.JSON_KINDS:
        body = envelope(event, delivery_id, fired_at, data)
        headers.update(
            {
                "X-Mlflow-Event": event,
                "X-Mlflow-Delivery": delivery_id,
                "X-PyCaret-Event": event,
                "X-PyCaret-Delivery": delivery_id,
            }
        )
        if dest.secret:
            sig = sign(dest.secret, body)
            headers["X-Mlflow-Signature"] = sig
            headers["X-PyCaret-Signature"] = sig
        url = dest.url or ""
    elif dest.kind == "slack":
        body = json.dumps({"text": text, "link_names": 0}).encode("utf-8")
        url = dest.url or ""
    elif dest.kind == "teams":
        body = json.dumps(teams_payload(text, subject)).encode("utf-8")
        url = dest.url or ""
    elif dest.kind == "pagerduty":
        body = json.dumps(pagerduty_payload(dest.secret or "", text, subject, data, delivery_id)).encode("utf-8")
        url = PAGERDUTY_API
    elif dest.kind == "telegram":
        body = json.dumps(
            {
                "chat_id": dest.config.get("chat_id"),
                "text": text[:4000],
                "disable_web_page_preview": True,
            }
        ).encode("utf-8")
        url = f"{TELEGRAM_API}/bot{dest.secret}/sendMessage"
    else:  # pragma: no cover - kinds are validated on save
        raise ActionError("unknown destination kind", code="action_destination_kind_unknown")
    try:
        resp = _post(url, body=body, headers=headers)
    except EgressBlockedError as exc:
        raise ActionError(
            "that address is not allowed (private or internal)", code="action_blocked"
        ) from exc
    except httpx.TimeoutException as exc:
        raise ActionError("the destination did not answer in time", code="action_timeout", retryable=True) from exc
    except httpx.HTTPError as exc:
        raise ActionError(
            "the destination could not be reached", code="action_unreachable", retryable=True
        ) from exc
    if resp.is_success:
        return resp.status_code
    raise ActionError(
        f"the destination answered HTTP {resp.status_code}",
        code="action_http_error",
        retryable=resp.status_code == 429 or resp.status_code >= 500,
        status=resp.status_code,
    )


def _send_email(dest: Resolved, *, subject: str, text: str, data: dict[str, Any]) -> int | None:
    from pycaret_server import mailer
    from pycaret_server.db import get_session
    from pycaret_server.pred_schedules import recipients

    if not mailer.email_enabled():
        raise ActionError("email is not set up on this server", code="action_email_not_configured")
    with get_session() as s:
        users = recipients.resolve(s, dest.workspace_id, list(dest.config.get("user_ids") or []))
        addresses = [u.email for u in users]
    if not addresses:
        raise ActionError("nobody can receive this email any more", code="action_email_no_recipients")
    lines = [ln for ln in text.split("\n") if ln.strip()] or [text]
    msg_text, page = mailer.notification_message(
        heading=subject, lines=lines, link=data.get("link"), link_label="Open in mlflow"
    )
    sent = sum(1 for a in addresses if mailer.send_email(a, subject, msg_text, page))
    if not sent:
        raise ActionError("the email could not be sent", code="action_email_failed", retryable=True)
    return None


def send(
    dest: Resolved,
    *,
    event: str,
    delivery_id: str,
    fired_at: str,
    data: dict[str, Any],
    text: str,
    subject: str,
    attempts: int | None = None,
) -> Outcome:
    """Send with retries (transport errors, 429 and 5xx; backoff 1 s then 3 s)."""
    total = MAX_ATTEMPTS if attempts is None else max(1, attempts)
    last: ActionError | None = None
    for attempt in range(total):
        try:
            code = _once(
                dest, event=event, delivery_id=delivery_id, fired_at=fired_at, data=data, text=text, subject=subject
            )
            return Outcome(attempts=attempt + 1, http_status=code)
        except ActionError as exc:
            last = exc
            exc.params.setdefault("attempts", attempt + 1)
            if not exc.retryable or attempt == total - 1:
                break
            time.sleep(BACKOFF_SECONDS[min(attempt, len(BACKOFF_SECONDS) - 1)])
    assert last is not None
    raise last


def to_text(values: dict[str, Any], template: str, kind: str) -> str:
    return templating.render(template, values, kind=kind)
