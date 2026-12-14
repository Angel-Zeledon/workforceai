"""Which external brokers a stream consumer may connect to.

A broker host is accepted when the operator listed it in ``stream_allowed_hosts``
(exact host, or ``*.example.com``), or when every address it resolves to is public under
the server's egress policy (same rule as webhooks and data sources). The check runs when
the consumer is saved (no DNS: coded 422) and again, with DNS, each time it connects.
"""

from __future__ import annotations

from urllib.parse import urlsplit

from pycaret_server.config import get_settings
from pycaret_server.serving_ops.streams.sources import SourceUnavailable


def broker_hosts(kind: str, value: str) -> list[tuple[str, int | None]]:
    """``[(host, port)]`` of a Redis URL or a Kafka bootstrap list."""
    value = (value or "").strip()
    if not value:
        raise SourceUnavailable("stream_url_invalid", "the broker address is empty")
    if kind == "redis_streams":
        parts = urlsplit(value)
        if parts.scheme not in ("redis", "rediss") or not parts.hostname:
            raise SourceUnavailable(
                "stream_url_invalid", "a Redis address looks like redis://host:6379/0 or rediss://..."
            )
        try:
            port = parts.port
        except ValueError as exc:
            raise SourceUnavailable("stream_url_invalid", "the broker port is not valid") from exc
        return [(parts.hostname, port)]
    out: list[tuple[str, int | None]] = []
    for item in value.split(","):
        item = item.strip()
        if not item:
            continue
        if "://" in item:
            item = item.split("://", 1)[1]
        host, _, port_s = item.rpartition(":") if item.count(":") == 1 else (item, "", "")
        if not host:
            host, port_s = port_s, ""
        try:
            port = int(port_s) if port_s else None
        except ValueError as exc:
            raise SourceUnavailable("stream_url_invalid", "the broker port is not valid") from exc
        out.append((host.strip("[]"), port))
    if not out or len(out) > 20:
        raise SourceUnavailable("stream_url_invalid", "give 1 to 20 Kafka brokers as host:port")
    return out


def _allowlisted(host: str) -> bool:
    h = host.lower().rstrip(".")
    for pattern in get_settings().stream_allowed_hosts or []:
        p = str(pattern).lower().strip().rstrip(".")
        if not p:
            continue
        if p.startswith("*."):
            if h.endswith(p[1:]):
                return True
        elif h == p:
            return True
    return False


def check_broker_url(kind: str, value: str, *, resolve: bool = True) -> None:
    """``SourceUnavailable("stream_host_not_allowed")`` for a refused broker."""
    from pycaret_server.security.egress import EgressBlockedError, check_host, check_host_static

    for host, port in broker_hosts(kind, value):
        if _allowlisted(host):
            continue
        try:
            if resolve:
                check_host(host, port)
            else:
                check_host_static(host)
        except EgressBlockedError as exc:
            raise SourceUnavailable(
                "stream_host_not_allowed",
                f"the broker {host} is not allowed: {exc}",
            ) from exc
        except OSError as exc:
            raise SourceUnavailable(
                "stream_connection_failed", f"the broker {host} could not be resolved"
            ) from exc
