"""Generic HTTP(S) JSON API datasource driver.

Backs ``Connection.kind == "http"`` (modeled since Phase 4, unimplemented
until now). Configurable GET (or any method) against a JSON API; the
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

Auth: the secret (resolved from the linked ``Secret`` row, same as every
other driver) is placed in ``config['auth_header']`` (default
``"Authorization"``), either raw or with a ``config['auth_scheme']``
prefix (e.g. ``"Bearer"``). No secret linked ⇒ no auth header sent —
useful for public APIs.
"""

from __future__ import annotations

from typing import Any
from urllib.parse import urljoin, urlsplit

from pycaret_server.datasources.base import (
    DatasourceDriver,
    DatasourceDriverError,
    SchemaDescription,
)


def _build_headers(config: dict[str, Any], secret_value: str | None) -> dict[str, str]:
    headers = dict(config.get("headers") or {})
    if secret_value:
        header_name = str(config.get("auth_header") or "Authorization")
        scheme = config.get("auth_scheme")
        headers[header_name] = f"{scheme} {secret_value}" if scheme else secret_value
    return headers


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
_PAGINATION_MODES = ("next_url", "next_page_token", "cursor", "link_header")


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

    def _request(
        self,
        config: dict[str, Any],
        secret_value: str | None,
        url: str,
        params: dict[str, Any] | None,
    ) -> Any:
        import httpx

        method = str(config.get("method") or "GET").upper()
        resp = httpx.request(
            method,
            url,
            headers=_build_headers(config, secret_value),
            params=params or None,
            timeout=config.get("timeout", 30),
            follow_redirects=True,
        )
        resp.raise_for_status()
        return resp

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
        origin = urlsplit(str(url)).netloc

        bodies: list[Any] = []
        seen: set[str] = set()
        cur_url = str(url)
        params: dict[str, Any] = dict(base_params)
        while True:
            resp = self._request(config, secret_value, cur_url, params)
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
            if urlsplit(next_url).netloc != origin:
                raise DatasourceDriverError(
                    f"pagination next page points at a different host ({next_url!r}); refusing "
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
        return self._request(
            config, secret_value, str(url), dict(config.get("params") or {})
        ).json()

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
