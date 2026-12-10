"""HTTP client for every outbound call of this package (egress-guarded; swappable in tests)."""

from __future__ import annotations

from typing import Any

import httpx

_test_transport: httpx.BaseTransport | None = None


def set_test_transport(transport: httpx.BaseTransport | None) -> None:
    """Route every call through ``transport`` (an ``httpx.MockTransport``); ``None`` restores."""
    global _test_transport
    _test_transport = transport


def client(**kwargs: Any) -> httpx.Client:
    """An ``httpx.Client`` that never dials private or metadata addresses.

    Redirects are not followed so a public host cannot bounce a signed or authenticated
    request anywhere else.
    """
    kwargs.setdefault("timeout", 10.0)
    kwargs.setdefault("follow_redirects", False)
    if _test_transport is not None:
        return httpx.Client(transport=_test_transport, **kwargs)
    from pycaret_server.security.egress import guarded_http_client

    return guarded_http_client(**kwargs)
