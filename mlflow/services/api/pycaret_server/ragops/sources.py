"""Document sources of a RAG pipeline: object storage, web crawl, sitemap and generic REST.

A source is a recipe (``kind`` + a validated ``config``) that lists documents somewhere else and
keeps one pipeline in step with them:

* ``s3`` / ``gcs`` / ``azure_blob``: a prefix of a bucket of a workspace connection (the
  connection and its secret already hold the credentials; ``datasources.object_backends`` does the
  talking, egress guard included).
* ``web``: a polite crawl from seed pages: ``robots.txt`` and its crawl delay are honoured, only
  the seeds' hosts are followed, page and depth caps apply, ``noindex`` pages are skipped.
* ``sitemap``: the URLs of a ``sitemap.xml`` (or index), re-read only when their ``lastmod`` moved.
* ``rest``: any JSON API (Confluence, Notion, Google Drive, SharePoint through Microsoft Graph and
  most others are plain REST): the item list, its id / title / text paths, paging and a bearer or
  header token from a workspace secret. There is no vendor SDK: nothing to license or patch.

A sync is incremental. Each document keeps the change token the source gave (etag, modified time,
``lastmod``) and the hash of its text: an unchanged document is not fetched again or, when it is,
not re-cut; a changed one is swapped and only its changed passages are embedded again; one that
disappeared from a complete listing is removed. Heavy lifting runs in a worker thread (the HTTP
API only queues it), bounded by item, byte and time caps, and every fetch of a user-chosen address
goes through the egress guard (public addresses only).
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import logging
import re
import threading
import time
from collections import deque
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from html.parser import HTMLParser
from typing import Any
from urllib import robotparser
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit, urlunsplit

from fastapi import status
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from pycaret_server.config import get_settings
from pycaret_server.errors import ApiError
from pycaret_server.rag import parse
from pycaret_server.rag.chunker import clean
from pycaret_server.rag.errors import RagError
from pycaret_server.ragops import policies, service
from pycaret_server.ragops.models import RagPipeline, RagPipelineDocument
from pycaret_server.ragops.source_limits import items_per_sync
from pycaret_server.ragops.sources_models import RagSource, RagSourceItem, RagSourceRun

_log = logging.getLogger(__name__)

OBJECT_KINDS = ("s3", "gcs", "azure_blob")
KINDS = (*OBJECT_KINDS, "web", "sitemap", "rest")
FILE_EXTENSIONS = ("pdf", "docx", "html", "htm", "txt", "md", "markdown")
SCHEDULE_MIN_MINUTES = 15
SCHEDULE_MAX_MINUTES = 7 * 24 * 60
_HEADER_NAME = re.compile(r"^[A-Za-z][A-Za-z0-9-]{0,39}$")
_FORBIDDEN_HEADERS = {"authorization", "cookie", "proxy-authorization", "host", "content-length", "x-forwarded-for"}
_FIELD = re.compile(r"^[A-Za-z_@$][A-Za-z0-9_.\-\[\]@$]{0,79}$")
_PATH = re.compile(r"^[A-Za-z0-9_.\-]{0,120}$")
_ROBOT_TOKEN = "mlflow-es-rag-crawler"
MAX_ERRORS_KEPT = 20
MAX_REDIRECTS = 5

#: Starting points a user can copy into a ``rest`` source (the platform ships no vendor client).
REST_PRESETS: dict[str, dict[str, Any]] = {
    "confluence": {
        "label": "Confluence Cloud (REST v1)",
        "config": {
            "url": "https://YOUR-SITE.atlassian.net/wiki/rest/api/content?type=page&expand=body.storage,version&limit=50",
            "method": "GET",
            "auth": {"type": "basic"},
            "items_path": "results",
            "id_field": "id",
            "title_field": "title",
            "text_fields": ["body.storage.value"],
            "text_format": "html",
            "modified_field": "version.when",
            "url_field": "_links.webui",
            "pagination": {"style": "link", "next_path": "_links.next", "base_url": "https://YOUR-SITE.atlassian.net/wiki"},
        },
        "secret": "Secret value: email:api_token (HTTP basic).",
    },
    "notion": {
        "label": "Notion (search API, page titles and properties)",
        "config": {
            "url": "https://api.notion.com/v1/search",
            "method": "POST",
            "body": {"filter": {"property": "object", "value": "page"}, "page_size": 50},
            "headers": {"Notion-Version": "2022-06-28"},
            "auth": {"type": "bearer"},
            "items_path": "results",
            "id_field": "id",
            "title_field": "properties.title.title.0.plain_text",
            "text_fields": ["properties"],
            "modified_field": "last_edited_time",
            "url_field": "url",
            "pagination": {"style": "cursor", "next_path": "next_cursor", "cursor_param": "start_cursor", "cursor_in": "body"},
        },
        "secret": "Secret value: the integration token. Page bodies are blocks: fetch them with a second source per page tree.",
    },
    "google_drive": {
        "label": "Google Drive (files list, exported Docs)",
        "config": {
            "url": "https://www.googleapis.com/drive/v3/files?pageSize=100&fields=nextPageToken,files(id,name,modifiedTime,webViewLink,description)",
            "method": "GET",
            "auth": {"type": "bearer"},
            "items_path": "files",
            "id_field": "id",
            "title_field": "name",
            "text_fields": ["description"],
            "modified_field": "modifiedTime",
            "url_field": "webViewLink",
            "pagination": {"style": "cursor", "next_path": "nextPageToken", "cursor_param": "pageToken", "cursor_in": "query"},
        },
        "secret": "Secret value: an OAuth access token with the drive.readonly scope. For file bodies, export to a bucket and use an object source.",
    },
    "sharepoint": {
        "label": "SharePoint / OneDrive (Microsoft Graph, list items)",
        "config": {
            "url": "https://graph.microsoft.com/v1.0/sites/YOUR-SITE-ID/lists/YOUR-LIST-ID/items?expand=fields&$top=100",
            "method": "GET",
            "auth": {"type": "bearer"},
            "items_path": "value",
            "id_field": "id",
            "title_field": "fields.Title",
            "text_fields": ["fields"],
            "modified_field": "lastModifiedDateTime",
            "url_field": "webUrl",
            "pagination": {"style": "link", "next_path": "@odata.nextLink"},
        },
        "secret": "Secret value: a Graph access token with Sites.Read.All. For document libraries, sync the files to a bucket.",
    },
}


class SourceError(Exception):
    """A failure with a stable ``code`` (localised by the web app); ``params`` fill its text."""

    def __init__(self, code: str, message: str, **params: Any) -> None:
        super().__init__(message)
        self.code, self.message, self.params = code, message, params


def _coded(code: str, message: str, **params: Any) -> SourceError:
    """A :class:`SourceError` whose code comes from data (a stored item code, an ``ApiError``), not from a literal."""
    err = SourceError("ragops_source_failed", message, **params)
    err.code = code
    return err


def _bad(message: str, **params: Any) -> ApiError:
    return ApiError(status.HTTP_422_UNPROCESSABLE_CONTENT, "ragops_source_invalid", message, **params)


# --------------------------------------------------------------- validation


def _str_list(section: str, raw: Any, *, n: int, max_len: int) -> list[str]:
    if raw is None:
        return []
    if not isinstance(raw, list) or len(raw) > n or not all(isinstance(x, str) and 1 <= len(x) <= max_len for x in raw):
        raise _bad(f"{section} must be a list of up to {n} short texts", field=section)
    return list(raw)


def _int(section: str, raw: Any, lo: int, hi: int, default: int) -> int:
    if raw is None:
        return default
    if isinstance(raw, bool) or not isinstance(raw, int) or not lo <= raw <= hi:
        raise _bad(f"{section} must be a whole number from {lo} to {hi}", field=section, lo=lo, hi=hi)
    return raw


def _field(name: str, raw: Any, *, default: str | None = None) -> str | None:
    if raw is None or raw == "":
        return default
    if not isinstance(raw, str) or not _FIELD.match(raw):
        raise _bad(f"{name} must be a field name or a dotted path", field=name)
    return raw


def _url(name: str, raw: Any) -> str:
    from pycaret_server.datasources.url_fetch import UrlImportError, validate_url

    if not isinstance(raw, str):
        raise _bad(f"{name} must be a web address", field=name)
    try:
        return validate_url(raw)
    except UrlImportError as exc:
        raise _bad(exc.message, field=name) from exc


def normalize_config(kind: str, raw: Any) -> dict[str, Any]:
    """The checked, complete config of a source of ``kind``. Unknown keys are refused."""
    s = get_settings()
    if kind not in KINDS:
        raise _bad("kind is not one of " + ", ".join(KINDS), field="kind")
    if raw is None:
        raw = {}
    if not isinstance(raw, dict):
        raise _bad("config must be an object", field="config")
    raw = dict(raw)
    tags = _str_list("tags", raw.pop("tags", None), n=10, max_len=40)
    out: dict[str, Any]
    if kind in OBJECT_KINDS:
        allowed = {"prefix", "extensions", "recursive"}
        _no_extra(raw, allowed)
        prefix = raw.get("prefix") or ""
        if not isinstance(prefix, str) or len(prefix) > 500 or ".." in prefix.split("/") or "\x00" in prefix:
            raise _bad("prefix must be a folder path without '..'", field="prefix")
        exts = [e.lower().lstrip(".") for e in _str_list("extensions", raw.get("extensions"), n=10, max_len=8)] or ["pdf", "docx", "html", "txt", "md"]
        if any(e not in FILE_EXTENSIONS for e in exts):
            raise _bad("extensions can be " + ", ".join(FILE_EXTENSIONS), field="extensions")
        out = {"prefix": prefix.lstrip("/"), "extensions": exts, "recursive": bool(raw.get("recursive", True))}
    elif kind == "web":
        _no_extra(raw, {"urls", "max_pages", "max_depth", "include", "exclude", "delay_seconds"})
        urls = raw.get("urls")
        if not isinstance(urls, list) or not 1 <= len(urls) <= 10:
            raise _bad("urls must list from 1 to 10 starting pages", field="urls")
        out = {
            "urls": [_url("urls", u) for u in urls],
            "max_pages": _int("max_pages", raw.get("max_pages"), 1, s.rag_source_max_items, min(50, s.rag_source_max_items)),
            "max_depth": _int("max_depth", raw.get("max_depth"), 0, s.rag_source_max_depth, 1),
            "include": _str_list("include", raw.get("include"), n=20, max_len=200),
            "exclude": _str_list("exclude", raw.get("exclude"), n=20, max_len=200),
            "delay_seconds": _delay(raw.get("delay_seconds")),
        }
    elif kind == "sitemap":
        _no_extra(raw, {"url", "max_pages", "include", "exclude", "delay_seconds"})
        out = {
            "url": _url("url", raw.get("url")),
            "max_pages": _int("max_pages", raw.get("max_pages"), 1, s.rag_source_max_items, min(100, s.rag_source_max_items)),
            "include": _str_list("include", raw.get("include"), n=20, max_len=200),
            "exclude": _str_list("exclude", raw.get("exclude"), n=20, max_len=200),
            "delay_seconds": _delay(raw.get("delay_seconds")),
        }
    else:
        out = _rest_config(raw)
    out["tags"] = tags
    return out


def _delay(raw: Any) -> float | None:
    if raw is None:
        return None
    if isinstance(raw, bool) or not isinstance(raw, (int, float)) or not 0 <= raw <= 30:
        raise _bad("delay_seconds must be a number from 0 to 30", field="delay_seconds")
    return float(raw)


def _no_extra(raw: dict[str, Any], allowed: set[str]) -> None:
    extra = set(raw) - allowed
    if extra:
        raise _bad(f"unknown key '{sorted(extra)[0][:30]}'", field=sorted(extra)[0][:30])


def _rest_config(raw: dict[str, Any]) -> dict[str, Any]:
    _no_extra(
        raw,
        {"url", "method", "headers", "params", "body", "auth", "items_path", "id_field", "title_field", "text_fields", "text_format",
         "modified_field", "url_field", "pagination", "max_requests", "preset"},
    )  # fmt: skip
    method = str(raw.get("method") or "GET").upper()
    if method not in ("GET", "POST"):
        raise _bad("method must be GET or POST", field="method")
    headers = raw.get("headers") or {}
    if not isinstance(headers, dict) or len(headers) > 10:
        raise _bad("headers must be an object of at most 10 entries", field="headers")
    for k, v in headers.items():
        if not isinstance(k, str) or not _HEADER_NAME.match(k) or k.lower() in _FORBIDDEN_HEADERS:
            raise _bad("a header name is not allowed here (credentials go in the secret)", field="headers")
        if not isinstance(v, str) or len(v) > 300 or re.search(r"[\r\n]", v):
            raise _bad("a header value must be short text", field="headers")
    params = raw.get("params") or {}
    if not isinstance(params, dict) or len(params) > 10 or not all(isinstance(k, str) and isinstance(v, (str, int, float, bool)) for k, v in params.items()):
        raise _bad("params must be an object of at most 10 short values", field="params")
    body = raw.get("body")
    if body is not None and (not isinstance(body, dict) or len(json.dumps(body)) > 4000):
        raise _bad("body must be a JSON object up to 4000 characters", field="body")
    auth = raw.get("auth") or {"type": "none"}
    if not isinstance(auth, dict) or auth.get("type", "none") not in ("none", "bearer", "header", "basic"):
        raise _bad("auth.type must be none, bearer, header or basic", field="auth.type")
    auth_out: dict[str, Any] = {"type": auth.get("type", "none")}
    if auth_out["type"] == "header":
        name = auth.get("header")
        if not isinstance(name, str) or not _HEADER_NAME.match(name) or name.lower() in _FORBIDDEN_HEADERS:
            raise _bad("auth.header must be a header name such as X-Api-Key", field="auth.header")
        auth_out["header"] = name
    text_fields = raw.get("text_fields") or []
    if not isinstance(text_fields, list) or not 1 <= len(text_fields) <= 10 or not all(isinstance(x, str) and _FIELD.match(x) for x in text_fields):
        raise _bad("text_fields must list from 1 to 10 field paths", field="text_fields")
    fmt = raw.get("text_format") or "plain"
    if fmt not in ("plain", "html"):
        raise _bad("text_format must be plain or html", field="text_format")
    pg = raw.get("pagination") or {"style": "none"}
    if not isinstance(pg, dict) or pg.get("style", "none") not in ("none", "link", "cursor"):
        raise _bad("pagination.style must be none, link or cursor", field="pagination.style")
    pg_out: dict[str, Any] = {"style": pg.get("style", "none")}
    if pg_out["style"] != "none":
        nxt = pg.get("next_path")
        if not isinstance(nxt, str) or not _FIELD.match(nxt):
            raise _bad("pagination.next_path must be a field path", field="pagination.next_path")
        pg_out["next_path"] = nxt
    if pg_out["style"] == "link" and pg.get("base_url"):
        pg_out["base_url"] = _url("pagination.base_url", pg["base_url"])
    if pg_out["style"] == "cursor":
        cp = pg.get("cursor_param")
        if not isinstance(cp, str) or not _HEADER_NAME.match(cp.replace("_", "-")):
            raise _bad("pagination.cursor_param must be a parameter name", field="pagination.cursor_param")
        where = pg.get("cursor_in", "query")
        if where not in ("query", "body"):
            raise _bad("pagination.cursor_in must be query or body", field="pagination.cursor_in")
        pg_out.update(cursor_param=cp, cursor_in=where)
    items_path = raw.get("items_path", "")
    if not isinstance(items_path, str) or not _PATH.match(items_path):
        raise _bad("items_path must be a dotted path ('' when the answer is the list)", field="items_path")
    return {
        "url": _url("url", raw.get("url")),
        "method": method,
        "headers": dict(headers),
        "params": dict(params),
        "body": body,
        "auth": auth_out,
        "items_path": items_path,
        "id_field": _field("id_field", raw.get("id_field"), default="id"),
        "title_field": _field("title_field", raw.get("title_field")),
        "text_fields": list(text_fields),
        "text_format": fmt,
        "modified_field": _field("modified_field", raw.get("modified_field")),
        "url_field": _field("url_field", raw.get("url_field")),
        "pagination": pg_out,
        "max_requests": _int("max_requests", raw.get("max_requests"), 1, 100, 20),
    }


def normalize_schedule(db: Session, workspace_id: str, minutes: Any) -> int | None:
    if minutes is None:
        return None
    if isinstance(minutes, bool) or not isinstance(minutes, int) or not SCHEDULE_MIN_MINUTES <= minutes <= SCHEDULE_MAX_MINUTES:
        raise _bad(
            f"schedule_minutes must be from {SCHEDULE_MIN_MINUTES} to {SCHEDULE_MAX_MINUTES}, or empty for manual syncs",
            field="schedule_minutes", lo=SCHEDULE_MIN_MINUTES, hi=SCHEDULE_MAX_MINUTES,
        )  # fmt: skip
    from pycaret_server.billing import plans

    _plan, limits = plans._workspace_limits(db, workspace_id)  # noqa: SLF001
    floor = getattr(limits, "min_schedule_seconds", None) if limits is not None else None
    if floor and minutes * 60 < floor:
        raise _bad(f"the shortest allowed interval is {-(-floor // 60)} minutes", field="schedule_minutes", min_minutes=-(-floor // 60))
    return minutes


# --------------------------------------------------------------------- http


def _make_client(timeout: Any) -> Any:
    """The guarded client of user-chosen addresses (public only; tests replace this with a mock transport)."""
    from pycaret_server.security.egress import EgressPolicy, guarded_http_client

    return guarded_http_client(
        EgressPolicy(),
        timeout=timeout,
        follow_redirects=False,
        trust_env=False,
        headers={"User-Agent": get_settings().rag_source_user_agent, "Accept-Encoding": "gzip, deflate"},
    )


def _check_url(url: str) -> None:
    """Shape + public-address check of one hop (tests replace this to avoid DNS)."""
    from pycaret_server.datasources.url_fetch import UrlImportError, validate_url
    from pycaret_server.security.egress import EgressBlockedError, EgressPolicy, check_url

    try:
        validate_url(url)
        check_url(url, policy=EgressPolicy())
    except (UrlImportError, EgressBlockedError, OSError) as exc:
        raise SourceError("ragops_source_unreachable", "that address is not reachable from this server (public web addresses only)") from exc


@dataclass
class Resp:
    status: int
    headers: dict[str, str]
    body: bytes
    url: str


class Http:
    """Blocking GET / POST with redirects checked hop by hop, a byte cap and a deadline."""

    def __init__(self, deadline: float, *, secret: str | None = None, auth: dict[str, Any] | None = None, base_headers: dict[str, str] | None = None) -> None:
        import httpx

        s = get_settings()
        self._httpx = httpx
        self.client = _make_client(httpx.Timeout(20.0, connect=s.url_import_connect_timeout_seconds))
        self.deadline = deadline
        self.auth_headers: dict[str, str] = {}
        auth = auth or {"type": "none"}
        if secret and auth.get("type") == "bearer":
            self.auth_headers["Authorization"] = "Bearer " + secret.strip()
        elif secret and auth.get("type") == "header":
            self.auth_headers[auth["header"]] = secret.strip()
        elif secret and auth.get("type") == "basic":
            import base64

            self.auth_headers["Authorization"] = "Basic " + base64.b64encode(secret.strip().encode()).decode()
        self.base_headers = dict(base_headers or {})
        self.requests = 0

    def close(self) -> None:
        with contextlib.suppress(Exception):
            self.client.close()

    def request(self, method: str, url: str, *, json_body: Any = None, max_bytes: int, send_auth: bool = True, accept: str = "*/*") -> Resp:
        first_host = urlsplit(url).hostname
        current = url
        for hop in range(MAX_REDIRECTS + 1):
            if time.monotonic() > self.deadline:
                raise SourceError("ragops_source_timeout", "the sync took longer than allowed")
            _check_url(current)
            headers = {"Accept": accept, **self.base_headers}
            if send_auth and urlsplit(current).hostname == first_host:
                headers.update(self.auth_headers)
            self.requests += 1
            try:
                with self.client.stream(method, current, headers=headers, json=json_body if method == "POST" else None) as resp:
                    if resp.status_code in (301, 302, 303, 307, 308):
                        loc = resp.headers.get("location")
                        if not loc or hop == MAX_REDIRECTS:
                            raise SourceError("ragops_source_unreachable", "the address redirects too many times")
                        current = urljoin(str(resp.url), loc)
                        if resp.status_code == 303:
                            method, json_body = "GET", None
                        continue
                    body = bytearray()
                    for piece in resp.iter_bytes():
                        body.extend(piece)
                        if len(body) > max_bytes:
                            raise SourceError("ragops_source_too_large", "a document is larger than allowed", max_mb=max(1, max_bytes // (1024 * 1024)))
                        if time.monotonic() > self.deadline:
                            raise SourceError("ragops_source_timeout", "the sync took longer than allowed")
                    return Resp(resp.status_code, {k.lower(): v for k, v in resp.headers.items()}, bytes(body), str(resp.url))
            except SourceError:
                raise
            except self._httpx.TimeoutException as exc:
                raise SourceError("ragops_source_timeout", "the address did not answer in time") from exc
            except Exception as exc:  # noqa: BLE001 - transport and egress failures look the same to a user
                raise SourceError("ragops_source_unreachable", "that address is not reachable from this server (public web addresses only)") from exc
        raise SourceError("ragops_source_unreachable", "the address redirects too many times")  # pragma: no cover

    def get(self, url: str, **kw: Any) -> Resp:
        return self.request("GET", url, **kw)


class Robots:
    """``robots.txt`` of each origin, read once per sync (RFC 9309: 4xx = no rules, 5xx = stay out)."""

    def __init__(self, http: Http) -> None:
        self.http = http
        self._by_origin: dict[str, tuple[robotparser.RobotFileParser | None, bool]] = {}

    def _load(self, url: str) -> tuple[robotparser.RobotFileParser | None, bool]:
        parts = urlsplit(url)
        origin = f"{parts.scheme}://{parts.netloc}"
        hit = self._by_origin.get(origin)
        if hit is not None:
            return hit
        rp = robotparser.RobotFileParser()
        deny_all = False
        try:
            r = self.http.get(origin + "/robots.txt", max_bytes=512 * 1024, send_auth=False, accept="text/plain")
            if r.status >= 500:
                deny_all = True
            elif r.status == 200:
                rp.parse(r.body.decode("utf-8", "replace").splitlines())
            else:
                rp = None  # type: ignore[assignment]
        except SourceError as exc:
            if exc.code == "ragops_source_timeout":
                raise
            deny_all = True
        self._by_origin[origin] = (rp, deny_all)
        return rp, deny_all

    def allowed(self, url: str) -> bool:
        rp, deny_all = self._load(url)
        if deny_all:
            return False
        if rp is None:
            return True
        return bool(rp.can_fetch(_ROBOT_TOKEN, url))

    def delay(self, url: str, default: float) -> float:
        rp, _deny = self._load(url)
        wanted = None
        if rp is not None:
            with contextlib.suppress(Exception):
                wanted = rp.crawl_delay(_ROBOT_TOKEN)
        return min(10.0, max(float(wanted), default)) if wanted else default


# -------------------------------------------------------------------- items


@dataclass
class Content:
    pages: list[tuple[int | None, str]]
    kind: str
    sha: str
    meta: dict[str, Any] = field(default_factory=dict)


@dataclass
class Item:
    external_id: str
    name: str
    token: str | None = None
    meta: dict[str, Any] = field(default_factory=dict)
    #: Fetch + parse on demand (skipped when the change token says nothing moved).
    fetch: Callable[[], Content] | None = None
    #: Already read (a crawl page): used as is.
    content: Content | None = None
    #: A coded reason the item was not usable (robots, type, size...): recorded, not ingested.
    skip: str | None = None


def _sha(pages: list[tuple[int | None, str]]) -> str:
    h = hashlib.sha256()
    for pg, tx in pages:
        h.update(f"{pg}\x00{tx}\x01".encode())
    return h.hexdigest()


def content_from_bytes(raw: bytes, filename: str, meta: dict[str, Any] | None = None, *, kind: str | None = None) -> Content:
    """Parse a file's bytes in the sandboxed child; raises ``RagError`` with its code."""
    k = kind or parse.kind_of(filename, raw)
    pages = parse.extract(raw, k)
    return Content(pages, k, _sha(pages), meta or {})


