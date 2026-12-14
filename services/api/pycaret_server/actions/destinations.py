"""Destinations: validation, encrypted storage and the public (secret-free) view."""

from __future__ import annotations

import re
import secrets
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

from fastapi import status
from sqlalchemy.orm import Session

from pycaret_server.actions import catalog
from pycaret_server.actions.errors import ActionError
from pycaret_server.config import get_settings
from pycaret_server.crypto import decrypt, encrypt
from pycaret_server.db import ActionDestination
from pycaret_server.errors import ApiError
from pycaret_server.security.destinations import require_public_destination

TOKEN_RE = re.compile(r"^\d{5,12}:[A-Za-z0-9_-]{30,60}$")
ROUTING_KEY_RE = re.compile(r"^[A-Za-z0-9]{32}$")
PAGERDUTY_HOST = "events.pagerduty.com"
CHAT_RE = re.compile(r"^(-?\d{1,20}|@[A-Za-z0-9_]{5,32})$")
#: kind -> (allowed host test, https only)
_HOSTS = {
    "slack": (lambda h: h == "hooks.slack.com", True),
    "zapier": (lambda h: h == "hooks.zapier.com", True),
    "make": (lambda h: h.endswith((".make.com", ".integromat.com")) or h == "make.com", True),
    # inbox-activity: Teams incoming webhooks / Workflows (Power Automate) addresses.
    "teams": (
        lambda h: h.endswith((".webhook.office.com", ".logic.azure.com", ".powerplatform.com", ".office.com"))
        or h in ("outlook.office.com", "outlook.office365.com"),
        True,
    ),
    "n8n": (lambda h: True, False),
    "webhook": (lambda h: True, False),
}


def _bad(code: str, message: str, **params: Any) -> ApiError:
    return ApiError(status.HTTP_422_UNPROCESSABLE_ENTITY, code, message, **params)


@dataclass
class Resolved:
    """A destination with its secrets decrypted, for one send. Never logged, never serialised."""

    kind: str
    url: str | None
    secret: str | None
    config: dict[str, Any]
    workspace_id: str = ""


def _clean_url(kind: str, url: Any) -> tuple[str, str]:
    if not isinstance(url, str) or not url.strip():
        raise _bad("action_destination_url_required", "this destination needs a web address", kind=kind)
    url = url.strip()
    if len(url) > 1000:
        raise _bad("action_destination_url_invalid", "that web address is too long", kind=kind)
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    ok_host, https_only = _HOSTS[kind]
    if parts.scheme not in ("http", "https") or not host or parts.username or parts.password:
        raise _bad(
            "action_destination_url_invalid", "enter a full http(s) address without a password", kind=kind
        )
    if https_only and parts.scheme != "https":
        raise _bad("action_destination_url_invalid", "this destination needs an https address", kind=kind)
    if not ok_host(host):
        raise _bad(
            "action_destination_host_not_allowed",
            f"that address does not look like a {kind} one",
            kind=kind,
        )
    require_public_destination(url)
    return url, host


