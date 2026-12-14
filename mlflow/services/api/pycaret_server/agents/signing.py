"""Signed, short-lived URLs for an agent's data download and artifact uploads.

The signature covers ``agent | job | resource | expiry``, so a URL works for one
agent, one job and one resource only, and stops working after
``agent_signed_url_ttl_seconds``. The bearer token is required on top of it.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import time

from fastapi import status

from pycaret_server.config import get_settings
from pycaret_server.errors import ApiError


def _key() -> bytes:
    secret = get_settings().jwt_secret.encode("utf-8")
    return hmac.new(secret, b"mlflow-agent-signed-url-v1", hashlib.sha256).digest()


def _mac(agent_id: str, job_id: str, resource: str, exp: int) -> str:
    msg = f"{agent_id}|{job_id}|{resource}|{exp}".encode()
    return base64.urlsafe_b64encode(hmac.new(_key(), msg, hashlib.sha256).digest()).decode().rstrip("=")


def sign_path(path: str, agent_id: str, job_id: str, resource: str) -> str:
    """``path`` + ``?exp=..&sig=..`` (a relative URL the agent joins to its base URL)."""
    exp = int(time.time()) + get_settings().agent_signed_url_ttl_seconds
    return f"{path}?exp={exp}&sig={_mac(agent_id, job_id, resource, exp)}"


def verify(agent_id: str, job_id: str, resource: str, exp: str | None, sig: str | None) -> None:
    """Raise 403 unless ``sig`` is the unexpired signature of exactly this request."""
    try:
        exp_i = int(exp or "")
    except ValueError:
        exp_i = 0
    try:
        ok = bool(sig) and hmac.compare_digest(
            _mac(agent_id, job_id, resource, exp_i).encode(), (sig or "").encode("utf-8")
        )
    except Exception:  # noqa: BLE001 - anything odd in the query string is a bad signature
        ok = False
    if not ok or exp_i < time.time():
        raise ApiError(
            status.HTTP_403_FORBIDDEN,
            "agent_url_invalid",
            "this agent URL is invalid or has expired",
        )
