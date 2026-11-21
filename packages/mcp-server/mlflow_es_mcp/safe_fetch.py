"""URL fetcher that refuses private and internal addresses.

``upload_dataset(url=...)`` makes the MCP server download a file chosen by the
model. When that server runs next to the platform (Streamable HTTP mode), an
unguarded fetch is a server-side request forgery primitive: the URL could
point at cloud metadata, the database or the API's own admin routes.

How the guard closes the usual gaps:

* **DNS rebinding.** Each hop's host is resolved exactly once, every answer
  must be a public address, and the TCP connection is made to that vetted IP
  (the URL host is replaced by the IP; ``Host`` and TLS SNI keep the original
  name, so virtual hosting and certificate checks still work). httpx never
  resolves the name itself, so a second, different answer cannot be used.
* **Redirects** are followed by hand (at most three) and every hop goes
  through the same resolve-vet-pin step.
* **Proxies.** ``trust_env=False``: ``HTTP(S)_PROXY`` / ``ALL_PROXY`` would
  otherwise hand the name to a proxy that resolves (and fetches) whatever it
  likes.
* **Size and time.** ``Content-Length`` above the cap fails before the body is
  read, the streamed body is capped, and the whole fetch has one deadline.
  The body is spooled to a temporary file, never held in memory.
"""

from __future__ import annotations

import ipaddress
import socket
import tempfile
import time
from collections.abc import Callable
from pathlib import Path
from urllib.parse import urljoin

import httpx

_MAX_REDIRECTS = 3
_CHUNK = 64 * 1024

#: ``(host, port) -> [ip, ...]``; injectable so tests need no DNS.
Resolver = Callable[[str, int], list[str]]


class UnsafeURLError(ValueError):
    """The URL's scheme or resolved address is not allowed."""


def system_resolver(host: str, port: int) -> list[str]:
    try:
        infos = socket.getaddrinfo(host, port, proto=socket.IPPROTO_TCP)
    except socket.gaierror as exc:
        raise UnsafeURLError(f"cannot resolve host {host!r}") from exc
    return [str(info[4][0]) for info in infos]


def _is_public(addr: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped is not None:
        addr = addr.ipv4_mapped
    return addr.is_global and not addr.is_multicast


def vet(url: str, resolver: Resolver = system_resolver) -> tuple[httpx.URL, str]:
    """Return ``(parsed_url, vetted_ip)`` or raise :class:`UnsafeURLError`.

    Every address the name resolves to must be public, so a mixed answer
    cannot be raced into the private one.
    """
    parsed = httpx.URL(url)
    if parsed.scheme not in ("http", "https"):
        raise UnsafeURLError("only http:// and https:// URLs are allowed")
    host = parsed.host
    if not host:
        raise UnsafeURLError("URL has no host")
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    try:
        answers = [str(ipaddress.ip_address(host))]  # literal IP: no DNS
    except ValueError:
        answers = resolver(host, port)
    if not answers:
        raise UnsafeURLError(f"cannot resolve host {host!r}")
    for answer in answers:
        addr = ipaddress.ip_address(answer.split("%", 1)[0])
        if not _is_public(addr):
            raise UnsafeURLError(f"host {host!r} resolves to a non-public address ({addr})")
    return parsed, answers[0]


def check_url(url: str) -> httpx.URL:
    """Validate scheme and resolved addresses of ``url``; return it parsed."""
    return vet(url)[0]


def _pinned_request(client: httpx.Client, parsed: httpx.URL, ip: str) -> httpx.Request:
    host_header = parsed.host if parsed.port is None else f"{parsed.host}:{parsed.port}"
    return client.build_request(
        "GET",
        parsed.copy_with(host=ip),
        headers={"Host": host_header, "Accept": "*/*"},
        # Certificate + SNI are checked against the name, not the IP.
        extensions={"sni_hostname": parsed.host},
    )


def safe_fetch(
    url: str,
    max_bytes: int,
    timeout: float,
    *,
    resolver: Resolver | None = None,
    transport: httpx.BaseTransport | None = None,
) -> tuple[Path, str]:
    """Download ``url`` to a temporary file. Returns ``(path, filename)``.

    The caller owns (and should delete) the returned file. Matches the
    ``fetch`` contract of :meth:`mlflow_es.resources.Datasets.upload_from_url`.
    """
    resolve = resolver or system_resolver
    deadline = time.monotonic() + timeout
    current = url
    with httpx.Client(
        timeout=timeout, follow_redirects=False, trust_env=False, transport=transport
    ) as client:
        for _ in range(_MAX_REDIRECTS + 1):
            parsed, ip = vet(current, resolve)
            request = _pinned_request(client, parsed, ip)
            response = client.send(request, stream=True)
            try:
                if response.is_redirect:
                    location = response.headers.get("location")
                    if not location:
                        raise UnsafeURLError("redirect without a Location header")
                    current = urljoin(str(parsed), location)
                    continue
                response.raise_for_status()
                declared = response.headers.get("content-length")
                if declared and declared.isdigit() and int(declared) > max_bytes:
                    raise ValueError(f"download exceeds {max_bytes} bytes")
                name = Path(parsed.path).name or "download.csv"
                return _spool(response, max_bytes, deadline), name
            finally:
                response.close()
    raise UnsafeURLError(f"more than {_MAX_REDIRECTS} redirects")


def _spool(response: httpx.Response, max_bytes: int, deadline: float) -> Path:
    fd, raw = tempfile.mkstemp(prefix="mlflow-es-fetch-", suffix=".download")
    path = Path(raw)
    total = 0
    try:
        with open(fd, "wb") as out:
            for chunk in response.iter_bytes(_CHUNK):
                total += len(chunk)
                if total > max_bytes:
                    raise ValueError(f"download exceeds {max_bytes} bytes")
                if time.monotonic() > deadline:
                    raise TimeoutError("download took longer than the allowed time")
                out.write(chunk)
    except BaseException:
        path.unlink(missing_ok=True)
        raise
    return path