def _name_of(pages: list[tuple[int | None, str]], fallback: str) -> str:
    for _pg, tx in pages[:1]:
        m = re.match(r"\s*#\s+(.+)", tx)
        if m:
            return clean(m.group(1)).replace("\n", " ")[:200]
    return fallback[:200]


# ---------------------------------------------------------------- connectors


@dataclass
class Ctx:
    source: RagSource
    cfg: dict[str, Any]
    max_items: int
    max_bytes: int
    deadline: float
    secret: str | None = None
    backend: Any = None
    http: Http | None = None
    truncated: bool = False
    #: Items (external ids -> token) the previous sync stored, so a connector can skip unchanged fetches.
    known: dict[str, str | None] = field(default_factory=dict)


def _object_items(ctx: Ctx) -> Iterator[Item]:
    cfg = ctx.cfg
    exts = set(cfg["extensions"]) | ({"htm"} if "html" in cfg["extensions"] else set()) | ({"markdown"} if "md" in cfg["extensions"] else set())
    prefix = cfg["prefix"]
    count = 0
    for info in ctx.backend.walk(prefix):
        key = info.key
        if key.endswith("/"):
            continue
        rel = key[len(prefix):].lstrip("/") if prefix and key.startswith(prefix) else key
        if not cfg.get("recursive", True) and "/" in rel:
            continue
        ext = key.rsplit(".", 1)[-1].lower() if "." in key.rsplit("/", 1)[-1] else ""
        if ext not in exts:
            continue
        if time.monotonic() > ctx.deadline:
            ctx.truncated = True
            return
        count += 1
        if count > ctx.max_items:
            ctx.truncated = True
            return
        meta = {"path": key, "modified": info.modified, "size": info.size}
        token = f"{info.size}:{info.modified}"
        if info.size is not None and info.size > ctx.max_bytes:
            yield Item(key, key.rsplit("/", 1)[-1], token, meta, skip="rag_file_too_large")
            continue

        def fetch(k: str = key, m: dict[str, Any] = meta, size: int | None = info.size) -> Content:
            raw = ctx.backend.read(k, 0, ctx.max_bytes + 1 if size is None else min(size, ctx.max_bytes) + 1)
            if len(raw) > ctx.max_bytes:
                raise RagError("rag_file_too_large", "a document is larger than allowed", 413)
            return content_from_bytes(raw, k.rsplit("/", 1)[-1], m)

        yield Item(key, key.rsplit("/", 1)[-1], token, meta, fetch=fetch)


