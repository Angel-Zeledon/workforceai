"""Generic HTTP(S) JSON API datasource driver.

Backs ``Connection.kind == "http"`` (modeled since Phase 4, unimplemented
until now). GET (or another verb the operator allows through
``PYCARET_HTTP_CONNECTOR_METHODS``) against a JSON API; the
response body is parsed into a DataFrame via a "records path" — a
minimal dot-separated JSONPath — that finds the array of record objects
inside an arbitrary response envelope (e.g. ``{"data": {"items": [...]}}``
with ``records_path="data.items"``).

Pagination: ``config['pagination']`` selects how follow-up pages are
discovered; without it only the first response is read and the driver
says so by never claiming more. Supported ``mode`` values:

- ``next_url``: ``next_path`` is a dotted body path holding the next page
  URL (absolute or relative); a missing/null/empty value ends the walk.
- ``next_page_token``: ``token_path`` (dotted body path) holds an opaque
  token that is sent back as the ``token_param`` query parameter
  (default ``page_token``).
- ``cursor``: same as ``next_page_token`` with ``cursor_path`` /
  ``cursor_param`` (default ``cursor``).
- ``link_header``: follows the ``rel="next"`` target of the RFC 8288
  ``Link`` response header.

Every walk is capped by ``max_pages`` (default 100). Hitting the cap
while a next page still exists raises ``DatasourceDriverError`` instead
of returning a silently truncated dataset. Repeated tokens/URLs (a
server that loops) and ``next`` URLs that point at a different host
(which would leak the auth header) are rejected too.

HTTP is done with ``httpx`` (a runtime dependency of ``pycaret-server``).
One ``httpx.Client`` serves a whole walk. Redirects are followed manually
(at most ``MAX_REDIRECTS`` hops) and every hop, like every ``next`` URL,
must keep the original *origin* (scheme, host, effective port): a
cross-origin redirect or an https->http downgrade raises instead of
forwarding ``auth_header``/custom headers. A walk is also bounded by
``config['max_total_seconds']`` (default 300 s).

Auth: the secret (resolved from the linked ``Secret`` row, same as every
other driver) is placed in ``config['auth_header']`` (default
``"Authorization"``), either raw or with a ``config['auth_scheme']``
prefix (e.g. ``"Bearer"``). No secret linked ⇒ no auth header sent —
useful for public APIs.
"""

from __future__ import annotations

import time
from typing import Any
from urllib.parse import urljoin, urlsplit

from pycaret_server.datasources.base import (
    DatasourceDriver,
    DatasourceDriverError,
    SchemaDescription,
)

# Headers a connector may not set: hop-by-hop / framing headers (request
# smuggling, proxy credentials) and the ones cloud metadata services require
# as proof that a request is not forged (SSRF, DC-3).
_FORBIDDEN_HEADERS = frozenset(
    {
        "host",
        "connection",
        "keep-alive",
        "transfer-encoding",
        "te",
        "trailer",
        "upgrade",
        "content-length",
        "expect",
        "proxy-authorization",
        "proxy-authenticate",
        "proxy-connection",
        "metadata",
        "metadata-flavor",
        "x-google-metadata-request",
        "x-aws-ec2-metadata-token",
        "x-aws-ec2-metadata-token-ttl-seconds",
        "x-identity-header",
    }
)


def _checked_header_name(name: Any) -> str:
    text = str(name).strip()
    if text.lower() in _FORBIDDEN_HEADERS or text.lower().startswith("proxy-"):
        raise DatasourceDriverError(f"The HTTP header {text[:100]!r} cannot be set on a connector.")
    return text


def _build_headers(config: dict[str, Any], secret_value: str | None) -> dict[str, str]:
    headers = {_checked_header_name(k): v for k, v in dict(config.get("headers") or {}).items()}
    if secret_value:
        header_name = _checked_header_name(config.get("auth_header") or "Authorization")
        scheme = config.get("auth_scheme")
        headers[header_name] = f"{scheme} {secret_value}" if scheme else secret_value
    return headers


def _allowed_methods() -> set[str]:
    from pycaret_server.config import get_settings

    raw = get_settings().http_connector_methods or "GET"
    return {m.strip().upper() for m in raw.split(",") if m.strip()} or {"GET"}


