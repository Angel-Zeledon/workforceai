"""Fetch a data file from a public URL, safely ("Add data" > From a URL).

This is a server-side request to an address a signed-in person typed, on a
shared host with open sign-up, so everything here is about *not* being a proxy
into the server's network:

- ``http`` / ``https`` only, no ``user:pass@``, explicit ports only 80 or 443.
- Every hop (the first URL and each redirect, at most :data:`MAX_REDIRECTS`) is
  validated and resolved by :func:`pycaret_server.security.egress.check_url`;
  the transport (:func:`~pycaret_server.security.egress.guarded_http_client`)
  checks again at every TCP connect and dials the validated IP, so DNS
  rebinding cannot swap the address in between.
- No environment proxies, no cookies, nothing of the caller's is sent.
- The body is read *raw* and decoded here (``gzip`` / ``deflate`` only, in
  small steps): the wire bytes and the decoded bytes both count against
  ``url_import_max_bytes``, so a decompression bomb stops at the cap.
- It is streamed to disk and the download stops as soon as the cap, the total
  time or a single slow read is exceeded.
- The format comes from the first bytes (magic numbers), never from the
  Content-Type or the extension alone; web pages, images, PDFs and archives
  are refused with a message that says what to do.

Every failure is a :class:`UrlImportError` with a stable ``code`` (localised by
the web app) and the HTTP status the API should answer with.
"""

from __future__ import annotations

import contextlib
import re
import threading
import time
import zlib
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit, urlunsplit

MAX_REDIRECTS = 3
MAX_URL_CHARS = 2048
ALLOWED_PORTS = (80, 443)
#: Decoded bytes produced per decompression step (bounds memory against a bomb).
_INFLATE_STEP = 1024 * 1024
#: Bytes of the body looked at to decide the format.
_SNIFF_BYTES = 512

_REDIRECTS = (301, 302, 303, 307, 308)
_HTML_START = re.compile(rb"^\s*<(?:!doctype\s+html|html|head|body|\?xml|!--|script|svg)", re.I)
_BAD_MAGIC: tuple[tuple[bytes, str], ...] = (
    (b"%PDF", "a PDF"),
    (b"\x89PNG", "an image"),
    (b"\xff\xd8\xff", "an image"),
    (b"GIF8", "an image"),
    (b"\x1f\x8b", "a compressed file (.gz)"),
    (b"Rar!", "an archive"),
    (b"7z\xbc\xaf", "an archive"),
    (b"BZh9", "a compressed file"),
    (b"BZh1", "a compressed file"),
    (b"\xfd7zXZ", "a compressed file"),
    (b"\x28\xb5\x2f\xfd", "a compressed file"),
)
_XLS = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"


#: HTTP status the API answers with, per code.
STATUS = {
    "url_invalid": 422,
    "url_has_credentials": 422,
    "url_port_not_allowed": 422,
    "url_blocked": 422,
    "url_unreachable": 502,
    "url_timeout": 504,
    "url_too_many_redirects": 422,
    "url_http_status": 422,
    "url_too_large": 413,
    "url_not_data": 422,
    "url_unsupported_type": 422,
    "url_encoding_unsupported": 422,
    "url_import_busy": 429,
    "url_import_disabled": 403,
}


class UrlImportError(Exception):
    """A refused or failed import. ``code`` is stable and localised by the web app."""

    def __init__(self, code: str, message: str, **params: Any) -> None:
        super().__init__(message)
        self.status = STATUS[code]
        self.code = code
        self.message = message
        self.params = params


@dataclass(frozen=True)
class Fetched:
    """A downloaded file: ``format`` is csv, excel, parquet or json."""

    path: Path
    format: str
    size_bytes: int
    wire_bytes: int
    final_url: str
    filename: str
    content_type: str | None


# ---------------------------------------------------------------- the URL