class _Links(HTMLParser):
    """Links and the ``robots`` meta of a page (nothing is executed)."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.links: list[str] = []
        self.noindex = False
        self.nofollow = False
        self.base: str | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        a = {k.lower(): (v or "") for k, v in attrs}
        if tag == "a" and a.get("href") and "nofollow" not in a.get("rel", "").lower():
            self.links.append(a["href"])
        elif tag == "base" and a.get("href") and self.base is None:
            self.base = a["href"]
        elif tag == "meta" and a.get("name", "").lower() in ("robots", _ROBOT_TOKEN):
            c = a.get("content", "").lower()
            self.noindex = self.noindex or "noindex" in c or "none" in c
            self.nofollow = self.nofollow or "nofollow" in c or "none" in c


_SKIP_EXT = {
    "png", "jpg", "jpeg", "gif", "svg", "webp", "ico", "css", "js", "json", "xml", "zip", "gz", "tar", "mp3", "mp4", "avi", "mov",
    "woff", "woff2", "ttf", "eot", "exe", "dmg", "csv", "xls", "xlsx", "ppt", "pptx",
}  # fmt: skip
_TRACKING = re.compile(r"^(utm_|fbclid|gclid|mc_)", re.I)


def _canon(url: str) -> str | None:
    p = urlsplit(url)
    if p.scheme not in ("http", "https") or not p.hostname:
        return None
    q = urlencode([(k, v) for k, v in parse_qsl(p.query, keep_blank_values=True) if not _TRACKING.match(k)])
    path = p.path or "/"
    return urlunsplit((p.scheme, p.netloc.lower(), path, q, ""))


def _wanted(url: str, include: list[str], exclude: list[str]) -> bool:
    ext = urlsplit(url).path.rsplit(".", 1)[-1].lower() if "." in urlsplit(url).path.rsplit("/", 1)[-1] else ""
    if ext in _SKIP_EXT:
        return False
    if exclude and any(x in url for x in exclude):
        return False
    return not include or any(x in url for x in include)


def _page_content(resp: Resp, url: str, ctx: Ctx) -> tuple[Content | None, list[str], str | None]:
    """``(content, links, skip_reason)`` of a fetched page or file."""
    ctype = resp.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    path_ext = urlsplit(resp.url).path.rsplit(".", 1)[-1].lower() if "." in urlsplit(resp.url).path.rsplit("/", 1)[-1] else ""
    links: list[str] = []
    meta = {"url": url, "modified": resp.headers.get("last-modified")}
    if ctype in ("text/html", "application/xhtml+xml") or (not ctype and path_ext in ("html", "htm", "")):
        lp = _Links()
        with contextlib.suppress(Exception):
            lp.feed(resp.body.decode("utf-8", "replace"))
        if lp.noindex:
            return None, [], "ragops_source_noindex"
        if not lp.nofollow:
            base = urljoin(resp.url, lp.base) if lp.base else resp.url
            links = [urljoin(base, h) for h in lp.links]
        content = content_from_bytes(resp.body, "page.html", meta, kind="html")
        return content, links, None
    if ctype == "application/pdf" or path_ext == "pdf":
        return content_from_bytes(resp.body, "file.pdf", meta, kind="pdf"), [], None
    if ctype.endswith("wordprocessingml.document") or path_ext == "docx":
        return content_from_bytes(resp.body, "file.docx", meta, kind="docx"), [], None
    if ctype in ("text/plain", "text/markdown") or path_ext in ("txt", "md"):
        return content_from_bytes(resp.body, "file.md" if path_ext == "md" or ctype == "text/markdown" else "file.txt", meta), [], None
    return None, [], "rag_file_type_unsupported"


def _web_items(ctx: Ctx) -> Iterator[Item]:
    cfg, http = ctx.cfg, ctx.http
    assert http is not None  # noqa: S101 - set by the engine for web sources
    robots = Robots(http)
    s = get_settings()
    hosts = {urlsplit(u).hostname for u in cfg["urls"]}
    queue: deque[tuple[str, int]] = deque((c, 0) for c in (_canon(u) for u in cfg["urls"]) if c)
    seen = {u for u, _d in queue}
    fetched = 0
    last_hit: dict[str, float] = {}
    default_delay = cfg.get("delay_seconds")
    default_delay = s.rag_source_crawl_delay_seconds if default_delay is None else default_delay
    while queue:
        url, depth = queue.popleft()
        if time.monotonic() > ctx.deadline:
            ctx.truncated = True
            return
        if fetched >= min(cfg["max_pages"], ctx.max_items):
            ctx.truncated = True
            return
        if not robots.allowed(url):
            yield Item(url, url, skip="ragops_source_robots_blocked")
            continue
        host = urlsplit(url).netloc
        wait = robots.delay(url, default_delay) - (time.monotonic() - last_hit.get(host, 0.0))
        if wait > 0:
            time.sleep(min(wait, 10.0))
        last_hit[host] = time.monotonic()
        fetched += 1
        try:
            resp = http.get(url, max_bytes=ctx.max_bytes, accept="text/html,application/xhtml+xml,application/pdf,text/plain;q=0.8,*/*;q=0.1")
        except SourceError as exc:
            if exc.code == "ragops_source_timeout":
                ctx.truncated = True
                return
            yield Item(url, url, skip=exc.code)
            continue
        if resp.status != 200:
            yield Item(url, url, skip="ragops_source_http_status")
            continue
        try:
            content, links, skip = _page_content(resp, url, ctx)
        except RagError as exc:
            yield Item(url, url, skip=exc.code)
            continue
        if skip or content is None:
            yield Item(url, url, skip=skip or "rag_file_type_unsupported")
            continue
        if depth < cfg["max_depth"]:
            for link in links:
                c = _canon(link)
                if c and c not in seen and urlsplit(c).hostname in hosts and _wanted(c, cfg["include"], cfg["exclude"]):
                    seen.add(c)
                    queue.append((c, depth + 1))
        name = _name_of(content.pages, urlsplit(url).path.strip("/").rsplit("/", 1)[-1] or urlsplit(url).netloc)
        yield Item(url, name, None, content.meta, content=content)


_LOC = re.compile(r"<(?:\w+:)?loc>\s*([^<]+?)\s*</(?:\w+:)?loc>", re.I)


def _sitemap_entries(http: Http, url: str, ctx: Ctx, depth: int = 0) -> Iterator[tuple[str, str | None]]:
    """``(loc, lastmod)`` of every URL of a sitemap or sitemap index (stdlib XML, DOCTYPE refused)."""
    import xml.etree.ElementTree as ET  # noqa: N817

    r = http.get(url, max_bytes=min(ctx.max_bytes, 10 * 1024 * 1024), accept="application/xml,text/xml,*/*;q=0.1")
    if r.status != 200:
        raise SourceError("ragops_source_http_status", "the sitemap could not be read", http_status=r.status)
    if re.search(rb"<!\s*(doctype|entity)", r.body[:4096], re.I):
        raise SourceError("ragops_source_invalid_xml", "the sitemap uses features that are not accepted")
    try:
        root = ET.fromstring(r.body)  # noqa: S314 - DOCTYPE / ENTITY refused above
    except ET.ParseError as exc:
        raise SourceError("ragops_source_invalid_xml", "the sitemap is not valid XML") from exc
    tag = root.tag.rsplit("}", 1)[-1].lower()
    host = urlsplit(url).hostname
    if tag == "sitemapindex":
        if depth >= 2:
            return
        for sm in root:
            loc = next((c.text.strip() for c in sm if c.tag.rsplit("}", 1)[-1] == "loc" and c.text), None)
            if loc and urlsplit(loc).hostname == host:
                yield from _sitemap_entries(http, loc, ctx, depth + 1)
        return
    for u in root:
        loc = next((c.text.strip() for c in u if c.tag.rsplit("}", 1)[-1] == "loc" and c.text), None)
        mod = next((c.text.strip() for c in u if c.tag.rsplit("}", 1)[-1] == "lastmod" and c.text), None)
        if loc:
            yield loc, mod


def _sitemap_items(ctx: Ctx) -> Iterator[Item]:
    cfg, http = ctx.cfg, ctx.http
    assert http is not None  # noqa: S101
    robots = Robots(http)
    host = urlsplit(cfg["url"]).hostname
    s = get_settings()
    delay = cfg.get("delay_seconds")
    delay = s.rag_source_crawl_delay_seconds if delay is None else delay
    n = 0
    for loc, mod in _sitemap_entries(http, cfg["url"], ctx):
        canon = _canon(loc)
        if not canon or urlsplit(canon).hostname != host or not _wanted(canon, cfg["include"], cfg["exclude"]):
            continue
        if time.monotonic() > ctx.deadline:
            ctx.truncated = True
            return
        n += 1
        if n > min(cfg["max_pages"], ctx.max_items):
            ctx.truncated = True
            return

        def fetch(u: str = canon, m: str | None = mod) -> Content:
            if not robots.allowed(u):
                raise SourceError("ragops_source_robots_blocked", "the site's robots.txt does not allow this page")
            time.sleep(min(robots.delay(u, delay), 10.0))
            r = http.get(u, max_bytes=ctx.max_bytes, accept="text/html,application/pdf,text/plain;q=0.8,*/*;q=0.1")
            if r.status != 200:
                raise SourceError("ragops_source_http_status", "the page answered with an error", http_status=r.status)
            content, _links, skip = _page_content(r, u, ctx)
            if content is None:
                raise _coded(skip or "rag_file_type_unsupported", "this page cannot be read")
            content.meta["modified"] = m or content.meta.get("modified")
            return content

        yield Item(canon, canon.rsplit("/", 1)[-1] or canon, mod, {"url": canon, "modified": mod}, fetch=fetch)


def _dig(obj: Any, path: str | None) -> Any:
    if not path:
        return obj
    if isinstance(obj, dict) and path in obj:  # a key that itself contains dots, such as "@odata.nextLink"
        return obj[path]
    cur = obj
    for part in path.replace("[", ".").replace("]", "").split("."):
        if part == "":
            continue
        if isinstance(cur, list):
            try:
                cur = cur[int(part)]
            except (ValueError, IndexError):
                return None
        elif isinstance(cur, dict):
            cur = cur.get(part)
        else:
            return None
        if cur is None:
            return None
    return cur


def _flatten(v: Any, out: list[str], depth: int = 0) -> None:
    if depth > 6 or len(out) > 2000:
        return
    if isinstance(v, str):
        if v.strip():
            out.append(v.strip())
    elif isinstance(v, (int, float)) and not isinstance(v, bool):
        out.append(str(v))
    elif isinstance(v, list):
        for x in v:
            _flatten(x, out, depth + 1)
    elif isinstance(v, dict):
        for k, x in v.items():
            if isinstance(x, (str, int, float, list, dict)) and not isinstance(x, bool):
                start = len(out)
                _flatten(x, out, depth + 1)
                if len(out) > start and isinstance(x, (str, int, float)) and not str(k).startswith(("_", "@")):
                    out[start] = f"{k}: {out[start]}"


def _rest_items(ctx: Ctx) -> Iterator[Item]:
    cfg, http = ctx.cfg, ctx.http
    assert http is not None  # noqa: S101
    pg = cfg["pagination"]
    url = cfg["url"]
    if cfg["params"]:
        p = urlsplit(url)
        q = parse_qsl(p.query, keep_blank_values=True) + [(k, str(v)) for k, v in cfg["params"].items()]
        url = urlunsplit((p.scheme, p.netloc, p.path, urlencode(q), ""))
    body = dict(cfg["body"]) if cfg.get("body") else None
    emitted = 0
    for _page in range(cfg["max_requests"]):
        if time.monotonic() > ctx.deadline:
            ctx.truncated = True
            return
        r = http.request(cfg["method"], url, json_body=body, max_bytes=min(ctx.max_bytes, 10 * 1024 * 1024), accept="application/json")
        if r.status in (401, 403):
            raise SourceError("ragops_source_auth_failed", "the service refused the credentials")
        if r.status != 200:
            raise SourceError("ragops_source_http_status", "the service answered with an error", http_status=r.status)
        try:
            data = json.loads(r.body)
        except ValueError as exc:
            raise SourceError("ragops_source_invalid_json", "the service did not answer with JSON") from exc
        items = _dig(data, cfg["items_path"])
        if not isinstance(items, list):
            raise SourceError("ragops_source_invalid_json", "items_path does not point at a list")
        for rec in items:
            if not isinstance(rec, dict):
                continue
            ident = _dig(rec, cfg["id_field"])
            if ident is None:
                continue
            emitted += 1
            if emitted > ctx.max_items:
                ctx.truncated = True
                return
            parts: list[str] = []
            for f in cfg["text_fields"]:
                _flatten(_dig(rec, f), parts)
            title = _dig(rec, cfg.get("title_field")) if cfg.get("title_field") else None
            title = str(title)[:200] if title not in (None, "") else str(ident)[:200]
            mod = _dig(rec, cfg.get("modified_field")) if cfg.get("modified_field") else None
            link = _dig(rec, cfg.get("url_field")) if cfg.get("url_field") else None
            text = "\n\n".join(parts)
            meta = {"id": str(ident), "url": str(link)[:300] if link else None, "modified": str(mod) if mod else None}
            token = str(mod) if mod else None

            def fetch(t: str = text, ti: str = title, m: dict[str, Any] = meta) -> Content:
                if cfg["text_format"] == "html":
                    c = content_from_bytes(t.encode(), "item.html", m, kind="html")
                    pages = [(None, f"# {ti}\n\n{c.pages[0][1]}")]
                else:
                    body_text = clean(t)
                    pages = [(None, f"# {ti}\n\n{body_text}" if body_text else ti)]
                return Content(pages, "rest", _sha(pages), m)

            yield Item(str(ident), title, token, meta, fetch=fetch)
        nxt = _dig(data, pg.get("next_path")) if pg["style"] != "none" else None
        if not nxt or (isinstance(nxt, bool)):
            return
        if pg["style"] == "link":
            nxt_url = urljoin(pg.get("base_url", url) + ("/" if pg.get("base_url") and not str(nxt).startswith(("http", "/")) else ""), str(nxt)) if not str(nxt).startswith("http") else str(nxt)
            if urlsplit(nxt_url).hostname != urlsplit(cfg["url"]).hostname:
                raise SourceError("ragops_source_unreachable", "the next page is on another host")
            url = nxt_url
        else:
            if pg["cursor_in"] == "body":
                body = {**(body or {}), pg["cursor_param"]: nxt}
            else:
                p = urlsplit(url)
                q = [(k, v) for k, v in parse_qsl(p.query, keep_blank_values=True) if k != pg["cursor_param"]] + [(pg["cursor_param"], str(nxt))]
                url = urlunsplit((p.scheme, p.netloc, p.path, urlencode(q), ""))
    ctx.truncated = True


def iter_items(ctx: Ctx) -> Iterator[Item]:
    kind = ctx.source.kind
    if kind in OBJECT_KINDS:
        return _object_items(ctx)
    if kind == "web":
        return _web_items(ctx)
    if kind == "sitemap":
        return _sitemap_items(ctx)
    return _rest_items(ctx)


# ---------------------------------------------------------------- the engine


_app_ref: dict[str, Any] = {}
_running_lock = threading.Lock()
_running: set[str] = set()


def set_app(app: Any) -> None:
    _app_ref["app"] = app


def get_app() -> Any:
    return _app_ref.get("app")


def _secret_value(db: Session, secret_id: str | None) -> str | None:
    if not secret_id:
        return None
    from pycaret_server.crypto import decrypt
    from pycaret_server.db import Secret

    row = db.get(Secret, secret_id)
    return decrypt(row.value_encrypted) if row is not None else None


def _build_ctx(db: Session, src: RagSource, *, max_items: int | None = None, seconds: float | None = None) -> Ctx:
    s = get_settings()
    deadline = time.monotonic() + (seconds or s.rag_source_sync_seconds)
    cap = items_per_sync(db, src.workspace_id)
    ctx = Ctx(
        source=src, cfg=src.config, max_items=min(cap, max_items) if max_items else cap,
        max_bytes=s.rag_source_max_item_bytes, deadline=deadline,
    )  # fmt: skip
    if src.kind in OBJECT_KINDS:
        from pycaret_server.datasources.object_backends import build_backend
        from pycaret_server.db import Connection

        conn = db.get(Connection, src.connection_id) if src.connection_id else None
        if conn is None or conn.workspace_id != src.workspace_id or conn.kind != src.kind:
            raise SourceError("ragops_source_connection_required", "this source needs a storage connection of its own kind")
        ctx.backend = build_backend(conn.kind, dict(conn.config or {}), _secret_value(db, conn.secret_id))
    else:
        cfg = src.config
        ctx.secret = _secret_value(db, src.secret_id)
        ctx.http = Http(
            deadline,
            secret=ctx.secret,
            auth=cfg.get("auth") if src.kind == "rest" else None,
            base_headers=cfg.get("headers") if src.kind == "rest" else None,
        )
    return ctx


def _translate(exc: Exception) -> SourceError:
    from pycaret_server.datasources.object_errors import IntegrationError
    from pycaret_server.security.egress import EgressBlockedError

    if isinstance(exc, SourceError):
        return exc
    if isinstance(exc, IntegrationError):
        return SourceError("ragops_source_storage_failed", str(exc), reason=exc.code)
    if isinstance(exc, EgressBlockedError):
        return SourceError("ragops_source_unreachable", "that address is not reachable from this server")
    if isinstance(exc, ApiError):
        return _coded(exc.code, str(exc.detail), **exc.params)
    return SourceError("ragops_source_failed", "the source could not be read")


def _meta_for(src: RagSource, item: Item, content: Content) -> dict[str, Any]:
    meta: dict[str, Any] = {"source": src.name, "source_kind": src.kind}
    for k, v in {**item.meta, **content.meta}.items():
        if v is not None and k not in ("size",):
            meta[k] = v
    if src.config.get("tags"):
        meta["tags"] = list(src.config["tags"])
    return policies.check_meta({k: (v[:300] if isinstance(v, str) else v) for k, v in meta.items()}) or {}


def _error_entry(item_id: str, code: str) -> dict[str, str]:
    return {"id": item_id[:200], "code": code}


def sync_source(source_id: str, *, trigger: str = "manual", user_id: str | None = None) -> dict[str, Any]:
    """Run one sync now (blocking: call it from a worker thread). Returns the run's summary."""
    from pycaret_server.ragops.runs import session

    with _running_lock:
        if source_id in _running:
            raise ApiError(status.HTTP_409_CONFLICT, "ragops_source_running", "this source is already syncing")
        _running.add(source_id)
    try:
        with session() as db:
            return _sync(db, source_id, trigger, user_id)
    finally:
        with _running_lock:
            _running.discard(source_id)