def _checked_method(config: dict[str, Any]) -> str:
    method = str(config.get("method") or "GET").strip().upper()
    allowed = _allowed_methods()
    if method not in allowed:
        raise DatasourceDriverError(
            f"The HTTP method {method[:20]!r} is not allowed for connectors (allowed: "
            f"{', '.join(sorted(allowed))}; the operator sets PYCARET_HTTP_CONNECTOR_METHODS)."
        )
    return method


def _extract_records(data: Any, path: str | None) -> list[Any]:
    """Navigate a dot-separated path to the array of records.

    ``path=None`` (or empty) requires the response body itself to already
    be a JSON array. Each path segment must be a dict key; the final
    segment must resolve to a list. Anything else raises
    ``DatasourceDriverError`` with a message pointing at the offending
    segment, so a misconfigured ``records_path`` fails legibly instead of
    with a bare ``KeyError``/``TypeError``.
    """
    if not path:
        if isinstance(data, list):
            return data
        raise DatasourceDriverError(
            "HTTP response body is not a JSON array; set 'records_path' to "
            "the dotted key path where the array of records lives"
        )
    cur = data
    for part in path.split("."):
        if not isinstance(cur, dict):
            raise DatasourceDriverError(
                f"records_path segment {part!r} traverses a non-object value "
                f"(records_path={path!r})"
            )
        if part not in cur:
            raise DatasourceDriverError(
                f"records_path segment {part!r} not found in response (records_path={path!r})"
            )
        cur = cur[part]
    if not isinstance(cur, list):
        raise DatasourceDriverError(
            f"records_path={path!r} resolved to a {type(cur).__name__}, not a list"
        )
    return cur


DEFAULT_MAX_PAGES = 100
# Bytes one read may pull, summed over every page of a walk (audit DC-8).
# Same figure as the upload cap: the parsed frame lives in server memory
# either way. A server setting only; a config cannot raise it.
MAX_RESPONSE_BYTES = 64 * 1024 * 1024
MAX_REDIRECTS = 5
DEFAULT_MAX_TOTAL_SECONDS = 300.0
_DEFAULT_PORTS = {"http": 80, "https": 443}


def _origin(url: str) -> tuple[str, str, int | None]:
    """Normalised ``(scheme, lowercased host, effective port)`` of ``url``."""
    parts = urlsplit(url)
    scheme = (parts.scheme or "").lower()
    try:
        port = parts.port
    except ValueError:
        port = None
    return scheme, (parts.hostname or "").lower(), port or _DEFAULT_PORTS.get(scheme)


_PAGINATION_MODES = ("next_url", "next_page_token", "cursor", "link_header")


def _send_capped(
    client: Any,
    method: str,
    url: str,
    headers: dict[str, str],
    params: dict[str, Any] | None,
    max_bytes: int,
    json_body: Any = None,
    form: dict[str, Any] | None = None,
) -> Any:
    """Send one request and read at most ``max_bytes`` of (decoded) body.

    The body is streamed so an oversized or endless response is cut off
    instead of being buffered whole; a declared ``Content-Length`` over the
    cap is refused before any body is read.
    """
    import httpx

    request = client.build_request(
        method, url, headers=headers, params=params, json=json_body, data=form
    )
    response = client.send(request, stream=True)
    try:
        declared = response.headers.get("content-length")
        if declared and declared.isdigit() and int(declared) > max_bytes:
            raise DatasourceDriverError(_response_too_large(max_bytes))
        body = bytearray()
        for chunk in response.iter_bytes():
            body.extend(chunk)
            if len(body) > max_bytes:
                raise DatasourceDriverError(_response_too_large(max_bytes))
    finally:
        response.close()
    # Rebuild a fully read response; the body is already decoded, so the
    # encoding / length headers of the wire body no longer apply.
    headers_out = [
        (k, v)
        for k, v in response.headers.multi_items()
        if k.lower() not in ("content-encoding", "content-length", "transfer-encoding")
    ]
    return httpx.Response(
        status_code=response.status_code,
        headers=headers_out,
        content=bytes(body),
        request=request,
    )


def _response_too_large(_remaining: int) -> str:
    # Name the whole-read limit, not the budget left for this page.
    limit = MAX_RESPONSE_BYTES
    size = f"{limit // (1024 * 1024)} MB" if limit >= 1024 * 1024 else f"{limit} bytes"
    return f"the HTTP response is too large: it exceeds the server limit of {size}"


