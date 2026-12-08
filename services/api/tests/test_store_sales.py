"""Store connectors with sales semantics (BA-P1 / H9) and Shopify's 2026 app model (BA-P2).

Synthetic, recorded-shape API payloads only; every HTTP call is mocked with ``respx``.
"""

from __future__ import annotations

import hashlib
import hmac
import json
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
import respx
from fastapi.testclient import TestClient
from test_store_connectors import _setup, client  # noqa: F401  (fixture)

from pycaret_server.datasources import connect_errors as ce
from pycaret_server.datasources import shopify_auth, store_common
from pycaret_server.datasources.shopify_driver import ShopifyDriver
from pycaret_server.datasources.store_orders import shopify_rows, woo_rows
from pycaret_server.datasources.woocommerce_driver import WooCommerceDriver

HOST = "https://my-store.myshopify.com"
SHOP = f"{HOST}/admin/api/2026-10"
TOKEN_URL = f"{HOST}/admin/oauth/access_token"
SCOPES_URL = f"{HOST}/admin/oauth/access_scopes.json"
WOO = "https://shop.example.com/wp-json/wc/v3"


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    monkeypatch.setattr(store_common, "_sleep", lambda _s: None)
    shopify_auth.clear_caches()
    yield
    shopify_auth.clear_caches()


# ----------------------------------------------------------- Shopify orders as sales


def _shopify_order(**over):
    """A paid order: 2 x 50 + 1 x 20, 10 off, tax 21, shipping 5, one unit of A refunded."""
    order = {
        "id": 1001,
        "name": "#1001",
        "created_at": "2026-03-02T10:00:00+01:00",
        "processed_at": "2026-03-02T10:00:00+01:00",
        "email": "  Ana@Example.com ",
        "customer": {"id": 77, "email": "ana@example.com"},
        "currency": "EUR",
        "financial_status": "partially_refunded",
        "test": False,
        "cancelled_at": None,
        "taxes_included": False,
        "subtotal_price": "110.00",
        "total_discounts": "10.00",
        "total_tax": "21.00",
        "total_price": "136.00",
        "current_total_price": "81.55",
        "total_shipping_price_set": {"shop_money": {"amount": "5.00", "currency_code": "EUR"}},
        "line_items": [
            {
                "id": 1,
                "product_id": 10,
                "variant_id": 100,
                "sku": "MUG-A",
                "title": "Mug",
                "variant_title": "Blue",
                "quantity": 2,
                "price": "50.00",
                "discount_allocations": [{"amount": "10.00"}],
                "tax_lines": [{"price": "18.90"}],
            },
            {
                "id": 2,
                "product_id": 11,
                "variant_id": 110,
                "sku": "TEA",
                "title": "Tea",
                "quantity": 1,
                "price": "20.00",
                "discount_allocations": [],
                "tax_lines": [{"price": "2.10"}],
            },
        ],
        "refunds": [
            {
                "id": 9,
                "created_at": "2026-03-10T09:00:00+01:00",
                "note": "broken",
                "refund_line_items": [
                    {"line_item_id": 1, "quantity": 1, "subtotal": 45.0, "total_tax": 9.45}
                ],
                "transactions": [
                    {"kind": "refund", "status": "success", "amount": "54.45"},
                    {"kind": "refund", "status": "failure", "amount": "54.45"},
                ],
                "order_adjustments": [],
            }
        ],
    }
    order.update(over)
    return order


def test_shopify_order_reconciles_with_the_sales_report():
    (row,) = shopify_rows(_shopify_order(), "orders")
    assert row["gross_sales"] == 120.0  # 2 x 50 + 20, before discounts, without tax
    assert row["discounts"] == 10.0
    assert row["returns"] == 45.0  # the refunded product, not the money with tax
    assert row["net_sales"] == 65.0
    assert row["taxes"] == 21.0 and row["shipping"] == 5.0
    assert row["refunded_amount"] == 54.45  # only the successful refund transaction
    assert row["total_price"] == 136.0  # the store's own total stays for reference
    assert row["currency"] == "EUR"
    assert row["customer_key"] == "ana@example.com"  # normalised e-mail
    assert row["cancelled"] is False and row["counts_as_sale"] is True