def _sync(db: Session, source_id: str, trigger: str, user_id: str | None) -> dict[str, Any]:
    src = db.get(RagSource, source_id)
    if src is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "ragops_source_not_found", "source not found")
    p = db.get(RagPipeline, src.pipeline_id)
    now = datetime.now(UTC)
    run = RagSourceRun(source_id=src.id, trigger=trigger, status="running", started_at=now, errors=[])
    db.add(run)
    src.status, src.last_error = "running", None
    db.commit()
    stats = {"seen": 0, "added": 0, "updated": 0, "unchanged": 0, "removed": 0, "failed": 0}
    errors: list[dict[str, str]] = []
    reuse_stats: dict[str, int] = {}
    ctx: Ctx | None = None
    fatal: SourceError | None = None
    complete = False
    changed = False
    actor = user_id or src.created_by
    try:
        if p is None:
            raise SourceError("ragops_pipeline_not_found", "pipeline not found")
        ctx = _build_ctx(db, src)
        known_rows = {r.external_id: r for r in db.scalars(select(RagSourceItem).where(RagSourceItem.source_id == src.id))}
        ctx.known = {k: v.change_token for k, v in known_rows.items()}
        emb = service._make_embedder(db, p, get_app(), actor)  # noqa: SLF001
        reuse = service._vector_cache(db, p, emb)  # noqa: SLF001
        seen_ids: set[str] = set()
        try:
            for item in iter_items(ctx):
                stats["seen"] += 1
                seen_ids.add(item.external_id)
                row = known_rows.get(item.external_id)
                if _handle_item(db, p, src, item, row, ctx, actor, reuse, reuse_stats, stats, errors):
                    changed = True
        except Exception as exc:  # noqa: BLE001 - the listing itself failed: keep what was read, remove nothing
            fatal = _translate(exc)
            _log.warning("rag source %s listing failed: %s", src.id, fatal.code)
        if fatal is None and stats["seen"] and not (stats["added"] + stats["updated"] + stats["unchanged"]) and errors:
            # Everything that was listed was refused (robots, unreachable, unsupported): say why instead of "ok".
            fatal = _coded(errors[0]["code"], "no document could be read")
        complete = fatal is None and not ctx.truncated
        if complete:
            for ext, row in known_rows.items():
                if ext in seen_ids:
                    continue
                if row.document_id:
                    with contextlib.suppress(ApiError):
                        service.remove_document(db, p, row.document_id, reindex_now=False)
                db.execute(delete(RagSourceItem).where(RagSourceItem.id == row.id))
                stats["removed"] += 1
                changed = True
            db.commit()
        if changed:
            db.refresh(p)
            service.reindex(db, p)
    except Exception as exc:  # noqa: BLE001 - setup failed (no connection, bad secret, egress)
        db.rollback()
        fatal = _translate(exc)
        _log.warning("rag source %s failed: %s", source_id, fatal.code)
    finally:
        if ctx is not None and ctx.http is not None:
            ctx.http.close()
    return _finish(db, source_id, run.id, stats, errors, fatal, ctx.truncated if ctx else False, reuse_stats, complete)


