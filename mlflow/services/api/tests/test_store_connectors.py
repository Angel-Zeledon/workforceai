"""Shopify / WooCommerce / HubSpot connectors: drivers and the routes that use them.

Every external API is mocked with ``respx`` (no network, no real keys).
"""

from __future__ import annotations

import base64
from collections.abc import Generator

import httpx
import pytest
import respx
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from pycaret_server.datasources import connect_errors as ce
from pycaret_server.datasources import get_driver, list_kinds, store_common
from pycaret_server.datasources.shopify_driver import ShopifyDriver, shop_host
from pycaret_server.datasources.sql_guard import InvalidNameError
from pycaret_server.datasources.store_common import StoreApiError
from pycaret_server.datasources.woocommerce_driver import WooCommerceDriver, site_base
from pycaret_server.security.egress import EgressBlockedError

SHOP = "https://my-store.myshopify.com/admin/api/2026-10"


@pytest.fixture(autouse=True)
def _no_waiting(monkeypatch):
    waits: list[float] = []
    monkeypatch.setattr(store_common, "_sleep", waits.append)
    return waits


def test_kinds_registered():
    assert {"shopify", "woocommerce", "hubspot"} <= set(list_kinds())


# ------------------------------------------------------------------ Shopify


def test_shop_host_is_always_myshopify():
    assert shop_host("My-Store") == "my-store.myshopify.com"
    assert shop_host("https://my-store.myshopify.com/admin") == "my-store.myshopify.com"
    for bad in ("evil.com", "a.b.c", "x/../y", "", "169.254.169.254", "-bad"):
        with pytest.raises(InvalidNameError):
            shop_host(bad)


CFG = {"shop": "my-store", "table": "orders"}


@respx.mock
def test_shopify_follows_link_header_and_flattens():
    # The cursor URL carries only page_info, so the first-page route (limit=250) cannot match it.
    page2 = f"{SHOP}/customers.json?page_info=abc"
    first = respx.get(f"{SHOP}/customers.json", params={"limit": "250"}).mock(
        return_value=httpx.Response(
            200,
            json={"customers": [{"id": 1, "addresses": [{}, {}], "default_address": {"id": 7}}]},
            headers={"Link": f'<{page2}>; rel="next"'},
        )
    )
    second = respx.get(page2).mock(
        return_value=httpx.Response(200, json={"customers": [{"id": 2, "addresses": []}]})
    )
    df = ShopifyDriver().read_full(
        config={**CFG, "table": "customers"}, secret_value="shpat_x"
    )
    assert list(df["id"]) == [1, 2]
    assert list(df["addresses_count"]) == [2, 0]
    assert "addresses" not in df.columns
    assert df["default_address_id"].iloc[0] == 7
    assert first.calls[0].request.headers["x-shopify-access-token"] == "shpat_x"
    assert second.called


@respx.mock
def test_shopify_preview_reads_one_page_only():
    respx.get(f"{SHOP}/products.json").mock(
        return_value=httpx.Response(
            200,
            json={"products": [{"id": i} for i in range(5)]},
            headers={"Link": f'<{SHOP}/products.json?page_info=z>; rel="next"'},
        )
    )
    d = ShopifyDriver().introspect(
        config={**CFG, "table": "products"}, secret_value="t", sample_rows=3
    )
    assert d.row_count is None
    assert len(d.sample_rows) == 3
    assert [c["name"] for c in d.columns] == ["id"]


@respx.mock
def test_shopify_since_and_version_validated():
    route = respx.get(f"{SHOP}/customers.json").mock(
        return_value=httpx.Response(200, json={"customers": []})
    )
    ShopifyDriver().read_full(
        config={"shop": "my-store", "table": "customers", "since": "2026-01-31"}, secret_value="t"
    )
    assert route.calls[0].request.url.params["updated_at_min"] == "2026-01-31T00:00:00Z"
    with pytest.raises(InvalidNameError):
        ShopifyDriver().read_full(
            config={"shop": "my-store", "table": "orders", "api_version": "../x"}, secret_value="t"
        )
    with pytest.raises(InvalidNameError):
        ShopifyDriver().read_full(config={**CFG, "table": "shop"}, secret_value="t")
    with pytest.raises(InvalidNameError):
        ShopifyDriver().read_full(config=CFG, secret_value=None)


