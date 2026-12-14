"""Where user-supplied ONNX is checked and run: the sandbox service, in-process (dev), or nowhere.

``sandbox``  the separate service (no secrets, no network) reached through ``client``.
``local``    the in-process / child-of-API path. Only outside production: in the API
             container it would parse attacker bytes next to the secrets.
``off``      the feature is unavailable.

A feature is switched on deliberately in production: the sandbox URL (and token) AND the
feature's own flag. An explicit ``false`` / ``off`` always wins.
"""

from __future__ import annotations

from typing import Any

from pycaret_server.config import get_settings

SANDBOX = "sandbox"
LOCAL = "local"
OFF = "off"


def _has_url(s: Any) -> bool:
    return bool(str(getattr(s, "onnx_sandbox_url", "") or "").strip())


def _resolve(flag_on: bool | None, s: Any) -> str:
    """``flag_on``: True / False for an explicit choice, ``None`` for "not set"."""
    if flag_on is False:
        return OFF
    prod = getattr(s, "environment", "dev") == "prod"
    if flag_on is None and prod:
        return OFF
    if _has_url(s):
        return SANDBOX
    return OFF if prod else LOCAL


def tracking_backend(s: Any | None = None) -> str:
    """Backend for ONNX models registered from code and served from them."""
    s = s or get_settings()
    return _resolve(getattr(s, "tracking_onnx_enabled", None), s)


def agent_backend(s: Any | None = None) -> str:
    """Backend for the ONNX files compute agents upload."""
    s = s or get_settings()
    mode = (getattr(s, "agent_onnx_verify", None) or "").strip().lower()
    if mode == "off":
        return OFF
    if mode == "sandbox":
        return SANDBOX if _has_url(s) else OFF
    if mode == "local":
        return _resolve(True, s)
    return _resolve(None, s)