def _handle_item(
    db: Session, p: RagPipeline, src: RagSource, item: Item, row: RagSourceItem | None, ctx: Ctx, actor: str | None,
    reuse: dict[str, bytes], reuse_stats: dict[str, int], stats: dict[str, int], errors: list[dict[str, str]],
) -> bool:  # fmt: skip
    """Ingest one item. Returns True when the pipeline's chunks changed."""
    now = datetime.now(UTC)

    def record(state: str, code: str | None, doc_id: str | None, sha: str | None) -> None:
        nonlocal row
        if row is None:
            row = RagSourceItem(source_id=src.id, external_id=item.external_id[:1000], last_seen_at=now)
            db.add(row)
        row.change_token, row.state, row.error_code, row.last_seen_at = item.token, state, code, now
        if doc_id is not None or state == "ok":
            row.document_id = doc_id
        if sha is not None:
            row.content_sha = sha
        db.commit()

    def fail(code: str) -> bool:
        stats["failed"] += 1
        if len(errors) < MAX_ERRORS_KEPT:
            errors.append(_error_entry(item.external_id, code))
        record("failed" if not code.endswith(("unsupported", "too_large", "robots_blocked", "noindex")) else "skipped", code, row.document_id if row else None, None)
        return False

    if item.skip:
        stats["failed"] += 0
        record("skipped", item.skip, row.document_id if row else None, None)
        stats["unchanged"] += 0
        if len(errors) < MAX_ERRORS_KEPT and item.skip not in ("ragops_source_noindex",):
            errors.append(_error_entry(item.external_id, item.skip))
        return False
    # Unchanged by the source's own token: no fetch at all.
    if row is not None and row.state == "ok" and row.document_id and item.token is not None and row.change_token == item.token:
        row.last_seen_at = now
        db.commit()
        stats["unchanged"] += 1
        return False
    try:
        content = item.content or (item.fetch() if item.fetch else None)
        if content is None:
            return fail("ragops_source_failed")
    except Exception as exc:  # noqa: BLE001 - one bad document never stops the sync
        err = _translate(exc)
        return fail(err.code)
    if row is not None and row.state == "ok" and row.document_id and row.content_sha == content.sha:
        record("ok", None, row.document_id, content.sha)
        stats["unchanged"] += 1
        return False
    meta = _meta_for(src, item, content)
    try:
        doc = db.get(RagPipelineDocument, row.document_id) if row is not None and row.document_id else None
        if doc is not None and doc.pipeline_id == p.id:
            service.replace_document(
                db, p, doc, user_id=actor, app=get_app(), pages=content.pages, sha=content.sha, meta=meta,
                reindex_now=False, reuse=reuse, stats=reuse_stats,
            )  # fmt: skip
            stats["updated"] += 1
        else:
            doc = service.add_document(
                db, p, user_id=actor, app=get_app(), name=item.name, source="connector", kind=content.kind[:8],
                pages=content.pages, sha=content.sha, meta=meta, reindex_now=False, reuse=reuse, stats=reuse_stats,
            )  # fmt: skip
            stats["added"] += 1
        record("ok", None, doc.id, content.sha)
        return True
    except ApiError as exc:
        db.rollback()
        if exc.code == "ragops_quota_documents" or exc.code == "ragops_quota_chunks":
            ctx.truncated = True
        return fail(exc.code)
    except Exception:  # noqa: BLE001
        db.rollback()
        _log.exception("rag source item failed")
        return fail("ragops_source_failed")