def test_shopify_test_orders_are_left_out_and_cancelled_flagged():
    assert shopify_rows(_shopify_order(test=True), "orders") == []
    assert shopify_rows(_shopify_order(test=True), "order_lines") == []
    (row,) = shopify_rows(_shopify_order(cancelled_at="2026-03-03T00:00:00Z"), "orders")
    assert row["cancelled"] is True and row["counts_as_sale"] is False


def test_shopify_tax_inclusive_prices_are_netted():
    order = _shopify_order(
        taxes_included=True,
        total_discounts="0",
        refunds=[],
        line_items=[{"id": 1, "quantity": 1, "price": "121.00", "tax_lines": [{"price": "21.00"}]}],
    )
    (row,) = shopify_rows(order, "orders")
    assert row["gross_sales"] == 100.0 and row["net_sales"] == 100.0


def test_shopify_guest_order_keeps_its_email_identity():
    (row,) = shopify_rows(_shopify_order(customer=None, email="Guest@Shop.es"), "orders")
    assert row["customer_id"] is None
    assert row["customer_key"] == "guest@shop.es"


def test_shopify_order_lines_and_refunds_tables():
    lines = shopify_rows(_shopify_order(), "order_lines")
    assert [(r["sku"], r["quantity"], r["unit_price"]) for r in lines] == [
        ("MUG-A", 2, 50.0),
        ("TEA", 1, 20.0),
    ]
    mug = lines[0]
    assert (mug["product_id"], mug["variant_id"], mug["variant"]) == (10, 100, "Blue")
    assert mug["discount"] == 10.0
    assert mug["refunded_quantity"] == 1 and mug["returns"] == 45.0
    assert mug["net_sales"] == 45.0  # 100 - 10 - 45
    assert sum(r["net_sales"] for r in lines) == shopify_rows(_shopify_order(), "orders")[0][
        "net_sales"
    ]
    (refund,) = shopify_rows(_shopify_order(), "refunds")
    assert refund == {
        "refund_id": 9,
        "order_id": 1001,
        "created_at": "2026-03-10T09:00:00+01:00",
        "customer_key": "ana@example.com",
        "refunded_amount": 54.45,
        "returns": 45.0,
        "shipping_refunded": 0.0,
        "note": "broken",
        "currency": "EUR",
    }


@respx.mock
def test_shopify_driver_reads_the_three_order_tables_from_one_endpoint():
    route = respx.get(f"{SHOP}/orders.json").mock(
        return_value=httpx.Response(
            200, json={"orders": [_shopify_order(), _shopify_order(id=1002, test=True)]}
        )
    )
    cfg = {"shop": "my-store", "since": "2025-01-01"}
    d = ShopifyDriver()
    orders = d.read_full(config={**cfg, "table": "orders"}, secret_value="shpat_x")
    lines = d.read_full(config={**cfg, "table": "order_lines"}, secret_value="shpat_x")
    refunds = d.read_full(config={**cfg, "table": "refunds"}, secret_value="shpat_x")
    assert list(orders["order_id"]) == [1001]  # the test order is not a sale
    assert len(lines) == 2 and len(refunds) == 1
    params = route.calls[0].request.url.params
    assert params["status"] == "any"
    assert params["created_at_min"] == "2025-01-01T00:00:00Z"  # placed since, not changed since
    assert "updated_at_min" not in params


# ----------------------------------------------------------- WooCommerce