def _body_value(data: Any, path: str | None) -> Any:
    """Return the value at a dotted ``path`` in ``data`` or ``None`` if absent."""
    cur = data
    for part in (path or "").split("."):
        if not part:
            continue
        if not isinstance(cur, dict) or part not in cur:
            return None
        cur = cur[part]
    return cur


class HttpApiDriver(DatasourceDriver):
    kind = "http"

    def _client(self, config: dict[str, Any]) -> Any:
        # Egress-guarded: every connect re-resolves the host, refuses private /
        # metadata addresses and dials the validated IP (DC-3).
        from pycaret_server.security.egress import guarded_http_client

        return guarded_http_client(timeout=config.get("timeout", 30), follow_redirects=False)

    def _request(
        self,
        client: Any,
        config: dict[str, Any],
        secret_value: str | None,
        url: str,
        params: dict[str, Any] | None,
        origin: tuple[str, str, int | None],
        max_bytes: int | None = None,
    ) -> Any:
        """Send one request, following redirects only within ``origin``."""
        from pycaret_server.security.egress import check_url

        cap = MAX_RESPONSE_BYTES if max_bytes is None else max_bytes
        method = _checked_method(config)
        headers = _build_headers(config, secret_value)
        cur_url, cur_params = url, params or None
        for _hop in range(MAX_REDIRECTS + 1):
            # Scheme and literal-address check on every hop; the transport
            # re-checks the resolved address when it connects.
            check_url(cur_url, resolve_host=False)
            resp = _send_capped(client, method, cur_url, headers, cur_params, cap)
            if resp.status_code not in (301, 302, 303, 307, 308):
                resp.raise_for_status()
                return resp
            location = resp.headers.get("location")
            if not location:
                resp.raise_for_status()
                return resp
            target = urljoin(str(resp.url), location)
            if _origin(target) != origin:
                raise DatasourceDriverError(
                    f"redirect to a different origin ({target!r}) refused; credentials and "
                    "custom headers are never forwarded across origins"
                )
            cur_url, cur_params = target, None
            if resp.status_code == 303:
                method = "GET"
        raise DatasourceDriverError(f"too many redirects (more than {MAX_REDIRECTS})")

    def _fetch_pages(self, config: dict[str, Any], secret_value: str | None) -> list[Any]:
        """Return the decoded JSON body of every page, in order."""
        url = config.get("url")
        if not url:
            raise DatasourceDriverError("http config missing 'url'")
        pagination = config.get("pagination") or {}
        mode = pagination.get("mode")
        if mode is not None and mode not in _PAGINATION_MODES:
            raise DatasourceDriverError(
                f"unknown pagination mode {mode!r}; expected one of {list(_PAGINATION_MODES)}"
            )
        max_pages = int(pagination.get("max_pages") or DEFAULT_MAX_PAGES)
        if max_pages < 1:
            raise DatasourceDriverError("pagination max_pages must be >= 1")
        base_params = dict(config.get("params") or {})
        origin = _origin(str(url))
        budget = float(config.get("max_total_seconds") or DEFAULT_MAX_TOTAL_SECONDS)
        deadline = time.monotonic() + budget
        client = self._client(config)
        try:
            return self._walk(
                client,
                config,
                secret_value,
                str(url),
                mode,
                pagination,
                max_pages,
                base_params,
                origin,
                deadline,
                budget,
            )
        finally:
            client.close()

    def _walk(
        self,
        client: Any,
        config: dict[str, Any],
        secret_value: str | None,
        url: str,
        mode: str | None,
        pagination: dict[str, Any],
        max_pages: int,
        base_params: dict[str, Any],
        origin: tuple[str, str, int | None],
        deadline: float,
        budget: float,
    ) -> list[Any]:

        bodies: list[Any] = []
        total_bytes = 0
        seen: set[str] = set()
        cur_url = url
        params: dict[str, Any] = dict(base_params)
        while True:
            if time.monotonic() > deadline:
                raise DatasourceDriverError(
                    f"HTTP pagination exceeded max_total_seconds={budget:g} after "
                    f"{len(bodies)} page(s)"
                )
            resp = self._request(
                client,
                config,
                secret_value,
                cur_url,
                params,
                origin,
                max_bytes=MAX_RESPONSE_BYTES - total_bytes,
            )
            total_bytes += len(resp.content)
            body = resp.json()
            bodies.append(body)

            next_url: str | None = None
            next_params: dict[str, Any] = dict(base_params)
            if mode == "next_url":
                nxt = _body_value(body, pagination.get("next_path"))
                if nxt:
                    next_url = urljoin(cur_url, str(nxt))
                    next_params = {}
            elif mode in ("next_page_token", "cursor"):
                key = "token" if mode == "next_page_token" else "cursor"
                default_param = "page_token" if mode == "next_page_token" else "cursor"
                token = _body_value(body, pagination.get(f"{key}_path"))
                if token not in (None, ""):
                    next_url = cur_url
                    next_params[str(pagination.get(f"{key}_param") or default_param)] = token
            elif mode == "link_header":
                link = resp.links.get("next")
                if link and link.get("url"):
                    next_url = urljoin(cur_url, link["url"])
                    next_params = {}

            if next_url is None:
                return bodies
            if _origin(next_url) != origin:
                raise DatasourceDriverError(
                    f"pagination next page points at a different origin ({next_url!r}); refusing "
                    "to forward credentials"
                )
            signature = f"{next_url}|{sorted(next_params.items())!r}"
            if signature in seen or (next_url == cur_url and next_params == params):
                raise DatasourceDriverError(
                    "pagination loop detected: the server returned an already-visited page"
                )
            seen.add(signature)
            if len(bodies) >= max_pages:
                raise DatasourceDriverError(
                    f"pagination exceeded max_pages={max_pages} and more pages remain; "
                    "raise 'pagination.max_pages' or narrow the query"
                )
            cur_url, params = next_url, next_params

    def _fetch(self, config: dict[str, Any], secret_value: str | None) -> Any:
        """Fetch the first page only (used by ``test_connection``)."""
        url = config.get("url")
        if not url:
            raise DatasourceDriverError("http config missing 'url'")
        client = self._client(config)
        try:
            return self._request(
                client,
                config,
                secret_value,
                str(url),
                dict(config.get("params") or {}),
                _origin(str(url)),
            ).json()
        finally:
            client.close()

    def _records(self, config: dict[str, Any], secret_value: str | None) -> list[Any]:
        records: list[Any] = []
        for body in self._fetch_pages(config, secret_value):
            records.extend(_extract_records(body, config.get("records_path")))
        return records

    def test_connection(
        self, *, config: dict[str, Any], secret_value: str | None
    ) -> tuple[bool, str | None]:
        try:
            self._fetch(config, secret_value)
            return True, None
        except Exception as exc:  # noqa: BLE001
            return False, f"{type(exc).__name__}: {exc}"

    def list_tables(
        self,
        *,
        config: dict[str, Any],
        secret_value: str | None,  # noqa: ARG002
    ) -> list[str]:
        # An HTTP endpoint is one logical "table" — the configured URL —
        # mirroring the CSV/Parquet drivers' single-item convention.
        return [str(config.get("name") or config.get("url") or "http")]

    def introspect(
        self,
        *,
        config: dict[str, Any],
        secret_value: str | None,
        sample_rows: int = 20,
    ) -> SchemaDescription:
        import pandas as pd

        from pycaret_server.datasources._sql_common import jsonable

        records = self._records(config, secret_value)
        df = pd.json_normalize(records)
        columns = []
        for col in df.columns:
            s = df[col]
            sample = s.dropna().iloc[0] if s.dropna().shape[0] else None
            columns.append(
                {
                    "name": str(col),
                    "dtype": str(s.dtype),
                    "nullable": bool(s.isna().any()),
                    "sample": jsonable(sample),
                }
            )
        sample_df = df.head(sample_rows).to_dict(orient="records")
        return SchemaDescription(
            columns=columns,
            row_count=int(len(df)),
            byte_count=None,
            sample_rows=[{k: jsonable(v) for k, v in row.items()} for row in sample_df],
        )

    def read_full(
        self,
        *,
        config: dict[str, Any],
        secret_value: str | None,
    ) -> Any:
        import pandas as pd

        return pd.json_normalize(self._records(config, secret_value))