def _finish(
    db: Session, source_id: str, run_id: str, stats: dict[str, int], errors: list[dict[str, str]], fatal: SourceError | None,
    truncated: bool, reuse_stats: dict[str, int], complete: bool,
) -> dict[str, Any]:  # fmt: skip
    src = db.get(RagSource, source_id)
    run = db.get(RagSourceRun, run_id)
    now = datetime.now(UTC)
    if fatal is not None and not (stats["added"] + stats["updated"] + stats["unchanged"]):
        state = "failed"
    elif fatal is not None or stats["failed"] or truncated:
        state = "partial"
    else:
        state = "ok"
    note = None
    if truncated and fatal is None:
        note = "truncated"
    if reuse_stats:
        note = (note + "; " if note else "") + f"embedded={reuse_stats.get('embedded', 0)} reused={reuse_stats.get('reused', 0)}"
    if run is not None:
        run.status, run.finished_at, run.errors, run.error_code, run.note = state, now, errors, fatal.code if fatal else None, note
        run.seen, run.added, run.updated, run.unchanged, run.removed, run.failed = (
            stats["seen"], stats["added"], stats["updated"], stats["unchanged"], stats["removed"], stats["failed"],
        )  # fmt: skip
    if src is not None:
        src.status, src.last_error, src.last_sync_at = state, fatal.code if fatal else None, now
        src.next_sync_at = now + timedelta(minutes=src.schedule_minutes) if src.schedule_minutes and src.enabled else None
    db.commit()
    return {
        "run_id": run_id, "status": state, "error_code": fatal.code if fatal else None, "truncated": truncated,
        **stats, "errors": errors, "embedding": reuse_stats,
    }  # fmt: skip