def normalise_url(raw: str) -> str:
    """Rewrite well-known "page" links to the file link; anything else unchanged.

    GitHub ``blob`` pages become ``raw.githubusercontent.com`` links and Google
    Sheets "publish to web" / share links become their CSV export.
    """
    parts = urlsplit(raw)
    host = (parts.hostname or "").lower()
    if host in ("github.com", "www.github.com"):
        segs = [s for s in parts.path.split("/") if s]
        if len(segs) >= 5 and segs[2] == "blob":
            path = "/".join([segs[0], segs[1], *segs[3:]])
            return urlunsplit(("https", "raw.githubusercontent.com", "/" + path, "", ""))
    if host == "docs.google.com":
        m = re.match(r"^/spreadsheets/d/e/([\w-]+)/pub(?:html)?$", parts.path)
        if m:
            q = [(k, v) for k, v in parse_qsl(parts.query) if k not in ("output", "single", "widget")]
            q.append(("output", "csv"))
            return urlunsplit(("https", host, f"/spreadsheets/d/e/{m.group(1)}/pub", urlencode(q), ""))
        m = re.match(r"^/spreadsheets/d/([\w-]+)/(?:edit|view|htmlview)?/?$", parts.path)
        if m and not parts.path.startswith("/spreadsheets/d/e/"):
            gid = dict(parse_qsl(parts.query)).get("gid") or dict(parse_qsl(parts.fragment)).get("gid")
            q2 = [("format", "csv")] + ([("gid", gid)] if gid else [])
            return urlunsplit(
                ("https", host, f"/spreadsheets/d/{m.group(1)}/export", urlencode(q2), "")
            )
    return raw


def validate_url(raw: str) -> str:
    """Check the shape of a URL (no DNS) and return it trimmed; raises :class:`UrlImportError`."""
    url = (raw or "").strip()
    if not url or len(url) > MAX_URL_CHARS or re.search(r"[\x00-\x20\x7f]", url):
        raise UrlImportError("url_invalid",
            "That is not a valid web address. Paste the full link, starting with http:// or https://.",
        )
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError as exc:
        raise UrlImportError("url_invalid",
            "That is not a valid web address. Paste the full link, starting with http:// or https://.",
        ) from exc
    if parts.scheme.lower() not in ("http", "https") or not parts.hostname:
        raise UrlImportError("url_invalid",
            "That is not a valid web address. Paste the full link, starting with http:// or https://.",
        )
    if parts.username is not None or parts.password is not None or "@" in parts.netloc:
        raise UrlImportError("url_has_credentials",
            "The link contains a user name or password. Use a public link that needs neither.",
        )
    if port is not None and port not in ALLOWED_PORTS:
        raise UrlImportError("url_port_not_allowed",
            "Only the standard web ports (80 and 443) are allowed. Use a link without a custom port.",
        )
    return url


def _check_hop(url: str) -> None:
    """Validate and resolve one hop; the connect-time guard re-checks the address."""
    from pycaret_server.security.egress import EgressBlockedError, check_url

    validate_url(url)
    try:
        check_url(url)
    except EgressBlockedError as exc:
        raise _blocked() from exc
    except OSError as exc:
        raise _unreachable() from exc


def _blocked() -> UrlImportError:
    return UrlImportError("url_blocked",
        "The server cannot fetch that address. Use a public link to a file on the internet.",
    )


def _unreachable() -> UrlImportError:
    return UrlImportError("url_unreachable",
        "Could not reach that address. Check the link opens in a private browser window and try again.",
    )


def _timeout() -> UrlImportError:
    return UrlImportError("url_timeout",
        "The download took too long. Try a smaller file or a faster host.",
    )