def _woo_order(oid, **over):
    order = {
        "id": oid,
        "number": str(oid),
        "status": "completed",
        "currency": "EUR",
        "date_created_gmt": "2026-03-01T10:00:00",
        "customer_id": 0,
        "billing": {"email": f"Guest{oid}@Mail.com"},
        "discount_total": "5.00",
        "shipping_total": "4.00",
        "total_tax": "8.40",
        "total": "47.40",
        "prices_include_tax": False,
        "line_items": [
            {
                "id": 1,
                "product_id": 5,
                "variation_id": 0,
                "sku": "SOAP",
                "name": "Soap",
                "quantity": 4,
                "subtotal": "40.00",
                "total": "35.00",
            }
        ],
        "refunds": [],
    }
    order.update(over)
    return order


def test_woo_guests_keep_their_email_and_are_not_merged():
    a = woo_rows(_woo_order(1), "orders")[0]
    b = woo_rows(_woo_order(2), "orders")[0]
    assert a["customer_id"] is None and b["customer_id"] is None  # never the shared 0
    assert a["customer_key"] == "guest1@mail.com" != b["customer_key"]
    registered = woo_rows(_woo_order(3, customer_id=42, billing={}), "orders")[0]
    assert registered["customer_key"] == "42" and registered["customer_id"] == "42"


def test_woo_refunds_netted_and_statuses_flagged():
    row = woo_rows(_woo_order(1, refunds=[{"id": 7, "total": "-10.00", "reason": "x"}]), "orders")[
        0
    ]
    assert (row["gross_sales"], row["discounts"], row["returns"], row["net_sales"]) == (
        40.0,
        5.0,
        10.0,
        25.0,
    )
    assert row["refunded_amount"] == 10.0 and row["taxes"] == 8.4 and row["shipping"] == 4.0
    cancelled = woo_rows(_woo_order(2, status="cancelled"), "orders")[0]
    assert cancelled["cancelled"] is True and cancelled["counts_as_sale"] is False
    pending = woo_rows(_woo_order(3, status="pending"), "orders")[0]
    assert pending["cancelled"] is False and pending["counts_as_sale"] is False
    assert woo_rows(_woo_order(4, status="trash"), "orders") == []
    (line,) = woo_rows(_woo_order(5), "order_lines")
    assert (line["sku"], line["quantity"], line["unit_price"], line["discount"]) == (
        "SOAP",
        4,
        10.0,
        5.0,
    )
    (refund,) = woo_rows(_woo_order(6, refunds=[{"id": 8, "total": "-3.5"}]), "refunds")
    assert refund["refunded_amount"] == 3.5 and refund["order_id"] == 6


@respx.mock
def test_woo_driver_order_tables_and_since_means_created():
    route = respx.get(f"{WOO}/orders").mock(
        return_value=httpx.Response(200, json=[_woo_order(1), _woo_order(2)])
    )
    cfg = {"site_url": "https://shop.example.com", "since": "2026-01-01"}
    df = WooCommerceDriver().read_full(config={**cfg, "table": "order_lines"}, secret_value="a:b")
    assert list(df["order_id"]) == [1, 2]
    assert route.calls[0].request.url.params["after"] == "2026-01-01T00:00:00"


# ----------------------------------------------------------- Shopify credentials


def _scopes(*handles):
    return httpx.Response(200, json={"access_scopes": [{"handle": h} for h in handles]})


FULL = ("read_orders", "read_all_orders", "read_customers", "read_products")


@respx.mock
def test_client_credentials_token_is_fetched_cached_and_renewed(monkeypatch):
    now = [1_000_000.0]
    monkeypatch.setattr(shopify_auth, "_now", lambda: now[0])
    token = respx.post(TOKEN_URL).mock(
        side_effect=[
            httpx.Response(200, json={"access_token": t, "scope": "read_orders", "expires_in": 86399})
            for t in ("tok1", "tok2")
        ]
    )
    orders = respx.get(f"{SHOP}/orders.json").mock(
        return_value=httpx.Response(200, json={"orders": []})
    )
    cfg = {"shop": "my-store", "table": "orders"}
    d = ShopifyDriver()
    d.read_full(config=cfg, secret_value="client-id:client-secret")
    d.read_full(config=cfg, secret_value="client-id:client-secret")
    assert token.call_count == 1  # reused while valid
    form = parse_qs(token.calls[0].request.content.decode())
    assert form == {
        "grant_type": ["client_credentials"],
        "client_id": ["client-id"],
        "client_secret": ["client-secret"],
    }
    assert orders.calls[1].request.headers["x-shopify-access-token"] == "tok1"
    now[0] += 86399 - 100  # inside the renewal margin
    d.read_full(config=cfg, secret_value="client-id:client-secret")
    assert token.call_count == 2
    assert orders.calls[2].request.headers["x-shopify-access-token"] == "tok2"