@respx.mock
def test_429_waits_retry_after_then_succeeds(_no_waiting):
    respx.get(f"{SHOP}/orders.json").mock(
        side_effect=[
            httpx.Response(429, headers={"Retry-After": "3"}),
            httpx.Response(200, json={"orders": [{"id": 1}]}),
        ]
    )
    df = ShopifyDriver().read_full(config=CFG, secret_value="t")
    assert len(df) == 1
    assert 3.0 in _no_waiting


@respx.mock
def test_429_forever_gives_a_clear_error():
    respx.get(f"{SHOP}/orders.json").mock(return_value=httpx.Response(429))
    with pytest.raises(StoreApiError, match="limiting requests"):
        ShopifyDriver().read_full(config=CFG, secret_value="t")


@respx.mock
def test_redirect_is_refused_and_never_followed():
    other = respx.get("https://evil.example/steal").mock(return_value=httpx.Response(200, json={}))
    respx.get(f"{SHOP}/orders.json").mock(
        return_value=httpx.Response(302, headers={"Location": "https://evil.example/steal"})
    )
    with pytest.raises(StoreApiError, match="redirected"):
        ShopifyDriver().read_full(config=CFG, secret_value="t")
    assert not other.called


@respx.mock
def test_next_link_on_another_origin_is_refused():
    respx.get(f"{SHOP}/orders.json").mock(
        return_value=httpx.Response(
            200,
            json={"orders": [{"id": 1}]},
            headers={"Link": '<https://evil.example/x?page_info=1>; rel="next"'},
        )
    )
    with pytest.raises(StoreApiError, match="different address"):
        ShopifyDriver().read_full(config=CFG, secret_value="t")


@respx.mock
def test_page_cap_raises_instead_of_truncating(monkeypatch):
    from pycaret_server.config import get_settings

    monkeypatch.setattr(get_settings(), "store_connector_max_pages", 2)
    respx.get(url__regex=r".*/orders\.json.*").mock(
        side_effect=lambda req: httpx.Response(
            200,
            json={"orders": [{"id": 1}]},
            headers={"Link": f'<{SHOP}/orders.json?page_info={req.url.params.get("page_info", "0")}1>; rel="next"'},
        )
    )
    with pytest.raises(StoreApiError, match="more than 2 pages"):
        ShopifyDriver().read_full(config=CFG, secret_value="t")


@respx.mock
def test_row_cap_raises(monkeypatch):
    from pycaret_server.config import get_settings

    monkeypatch.setattr(get_settings(), "upload_max_rows", 3)
    respx.get(f"{SHOP}/orders.json").mock(
        return_value=httpx.Response(200, json={"orders": [{"id": i} for i in range(4)]})
    )
    with pytest.raises(StoreApiError, match="more than 3 rows"):
        ShopifyDriver().read_full(config=CFG, secret_value="t")


@respx.mock
def test_auth_errors_are_classified():
    route = respx.get(f"{SHOP}/shop.json")
    route.mock(return_value=httpx.Response(401))
    d = ShopifyDriver()
    with pytest.raises(StoreApiError) as e:
        d.check_connection(config=CFG, secret_value="bad")
    assert ce.classify_connect_error(e.value, ["my-store"]).code == ce.AUTH_FAILED
    route.mock(return_value=httpx.Response(403))
    with pytest.raises(StoreApiError) as e:
        d.check_connection(config=CFG, secret_value="bad")
    assert ce.classify_connect_error(e.value).code == ce.PERMISSION_DENIED
    route.mock(return_value=httpx.Response(200, json={"shop": {}}))
    d.check_connection(config=CFG, secret_value="ok")
    assert d.test_connection(config=CFG, secret_value="ok") == (True, None)


