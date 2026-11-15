"""Egress guard: the one place that decides where the server may connect.

Connectors (HTTP API, SQL hosts) and the LLM ``base_url`` take a
destination from a workspace member. Without a check the API server or
worker can be steered at loopback services, the private network or the
cloud metadata endpoint (server-side request forgery). Every such client
goes through this module:

- :func:`check_host` resolves a host and refuses it unless **every**
  resolved address is allowed (a name with one public and one private
  record is refused).
- :func:`guarded_http_client` returns an ``httpx.Client`` whose transport
  re-runs that check inside ``connect_tcp`` and then dials the exact IP
  it validated, so DNS rebinding between the check and the connect cannot
  swap the address. TLS still verifies against the original host name.
- :func:`guard_sql_engine` checks the host on every DBAPI connect
  (SQLAlchemy ``do_connect``) and, for Postgres/Redshift, pins the
  validated IP through libpq's ``hostaddr``.

Address classes:

- *public* (``is_global``): always allowed.
- *private* (loopback, RFC 1918, CGNAT ``100.64/10``, IPv6 ULA and
  site-local): allowed only when ``PYCARET_ALLOW_PRIVATE_EGRESS=true``,
  the switch for self-hosted installs whose databases or LLM live on the
  internal network or on the same machine.
- *blocked* (link-local, cloud metadata, multicast, unspecified, reserved
  and every other non-global range): refused even with that switch.

``PYCARET_EGRESS_ALLOWED_HOSTS`` names hosts, ``*.suffix`` patterns and
IPs/CIDRs that are always allowed, whatever their class.

IPv4 addresses embedded in IPv6 (mapped ``::ffff:a.b.c.d``, compatible
``::a.b.c.d``, NAT64 ``64:ff9b::/96`` and 6to4) are judged by the IPv4
address they carry.
"""

from __future__ import annotations

import ipaddress
import socket
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

IPAddress = ipaddress.IPv4Address | ipaddress.IPv6Address
IPNetwork = ipaddress.IPv4Network | ipaddress.IPv6Network


class EgressBlockedError(ValueError):
    """A destination the egress policy refuses.

    The message is written by this module (never upstream text), so it is
    safe to show to the client. It deliberately omits resolved addresses,
    which would turn the error into a DNS oracle for internal names.
    """


_HINT = (
    "Private, loopback, link-local and cloud-metadata addresses are blocked. "
    "On a self-hosted install, set PYCARET_ALLOW_PRIVATE_EGRESS=true or list the "
    "host in PYCARET_EGRESS_ALLOWED_HOSTS."
)

# Cloud metadata services (AWS IMDS / ECS / EKS pod identity, GCP, Azure,
# Oracle, Alibaba). All but Alibaba's are link-local anyway; listing them
# keeps them blocked even if an operator allows a whole range around them.
_METADATA_IPS: frozenset[IPAddress] = frozenset(
    ipaddress.ip_address(a)
    for a in (
        "169.254.169.254",
        "169.254.170.2",
        "169.254.170.23",
        "100.100.100.200",
        "fd00:ec2::254",
        "fd00:ec2::23",
    )
)
_METADATA_HOSTS = frozenset(
    {
        "metadata",
        "metadata.google.internal",
        "metadata.goog",
        "instance-data",
        "instance-data.ec2.internal",
    }
)
_PRIVATE_NETS: tuple[IPNetwork, ...] = tuple(
    ipaddress.ip_network(n)
    for n in (
        "10.0.0.0/8",
        "172.16.0.0/12",
        "192.168.0.0/16",
        "100.64.0.0/10",
        "127.0.0.0/8",
        "::1/128",
        "fc00::/7",
        "fec0::/10",
    )
)
_NAT64 = ipaddress.ip_network("64:ff9b::/96")


# ------------------------------------------------------------------ policy


@dataclass(frozen=True)
class EgressPolicy:
    allow_private: bool = False
    allowed_hosts: frozenset[str] = frozenset()
    allowed_suffixes: tuple[str, ...] = ()
    allowed_networks: tuple[IPNetwork, ...] = ()

    @classmethod
    def from_settings(cls, allow_private: bool, allowed: str) -> EgressPolicy:
        hosts: set[str] = set()
        suffixes: list[str] = []
        nets: list[IPNetwork] = []
        for raw in allowed.replace(";", ",").replace("\n", ",").split(","):
            item = raw.strip().lower().rstrip(".")
            if not item:
                continue
            try:
                nets.append(ipaddress.ip_network(item.strip("[]"), strict=False))
                continue
            except ValueError:
                pass
            if item.startswith("*."):
                suffixes.append(item[1:])
            else:
                hosts.add(item)
        return cls(bool(allow_private), frozenset(hosts), tuple(suffixes), tuple(nets))

    def host_allowlisted(self, host: str) -> bool:
        return host in self.allowed_hosts or any(host.endswith(s) for s in self.allowed_suffixes)

    def ip_allowlisted(self, ip: IPAddress) -> bool:
        return any(ip.version == n.version and ip in n for n in self.allowed_networks)