@respx.mock
def test_legacy_admin_token_still_works_without_a_token_request():
    token = respx.post(TOKEN_URL).mock(return_value=httpx.Response(500))
    respx.get(f"{SHOP}/shop.json").mock(return_value=httpx.Response(200, json={"shop": {}}))
    ShopifyDriver().check_connection(config={"shop": "my-store"}, secret_value="shpat_legacy")
    assert not token.called


@respx.mock
def test_store_of_another_organisation_is_explained():
    respx.post(TOKEN_URL).mock(
        return_value=httpx.Response(
            400,
            json={
                "error": "shop_not_permitted",
                "error_description": "Client credentials cannot be performed on this shop.",
            },
        )
    )
    with pytest.raises(shopify_auth.ShopifyAuthError) as e:
        ShopifyDriver().check_connection(config={"shop": "my-store"}, secret_value="id:secret")
    assert ce.classify_connect_error(e.value).code == ce.SHOPIFY_SHOP_NOT_PERMITTED


def test_oauth_mode_waits_for_the_authorization_step():
    with pytest.raises(shopify_auth.ShopifyAuthError) as e:
        ShopifyDriver().check_connection(
            config={"shop": "my-store", "auth": "oauth"}, secret_value="id:secret"
        )
    assert ce.classify_connect_error(e.value).code == ce.SHOPIFY_NOT_AUTHORIZED


@respx.mock
def test_scope_notices():
    d = ShopifyDriver()
    cfg = {"shop": "my-store"}
    respx.get(SCOPES_URL).mock(return_value=_scopes(*FULL))
    assert d.connection_notices(config=cfg, secret_value="t") == []
    respx.get(SCOPES_URL).mock(
        return_value=_scopes("read_orders", "write_customers", "read_products")
    )
    assert d.connection_notices(config=cfg, secret_value="t") == [ce.SHOPIFY_ORDERS_LIMITED_60D]
    respx.get(SCOPES_URL).mock(return_value=_scopes("read_products"))
    assert d.connection_notices(config=cfg, secret_value="t") == [ce.SHOPIFY_MISSING_SCOPES]


# ----------------------------------------------------------- the routes


@respx.mock
def test_route_warns_when_only_60_days_are_visible(client: TestClient):  # noqa: F811
    h, ws, cid, _ = _setup(client, "shopify", {"shop": "my-store"}, "shpat_secret_value")
    respx.get(f"{SHOP}/shop.json").mock(return_value=httpx.Response(200, json={"shop": {}}))
    respx.get(SCOPES_URL).mock(return_value=_scopes("read_orders", "read_customers", "read_products"))
    r = client.post(f"/api/v1/workspaces/{ws}/connections/{cid}/test", headers=h).json()
    assert r["ok"] is True and r["error_code"] is None
    assert [w["code"] for w in r["warnings"]] == ["shopify_orders_limited_60d"]
    (row,) = client.get(f"/api/v1/workspaces/{ws}/connections", headers=h).json()
    assert row["last_test_status"] == "ok"
    assert row["last_test_error_code"] == "shopify_orders_limited_60d"


def _stored_secret(cid: str) -> dict:
    from pycaret_server.crypto import decrypt
    from pycaret_server.db import Connection, Secret
    from pycaret_server.db.session import get_session

    db = get_session()
    try:
        c = db.get(Connection, cid)
        return json.loads(decrypt(db.get(Secret, c.secret_id).value_encrypted))
    finally:
        db.close()