@respx.mock
def test_shopify_push_replaces_the_tag_with_the_same_prefix():
    get = respx.get(f"{SHOP}/customers/5.json").mock(
        return_value=httpx.Response(
            200, json={"customer": {"id": 5, "tags": "vip, ltv:old, news"}}
        )
    )
    put = respx.put(f"{SHOP}/customers/5.json").mock(return_value=httpx.Response(200, json={}))
    res = ShopifyDriver().push(
        config={"shop": "my-store"},
        secret_value="t",
        table="customers",
        field_name="ltv",
        records=[{"id": "5", "value": "high"}, {"id": "x1", "value": "low"}],
    )
    assert (res.total, res.updated, res.failed) == (2, 1, 1)
    assert res.errors[0]["id"] == "x1"
    assert get.called
    import json

    assert json.loads(put.calls[0].request.content)["customer"]["tags"] == "vip, news, ltv:high"


# -------------------------------------------------------------- WooCommerce

WOO = "https://shop.example.com/wp-json/wc/v3"
WCFG = {"site_url": "https://shop.example.com/", "table": "orders"}


def test_site_base_rules():
    assert site_base("shop.example.com/") == "https://shop.example.com"
    assert site_base("https://Shop.example.com/blog/") == "https://shop.example.com/blog"
    for bad in ("http://shop.example.com", "https://u:p@shop.example.com", "https://a.com/?x=1", ""):
        with pytest.raises(InvalidNameError):
            site_base(bad)


@respx.mock
def test_woocommerce_pages_by_total_pages_header_and_basic_auth():
    route = respx.get(f"{WOO}/orders").mock(
        side_effect=[
            httpx.Response(200, json=[{"id": 1}], headers={"X-WP-TotalPages": "2"}),
            httpx.Response(200, json=[{"id": 2}], headers={"X-WP-TotalPages": "2"}),
        ]
    )
    df = WooCommerceDriver().read_full(config=WCFG, secret_value="ck_1:cs_2")
    assert list(df["order_id"]) == [1, 2]
    pages = [c.request.url.params["page"] for c in route.calls]
    assert pages == ["1", "2"]
    want = "Basic " + base64.b64encode(b"ck_1:cs_2").decode()
    assert route.calls[0].request.headers["authorization"] == want


def test_woocommerce_bad_secret_and_private_address():
    with pytest.raises(InvalidNameError, match="consumer key"):
        WooCommerceDriver().read_full(config=WCFG, secret_value="only-one-part")
    with pytest.raises(EgressBlockedError):
        WooCommerceDriver().read_full(
            config={"site_url": "https://127.0.0.1", "table": "orders"}, secret_value="a:b"
        )
    with pytest.raises(EgressBlockedError):
        WooCommerceDriver().read_full(
            config={"site_url": "https://169.254.169.254", "table": "orders"}, secret_value="a:b"
        )


@respx.mock
def test_woocommerce_not_woocommerce_gives_a_clear_error():
    respx.get(f"{WOO}/orders").mock(return_value=httpx.Response(200, json={"message": "hi"}))
    with pytest.raises(StoreApiError, match="unexpected shape"):
        WooCommerceDriver().read_full(config=WCFG, secret_value="a:b")


@respx.mock
def test_woocommerce_push_sets_meta():
    put = respx.put(f"{WOO}/customers/9").mock(return_value=httpx.Response(200, json={}))
    res = WooCommerceDriver().push(
        config=WCFG,
        secret_value="a:b",
        table="customers",
        field_name="churn_score",
        records=[{"id": "9", "value": "0.8"}],
    )
    assert res.updated == 1
    import json

    assert json.loads(put.calls[0].request.content) == {
        "meta_data": [{"key": "churn_score", "value": "0.8"}]
    }


# ------------------------------------------------------------------ HubSpot

HS = "https://api.hubapi.com/crm/v3/objects"