def _oversize(cap: int) -> UrlImportError:
    mb = max(1, cap // (1024 * 1024))
    return UrlImportError("url_too_large",
        f"The file is larger than {mb} MB. Use a smaller file, or upload it instead.",
        cap_mb=mb,
    )


# ---------------------------------------------------------------- sniffing


def sniff_format(head: bytes, content_type: str | None = None) -> str:
    """``csv`` / ``excel`` / ``parquet`` / ``json`` from the first bytes, or raise."""
    ctype = (content_type or "").split(";", 1)[0].strip().lower()
    if head.startswith(b"PAR1"):
        return "parquet"
    if head.startswith(_XLS):
        raise UrlImportError("url_unsupported_type",
            "That is an old .xls workbook. Save it as .xlsx or CSV and try again.",
        )
    if head.startswith(b"PK\x03\x04"):
        return "excel"
    for magic, _what in _BAD_MAGIC:
        if head.startswith(magic):
            raise UrlImportError("url_unsupported_type",
                "That link is not a CSV, TSV, JSON, Excel or Parquet file. Use a direct link to one.",
            )
    if ctype in ("text/html", "application/xhtml+xml") or _HTML_START.match(head):
        raise UrlImportError("url_not_data",
            "That link is a web page, not a data file. Open the file's raw or download link and paste that.",
        )
    if ctype.startswith(("image/", "video/", "audio/", "font/")) or ctype in (
        "application/pdf",
        "application/zip",
        "application/octet-stream-bad",
    ):
        raise UrlImportError("url_unsupported_type",
            "That link is not a CSV, TSV, JSON, Excel or Parquet file. Use a direct link to one.",
        )
    if b"\x00" in head and not head.startswith((b"\xff\xfe", b"\xfe\xff")):
        raise UrlImportError("url_unsupported_type",
            "That link is not a CSV, TSV, JSON, Excel or Parquet file. Use a direct link to one.",
        )
    first = head.lstrip(b"\xef\xbb\xbf \t\r\n")[:1]
    if first in (b"[", b"{"):
        return "json"
    return "csv"


# ---------------------------------------------------------------- client


def _make_client(timeout: Any) -> Any:
    """The guarded client (tests replace this with a mock transport)."""
    from pycaret_server.security.egress import guarded_http_client

    return guarded_http_client(
        timeout=timeout,
        follow_redirects=False,
        trust_env=False,
        headers={
            "User-Agent": "mlflow-data-import/1.0",
            "Accept": "text/csv, text/tab-separated-values, application/json, */*;q=0.5",
            "Accept-Encoding": "gzip, deflate",
        },
    )


_slots_lock = threading.Lock()
_slots: threading.BoundedSemaphore | None = None
_slots_n = 0


@contextlib.contextmanager
def download_slot() -> Iterator[None]:
    """At most ``url_import_max_concurrent`` downloads at once, server-wide."""
    global _slots, _slots_n
    from pycaret_server.config import get_settings

    n = get_settings().url_import_max_concurrent
    with _slots_lock:
        if _slots is None or _slots_n != n:
            _slots, _slots_n = threading.BoundedSemaphore(n), n
        sem = _slots
    if not sem.acquire(blocking=False):
        raise UrlImportError("url_import_busy",
            "The server is busy fetching other files. Try again in a minute.",
        )
    try:
        yield
    finally:
        sem.release()


# ---------------------------------------------------------------- download


class _Inflater:
    """Incremental gzip/deflate decoder whose output is bounded per step."""

    def __init__(self, encoding: str) -> None:
        self.encoding = encoding
        self._d = zlib.decompressobj(16 + zlib.MAX_WBITS if encoding == "gzip" else zlib.MAX_WBITS)
        self._first = True

    def feed(self, chunk: bytes) -> Iterator[bytes]:
        data = chunk
        while data:
            try:
                out = self._d.decompress(data, _INFLATE_STEP)
            except zlib.error as exc:
                if self.encoding == "deflate" and self._first:
                    # Some servers send raw deflate without the zlib header.
                    self._d = zlib.decompressobj(-zlib.MAX_WBITS)
                    self._first = False
                    out = self._d.decompress(data, _INFLATE_STEP)
                else:
                    raise UrlImportError("url_unsupported_type",
                        "The download is corrupted. Try again or use another link.",
                    ) from exc
            self._first = False
            if out:
                yield out
            data = self._d.unconsumed_tail
            if self._d.eof:
                return

    @property
    def complete(self) -> bool:
        return self._d.eof


def _filename(url: str) -> str:
    name = urlsplit(url).path.rsplit("/", 1)[-1]
    return re.sub(r"[^\w.\- ]", "_", name)[:200] or "download"


def fetch_to_file(url: str, dest: Path) -> Fetched:
    """Download ``url`` to ``dest`` (a path in a private staging directory).

    Blocking: run it in a worker thread. Raises :class:`UrlImportError`.
    """
    import httpx

    from pycaret_server.config import get_settings
    from pycaret_server.security.egress import EgressBlockedError

    s = get_settings()
    cap = min(s.url_import_max_bytes, 64 * 1024 * 1024)
    deadline = time.monotonic() + s.url_import_total_timeout_seconds
    timeout = httpx.Timeout(
        s.url_import_read_timeout_seconds,
        connect=s.url_import_connect_timeout_seconds,
        read=s.url_import_read_timeout_seconds,
        write=s.url_import_read_timeout_seconds,
    )
    current = normalise_url(validate_url(url))
    client = _make_client(timeout)
    try:
        for hop in range(MAX_REDIRECTS + 1):
            _check_hop(current)
            if time.monotonic() > deadline:
                raise _timeout()
            try:
                with client.stream("GET", current) as resp:
                    if resp.status_code in _REDIRECTS:
                        location = resp.headers.get("location")
                        if not location:
                            raise UrlImportError("url_http_status",
                                "The server answered with an empty redirect. Check the link.",
                                http_status=resp.status_code,
                            )
                        if hop == MAX_REDIRECTS:
                            raise UrlImportError("url_too_many_redirects",
                                "The link redirects too many times. Open it in a browser and paste the final address.",
                            )
                        current = urljoin(str(resp.url), location)
                        continue
                    return _read_body(resp, dest, cap, deadline, current)
            except UrlImportError:
                raise
            except EgressBlockedError as exc:
                raise _blocked() from exc
            except httpx.TimeoutException as exc:
                raise _timeout() from exc
            except (httpx.TransportError, OSError) as exc:
                if isinstance(exc.__cause__, EgressBlockedError):
                    raise _blocked() from exc
                raise _unreachable() from exc
        raise UrlImportError(  # pragma: no cover - the loop returns or raises
            "url_too_many_redirects", "The link redirects too many times."
        )
    except BaseException:
        dest.unlink(missing_ok=True)
        raise
    finally:
        client.close()


def _read_body(resp: Any, dest: Path, cap: int, deadline: float, url: str) -> Fetched:
    if resp.status_code != 200:
        code = resp.status_code
        hint = (
            "The file is not public (the server asked for a sign-in). Use a link anyone can open."
            if code in (401, 403)
            else "The file was not found. Check the link."
            if code in (404, 410)
            else f"The server answered {code}. Check the link opens in a private browser window."
        )
        raise UrlImportError("url_http_status", hint, http_status=code)
    ctype = resp.headers.get("content-type")
    encoding = (resp.headers.get("content-encoding") or "identity").strip().lower()
    if encoding not in ("identity", "gzip", "deflate", "x-gzip"):
        raise UrlImportError("url_encoding_unsupported",
            "The server compresses the file in a way that is not supported. Try another link to the same file.",
        )
    declared = resp.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > cap:
        raise _oversize(cap)
    inflater = (
        None if encoding == "identity" else _Inflater("gzip" if encoding == "x-gzip" else encoding)
    )
    wire = 0
    size = 0
    head = bytearray()
    kind: str | None = None

    def write(f: Any, piece: bytes) -> None:
        nonlocal size, kind
        size += len(piece)
        if size > cap:
            raise _oversize(cap)
        f.write(piece)
        if kind is None:
            head.extend(piece[: _SNIFF_BYTES - len(head)])
            if len(head) >= _SNIFF_BYTES:
                kind = sniff_format(bytes(head), ctype)

    with dest.open("wb") as f:
        for chunk in resp.iter_raw():
            wire += len(chunk)
            if wire > cap:
                raise _oversize(cap)
            if time.monotonic() > deadline:
                raise _timeout()
            if inflater is None:
                write(f, chunk)
            else:
                for piece in inflater.feed(chunk):
                    write(f, piece)
        if inflater is not None and not inflater.complete:
            raise UrlImportError("url_unsupported_type", "The download was cut short. Try again."
            )
    if size == 0:
        raise UrlImportError("url_not_data", "The link returned an empty file. Check the link and try again."
        )
    if kind is None:
        kind = sniff_format(bytes(head), ctype)
    return Fetched(
        path=dest,
        format=kind,
        size_bytes=size,
        wire_bytes=wire,
        final_url=url,
        filename=_filename(url),
        content_type=ctype,
    )


def display_url(url: str) -> str:
    """The URL without query string, fragment or credentials (what is stored)."""
    p = urlsplit(url)
    host = p.hostname or ""
    port = f":{p.port}" if p.port and p.port not in ALLOWED_PORTS else ""
    return urlunsplit((p.scheme, host + port, p.path, "", ""))[:500]