def preview(db: Session, src: RagSource, limit: int = 10) -> dict[str, Any]:
    """The first few documents a sync would read (nothing is stored, nothing is embedded)."""
    ctx = _build_ctx(db, src, max_items=limit, seconds=40)
    out: list[dict[str, Any]] = []
    try:
        for item in iter_items(ctx):
            if len(out) >= limit:
                break
            out.append({"id": item.external_id[:300], "name": item.name, "skip": item.skip, "token": item.token})
    except Exception as exc:  # noqa: BLE001
        raise _api(_translate(exc)) from exc
    finally:
        if ctx.http is not None:
            ctx.http.close()
    return {"items": out, "truncated": ctx.truncated or len(out) >= limit}


def _api(exc: SourceError) -> ApiError:
    code = 502 if exc.code in ("ragops_source_unreachable", "ragops_source_http_status", "ragops_source_storage_failed") else 422
    if exc.code == "ragops_source_timeout":
        code = 504
    return ApiError(code, exc.code, exc.message, **exc.params)


# ------------------------------------------------------------------ schedule


def due_sources(db: Session, limit: int) -> list[str]:
    now = datetime.now(UTC)
    rows = db.scalars(
        select(RagSource.id)
        .where(RagSource.enabled.is_(True), RagSource.schedule_minutes.is_not(None), RagSource.next_sync_at <= now, RagSource.status.not_in(("running", "queued")))
        .order_by(RagSource.next_sync_at)
        .limit(limit)
    )
    return list(rows)


