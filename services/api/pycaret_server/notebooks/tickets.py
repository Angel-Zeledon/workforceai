"""Signed, short-lived tickets for the notebook proxy (HMAC-SHA256 over the JWT secret).

- ``enter`` (60 s): in the URL the app opens on the notebook origin; the ``enter`` route trades it for
- ``ssh`` (60 s): minted by an authenticated call, presented once on the SSH WebSocket (no cookie there).
- ``proxy`` (cookie, ``notebook_proxy_ticket_ttl_seconds``): HttpOnly cookie scoped to one server's proxy path.

A ticket names ONE server and ONE user and a purpose, so a cookie for server A opens nothing else and
an ``enter`` URL cannot be replayed as a cookie.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time

from pycaret_server.config import get_settings

ENTER = "enter"
PROXY = "proxy"
SSH = "ssh"
ENTER_TTL = 60
SSH_TTL = 60


def _key() -> bytes:
    return hashlib.sha256(b"notebook-proxy|" + get_settings().jwt_secret.encode("utf-8")).digest()


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def make_ticket(server_id: str, user_id: str, purpose: str, ttl: int, *, now: float | None = None) -> str:
    body = json.dumps(
        {"s": server_id, "u": user_id, "p": purpose, "e": int((time.time() if now is None else now) + ttl)},
        separators=(",", ":"),
    ).encode("utf-8")
    sig = hmac.new(_key(), body, hashlib.sha256).digest()
    return f"{_b64(body)}.{_b64(sig)}"


def verify_ticket(token: str | None, server_id: str, purpose: str, *, now: float | None = None) -> str | None:
    """The user id the ticket was issued to, or ``None`` when it is wrong, expired or for another server."""
    if not token or len(token) > 512 or "." not in token:
        return None
    raw_body, _, raw_sig = token.partition(".")
    try:
        body = _unb64(raw_body)
        sig = _unb64(raw_sig)
    except (ValueError, TypeError):
        return None
    good = hmac.new(_key(), body, hashlib.sha256).digest()
    if not hmac.compare_digest(sig, good):
        return None
    try:
        data = json.loads(body)
    except ValueError:
        return None
    if not isinstance(data, dict) or data.get("s") != server_id or data.get("p") != purpose:
        return None
    exp = data.get("e")
    if not isinstance(exp, int) or exp < (time.time() if now is None else now):
        return None
    user = data.get("u")
    return user if isinstance(user, str) and user else None


def cookie_name(server_id: str) -> str:
    return "mlfes_nb_" + server_id.replace("-", "")[:32]