@respx.mock
def test_hubspot_follows_after_cursor_and_flattens_properties():
    route = respx.get(f"{HS}/contacts").mock(
        side_effect=[
            httpx.Response(
                200,
                json={
                    "results": [{"id": "1", "properties": {"email": "a@x.com"}, "createdAt": "t"}],
                    "paging": {"next": {"after": "100"}},
                },
            ),
            httpx.Response(
                200, json={"results": [{"id": "2", "properties": {"email": "b@x.com"}}]}
            ),
        ]
    )
    df = get_driver("hubspot").read_full(config={"table": "contacts"}, secret_value="pat-1")
    assert list(df["email"]) == ["a@x.com", "b@x.com"]
    assert route.calls[1].request.url.params["after"] == "100"
    assert "email" in route.calls[0].request.url.params["properties"]
    assert route.calls[0].request.headers["authorization"] == "Bearer pat-1"


@respx.mock
def test_hubspot_custom_properties_validated():
    route = respx.get(f"{HS}/deals").mock(return_value=httpx.Response(200, json={"results": []}))
    get_driver("hubspot").read_full(
        config={"table": "deals", "properties": "dealname, amount"}, secret_value="t"
    )
    assert route.calls[0].request.url.params["properties"] == "dealname,amount"
    with pytest.raises(InvalidNameError):
        get_driver("hubspot").read_full(
            config={"table": "deals", "properties": ["a b"]}, secret_value="t"
        )


@respx.mock
def test_hubspot_push_batches_and_reports_item_errors():
    import json

    route = respx.post(f"{HS}/contacts/batch/update").mock(
        return_value=httpx.Response(
            207,
            json={
                "results": [{}],
                "errors": [{"message": "no such contact", "context": {"ids": ["b@x.com"]}}],
            },
        )
    )
    res = get_driver("hubspot").push(
        config={},
        secret_value="t",
        table="contacts",
        field_name="ltv_score",
        records=[{"id": "a@x.com", "value": "1"}, {"id": "b@x.com", "value": "2"}],
        id_property="email",
    )
    assert (res.updated, res.failed) == (1, 1)
    assert res.errors == [{"id": "b@x.com", "error": "no such contact"}]
    sent = json.loads(route.calls[0].request.content)["inputs"][0]
    assert sent == {"id": "a@x.com", "idProperty": "email", "properties": {"ltv_score": "1"}}


@respx.mock
def test_hubspot_push_stops_on_rejected_key():
    respx.post(f"{HS}/contacts/batch/update").mock(return_value=httpx.Response(403))
    with pytest.raises(StoreApiError):
        get_driver("hubspot").push(
            config={},
            secret_value="t",
            table="contacts",
            field_name="x",
            records=[{"id": "1", "value": "1"}],
        )


# --------------------------------------------------------------- the routes


@pytest.fixture
def client(tmp_path, monkeypatch) -> Generator[TestClient]:
    db_file = tmp_path / "test.db"
    monkeypatch.setenv("PYCARET_DATABASE_URL", f"sqlite:///{db_file}")
    monkeypatch.setenv("PYCARET_JWT_SECRET", "test-secret-only")
    monkeypatch.setenv("PYCARET_ARTIFACT_DIR", str(tmp_path / "artifacts"))
    from pycaret_server.config import get_settings

    get_settings.cache_clear()
    from pycaret_server.db import session as sess_mod

    sess_mod.engine = create_engine(
        f"sqlite:///{db_file}", connect_args={"check_same_thread": False}, future=True
    )
    sess_mod.session_factory = sessionmaker(
        bind=sess_mod.engine, autocommit=False, autoflush=False, expire_on_commit=False
    )
    from pycaret_server.app import create_app
    from pycaret_server.db import Base

    Base.metadata.create_all(sess_mod.engine)
    with TestClient(create_app()) as c:
        yield c
    get_settings.cache_clear()