def current_policy() -> EgressPolicy:
    from pycaret_server.config import get_settings

    s = get_settings()
    return EgressPolicy.from_settings(s.allow_private_egress, s.egress_allowed_hosts)


# --------------------------------------------------------------- addresses


def _unwrap(ip: IPAddress) -> IPAddress:
    """The IPv4 address an IPv6 address carries, if any."""
    if isinstance(ip, ipaddress.IPv6Address):
        if ip.ipv4_mapped is not None:
            return ip.ipv4_mapped
        if ip in _NAT64:
            return ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF)
        if ip.sixtofour is not None:
            return ip.sixtofour
        if 1 < int(ip) < 2**32:  # deprecated IPv4-compatible ::a.b.c.d
            return ipaddress.IPv4Address(int(ip))
    return ip


def classify(ip: IPAddress) -> str:
    """``"public"``, ``"private"`` or ``"blocked"`` (see the module docstring)."""
    ip = _unwrap(ip)
    if ip in _METADATA_IPS:
        return "blocked"
    if ip.is_link_local or ip.is_multicast or ip.is_unspecified:
        return "blocked"
    # Before ``is_reserved``: Python counts ``::1`` as part of reserved ``::/8``.
    if ip.is_loopback or any(ip.version == n.version and ip in n for n in _PRIVATE_NETS):
        return "private"
    if ip.is_global and not ip.is_reserved:
        return "public"
    return "blocked"


def check_ip(ip: IPAddress | str, policy: EgressPolicy | None = None) -> None:
    """Raise :class:`EgressBlockedError` unless ``ip`` may be dialled."""
    policy = policy or current_policy()
    addr = ipaddress.ip_address(ip) if isinstance(ip, str) else ip
    if policy.ip_allowlisted(addr) or policy.ip_allowlisted(_unwrap(addr)):
        return
    kind = classify(addr)
    if kind == "public" or (kind == "private" and policy.allow_private):
        return
    raise EgressBlockedError(f"The server is not allowed to connect to that address. {_HINT}")


def _literal_ip(host: str) -> IPAddress | None:
    try:
        return ipaddress.ip_address(host.split("%", 1)[0])
    except ValueError:
        return None


def _normalise_host(host: str) -> str:
    h = str(host or "").strip().lower()
    if h.startswith("[") and h.endswith("]"):
        h = h[1:-1]
    return h.rstrip(".")


# Indirection so tests can mock name resolution without touching ``socket``.
_getaddrinfo = socket.getaddrinfo


def resolve(host: str, port: int | None = None) -> list[str]:
    """Every address ``host`` resolves to, in resolver order, de-duplicated."""
    infos = _getaddrinfo(host, port or 0, type=socket.SOCK_STREAM)
    out: list[str] = []
    for info in infos:
        addr = str(info[4][0]).split("%", 1)[0]
        if addr not in out:
            out.append(addr)
    return out


def check_host_static(host: str, policy: EgressPolicy | None = None) -> None:
    """The checks that need no DNS: literal IPs and well-known names."""
    policy = policy or current_policy()
    h = _normalise_host(host)
    if not h:
        raise EgressBlockedError("The destination host is empty.")
    lit = _literal_ip(h)
    if lit is not None:
        check_ip(lit, policy)
        return
    if policy.host_allowlisted(h):
        return
    if h in _METADATA_HOSTS:
        raise EgressBlockedError(f"The server is not allowed to connect to that address. {_HINT}")
    if (h == "localhost" or h.endswith(".localhost")) and not policy.allow_private:
        raise EgressBlockedError(f"The server is not allowed to connect to that address. {_HINT}")


def check_host(host: str, port: int | None = None, policy: EgressPolicy | None = None) -> list[str]:
    """Resolve ``host`` and return its addresses if every one is allowed.

    Raises :class:`EgressBlockedError` for a refused destination and lets
    ``OSError`` (``socket.gaierror``) through for a name that does not
    resolve, so callers report "could not reach" as before.
    """
    policy = policy or current_policy()
    h = _normalise_host(host)
    check_host_static(h, policy)
    lit = _literal_ip(h)
    if lit is not None:
        return [str(lit)]
    ips = resolve(h, port)
    if not ips:
        raise OSError(f"could not resolve {h!r}")
    if not policy.host_allowlisted(h):
        for ip in ips:
            check_ip(ip, policy)
    return ips


def check_url(
    url: str,
    *,
    schemes: Iterable[str] = ("http", "https"),
    resolve_host: bool = True,
    policy: EgressPolicy | None = None,
) -> None:
    """Validate a URL's scheme and host (resolving it unless told not to)."""
    policy = policy or current_policy()
    parts = urlsplit(str(url or "").strip())
    if parts.scheme.lower() not in set(schemes):
        raise EgressBlockedError(
            f"Only {', '.join(sorted(set(schemes)))} URLs are allowed for this destination."
        )
    if not parts.hostname:
        raise EgressBlockedError("The URL has no host.")
    if resolve_host:
        try:
            port = parts.port
        except ValueError as exc:
            raise EgressBlockedError("The URL has an invalid port.") from exc
        check_host(parts.hostname, port, policy)
    else:
        check_host_static(parts.hostname, policy)


