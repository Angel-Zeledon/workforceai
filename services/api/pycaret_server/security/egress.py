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
  Environment proxies are not used.
- :func:`guard_sql_engine` checks the host on every DBAPI connect
  (SQLAlchemy ``do_connect``) and pins the validated IP for Postgres,
  Redshift, MySQL, SQL Server and Oracle.
- :func:`snowflake_host` limits Snowflake to ``*.snowflakecomputing.com``.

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
import re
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


def _guarded_backend(policy: EgressPolicy | None = None) -> Any:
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
                ips = check_host(host, port, policy)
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


def guarded_transport(policy: EgressPolicy | None = None, **kwargs: Any) -> Any:
    """An ``httpx.HTTPTransport`` that runs the egress check on every connect.

    ``policy`` overrides the operator policy (the URL import passes a public-only one).
    """
    import httpx

    transport = httpx.HTTPTransport(**kwargs)
    pool = transport._pool
    if not hasattr(pool, "_network_backend"):  # pragma: no cover - httpcore changed
        raise RuntimeError("httpcore no longer exposes _network_backend; update the egress guard")
    pool._network_backend = _guarded_backend(policy)
    return transport


def guarded_http_client(policy: EgressPolicy | None = None, **kwargs: Any) -> Any:
    """An ``httpx.Client`` for user-chosen destinations.

    Every connection is checked at connect time and dials the validated IP.
    Environment proxies (``HTTP_PROXY`` / ``HTTPS_PROXY`` / ``ALL_PROXY``) are
    **not** used: ``httpx`` ignores them once a transport is passed, and a
    proxy would dial the target itself, out of this guard's reach. Outbound
    connector and LLM traffic therefore needs direct internet access.
    """
    import httpx

    return httpx.Client(transport=guarded_transport(policy), **kwargs)


# ------------------------------------------------------------ Snowflake

_SNOWFLAKE_ACCOUNT = re.compile(r"[a-z0-9_-]+(?:\.[a-z0-9_-]+)*")
_SNOWFLAKE_SUFFIX = ".snowflakecomputing.com"


def snowflake_host(account: Any, policy: EgressPolicy | None = None) -> str:
    """The checked ``<account>.snowflakecomputing.com`` host for a Snowflake account.

    The account identifier (``orgname-acct``, ``xy12345.us-east-1`` ...) may
    only hold letters, digits, ``_``, ``-`` and dots, so the host always ends
    in ``.snowflakecomputing.com``. PrivateLink accounts (a ``privatelink``
    label) resolve to private addresses and need
    ``PYCARET_ALLOW_PRIVATE_EGRESS``. The host is then resolved and checked
    like any other; the Snowflake connector resolves it again (not pinned).
    """
    policy = policy or current_policy()
    acct = str(account or "").strip().lower()
    if acct.endswith(_SNOWFLAKE_SUFFIX):
        acct = acct[: -len(_SNOWFLAKE_SUFFIX)]
    if not _SNOWFLAKE_ACCOUNT.fullmatch(acct) or len(acct) > 255:
        raise EgressBlockedError(
            "The Snowflake account may only contain letters, digits, '_', '-' and '.' "
            "(for example orgname-account or xy12345.us-east-1)."
        )
    if "privatelink" in acct.split(".") and not policy.allow_private:
        raise EgressBlockedError(
            "Snowflake PrivateLink accounts resolve to private addresses. On a self-hosted "
            "install, set PYCARET_ALLOW_PRIVATE_EGRESS=true."
        )
    host = acct + _SNOWFLAKE_SUFFIX
    check_host(host, 443, policy)
    return host


# ------------------------------------------------- object storage & SaaS hubs

_BUCKET = re.compile(r"[a-z0-9][a-z0-9._-]{1,220}[a-z0-9]")
_REGION = re.compile(r"[a-z0-9-]{2,30}")
_AZURE_ACCOUNT = re.compile(r"[a-z0-9]{3,24}")
_ACCOUNT_ID = re.compile(r"[A-Za-z0-9]{8,64}")
# Sovereign-cloud suffixes Azure Storage lives under.
AZURE_SUFFIXES = frozenset({"core.windows.net", "core.chinacloudapi.cn", "core.usgovcloudapi.net"})
# Databricks workspace domains (AWS, Azure, GCP, Azure China / US Gov).
DATABRICKS_SUFFIXES = (
    ".cloud.databricks.com",
    ".azuredatabricks.net",
    ".gcp.databricks.com",
    ".databricks.azure.cn",
    ".databricks.azure.us",
)
_DATABRICKS_HOST = re.compile(r"[a-z0-9][a-z0-9.-]{0,200}")