@respx.mock
def test_expired_oauth_token_is_refreshed_and_saved_back(client: TestClient, monkeypatch):  # noqa: F811
    monkeypatch.setattr(shopify_auth, "_now", lambda: 2_000_000.0)
    stored = shopify_auth.Credential(
        mode="oauth",
        client_id="agency-id",
        client_secret="agency-secret",
        access_token="old-access",
        refresh_token="r1",
        expires_at=2_000_000.0 - 10,  # expired
        refresh_expires_at=2_000_000.0 + 86400 * 60,
        shop="my-store.myshopify.com",
    ).to_secret()
    h, ws, cid, _ = _setup(client, "shopify", {"shop": "my-store", "auth": "oauth"}, stored)
    token = respx.post(TOKEN_URL).mock(
        return_value=httpx.Response(
            200,
            json={
                "access_token": "new-access",
                "expires_in": 3600,
                "refresh_token": "r2",
                "refresh_token_expires_in": 7776000,
                "scope": ",".join(FULL),
            },
        )
    )
    shop = respx.get(f"{SHOP}/shop.json").mock(return_value=httpx.Response(200, json={"shop": {}}))
    respx.get(SCOPES_URL).mock(return_value=_scopes(*FULL))
    r = client.post(f"/api/v1/workspaces/{ws}/connections/{cid}/test", headers=h).json()
    assert r["ok"] is True, r
    form = parse_qs(token.calls[0].request.content.decode())
    assert form["grant_type"] == ["refresh_token"] and form["refresh_token"] == ["r1"]
    assert shop.calls[0].request.headers["x-shopify-access-token"] == "new-access"
    saved = _stored_secret(cid)
    assert saved["refresh_token"] == "r2" and saved["access_token"] == "new-access"
    assert saved["expires_at"] == 2_000_000.0 + 3600
    assert token.call_count == 1  # the fresh token is reused for the scope check


def _signed(params: dict[str, str], secret: str) -> dict[str, str]:
    msg = "&".join(f"{k}={v}" for k, v in sorted(params.items()))
    return {**params, "hmac": hmac.new(secret.encode(), msg.encode(), hashlib.sha256).hexdigest()}


@respx.mock
def test_agency_authorization_code_flow(client: TestClient, monkeypatch):  # noqa: F811
    from pycaret_server.config import get_settings

    h, ws, cid, _ = _setup(
        client, "shopify", {"shop": "my-store", "auth": "oauth"}, "agency-id:agency-secret"
    )
    start = f"/api/v1/workspaces/{ws}/connections/{cid}/shopify/authorize"
    monkeypatch.setattr(get_settings(), "public_base_url", None)
    assert client.post(start, headers=h).json()["code"] == "shopify_oauth_not_configured"
    monkeypatch.setattr(get_settings(), "public_base_url", "https://app.example.com")

    r = client.post(start, headers=h)
    assert r.status_code == 200, r.text
    url = urlsplit(r.json()["authorize_url"])
    q = {k: v[0] for k, v in parse_qs(url.query).items()}
    assert url.netloc == "my-store.myshopify.com" and url.path == "/admin/oauth/authorize"
    assert q["client_id"] == "agency-id"
    assert "read_all_orders" in q["scope"].split(",")
    assert q["redirect_uri"] == "https://app.example.com/api/v1/connectors/shopify/callback"

    exchange = respx.post(TOKEN_URL).mock(
        return_value=httpx.Response(
            200,
            json={
                "access_token": "a1",
                "expires_in": 3600,
                "refresh_token": "r1",
                "refresh_token_expires_in": 7776000,
                "scope": ",".join(FULL),
            },
        )
    )
    back = {"code": "c0de", "shop": "my-store.myshopify.com", "state": q["state"], "timestamp": "1"}
    bad = client.get(
        "/api/v1/connectors/shopify/callback",
        params={**back, "hmac": "0" * 64},
        follow_redirects=False,
    )
    assert bad.status_code == 302
    assert "shopify_error=shopify_oauth_state" in bad.headers["location"]
    assert not exchange.called

    ok = client.get(
        "/api/v1/connectors/shopify/callback",
        params=_signed(back, "agency-secret"),
        follow_redirects=False,
    )
    assert ok.status_code == 302
    assert ok.headers["location"] == (
        f"https://app.example.com/workspaces/{ws}/settings/connections?shopify=connected"
    )
    form = parse_qs(exchange.calls[0].request.content.decode())
    assert form["code"] == ["c0de"] and form["expiring"] == ["1"]
    saved = _stored_secret(cid)
    assert saved["mode"] == "oauth" and saved["refresh_token"] == "r1"
    assert saved["client_secret"] == "agency-secret"

    plain = client.post(
        f"/api/v1/workspaces/{ws}/connections",
        headers=h,
        json={"name": "own", "kind": "shopify", "config": {"shop": "my-store"}},
    ).json()
    r = client.post(
        f"/api/v1/workspaces/{ws}/connections/{plain['id']}/shopify/authorize", headers=h
    )
    assert r.json()["code"] == "shopify_oauth_wrong_mode"


