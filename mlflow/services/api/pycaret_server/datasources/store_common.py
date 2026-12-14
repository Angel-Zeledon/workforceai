"""Shared plumbing of the store / CRM connectors (Shopify, WooCommerce, HubSpot).

One :class:`StoreClient` per read or write walk: every request goes through the egress-guarded
HTTP client (:func:`pycaret_server.security.egress.guarded_http_client`), is limited to the
origin the connection names, never follows a redirect (the token would leave its origin), is
read with a byte cap, spaced out to respect the provider's rate limit and retried a few times on
``429``. A walk is bounded by pages, rows and seconds; hitting a bound raises instead of
returning a silently shortened table.

:class:`StoreDriver` is the small template the three drivers fill in: where the first page is,
how to find the rows and the next page. Errors written here are :class:`StoreApiError` (safe to
show: no URLs, no tokens) or :class:`InvalidNameError` (a bad value in the connection's config).
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from typing import Any

from pycaret_server.datasources.base import (
    DatasourceDriverError,
    ProbedConnection,
    SchemaDescription,
)
from pycaret_server.datasources.http_driver import MAX_RESPONSE_BYTES, _origin, _send_capped
from pycaret_server.datasources.sql_guard import InvalidNameError

# Patched by the tests so no test ever waits.
_sleep = time.sleep
_monotonic = time.monotonic

PREVIEW_ROWS = 100
MAX_RETRY_AFTER_SECONDS = 30.0
RETRIES_ON_429 = 3
MAX_VALUE_CHARS = 255
MAX_ERRORS_REPORTED = 20
FIELD_NAME = re.compile(r"[A-Za-z][A-Za-z0-9_]{0,63}")


class StoreApiError(DatasourceDriverError):
    """A refusal or failure of the store / CRM API, worded by this server (safe to show)."""

    def __init__(self, message: str, *, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status


@dataclass
class PushResult:
    total: int = 0
    updated: int = 0
    failed: int = 0
    errors: list[dict[str, str]] = field(default_factory=list)
    #: Every record id that was not written (``errors`` keeps only the first few messages).
    failed_ids: list[str] = field(default_factory=list)
    #: Ids the destination itself says must not be written (for example a profile unsubscribed in
    #: the email tool). Not failures: counted apart.
    skipped_ids: list[str] = field(default_factory=list)

    def fail(self, record_id: str, message: str) -> None:
        self.failed += 1
        self.failed_ids.append(record_id)
        if len(self.errors) < MAX_ERRORS_REPORTED:
            self.errors.append({"id": record_id, "error": message})


class StoreClient:
    """Guarded, throttled, capped HTTP session bound to one origin."""

    def __init__(
        self,
        base_url: str,
        headers: dict[str, str],
        *,
        min_interval: float,
        timeout: float = 30.0,
    ) -> None:
        from pycaret_server.config import get_settings
        from pycaret_server.security.egress import check_url, guarded_http_client

        check_url(base_url, schemes=("https",), resolve_host=False)
        self.origin = _origin(base_url)
        self.headers = headers
        self.min_interval = min_interval
        self._last = 0.0
        self._bytes = 0
        self._deadline = _monotonic() + get_settings().store_connector_max_total_seconds
        self._client = guarded_http_client(timeout=timeout, follow_redirects=False)

    def __enter__(self) -> StoreClient:
        return self

    def __exit__(self, *_exc: object) -> None:
        self._client.close()

    def _throttle(self) -> None:
        wait = self._last + self.min_interval - _monotonic()
        if wait > 0:
            _sleep(wait)
        self._last = _monotonic()

    def request(
        self,
        method: str,
        url: str,
        params: dict[str, Any] | None = None,
        json: Any = None,
        *,
        form: dict[str, Any] | None = None,
        raw: bool = False,
    ) -> Any:
        """One request. ``form`` sends a urlencoded body; ``raw`` returns a 4xx answer unchecked
        (the caller reads the provider's own error code, as the token endpoint needs)."""
        from pycaret_server.security.egress import check_url

        if _origin(url) != self.origin:
            raise StoreApiError(
                "The service pointed at a different address; the keys are never sent there."
            )
        check_url(url, schemes=("https",), resolve_host=False)
        for attempt in range(RETRIES_ON_429 + 1):
            if _monotonic() > self._deadline:
                raise StoreApiError("Reading took longer than the server allows; narrow it.")
            self._throttle()
            resp = _send_capped(
                self._client,
                method,
                url,
                self.headers,
                params,
                MAX_RESPONSE_BYTES - self._bytes,
                json_body=json,
                form=form,
            )
            self._bytes += len(resp.content)
            status = resp.status_code
            if status == 429:
                try:
                    wait = float(resp.headers.get("retry-after", "2"))
                except ValueError:
                    wait = 2.0
                if attempt == RETRIES_ON_429 or wait > MAX_RETRY_AFTER_SECONDS:
                    raise StoreApiError(
                        "The service is limiting requests (HTTP 429). Try again in a few minutes.",
                        status=429,
                    )
                _sleep(max(wait, 0.0))
                continue
            if raw and 400 <= status < 500:
                return resp
            return self._checked(resp)
        raise StoreApiError("The service kept limiting requests.", status=429)  # pragma: no cover

    @staticmethod
    def _checked(resp: Any) -> Any:
        status = resp.status_code
        if 300 <= status < 400:
            raise StoreApiError(
                f"The service redirected the request (HTTP {status}); the keys are never sent "
                "along. Check the address.",
                status=status,
            )
        if status == 401:
            raise StoreApiError(
                "Authentication failed (HTTP 401): the token or keys were rejected.", status=401
            )
        if status == 403:
            raise StoreApiError(
                "Permission denied (HTTP 403): the token or keys lack the access needed.",
                status=403,
            )
        if status == 404:
            raise StoreApiError(
                "Not found (HTTP 404): check the shop or site address and the data chosen.",
                status=404,
            )
        if status >= 400:
            raise StoreApiError(
                f"The service answered with an error (HTTP {status}).", status=status
            )
        return resp


def json_body(resp: Any) -> Any:
    try:
        return resp.json()
    except ValueError as exc:
        raise StoreApiError("The service did not answer with JSON. Check the address.") from exc


def to_frame(rows: list[dict[str, Any]]) -> Any:
    """Flat table: nested objects get ``a_b`` columns, lists become ``<col>_count``."""
    import pandas as pd

    df = pd.json_normalize(rows, sep="_") if rows else pd.DataFrame()
    for col in list(df.columns):
        series = df[col]
        if series.map(lambda v: isinstance(v, list)).any():
            df[f"{col}_count"] = series.map(lambda v: len(v) if isinstance(v, list) else 0)
            df = df.drop(columns=[col])
    return df


def clean_value(value: Any) -> str:
    """A value to write into a customer record: short text without control characters."""
    if isinstance(value, bool) or not isinstance(value, str | int | float):
        raise InvalidNameError("Each value must be text or a number.")
    text = str(value).strip()
    if not text or len(text) > MAX_VALUE_CHARS or any(ord(c) < 32 for c in text):
        raise InvalidNameError(f"Each value must be 1 to {MAX_VALUE_CHARS} characters of text.")
    return text


def check_field(name: Any) -> str:
    text = str(name or "").strip()
    if not FIELD_NAME.fullmatch(text):
        raise InvalidNameError(
            "The field name must start with a letter and use only letters, digits and _ "
            "(64 characters at most)."
        )
    return text


class StoreDriver(ProbedConnection):
    """Template of a read-only store / CRM connector; subclasses say where the data is."""

    kind = ""
    tables: tuple[str, ...] = ()
    push_tables: tuple[str, ...] = ()
    min_interval = 0.5

    # -- to fill in ---------------------------------------------------------------------
    def _client(self, config: dict[str, Any], secret_value: str | None) -> StoreClient:
        raise NotImplementedError

    def _first_request(
        self, config: dict[str, Any], table: str, page_size: int | None
    ) -> tuple[str, dict[str, Any] | None]:
        raise NotImplementedError

    def _probe_request(self, config: dict[str, Any]) -> tuple[str, dict[str, Any] | None]:
        raise NotImplementedError

    def _start(
        self, client: StoreClient, config: dict[str, Any], table: str, page_size: int | None
    ) -> tuple[str, dict[str, Any] | None]:
        """First page of a read; drivers that need a lookup first (an id by name) override it."""
        return self._first_request(config, table, page_size)

    def _extract(self, table: str, body: Any) -> list[dict[str, Any]]:
        raise NotImplementedError

    def _next(
        self, resp: Any, body: Any, rows: list[Any], url: str, params: dict[str, Any] | None
    ) -> tuple[str, dict[str, Any] | None] | None:
        raise NotImplementedError

    def _shape(self, table: str, batch: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Rows of ``table`` made from one page of API documents (default: as they are)."""
        return batch

    def push(
        self,
        *,
        config: dict[str, Any],
        secret_value: str | None,
        table: str,
        field_name: str,
        records: list[dict[str, str]],
        id_property: str | None = None,
        clear: bool = False,
    ) -> PushResult:
        """Write ``field_name`` per record; ``clear=True`` empties it instead (values are ignored)."""
        raise StoreApiError("This connection cannot write back.")

    # -- shared -------------------------------------------------------------------------
    def _table(self, config: dict[str, Any]) -> str:
        table = str(config.get("table") or "").strip()
        if table not in self.tables:
            raise InvalidNameError(
                f"Pick what to read: one of {', '.join(self.tables)}."
                if not table
                else f"{table[:60]!r} is not available here; use one of {', '.join(self.tables)}."
            )
        return table

    def check_connection(self, *, config: dict[str, Any], secret_value: str | None) -> None:
        url, params = self._probe_request(config)
        with self._client(config, secret_value) as client:
            json_body(client.request("GET", url, params))

    def list_tables(self, *, config: dict[str, Any], secret_value: str | None) -> list[str]:  # noqa: ARG002
        return list(self.tables)

    def _read(
        self, config: dict[str, Any], secret_value: str | None, *, preview: bool
    ) -> list[dict[str, Any]]:
        from pycaret_server.config import get_settings

        s = get_settings()
        table = self._table(config)
        max_pages = s.store_connector_max_pages
        rows: list[dict[str, Any]] = []
        seen: set[str] = set()
        pages = 0
        with self._client(config, secret_value) as client:
            url, params = self._start(client, config, table, PREVIEW_ROWS if preview else None)
            while True:
                resp = client.request("GET", url, params)
                body = json_body(resp)
                batch = self._extract(table, body)
                rows.extend(self._shape(table, batch))
                pages += 1
                if preview:
                    return rows[:PREVIEW_ROWS]
                if len(rows) > s.upload_max_rows:
                    raise StoreApiError(
                        f"There are more than {s.upload_max_rows:,} rows; narrow it with a "
                        "start date."
                    )
                nxt = self._next(resp, body, batch, url, params)
                if nxt is None:
                    return rows
                if pages >= max_pages:
                    raise StoreApiError(
                        f"There are more than {max_pages} pages of data; narrow it with a "
                        "start date."
                    )
                sig = repr(nxt)
                if sig in seen:
                    raise StoreApiError("The service repeated a page; reading stopped.")
                seen.add(sig)
                url, params = nxt

    def introspect(
        self,
        *,
        config: dict[str, Any],
        secret_value: str | None,
        sample_rows: int = 20,
    ) -> SchemaDescription:
        from pycaret_server.datasources._sql_common import jsonable

        df = to_frame(self._read(config, secret_value, preview=True))
        columns = []
        for col in df.columns:
            s = df[col]
            non_null = s.dropna()
            columns.append(
                {
                    "name": str(col),
                    "dtype": str(s.dtype),
                    "nullable": bool(s.isna().any()),
                    "sample": jsonable(non_null.iloc[0]) if len(non_null) else None,
                }
            )
        head = df.head(sample_rows).to_dict(orient="records")
        return SchemaDescription(
            columns=columns,
            row_count=None,  # a preview reads one page; the total is not known
            byte_count=None,
            sample_rows=[{k: jsonable(v) for k, v in row.items()} for row in head],
        )

    def read_full(self, *, config: dict[str, Any], secret_value: str | None) -> Any:
        return to_frame(self._read(config, secret_value, preview=False))


def bearer(token: str | None, *, what: str) -> dict[str, str]:
    if not token or not token.strip():
        raise InvalidNameError(f"Add the {what}: the connection has no credentials saved.")
    return {"Authorization": f"Bearer {token.strip()}", "Accept": "application/json"}
