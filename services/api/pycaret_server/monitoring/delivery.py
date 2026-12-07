"""Alert destination delivery."""

from __future__ import annotations

import json
import logging
from email.message import EmailMessage
from typing import Any

from sqlalchemy import func, select

from pycaret_server import mailer
from pycaret_server.config import get_settings
from pycaret_server.db import User, WorkspaceMember, get_session
from pycaret_server.security.egress import guarded_http_client

_log = logging.getLogger(__name__)


def deliver_fired_rule(fired: dict[str, Any]) -> tuple[bool, str | None]:
    """Send one fired-rule notification to its destination.

    ``fired`` matches the dict shape returned by
    ``evaluate_rules_for_workspace`` (see ``api/monitoring.py``).
    Returns ``(ok, error_message)`` so the caller can stamp the
    AlertRule row with the result.
    """
    kind = str(fired.get("destination_kind", "")).lower()
    config = dict(fired.get("destination_config") or {})
    text = _format_message(fired)
    try:
        if kind == "slack":
            return _post_slack(config, text, fired)
        if kind == "webhook":
            return _post_webhook(config, text, fired)
        if kind == "email":
            return _send_email(config, text, fired)
    except Exception as exc:  # noqa: BLE001
        _log.exception("alert delivery failed")
        return False, f"{type(exc).__name__}: {exc}"
    return False, f"unknown destination_kind {kind!r}"


def _format_message(fired: dict[str, Any]) -> str:
    name = fired.get("name") or "unnamed"
    metric = fired.get("metric")
    val = fired.get("agg_value")
    comp = fired.get("comparator")
    thr = fired.get("threshold")
    return (
        f":rotating_light: mymlflow alert *{name}* fired — `{metric}` {val:.4g} {comp} {thr}"
        if isinstance(val, (int, float))
        else f":rotating_light: mymlflow alert *{name}* fired — {metric} {comp} {thr}"
    )


def _post_slack(
    config: dict[str, Any], text: str, fired: dict[str, Any]
) -> tuple[bool, str | None]:
    url = config.get("webhook_url")
    if not url:
        return False, "slack config missing webhook_url"
    payload = {"text": text, "attachments": [{"text": json.dumps(fired, default=str)}]}
    return _http_post_json(str(url), payload)


def _post_webhook(
    config: dict[str, Any], text: str, fired: dict[str, Any]
) -> tuple[bool, str | None]:
    url = config.get("url")
    if not url:
        return False, "webhook config missing url"
    body = {"text": text, **fired}
    return _http_post_json(str(url), body, extra_headers=config.get("headers") or {})


def _send_email(
    config: dict[str, Any], text: str, fired: dict[str, Any]
) -> tuple[bool, str | None]:
    settings = get_settings()
    if not settings.smtp_host:
        return False, "SMTP not configured (set PYCARET_SMTP_HOST)"
    to_list = config.get("to")
    if not isinstance(to_list, list) or not to_list:
        return False, "email config needs to: [...]"
    if settings.allow_public_signup:
        # Anyone can open a workspace here: without this the server's mail
        # account would send a stranger's text to any address.
        with get_session() as db:
            allowed = member_emails(db, str(fired.get("workspace_id") or ""))
        to_list = [t for t in to_list if str(t).strip().lower() in allowed]
        if not to_list:
            return False, "email recipients must be members of the workspace"
    msg = EmailMessage()
    msg["Subject"] = " ".join(f"mymlflow alert: {fired.get('name', 'fired')}".split())[:200]
    msg["From"] = settings.smtp_from or settings.smtp_username or "pycaret@localhost"
    msg["To"] = ", ".join(map(str, to_list))
    msg.set_content(text + "\n\n" + json.dumps(fired, indent=2, default=str))
    try:
        mailer.deliver(msg)
        return True, None
    except Exception as exc:  # noqa: BLE001
        return False, f"{type(exc).__name__}: {exc}"


def member_emails(db: Any, workspace_id: str) -> set[str]:
    """Lower-cased addresses of the active members of ``workspace_id``."""
    rows = db.scalars(
        select(func.lower(User.email))
        .join(WorkspaceMember, WorkspaceMember.user_id == User.id)
        .where(WorkspaceMember.workspace_id == workspace_id, User.is_active.is_(True))
    ).all()
    return {str(e) for e in rows}


# Headers an alert rule may not set: framing, routing, and the ones cloud
# metadata services ask for.
_BLOCKED_HEADERS = frozenset(
    {
        "host",
        "content-length",
        "content-type",
        "transfer-encoding",
        "connection",
        "upgrade",
        "te",
        "trailer",
        "expect",
        "proxy-authorization",
        "metadata",
        "metadata-flavor",
        "x-aws-ec2-metadata-token",
        "x-aws-ec2-metadata-token-ttl-seconds",
        "x-forwarded-for",
        "x-forwarded-host",
        "x-forwarded-proto",
        "x-real-ip",
    }
)


def _safe_headers(headers: Any) -> dict[str, str]:
    if not isinstance(headers, dict):
        return {}
    return {
        str(k): str(v) for k, v in headers.items() if str(k).strip().lower() not in _BLOCKED_HEADERS
    }


def _http_post_json(
    url: str,
    body: dict[str, Any],
    extra_headers: dict[str, str] | None = None,
) -> tuple[bool, str | None]:
    data = json.dumps(body, default=str).encode("utf-8")
    headers = {"Content-Type": "application/json", **_safe_headers(extra_headers)}
    try:
        with guarded_http_client(timeout=10, follow_redirects=False) as client:
            resp = client.post(url, content=data, headers=headers)
        if resp.is_success:
            return True, None
        return False, f"http {resp.status_code}"
    except Exception as exc:  # noqa: BLE001
        return False, f"{type(exc).__name__}: {exc}"