@respx.mock
def test_scheduled_refresh_rechecks_scopes_and_the_source_shows_it(client: TestClient):  # noqa: F811
    from pycaret_server import data_refresh
    from pycaret_server.db.session import get_session

    h, ws, cid, _ = _setup(client, "shopify", {"shop": "my-store"}, "shpat_secret_value")
    respx.get(f"{SHOP}/orders.json").mock(
        return_value=httpx.Response(200, json={"orders": [_shopify_order()]})
    )
    scopes = respx.get(SCOPES_URL).mock(return_value=_scopes(*FULL))
    r = client.post(
        f"/api/v1/workspaces/{ws}/data-sources/from-connection",
        headers=h,
        json={"connection_id": cid, "table": "orders", "snapshot": True},
    )
    assert r.status_code == 201, r.text
    ds_id = r.json()["id"]
    assert client.get(f"/api/v1/data-sources/{ds_id}", headers=h).json()["warnings"] == []

    # The app loses read_all_orders; nobody presses Test, the weekly refresh runs.
    scopes.mock(return_value=_scopes("read_orders", "read_customers", "read_products"))
    db = get_session()
    try:
        data_refresh.refresh_data_source(db, ds_id, trigger="schedule")
    finally:
        db.close()
    got = client.get(f"/api/v1/data-sources/{ds_id}", headers=h).json()
    assert [w["code"] for w in got["warnings"]] == ["shopify_orders_limited_60d"]
    (listed,) = client.get(f"/api/v1/workspaces/{ws}/data-sources", headers=h).json()
    assert listed["warnings"] == got["warnings"]

    # Permission added back: the next refresh clears the warning.
    scopes.mock(return_value=_scopes(*FULL))
    db = get_session()
    try:
        data_refresh.refresh_data_source(db, ds_id, trigger="schedule")
    finally:
        db.close()
    assert client.get(f"/api/v1/data-sources/{ds_id}", headers=h).json()["warnings"] == []


def test_setup_endpoint_derives_the_redirect_url_from_the_public_address(
    client: TestClient,  # noqa: F811
    monkeypatch,
):
    from pycaret_server.config import get_settings

    h, *_ = _setup(client, "shopify", {"shop": "my-store"}, "shpat_x")
    monkeypatch.setattr(get_settings(), "public_base_url", None)
    assert client.get("/api/v1/connectors/shopify/setup", headers=h).json()["redirect_uri"] is None
    monkeypatch.setattr(get_settings(), "public_base_url", "https://self-hosted.example.org/")
    body = client.get("/api/v1/connectors/shopify/setup", headers=h).json()
    assert body["redirect_uri"] == (
        "https://self-hosted.example.org/api/v1/connectors/shopify/callback"
    )
    assert "read_all_orders" in body["scopes"]
    assert client.get("/api/v1/connectors/shopify/setup").status_code == 401