def checked_bucket(value: Any) -> str:
    """A bucket / container name made only of the characters every cloud allows."""
    name = str(value or "").strip()
    if not _BUCKET.fullmatch(name) or ".." in name:
        raise EgressBlockedError(
            "The bucket name may only contain lowercase letters, digits, '.', '-' and '_' "
            "(3 to 222 characters)."
        )
    return name


def _checked_endpoint(url: str, policy: EgressPolicy) -> tuple[str, int | None]:
    """``(host, port)`` of a custom endpoint URL; http only for hosts the operator opened."""
    check_llm_base_url(url, policy)
    parts = urlsplit(url.strip())
    host = _normalise_host(parts.hostname or "")
    if not host:
        raise EgressBlockedError("The endpoint URL has no host.")
    try:
        port = parts.port
    except ValueError as exc:
        raise EgressBlockedError("The endpoint URL has an invalid port.") from exc
    return host, port


def object_store_host(kind: str, config: dict[str, Any], policy: EgressPolicy | None = None) -> str:
    """Check where an object-storage connection will dial and return the host.

    ``s3``: ``s3.<region>.amazonaws.com`` for AWS, ``<account_id>.r2.cloudflarestorage.com`` for
    R2, ``s3.<region>.wasabisys.com`` for Wasabi, or the custom ``endpoint_url`` (MinIO and
    other S3-compatible stores). ``gcs``: ``storage.googleapis.com``. ``azure_blob``:
    ``<account>.blob.<suffix>`` for an allow-listed suffix, or a custom ``endpoint_url``.
    Every host is then resolved and judged like any other destination (private addresses need
    the operator switch). The cloud client libraries resolve it again (not pinned).
    """
    policy = policy or current_policy()
    endpoint = str(config.get("endpoint_url") or "").strip()
    if kind == "s3":
        provider = str(config.get("provider") or "aws").lower()
        region = str(config.get("region") or "us-east-1").strip().lower()
        if not _REGION.fullmatch(region):
            raise EgressBlockedError("The region may only contain lowercase letters, digits and '-'.")
        if provider == "aws" and not endpoint:
            host, port = f"s3.{region}.amazonaws.com", 443
        elif provider == "r2" and not endpoint:
            acct = str(config.get("account_id") or "").strip()
            if not _ACCOUNT_ID.fullmatch(acct):
                raise EgressBlockedError("The Cloudflare R2 account id is missing or not valid.")
            host, port = f"{acct.lower()}.r2.cloudflarestorage.com", 443
        elif provider == "wasabi" and not endpoint:
            host, port = f"s3.{region}.wasabisys.com", 443
        else:
            if not endpoint:
                raise EgressBlockedError("This S3-compatible store needs an endpoint URL.")
            host, port = _checked_endpoint(endpoint, policy)
    elif kind == "gcs":
        host, port = "storage.googleapis.com", 443
    elif kind in ("azure_blob", "adls_gen2"):
        if endpoint:
            host, port = _checked_endpoint(endpoint, policy)
        else:
            account = str(config.get("account") or "").strip()
            suffix = str(config.get("endpoint_suffix") or "core.windows.net").strip().lower()
            if not _AZURE_ACCOUNT.fullmatch(account):
                raise EgressBlockedError(
                    "The storage account name must be 3 to 24 lowercase letters and digits."
                )
            if suffix not in AZURE_SUFFIXES:
                raise EgressBlockedError("This Azure endpoint suffix is not supported.")
            host, port = f"{account}.blob.{suffix}", 443
    else:  # pragma: no cover - callers pass a registered kind
        raise EgressBlockedError("Unknown object storage kind.")
    check_host(host, port or 443, policy)
    return host


def databricks_host(server_hostname: Any, policy: EgressPolicy | None = None) -> str:
    """The checked workspace host of a Databricks connection.

    Must be a Databricks cloud domain (or something the operator allow-listed, for a private-link
    or vanity domain), with no scheme, path or port.
    """
    policy = policy or current_policy()
    host = _normalise_host(str(server_hostname or ""))
    if host.startswith("https://"):
        host = host[len("https://") :].strip("/")
    if not _DATABRICKS_HOST.fullmatch(host) or ".." in host:
        raise EgressBlockedError(
            "The server host must be the workspace host name only (for example "
            "adb-123.4.azuredatabricks.net), without https:// or a path."
        )
    if not host.endswith(DATABRICKS_SUFFIXES) and not policy.host_allowlisted(host):
        raise EgressBlockedError(
            "The server host must be a Databricks workspace domain. The operator can allow "
            "another with PYCARET_EGRESS_ALLOWED_HOSTS."
        )
    check_host(host, 443, policy)
    return host