def run_due() -> int:
    """One scheduler tick: sync the sources that are due (a few at a time, never in the API process's request path)."""
    from pycaret_server.ragops.runs import session

    if not get_settings().ragops_enabled:
        return 0
    with session() as db:
        ids = due_sources(db, get_settings().rag_source_ticks_per_run)
    done = 0
    for sid in ids:
        try:
            sync_source(sid, trigger="schedule")
            done += 1
        except ApiError:
            continue
        except Exception:  # noqa: BLE001 - the next tick retries
            _log.exception("scheduled rag source sync failed (%s)", sid)
    return done


def reap_stale(minutes: float | None = None) -> int:
    """Sources left ``running`` by a crashed process go back to ``failed`` (their run row too)."""
    from pycaret_server.ragops.runs import session

    cutoff = datetime.now(UTC) - timedelta(minutes=minutes or (get_settings().rag_source_sync_seconds * 2 / 60 + 5))
    n = 0
    with session() as db:
        for r in db.scalars(select(RagSourceRun).where(RagSourceRun.status == "running", RagSourceRun.started_at < cutoff)):
            if r.source_id in _running:
                continue
            r.status, r.finished_at, r.error_code = "failed", datetime.now(UTC), "ragops_source_crashed"
            src = db.get(RagSource, r.source_id)
            if src is not None and src.status == "running":
                src.status, src.last_error = "failed", "ragops_source_crashed"
            n += 1
        db.commit()
    return n