# --------------------------------------------------------------- LLM URL


def check_llm_base_url(url: str | None, policy: EgressPolicy | None = None) -> None:
    """Write-time check of an LLM ``base_url`` (no DNS; connect time re-checks).

    ``https`` only. Plain ``http`` is accepted only for destinations the
    operator opened up (private egress on, or an allowlisted host), which
    covers a local Ollama or vLLM server.
    """
    if not url:
        return
    policy = policy or current_policy()
    parts = urlsplit(url.strip())
    scheme = parts.scheme.lower()
    host = _normalise_host(parts.hostname or "")
    if parts.username or parts.password:
        raise EgressBlockedError("The base URL must not contain a user name or password.")
    if scheme == "http":
        lit = _literal_ip(host)
        opened = policy.allow_private or policy.host_allowlisted(host)
        if lit is not None and policy.ip_allowlisted(lit):
            opened = True
        if not opened:
            raise EgressBlockedError(
                "The base URL must use https. Plain http is allowed only for internal "
                "servers the operator enabled (PYCARET_ALLOW_PRIVATE_EGRESS or "
                "PYCARET_EGRESS_ALLOWED_HOSTS)."
            )
    check_url(url, schemes=("http", "https"), resolve_host=False, policy=policy)


# --------------------------------------------------------------- httpx


def _guarded_backend() -> Any:
    import httpcore

    class _GuardedBackend(httpcore.SyncBackend):
        """Checks the destination inside ``connect_tcp`` and dials the checked IP."""

        def connect_tcp(  # type: ignore[override]
            self,
            host: str,
            port: int,
            timeout: float | None = None,
            local_address: str | None = None,
            socket_options: Any = None,
        ) -> Any:
            try:
                ips = check_host(host, port)
            except EgressBlockedError:
                raise
            except OSError as exc:
                raise httpcore.ConnectError(f"could not resolve {host!r}") from exc
            last: Exception | None = None
            for ip in ips:
                try:
                    return super().connect_tcp(
                        ip,
                        port,
                        timeout=timeout,
                        local_address=local_address,
                        socket_options=socket_options,
                    )
                except (httpcore.ConnectError, httpcore.ConnectTimeout) as exc:
                    last = exc
            assert last is not None
            raise last

        def connect_unix_socket(self, *args: Any, **kwargs: Any) -> Any:  # noqa: ARG002
            raise EgressBlockedError("Unix sockets are not allowed for this destination.")

    return _GuardedBackend()


def guarded_transport(**kwargs: Any) -> Any:
    """An ``httpx.HTTPTransport`` that runs the egress check on every connect."""
    import httpx

    transport = httpx.HTTPTransport(**kwargs)
    pool = transport._pool
    if not hasattr(pool, "_network_backend"):  # pragma: no cover - httpcore changed
        raise RuntimeError("httpcore no longer exposes _network_backend; update the egress guard")
    pool._network_backend = _guarded_backend()
    return transport


def guarded_http_client(**kwargs: Any) -> Any:
    """An ``httpx.Client`` for user-chosen destinations.

    Direct connections are checked at connect time (pinned IP). A request
    that ``httpx`` routes through an environment proxy is checked by name
    before it is sent, since the proxy, not this process, dials the target.
    """
    import httpx

    transport = guarded_transport()
    client = httpx.Client(transport=transport, **kwargs)

    def _precheck(request: Any) -> None:
        route = getattr(client, "_transport_for_url", None)
        if route is not None and route(request.url) is transport:
            return
        check_host(request.url.host, request.url.port)

    client.event_hooks["request"].append(_precheck)
    return client


# --------------------------------------------------------------- SQL


def guard_sql_engine(engine: Any) -> Any:
    """Check the engine's host on every DBAPI connect; pin it for Postgres.

    Non-``Engine`` objects (test doubles) and SQLite pass through untouched.
    """
    try:
        from sqlalchemy import event
        from sqlalchemy.engine import Engine
    except ImportError:  # pragma: no cover
        return engine
    if not isinstance(engine, Engine):
        return engine
    url = engine.url
    backend = url.get_backend_name()
    if backend == "sqlite":
        return engine
    host = url.host or "localhost"
    port = url.port

    def _check(_dialect: Any, _rec: Any, _cargs: Any, cparams: dict[str, Any]) -> None:
        ips = check_host(host, port)
        if backend == "postgresql":
            # libpq dials ``hostaddr`` and keeps ``host`` for TLS and .pgpass.
            cparams["hostaddr"] = ips[0]

    event.listen(engine, "do_connect", _check)
    return engine
