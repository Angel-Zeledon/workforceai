"""Egress check for connectors whose client library cannot be pinned to the checked address."""

from __future__ import annotations

from typing import Any

from pycaret_server.datasources._sql_common import checked_host, checked_port


def check_host_port(host: Any, port: Any = None) -> str:
    """Validate ``host`` (a hostname or IP) and ``port``, run the egress policy, return the host.

    Raises ``InvalidNameError`` for a malformed value and ``EgressBlockedError`` for a
    destination the policy refuses (private, loopback, link-local, cloud metadata). A name that
    does not resolve raises ``OSError``, which the connection test reports as unreachable.
    """
    from pycaret_server.security import egress

    h = checked_host(host)
    p = checked_port(port) if port not in (None, "") else None
    egress.check_host(h, p)
    return h


def pinned_address(host: Any, port: Any = None) -> str:
    """The first allowed IPv4 (else IPv6) address of ``host``, for libraries that take an IP."""
    from pycaret_server.security import egress

    h = checked_host(host)
    p = checked_port(port) if port not in (None, "") else None
    ips = egress.check_host(h, p)
    return next((a for a in ips if ":" not in a), ips[0])
