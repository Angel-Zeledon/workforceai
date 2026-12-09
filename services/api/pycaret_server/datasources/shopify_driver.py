"""Shopify connector: orders (as sales), order lines, refunds, customers and products.

Authentication follows Shopify's app model since 2026 (see :mod:`shopify_auth`): a Dev Dashboard
app's client ID and secret (client credentials grant, 24-hour tokens renewed here), an agency
app authorized on a client's store (authorization code grant, 1-hour tokens refreshed and saved
back), or an Admin API token of an app created before 2026. The host is built from the shop name
and always ends in ``.myshopify.com``, so the address cannot be pointed anywhere else. Pages are
250 rows and are followed through the ``Link: rel="next"`` header (Shopify's cursor); the
leaky-bucket limit of 2 calls per second is respected by spacing calls and honouring ``429``.

``orders``, ``order_lines`` and ``refunds`` all come from the orders endpoint and are shaped by
:mod:`store_orders` (test orders left out, net sales, cancelled flagged). Without the
``read_all_orders`` scope Shopify silently returns only the last 60 days of orders;
:meth:`ShopifyDriver.connection_notices` tells the connection test so.
"""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import urljoin

from pycaret_server.datasources import shopify_auth
from pycaret_server.datasources.sql_guard import InvalidNameError
from pycaret_server.datasources.store_common import (
    PushResult,
    StoreApiError,
    StoreClient,
    StoreDriver,
    check_field,
    clean_value,
    json_body,
)
from pycaret_server.datasources.store_orders import ORDER_TABLES, shopify_rows

DEFAULT_API_VERSION = "2026-10"
_SHOP = re.compile(r"[a-z0-9][a-z0-9-]{0,60}")
_VERSION = re.compile(r"\d{4}-(?:01|04|07|10)|unstable")
_SUFFIX = ".myshopify.com"
_PAGE = 250


def shop_host(value: Any) -> str:
    """``<shop>.myshopify.com`` for a shop name, a host or a pasted admin URL."""
    text = str(value or "").strip().lower()
    is_url = bool(re.match(r"^https?://", text))
    text = re.sub(r"^https?://", "", text)
    if not is_url and "/" in text:
        # A bare name has no path; only a pasted URL may carry one.
        raise InvalidNameError(
            "The shop must be its name, like my-store or my-store.myshopify.com."
        )
    text = text.split("/", 1)[0]
    if text.endswith(_SUFFIX):
        text = text[: -len(_SUFFIX)]
    if not _SHOP.fullmatch(text):
        raise InvalidNameError(
            "The shop must be its name, like my-store or my-store.myshopify.com."
        )
    return text + _SUFFIX


def _version(config: dict[str, Any]) -> str:
    v = str(config.get("api_version") or DEFAULT_API_VERSION).strip()
    if not _VERSION.fullmatch(v):
        raise InvalidNameError("The API version must look like 2026-10.")
    return v


def _since(config: dict[str, Any]) -> str | None:
    raw = str(config.get("since") or "").strip()
    if not raw:
        return None
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}(?:T[0-9:.+\-Z]{2,30})?", raw):
        raise InvalidNameError("The start date must look like 2026-01-31.")
    return raw if "T" in raw else raw + "T00:00:00Z"


