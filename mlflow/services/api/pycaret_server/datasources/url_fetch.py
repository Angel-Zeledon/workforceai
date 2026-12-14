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

import base64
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
    "url_unreachable": 422,
    "url_timeout": 504,
    "url_too_many_redirects": 422,
    "url_http_status": 422,
    "url_too_large": 413,
    "url_not_data": 422,
    "url_unsupported_type": 422,
    "url_encoding_unsupported": 422,
    "url_import_busy": 429,
    "url_import_disabled": 403,
    "url_provider_unsupported": 422,
    "url_login_required": 422,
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
    if host in ("drive.google.com", "www.drive.google.com"):
        m = re.match(r"^/file/d/([\w-]+)", parts.path)
        file_id = m.group(1) if m else dict(parse_qsl(parts.query)).get("id")
        if parts.path.startswith(("/drive/folders", "/folders")):
            raise _unsupported("Google Drive folders")
        if file_id and (m or parts.path in ("/open", "/uc")):
            q2 = urlencode([("export", "download"), ("id", file_id)])
            return urlunsplit(("https", "drive.google.com", "/uc", q2, ""))
    if host in ("dropbox.com", "www.dropbox.com"):
        if parts.path.startswith(("/scl/fo/", "/sh/")):
            raise _unsupported("Dropbox folders")
        if parts.path.startswith(("/s/", "/scl/fi/")):
            q3 = [(k, v) for k, v in parse_qsl(parts.query) if k not in ("dl", "raw")]
            q3.append(("dl", "1"))
            return urlunsplit(("https", "www.dropbox.com", parts.path, urlencode(q3), ""))
    if host in ("1drv.ms", "onedrive.live.com") and not parts.path.startswith("/download"):
        # Personal OneDrive share links: the public "shares" API turns the link itself
        # into the file content, no sign-in needed for "anyone with the link" shares.
        token = base64.urlsafe_b64encode(raw.encode("utf-8")).decode("ascii").rstrip("=")
        return f"https://api.onedrive.com/v1.0/shares/u!{token}/root/content"
    if host.endswith(".sharepoint.com"):
        q4 = [(k, v) for k, v in parse_qsl(parts.query) if k != "download"]
        q4.append(("download", "1"))
        return urlunsplit(("https", host, parts.path, urlencode(q4), ""))
    for provider, label in _UNSUPPORTED_PROVIDERS.items():
        if host == provider or host.endswith("." + provider):
            raise _unsupported(label)
    return raw


#: Hosts of file-sharing services that cannot be read without signing in.
_UNSUPPORTED_PROVIDERS = {
    "box.com": "Box",
    "icloud.com": "iCloud",
    "notion.so": "Notion",
    "airtable.com": "Airtable",
    "wetransfer.com": "WeTransfer",
}
#: Hosts that answer a sign-in page when the file is not shared with "anyone with the link".
_SIGN_IN_HOSTS = (
    "docs.google.com",
    "drive.google.com",
    "dropbox.com",
    "1drv.ms",
    "onedrive.live.com",
    "api.onedrive.com",
    "sharepoint.com",
)


def _unsupported(what: str) -> UrlImportError:
    return UrlImportError(
        "url_provider_unsupported",
        f"Links from {what} are not supported yet. Download the file and upload it, "
        "or share it from Google Sheets, Google Drive, OneDrive, SharePoint or Dropbox.",
        provider=what,
    )


def _needs_sign_in(url: str) -> bool:
    host = (urlsplit(url).hostname or "").lower()
    return any(host == h or host.endswith("." + h) for h in _SIGN_IN_HOSTS)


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


def _policy() -> Any:
    """Public addresses only. The operator's private-egress switch and host allowlist
    are meant for connectors and LLM endpoints; they never apply to what a user can
    make the server download."""
    from pycaret_server.security.egress import EgressPolicy

    return EgressPolicy()


def _unreachable() -> UrlImportError:
    # One answer for "private address", "does not resolve" and "refused": a
    # different one would let a user probe which internal names exist.
    return UrlImportError(
        "url_unreachable",
        "Could not fetch that address. It must be a public web link that opens in a "
        "private browser window.",
    )



def _check_hop(url: str, deadline: float) -> None:
    """Validate and resolve one hop (name lookup bounded by the deadline).

    The connect-time guard re-checks the address the socket really dials.
    """
    from pycaret_server.security.egress import EgressBlockedError, check_url

    validate_url(url)
    box: dict[str, Any] = {"err": None}

    def look() -> None:
        try:
            check_url(url, policy=_policy())
        except BaseException as exc:  # noqa: BLE001 - re-raised below
            box["err"] = exc

    t = threading.Thread(target=look, daemon=True, name="url-import-dns")
    t.start()
    t.join(max(0.1, min(5.0, deadline - time.monotonic())))
    if t.is_alive():
        raise _timeout()
    err = box["err"]
    if isinstance(err, (EgressBlockedError, OSError)):
        raise _unreachable() from err
    if err is not None:
        raise err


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
    # w1-connectors: Avro and ORC have their own magic numbers.
    if head.startswith(b"Obj\x01"):
        return "avro"
    if head.startswith(b"ORC"):
        return "orc"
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
        _policy(),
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
_owners: set[str] = set()