def _setup(client: TestClient, kind: str, config: dict, secret: str):
    r = client.post(
        "/api/v1/setup/bootstrap",
        json={
            "email": "admin@example.com",
            "password": "supersecret",
            "display_name": "Admin",
            "workspace_name": "Default",
        },
    )
    h = {"Authorization": f"Bearer {r.json()['access_token']}"}
    ws = client.get("/api/v1/workspaces", headers=h).json()[0]["id"]
    sid = client.post(
        f"/api/v1/workspaces/{ws}/secrets",
        headers=h,
        json={"name": "k", "kind": "opaque", "value": secret},
    ).json()["id"]
    conn = client.post(
        f"/api/v1/workspaces/{ws}/connections",
        headers=h,
        json={"name": "shop", "kind": kind, "config": config, "secret_id": sid},
    )
    assert conn.status_code == 201, conn.text
    return h, ws, conn.json()["id"], conn.json()


@respx.mock
def test_shopify_connection_flow_through_the_routes(client: TestClient):
    h, ws, cid, created = _setup(client, "shopify", {"shop": "my-store"}, "shpat_secret_value")
    assert "shpat_secret_value" not in str(created)
    base = f"/api/v1/workspaces/{ws}/connections/{cid}"

    respx.get(f"{SHOP}/shop.json").mock(return_value=httpx.Response(200, json={"shop": {}}))
    respx.get("https://my-store.myshopify.com/admin/oauth/access_scopes.json").mock(
        return_value=httpx.Response(
            200,
            json={
                "access_scopes": [
                    {"handle": h}
                    for h in ("read_orders", "read_all_orders", "read_customers", "read_products")
                ]
            },
        )
    )
    assert client.post(f"{base}/test", headers=h).json() == {
        "ok": True,
        "error": None,
        "error_code": None,
        "warnings": [],
    }

    assert client.get(f"{base}/tables", headers=h).json()["tables"] == [
        "orders",
        "order_lines",
        "refunds",
        "customers",
        "products",
    ]

    respx.get(f"{SHOP}/products.json").mock(
        return_value=httpx.Response(200, json={"products": [{"id": 1, "title": "Mug"}]})
    )
    r = client.post(f"{base}/preview", headers=h, json={"table": "products"})
    assert r.status_code == 200, r.text
    assert r.json()["sample_rows"] == [{"id": 1, "title": "Mug"}]

    respx.get(f"{SHOP}/shop.json").mock(return_value=httpx.Response(401))
    bad = client.post(f"{base}/test", headers=h).json()
    assert bad["ok"] is False and bad["error_code"] == "auth_failed"


@respx.mock
def test_push_route_dry_run_real_run_and_refusals(client: TestClient):
    h, ws, cid, _ = _setup(client, "hubspot", {}, "pat-secret")
    url = f"/api/v1/workspaces/{ws}/connections/{cid}/push"
    body = {
        "target": "contacts",
        "field": "mymlflow_ltv_score",
        "records": [{"id": "1", "value": "0.9"}, {"id": "2", "value": ""}],
    }
    route = respx.post(f"{HS}/contacts/batch/update").mock(
        return_value=httpx.Response(200, json={"results": [{}]})
    )
    dry = client.post(url, headers=h, json=body).json()
    assert dry["dry_run"] is True and dry["valid"] == 1 and dry["failed"] == 1
    assert not route.called

    real = client.post(url, headers=h, json={**body, "dry_run": False})
    assert real.status_code == 200, real.text
    assert real.json()["updated"] == 1 and real.json()["failed"] == 1
    assert route.called

    codes = {
        "connector_push_unsupported": {**body, "target": "deals"},
        "connector_push_no_records": {**body, "records": []},
        "connector_push_invalid_field": {**body, "field": "bad name!"},
        "connector_push_field_not_allowed": {**body, "field": "email"},
    }
    for code, payload in codes.items():
        r = client.post(url, headers=h, json=payload)
        assert r.json()["code"] == code, (code, r.text)
    many = {**body, "records": [{"id": str(i), "value": "1"} for i in range(201)]}
    assert client.post(url, headers=h, json=many).json()["code"] == "connector_push_too_many_records"