class ShopifyDriver(StoreDriver):
    kind = "shopify"
    tables = ("orders", "order_lines", "refunds", "customers", "products")
    push_tables = ("customers",)
    min_interval = 0.5

    def _base(self, config: dict[str, Any]) -> str:
        return f"https://{shop_host(config.get('shop'))}/admin/api/{_version(config)}"

    def _client(self, config: dict[str, Any], secret_value: str | None) -> StoreClient:
        base = self._base(config)  # validates shop and version before any request
        shopify_auth.parse_credential(secret_value, config)  # a clear message before any request
        client = StoreClient(base, {"Accept": "application/json"}, min_interval=self.min_interval)
        try:
            token = shopify_auth.access_token(
                client, shop_host(config.get("shop")), secret_value, config
            )
        except BaseException:
            client.__exit__(None, None, None)
            raise
        client.headers = {**client.headers, "X-Shopify-Access-Token": token}
        return client

    def _probe_request(self, config: dict[str, Any]) -> tuple[str, dict[str, Any] | None]:
        return f"{self._base(config)}/shop.json", None

    @staticmethod
    def _resource(table: str) -> str:
        return "orders" if table in ORDER_TABLES else table

    def _first_request(
        self, config: dict[str, Any], table: str, page_size: int | None
    ) -> tuple[str, dict[str, Any] | None]:
        resource = self._resource(table)
        params: dict[str, Any] = {"limit": min(page_size or _PAGE, _PAGE)}
        since = _since(config)
        if resource == "orders":
            params["status"] = "any"
            if since:
                # A start date for sales history: orders *placed* since then.
                params["created_at_min"] = since
        elif since:
            params["updated_at_min"] = since
        return f"{self._base(config)}/{resource}.json", params

    def _extract(self, table: str, body: Any) -> list[dict[str, Any]]:
        rows = body.get(self._resource(table)) if isinstance(body, dict) else None
        if not isinstance(rows, list):
            raise StoreApiError("Shopify answered in an unexpected shape.")
        return [r for r in rows if isinstance(r, dict)]

    def _shape(self, table: str, batch: list[dict[str, Any]]) -> list[dict[str, Any]]:
        if table not in ORDER_TABLES:
            return batch
        return [row for order in batch for row in shopify_rows(order, table)]

    def _next(self, resp: Any, body: Any, rows: list[Any], url: str, params: Any):  # noqa: ARG002
        link = resp.links.get("next")
        if link and link.get("url"):
            return urljoin(url, link["url"]), None  # the cursor URL carries its own query
        return None

    def connection_notices(
        self, *, config: dict[str, Any], secret_value: str | None
    ) -> list[str]:
        """Warning codes for a working connection that cannot see everything.

        ``shopify_orders_limited_60d`` when the token lacks ``read_all_orders`` (Shopify then
        returns only the last 60 days of orders, without an error), ``shopify_missing_scopes``
        when it cannot read orders, customers or products at all.
        """
        from pycaret_server.datasources import connect_errors as ce

        host = shop_host(config.get("shop"))
        try:
            with self._client(config, secret_value) as client:
                scopes = shopify_auth.granted_scopes(client, host)
        except StoreApiError:
            return []
        # write_* implies read_* in Shopify.
        readable = scopes | {s.replace("write_", "read_", 1) for s in scopes}
        if not {"read_orders", "read_customers", "read_products"} <= readable:
            return [ce.SHOPIFY_MISSING_SCOPES]
        if shopify_auth.ALL_ORDERS_SCOPE not in scopes:
            return [ce.SHOPIFY_ORDERS_LIMITED_60D]
        return []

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
        """Tag customers ``<field>:<value>``; an older tag with the same prefix is replaced.

        ``clear=True`` removes the tag with that prefix and adds nothing.
        """
        field = check_field(field_name)
        prefix = f"{field}:"
        result = PushResult(total=len(records))
        base = self._base(config)
        with self._client(config, secret_value) as client:
            for rec in records:
                rid = str(rec["id"])
                try:
                    value = "" if clear else clean_value(rec["value"])
                    if "," in value:
                        raise InvalidNameError("A tag value cannot contain a comma.")
                    if not rid.isdigit():
                        raise InvalidNameError("The customer id must be the Shopify number.")
                    got = json_body(
                        client.request("GET", f"{base}/customers/{rid}.json", {"fields": "id,tags"})
                    )
                    tags = [
                        t.strip()
                        for t in str((got.get("customer") or {}).get("tags") or "").split(",")
                        if t.strip() and not t.strip().startswith(prefix)
                    ]
                    if not clear:
                        tags.append(f"{prefix}{value}")
                    client.request(
                        "PUT",
                        f"{base}/customers/{rid}.json",
                        None,
                        {"customer": {"id": int(rid), "tags": ", ".join(tags)}},
                    )
                    result.updated += 1
                except StoreApiError as exc:
                    if exc.status in (401, 403, 429):
                        raise
                    result.fail(rid, str(exc))
                except InvalidNameError as exc:
                    result.fail(rid, str(exc))
        return result
