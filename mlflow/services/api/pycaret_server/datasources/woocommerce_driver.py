"""WooCommerce connector: orders, customers and products from a store's REST API (wc/v3).

The customer brings a REST API key pair (``consumer_key:consumer_secret``, read access). The
store address is the customer's own domain, so the egress guard is what keeps it off private
networks; the address must be ``https`` (the keys travel in a Basic header) and a redirect is
refused. Pages are 100 rows; the total is read from ``X-WP-TotalPages``.

``orders``, ``order_lines`` and ``refunds`` come from the orders endpoint and are shaped by
:mod:`store_orders`: net sales, cancelled and unpaid orders flagged, and guest checkouts
identified by their billing e-mail instead of the shared ``customer_id`` 0.
"""

from __future__ import annotations

import base64
from typing import Any
from urllib.parse import urlsplit

from pycaret_server.datasources.sql_guard import InvalidNameError
from pycaret_server.datasources.store_common import (
    PushResult,
    StoreApiError,
    StoreClient,
    StoreDriver,
    check_field,
    clean_value,
)
from pycaret_server.datasources.store_orders import ORDER_TABLES, woo_rows

_PAGE = 100


def site_base(value: Any) -> str:
    """``https://host[/path]`` of the shop; refuses anything but a plain https address."""
    text = str(value or "").strip()
    if "://" not in text:
        text = "https://" + text
    parts = urlsplit(text)
    if parts.scheme.lower() != "https" or not parts.hostname:
        raise InvalidNameError("The shop address must start with https://.")
    if parts.username or parts.password or parts.query or parts.fragment:
        raise InvalidNameError("The shop address must not contain a user, a query or a fragment.")
    try:
        port = parts.port
    except ValueError as exc:
        raise InvalidNameError("The shop address has an invalid port.") from exc
    host = parts.hostname.lower() + (f":{port}" if port and port != 443 else "")
    return f"https://{host}{parts.path.rstrip('/')}"


def _basic(secret_value: str | None) -> dict[str, str]:
    key, sep, secret = (secret_value or "").strip().partition(":")
    if not sep or not key or not secret:
        raise InvalidNameError(
            "The credentials must be the consumer key and the consumer secret joined by a colon "
            "(ck_...:cs_...)."
        )
    token = base64.b64encode(f"{key}:{secret}".encode()).decode()
    return {"Authorization": f"Basic {token}", "Accept": "application/json"}


def _since(config: dict[str, Any]) -> str | None:
    import re

    raw = str(config.get("since") or "").strip()
    if not raw:
        return None
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}(?:T[0-9:.+\-Z]{2,30})?", raw):
        raise InvalidNameError("The start date must look like 2026-01-31.")
    return raw if "T" in raw else raw + "T00:00:00"


class WooCommerceDriver(StoreDriver):
    kind = "woocommerce"
    tables = ("orders", "order_lines", "refunds", "customers", "products")
    push_tables = ("customers",)
    min_interval = 0.25

    def _api(self, config: dict[str, Any]) -> str:
        return f"{site_base(config.get('site_url'))}/wp-json/wc/v3"

    def _client(self, config: dict[str, Any], secret_value: str | None) -> StoreClient:
        headers = _basic(secret_value)
        return StoreClient(self._api(config), headers, min_interval=self.min_interval)

    def _probe_request(self, config: dict[str, Any]) -> tuple[str, dict[str, Any] | None]:
        return f"{self._api(config)}/orders", {"per_page": 1}

    def _first_request(
        self, config: dict[str, Any], table: str, page_size: int | None
    ) -> tuple[str, dict[str, Any] | None]:
        params: dict[str, Any] = {"per_page": min(page_size or _PAGE, _PAGE), "page": 1}
        resource = "orders" if table in ORDER_TABLES else table
        since = _since(config)
        if since:
            # Orders: placed since the date (sales history); the rest: changed since.
            params["after" if resource == "orders" else "modified_after"] = since
        return f"{self._api(config)}/{resource}", params

    def _extract(self, table: str, body: Any) -> list[dict[str, Any]]:  # noqa: ARG002
        if not isinstance(body, list):
            raise StoreApiError("The shop answered in an unexpected shape. Is WooCommerce active?")
        return [r for r in body if isinstance(r, dict)]

    def _shape(self, table: str, batch: list[dict[str, Any]]) -> list[dict[str, Any]]:
        if table not in ORDER_TABLES:
            return batch
        return [row for order in batch for row in woo_rows(order, table)]

    def _next(self, resp: Any, body: Any, rows: list[Any], url: str, params: Any):  # noqa: ARG002
        page = int((params or {}).get("page", 1))
        per_page = int((params or {}).get("per_page", _PAGE))
        total = resp.headers.get("x-wp-totalpages")
        more = page < int(total) if total and total.isdigit() else len(rows) >= per_page
        return (url, {**params, "page": page + 1}) if more and rows else None

    def push(
        self,
        *,
        config: dict[str, Any],
        secret_value: str | None,
        table: str,  # noqa: ARG002
        field_name: str,
        records: list[dict[str, str]],
        id_property: str | None = None,  # noqa: ARG002
        clear: bool = False,
    ) -> PushResult:
        """Set the customer meta ``<field>`` to the value (needs a read/write key).

        ``clear=True`` sets it to an empty string.
        """
        field = check_field(field_name)
        result = PushResult(total=len(records))
        api = self._api(config)
        with self._client(config, secret_value) as client:
            for rec in records:
                rid = str(rec["id"])
                try:
                    value = "" if clear else clean_value(rec["value"])
                    if not rid.isdigit():
                        raise InvalidNameError("The customer id must be the WooCommerce number.")
                    client.request(
                        "PUT",
                        f"{api}/customers/{rid}",
                        None,
                        {"meta_data": [{"key": field, "value": value}]},
                    )
                    result.updated += 1
                except StoreApiError as exc:
                    if exc.status in (401, 403, 429):
                        raise
                    result.fail(rid, str(exc))
                except InvalidNameError as exc:
                    result.fail(rid, str(exc))
        return result