def hub_url(url: Any, *, default: str, policy: EgressPolicy | None = None) -> str:
    """The checked base URL of a SaaS hub (Hugging Face, W&B, Comet).

    Empty means ``default`` (the vendor's cloud, still checked). A custom URL (self-managed server)
    needs https unless the operator opened the host, and goes through the same host check.
    """
    policy = policy or current_policy()
    value = str(url or "").strip() or default
    check_llm_base_url(value, policy)
    parts = urlsplit(value)
    check_host(_normalise_host(parts.hostname or ""), parts.port or (80 if parts.scheme == "http" else 443), policy)
    return value.rstrip("/")


# --------------------------------------------------------------- SQL


_ODBC_SERVER = re.compile(r"(?i)(^|;)server=([^;]*)")


def _pin_mssql(cargs: list[Any], host: str, port: int | None, ip: str) -> None:
    """Point the pyodbc connection string's ``Server=`` at the validated IP.

    SQLAlchemy builds ``DRIVER={...};Server=<host>,<port>;...;PWD=...``.
    Only the first ``Server=`` segment is rewritten (``DRIVER`` is checked
    and holds no ``;``, so a ``Server=`` inside a braced password comes
    later and is never touched), and it must hold exactly the host that was
    checked, or the connect fails closed. ``HostNameInCertificate`` keeps
    TLS certificate validation on the original name (ODBC Driver 18+).
    """
    if not cargs or not isinstance(cargs[0], str):
        raise EgressBlockedError("Could not pin the SQL Server address; refusing to connect.")
    conn_str = cargs[0]
    m = _ODBC_SERVER.search(conn_str)
    expected = {host, f"{host},{port}"} if port else {host}
    if m is None or m.group(2) not in expected:
        raise EgressBlockedError("Could not pin the SQL Server address; refusing to connect.")
    target = f"[{ip}]" if ":" in ip else ip
    server = f"{target},{port}" if port else target
    pinned = conn_str[: m.start(2)] + server + conn_str[m.end(2) :]
    if _literal_ip(host) is None and "hostnameincertificate=" not in conn_str.lower():
        pinned = f"{pinned};HostNameInCertificate={host}"
    cargs[0] = pinned


def _pin_oracle(cparams: dict[str, Any], host: str, ip: str) -> None:
    """Swap the ``(HOST=...)`` of the TNS descriptor for the validated IP."""
    dsn = cparams.get("dsn")
    marker = f"(HOST={host})"
    if not isinstance(dsn, str) or dsn.count(marker) != 1:
        raise EgressBlockedError("Could not pin the Oracle address; refusing to connect.")
    cparams["dsn"] = dsn.replace(marker, f"(HOST={ip})")


def guard_sql_engine(engine: Any) -> Any:
    """Check the engine's host on every DBAPI connect and dial the checked IP.

    Pinning (so DNS rebinding cannot swap the address after the check):

    - Postgres / Redshift: libpq ``hostaddr`` (``host`` stays for TLS and
      ``.pgpass``).
    - MySQL (pymysql): ``host`` is replaced by the IP. The MySQL driver here
      configures no TLS, so there is no certificate name to keep.
    - SQL Server (pyodbc): ``Server=`` is rewritten to the IP and
      ``HostNameInCertificate`` names the original host, so ``Encrypt=yes``
      still validates the certificate (ODBC Driver 18 and later).
    - Oracle (oracledb): ``(HOST=...)`` in the TNS descriptor becomes the
      IP (plain TCP; the Oracle driver here does not configure TCPS).

    Other dialects are checked but not pinned. Non-``Engine`` objects (test
    doubles) and SQLite pass through untouched.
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

    def _check(_dialect: Any, _rec: Any, cargs: list[Any], cparams: dict[str, Any]) -> None:
        ips = check_host(host, port)
        # Prefer IPv4: every driver accepts it in its plain host slot.
        ip = next((a for a in ips if ":" not in a), ips[0])
        if backend == "postgresql":
            cparams["hostaddr"] = ip
        elif backend == "mysql":
            cparams["host"] = ip
        elif backend == "mssql":
            _pin_mssql(cargs, host, port, ip)
        elif backend == "oracle":
            _pin_oracle(cparams, host, ip)

    event.listen(engine, "do_connect", _check)
    return engine