@contextlib.contextmanager
def download_slot(owner: str | None = None) -> Iterator[None]:
    """At most ``url_import_max_concurrent`` downloads at once, server-wide, and one per ``owner``."""
    global _slots, _slots_n
    from pycaret_server.config import get_settings

    n = get_settings().url_import_max_concurrent
    with _slots_lock:
        if _slots is None or _slots_n != n:
            _slots, _slots_n = threading.BoundedSemaphore(n), n
        sem = _slots
        if owner is not None:
            if owner in _owners:
                raise UrlImportError(
                    "url_import_busy",
                    "You already have a download running. Wait for it to finish.",
                )
            _owners.add(owner)
    if not sem.acquire(blocking=False):
        if owner is not None:
            with _slots_lock:
                _owners.discard(owner)
        raise UrlImportError(
            "url_import_busy",
            "The server is busy fetching other files. Try again in a minute.",
        )
    try:
        yield
    finally:
        sem.release()
        if owner is not None:
            with _slots_lock:
                _owners.discard(owner)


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


class _State:
    """What the watchdog needs to abort a download from another thread."""

    def __init__(self) -> None:
        self.client: Any = None
        self.cancelled = False

    def cancel(self) -> None:
        self.cancelled = True
        client = self.client
        if client is not None:
            with contextlib.suppress(Exception):
                client.close()  # closes the sockets, so blocked reads fail at once


def fetch_to_file(
    url: str, dest: Path, *, cap: int | None = None, owner: str | None = None
) -> Fetched:
    """Download ``url`` to ``dest`` (a path in a private staging directory).

    The whole job (name lookup, connect, TLS, headers, body) runs in a worker
    thread under a hard wall-clock limit: when ``url_import_total_timeout_seconds``
    is over, its sockets are closed and :class:`UrlImportError` ``url_timeout`` is
    raised. ``cap`` lowers the byte cap (a plan's dataset limit). ``owner`` allows one
    running download per person. Blocking: call it from a thread pool.
    """
    from pycaret_server.config import get_settings

    s = get_settings()
    total = s.url_import_total_timeout_seconds
    deadline = time.monotonic() + total
    limit = min(s.url_import_max_bytes, 64 * 1024 * 1024)
    if cap is not None:
        limit = max(1, min(limit, cap))
    state = _State()
    box: dict[str, Any] = {}

    def work() -> None:
        try:
            with download_slot(owner):
                box["ok"] = _fetch(url, dest, limit, deadline, state)
        except BaseException as exc:  # noqa: BLE001 - handed to the caller
            box["err"] = exc

    worker = threading.Thread(target=work, daemon=True, name="url-import")
    worker.start()
    worker.join(total)
    if worker.is_alive():
        state.cancel()
        worker.join(2.0)
        dest.unlink(missing_ok=True)
        raise _timeout()
    if "err" in box:
        raise box["err"]
    return box["ok"]


def _fetch(url: str, dest: Path, cap: int, deadline: float, state: _State) -> Fetched:
    import httpx

    from pycaret_server.config import get_settings
    from pycaret_server.security.egress import EgressBlockedError

    s = get_settings()
    timeout = httpx.Timeout(
        s.url_import_read_timeout_seconds,
        connect=s.url_import_connect_timeout_seconds,
        read=s.url_import_read_timeout_seconds,
        write=s.url_import_read_timeout_seconds,
    )
    current = normalise_url(validate_url(url))
    first = current
    client = _make_client(timeout)
    state.client = client
    try:
        for hop in range(MAX_REDIRECTS + 1):
            _check_hop(current, deadline)
            if time.monotonic() > deadline or state.cancelled:
                raise _timeout()
            try:
                with client.stream("GET", current) as resp:
                    if resp.status_code in _REDIRECTS:
                        location = resp.headers.get("location")
                        if not location:
                            raise UrlImportError(
                                "url_http_status",
                                "The server answered with an empty redirect. Check the link.",
                                http_status=resp.status_code,
                            )
                        if hop == MAX_REDIRECTS:
                            raise UrlImportError(
                                "url_too_many_redirects",
                                "The link redirects too many times. Open it in a browser and paste the final address.",
                            )
                        current = urljoin(str(resp.url), location)
                        continue
                    try:
                        return _read_body(resp, dest, cap, deadline, current)
                    except UrlImportError as exc:
                        if exc.code in ("url_not_data", "url_http_status") and (
                            _needs_sign_in(first) or _needs_sign_in(current)
                        ):
                            if exc.code == "url_not_data" or exc.params.get("http_status") in (
                                401,
                                403,
                            ):
                                raise UrlImportError(
                                    "url_login_required",
                                    "That link asks for a sign-in. Open the file's sharing "
                                    "settings and choose 'Anyone with the link can view', "
                                    "then paste the link again.",
                                ) from exc
                        raise
            except UrlImportError:
                raise
            except Exception as exc:
                if state.cancelled:
                    raise _timeout() from exc
                if isinstance(exc, EgressBlockedError) or isinstance(
                    exc.__cause__, EgressBlockedError
                ):
                    raise _unreachable() from exc
                if isinstance(exc, httpx.TimeoutException):
                    raise _timeout() from exc
                if isinstance(exc, (httpx.TransportError, OSError)):
                    raise _unreachable() from exc
                raise
        raise UrlImportError(  # pragma: no cover - the loop returns or raises
            "url_too_many_redirects", "The link redirects too many times."
        )
    except BaseException:
        dest.unlink(missing_ok=True)
        raise
    finally:
        with contextlib.suppress(Exception):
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