def build(
    db: Session,
    workspace_id: str,
    kind: str,
    *,
    url: Any = None,
    secret: Any = None,
    bot_token: Any = None,
    chat_id: Any = None,
    user_ids: Any = None,
    routing_key: Any = None,
    previous: ActionDestination | None = None,
) -> tuple[dict[str, Any], str | None]:
    """Validate the fields of ``kind`` and return the column values to store.

    Returns ``(columns, generated_secret)``; ``generated_secret`` is the signing
    secret made for a webhook that had none: it is shown once to the person.
    On an edit (``previous``) the fields left out keep their stored value.
    """
    if kind not in catalog.KINDS:
        raise _bad("action_destination_kind_unknown", f"unknown destination kind {kind!r}", kind=str(kind)[:20])
    cols: dict[str, Any] = {"kind": kind}
    config: dict[str, Any] = dict(previous.config or {}) if previous else {}
    generated: str | None = None

    if kind == "pagerduty":
        if routing_key is None and previous is not None:
            cols["secret_encrypted"] = previous.secret_encrypted
        else:
            key = routing_key.strip() if isinstance(routing_key, str) else ""
            if not ROUTING_KEY_RE.match(key):
                raise _bad(
                    "action_pagerduty_key_invalid",
                    "the PagerDuty integration (routing) key has 32 letters and digits",
                )
            cols["secret_encrypted"] = encrypt(key)
        config["url_host"] = PAGERDUTY_HOST
        cols["url_encrypted"] = None
    elif kind in catalog.JSON_KINDS or kind in ("slack", "teams"):
        if url is None and previous is not None:
            cols["url_encrypted"] = previous.url_encrypted
        else:
            clean, host = _clean_url(kind, url)
            cols["url_encrypted"] = encrypt(clean)
            config["url_host"] = host
        if kind in catalog.SIGNED_KINDS or secret:
            if secret:
                if not isinstance(secret, str) or not 8 <= len(secret) <= 200:
                    raise _bad("action_secret_invalid", "the signing secret needs 8 to 200 characters")
                cols["secret_encrypted"] = encrypt(secret)
            elif previous is not None and previous.secret_encrypted:
                cols["secret_encrypted"] = previous.secret_encrypted
            else:
                generated = "whsec_" + secrets.token_urlsafe(24)
                cols["secret_encrypted"] = encrypt(generated)
        elif previous is not None:
            cols["secret_encrypted"] = previous.secret_encrypted
    elif kind == "telegram":
        if bot_token is None and previous is not None:
            cols["secret_encrypted"] = previous.secret_encrypted
        else:
            if not isinstance(bot_token, str) or not TOKEN_RE.match(bot_token.strip()):
                raise _bad(
                    "action_telegram_token_invalid",
                    "that does not look like a Telegram bot token (123456:ABC...)",
                )
            cols["secret_encrypted"] = encrypt(bot_token.strip())
        if chat_id is None and previous is not None:
            pass
        else:
            cid = str(chat_id).strip() if chat_id is not None else ""
            if not CHAT_RE.match(cid):
                raise _bad(
                    "action_telegram_chat_invalid",
                    "the chat id is a number (negative for groups) or @channelname",
                )
            config["chat_id"] = cid
        cols["url_encrypted"] = None
    else:  # email
        from pycaret_server.pred_schedules import recipients

        if user_ids is None and previous is not None:
            ids = list(config.get("user_ids") or [])
        else:
            ids = list(dict.fromkeys(user_ids or [])) if isinstance(user_ids, list) else []
        if not ids or not all(isinstance(i, str) for i in ids):
            raise _bad("action_email_recipients_required", "choose at least one workspace member to email")
        cap = get_settings().pred_max_recipients
        if len(ids) > cap:
            raise _bad("action_too_many_recipients", f"at most {cap} recipients", max=cap)
        ok = {u.id for u in recipients.eligible(db, workspace_id)}
        if any(i not in ok for i in ids):
            raise _bad(
                "action_recipient_not_allowed",
                "only workspace members with a verified email can receive messages",
            )
        config["user_ids"] = ids
        cols["url_encrypted"] = None
        cols["secret_encrypted"] = None
    cols["config"] = config
    return cols, generated


def resolve(dest: ActionDestination) -> Resolved:
    try:
        url = decrypt(dest.url_encrypted) if dest.url_encrypted else None
        secret = decrypt(dest.secret_encrypted) if dest.secret_encrypted else None
    except Exception as exc:  # noqa: BLE001
        raise ActionError(
            "the stored credentials of this destination cannot be read; save it again",
            code="action_destination_unreadable",
        ) from exc
    return Resolved(
        kind=dest.kind,
        url=url,
        secret=secret,
        config=dict(dest.config or {}),
        workspace_id=dest.workspace_id,
    )


def hint(dest: ActionDestination) -> str:
    """What people may see of where a destination points (never a token or a full URL)."""
    cfg = dest.config or {}
    if dest.kind == "telegram":
        cid = str(cfg.get("chat_id") or "")
        return cid if cid.startswith("@") else ("\u2026" + cid[-4:] if len(cid) > 4 else cid)
    if dest.kind == "email":
        return str(len(cfg.get("user_ids") or []))
    return str(cfg.get("url_host") or "")
