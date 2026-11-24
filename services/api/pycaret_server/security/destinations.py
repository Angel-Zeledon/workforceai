"""Write-time check of a URL a user wants the server to call (webhooks, alerts).

The connection itself goes through :mod:`pycaret_server.security.egress`,
which checks again at connect time; this only turns an obviously refused
destination into a coded error when it is saved instead of a silent delivery
failure later.
"""

from __future__ import annotations

from pycaret_server.errors import ApiError
from pycaret_server.security.egress import EgressBlockedError, check_url


def require_public_destination(url: str) -> None:
    """422 for a URL the egress policy refuses (no DNS lookup)."""
    try:
        check_url(url, resolve_host=False)
    except EgressBlockedError as exc:
        raise ApiError(
            422,
            "destination_not_allowed",
            f"this destination is not allowed: {exc}",
        ) from exc
