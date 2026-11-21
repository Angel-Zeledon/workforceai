"""URL fetcher that refuses private and internal addresses.

``upload_dataset(url=...)`` makes the MCP server download a file chosen by the
model. When that server runs next to the platform (Streamable HTTP mode), an
unguarded fetch is a server-side request forgery primitive: the URL could
point at cloud metadata, the database or the API's own admin routes. Every
hop (including redirects) is therefore resolved and checked before connecting.

The check-then-connect gap (DNS rebinding) is narrowed by re-resolving on each
hop; the HTTP deployment should additionally run with egress limited at the
network layer.
"""

from __future__ import annotations

import ipaddress
import socket
from pathlib import Path
from urllib.parse import urljoin

import httpx

_MAX_REDIRECTS = 3


class UnsafeURLError(ValueError):
    """The URL's scheme or resolved address is not allowed."""


def _check_host(host: str, port: int) -> None:
    try:
        infos = socket.getaddrinfo(host, port, proto=socket.IPPROTO_TCP)
    except socket.gaierror as exc:
        raise UnsafeURLError(f"cannot resolve host {host!r}") from exc
    for info in infos:
        addr = ipaddress.ip_address(info[4][0])
        if not addr.is_global or addr.is_multicast:
            raise UnsafeURLError(f"host {host!r} resolves to a non-public address ({addr})")


def check_url(url: str) -> httpx.URL:
    """Validate scheme and resolved addresses of ``url``; return it parsed."""
    parsed = httpx.URL(url)
    if parsed.scheme not in ("http", "https"):
        raise UnsafeURLError("only http:// and https:// URLs are allowed")
    if not parsed.host:
        raise UnsafeURLError("URL has no host")
    _check_host(parsed.host, parsed.port or (443 if parsed.scheme == "https" else 80))
    return parsed


def safe_fetch(url: str, max_bytes: int, timeout: float) -> tuple[bytes, str]:
    """Download ``url`` with a size cap, validating every redirect hop.

    Matches the ``fetch`` signature of :meth:`mlflow_es.resources.Datasets.upload_from_url`.
    """
    current = url
    with httpx.Client(timeout=timeout, follow_redirects=False) as client:
        for _ in range(_MAX_REDIRECTS + 1):
            parsed = check_url(current)
            with client.stream("GET", str(parsed)) as resp:
                if resp.is_redirect:
                    location = resp.headers.get("location")
                    if not location:
                        raise UnsafeURLError("redirect without a Location header")
                    current = urljoin(str(parsed), location)
                    continue
                resp.raise_for_status()
                chunks: list[bytes] = []
                total = 0
                for chunk in resp.iter_bytes():
                    total += len(chunk)
                    if total > max_bytes:
                        raise ValueError(f"download exceeds {max_bytes} bytes")
                    chunks.append(chunk)
                return b"".join(chunks), Path(parsed.path).name or "download.csv"
    raise UnsafeURLError(f"more than {_MAX_REDIRECTS} redirects")
