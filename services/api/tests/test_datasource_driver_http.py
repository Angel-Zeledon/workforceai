"""Generic HTTP API driver tests.

The transport is mocked with ``respx`` (the driver uses ``httpx``), so the
real request path (URL, params, headers, status handling) is exercised
without any network. Covers: happy path with/without ``records_path``,
header/auth construction, the JSONPath-lite error paths, and every
pagination mode with its safety cap.
"""

from __future__ import annotations

import httpx
import pytest
import respx

from pycaret_server.datasources.base import DatasourceDriverError
from pycaret_server.datasources.http_driver import (
    HttpApiDriver,
    _build_headers,
    _extract_records,
)


def test_build_headers_no_secret():
    assert _build_headers({}, None) == {}


def test_build_headers_raw_secret_no_scheme():
    headers = _build_headers({"auth_header": "X-Api-Key"}, "tok123")
    assert headers == {"X-Api-Key": "tok123"}


def test_build_headers_bearer_scheme():
    headers = _build_headers({"auth_scheme": "Bearer"}, "tok123")
    assert headers == {"Authorization": "Bearer tok123"}


def test_build_headers_merges_static_headers():
    headers = _build_headers(
        {"headers": {"Accept": "application/json"}, "auth_scheme": "Bearer"}, "tok"
    )
    assert headers == {"Accept": "application/json", "Authorization": "Bearer tok"}


def test_extract_records_no_path_requires_list():
    assert _extract_records([1, 2], None) == [1, 2]
    with pytest.raises(DatasourceDriverError):
        _extract_records({"a": 1}, None)


def test_extract_records_dot_path():
    data = {"data": {"items": [{"id": 1}, {"id": 2}]}}
    assert _extract_records(data, "data.items") == [{"id": 1}, {"id": 2}]


def test_extract_records_missing_segment_raises():
    with pytest.raises(DatasourceDriverError, match="items"):
        _extract_records({"data": {}}, "data.items")


def test_extract_records_non_dict_segment_raises():
    with pytest.raises(DatasourceDriverError):
        _extract_records({"data": [1, 2]}, "data.items")


def test_extract_records_non_list_result_raises():
    with pytest.raises(DatasourceDriverError):
        _extract_records({"data": {"items": {"not": "a list"}}}, "data.items")


@respx.mock
def test_read_full_happy_path():
    payload = {"data": {"items": [{"id": 1, "name": "a"}, {"id": 2, "name": "b"}]}}
    route = respx.get("https://api.example.com/orders").mock(
        return_value=httpx.Response(200, json=payload)
    )
    config = {
        "url": "https://api.example.com/orders",
        "records_path": "data.items",
        "auth_scheme": "Bearer",
        "params": {"limit": 2},
    }
    df = HttpApiDriver().read_full(config=config, secret_value="tok")

    req = route.calls.last.request
    assert req.headers["Authorization"] == "Bearer tok"
    assert req.url.params["limit"] == "2"
    assert list(df.columns) == ["id", "name"]
    assert len(df) == 2


@respx.mock
def test_read_full_no_records_path_body_is_list():
    respx.get("https://x/y").mock(return_value=httpx.Response(200, json=[{"id": 1}, {"id": 2}]))
    df = HttpApiDriver().read_full(config={"url": "https://x/y"}, secret_value=None)
    assert len(df) == 2


@respx.mock
def test_introspect_shapes_schema_description():
    payload = {"items": [{"id": 1, "name": "a"}, {"id": 2, "name": None}]}
    respx.get("https://x/y").mock(return_value=httpx.Response(200, json=payload))
    schema = HttpApiDriver().introspect(
        config={"url": "https://x/y", "records_path": "items"},
        secret_value=None,
        sample_rows=1,
    )
    assert schema.row_count == 2
    assert len(schema.sample_rows) == 1
    assert {c["name"] for c in schema.columns} == {"id", "name"}


@respx.mock
def test_test_connection_ok_and_error():
    driver = HttpApiDriver()
    respx.get("https://x/ok").mock(return_value=httpx.Response(200, json={"ok": True}))
    respx.get("https://x/denied").mock(return_value=httpx.Response(401))
    ok, err = driver.test_connection(config={"url": "https://x/ok"}, secret_value=None)
    assert ok
    assert err is None
    ok, err = driver.test_connection(config={"url": "https://x/denied"}, secret_value=None)
    assert not ok
    assert "401" in err


@respx.mock
def test_server_error_surfaces_from_read_full():
    respx.get("https://x/y").mock(return_value=httpx.Response(500))
    with pytest.raises(httpx.HTTPStatusError):
        HttpApiDriver().read_full(config={"url": "https://x/y"}, secret_value=None)


def test_list_tables_returns_single_item():
    driver = HttpApiDriver()
    assert driver.list_tables(
        config={"url": "https://api.example.com/orders"}, secret_value=None
    ) == ["https://api.example.com/orders"]
    assert driver.list_tables(
        config={"name": "orders_feed", "url": "https://x"}, secret_value=None
    ) == ["orders_feed"]


def test_fetch_missing_url_raises():
    driver = HttpApiDriver()
    ok, err = driver.test_connection(config={}, secret_value=None)
    assert not ok
    assert "url" in err


# ------------------------------------------------------------ pagination


@respx.mock
def test_no_pagination_config_reads_only_the_first_page():
    route = respx.get("https://x/items").mock(
        return_value=httpx.Response(200, json={"items": [{"id": 1}], "next": "/items?p=2"})
    )
    df = HttpApiDriver().read_full(
        config={"url": "https://x/items", "records_path": "items"}, secret_value=None
    )
    assert len(df) == 1
    assert route.call_count == 1


@respx.mock
def test_next_url_in_body_follows_relative_and_absolute_urls():
    respx.get("https://x/items", params={"p": "1"}).mock(
        return_value=httpx.Response(200, json={"items": [{"id": 1}], "next": "/items?p=2"})
    )
    respx.get("https://x/items", params={"p": "2"}).mock(
        return_value=httpx.Response(200, json={"items": [{"id": 2}], "next": "https://x/items?p=3"})
    )
    respx.get("https://x/items", params={"p": "3"}).mock(
        return_value=httpx.Response(200, json={"items": [{"id": 3}], "next": None})
    )
    df = HttpApiDriver().read_full(
        config={
            "url": "https://x/items",
            "params": {"p": 1},
            "records_path": "items",
            "pagination": {"mode": "next_url", "next_path": "next"},
        },
        secret_value="tok",
    )
    assert df["id"].tolist() == [1, 2, 3]


@respx.mock
def test_next_page_token_is_sent_back_as_query_param_with_other_params_kept():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.params["limit"] == "2"
        token = request.url.params.get("page_token")
        if token is None:
            return httpx.Response(200, json={"rows": [{"id": 1}, {"id": 2}], "meta": {"t": "A"}})
        assert token == "A"
        return httpx.Response(200, json={"rows": [{"id": 3}], "meta": {"t": ""}})

    respx.get("https://x/rows").mock(side_effect=handler)
    df = HttpApiDriver().read_full(
        config={
            "url": "https://x/rows",
            "params": {"limit": 2},
            "records_path": "rows",
            "pagination": {"mode": "next_page_token", "token_path": "meta.t"},
        },
        secret_value=None,
    )
    assert df["id"].tolist() == [1, 2, 3]


@respx.mock
def test_cursor_mode_uses_custom_param_name():
    def handler(request: httpx.Request) -> httpx.Response:
        after = request.url.params.get("after")
        if after is None:
            return httpx.Response(200, json={"data": [{"id": 1}], "cursor": 10})
        assert after == "10"
        return httpx.Response(200, json={"data": [{"id": 2}], "cursor": None})

    respx.get("https://x/feed").mock(side_effect=handler)
    df = HttpApiDriver().read_full(
        config={
            "url": "https://x/feed",
            "records_path": "data",
            "pagination": {"mode": "cursor", "cursor_path": "cursor", "cursor_param": "after"},
        },
        secret_value=None,
    )
    assert df["id"].tolist() == [1, 2]


@respx.mock
def test_link_header_rel_next_is_followed():
    link = '<https://x/list?page=2>; rel="next", <https://x/list?page=9>; rel="last"'
    respx.get("https://x/list", params={"page": "1"}).mock(
        return_value=httpx.Response(200, json=[{"id": 1}], headers={"Link": link})
    )
    respx.get("https://x/list", params={"page": "2"}).mock(
        return_value=httpx.Response(200, json=[{"id": 2}])
    )
    df = HttpApiDriver().read_full(
        config={
            "url": "https://x/list",
            "params": {"page": 1},
            "pagination": {"mode": "link_header"},
        },
        secret_value=None,
    )
    assert df["id"].tolist() == [1, 2]


@respx.mock
def test_max_pages_cap_raises_instead_of_truncating():
    def handler(request: httpx.Request) -> httpx.Response:
        n = int(request.url.params.get("n", "0"))
        return httpx.Response(200, json={"items": [{"id": n}], "next": f"/p?n={n + 1}"})

    route = respx.get("https://x/p").mock(side_effect=handler)
    with pytest.raises(DatasourceDriverError, match="max_pages=3"):
        HttpApiDriver().read_full(
            config={
                "url": "https://x/p",
                "records_path": "items",
                "pagination": {"mode": "next_url", "next_path": "next", "max_pages": 3},
            },
            secret_value=None,
        )
    assert route.call_count == 3


@respx.mock
def test_walk_that_ends_exactly_at_the_cap_is_not_an_error():
    respx.get("https://x/p", params={"n": "0"}).mock(
        return_value=httpx.Response(200, json={"items": [{"id": 0}], "next": "/p?n=1"})
    )
    respx.get("https://x/p", params={"n": "1"}).mock(
        return_value=httpx.Response(200, json={"items": [{"id": 1}], "next": None})
    )
    df = HttpApiDriver().read_full(
        config={
            "url": "https://x/p",
            "params": {"n": 0},
            "records_path": "items",
            "pagination": {"mode": "next_url", "next_path": "next", "max_pages": 2},
        },
        secret_value=None,
    )
    assert len(df) == 2


@respx.mock
def test_server_that_repeats_a_page_is_detected_as_a_loop():
    respx.get("https://x/p").mock(
        return_value=httpx.Response(200, json={"items": [{"id": 1}], "next": "https://x/p"})
    )
    with pytest.raises(DatasourceDriverError, match="loop"):
        HttpApiDriver().read_full(
            config={
                "url": "https://x/p",
                "records_path": "items",
                "pagination": {"mode": "next_url", "next_path": "next"},
            },
            secret_value=None,
        )


@respx.mock
def test_cross_host_next_url_is_refused_so_credentials_do_not_leak():
    respx.get("https://x/p").mock(
        return_value=httpx.Response(
            200, json={"items": [{"id": 1}], "next": "https://evil.example/p"}
        )
    )
    with pytest.raises(DatasourceDriverError, match="different origin"):
        HttpApiDriver().read_full(
            config={
                "url": "https://x/p",
                "records_path": "items",
                "pagination": {"mode": "next_url", "next_path": "next"},
            },
            secret_value="secret",
        )


def test_unknown_pagination_mode_is_rejected():
    with pytest.raises(DatasourceDriverError, match="unknown pagination mode"):
        HttpApiDriver().read_full(
            config={"url": "https://x/p", "pagination": {"mode": "magic"}}, secret_value=None
        )


@respx.mock
def test_introspect_row_count_covers_all_pages():
    respx.get("https://x/p", params={"n": "0"}).mock(
        return_value=httpx.Response(200, json={"items": [{"id": 0}, {"id": 1}], "next": "/p?n=1"})
    )
    respx.get("https://x/p", params={"n": "1"}).mock(
        return_value=httpx.Response(200, json={"items": [{"id": 2}], "next": None})
    )
    schema = HttpApiDriver().introspect(
        config={
            "url": "https://x/p",
            "params": {"n": 0},
            "records_path": "items",
            "pagination": {"mode": "next_url", "next_path": "next"},
        },
        secret_value=None,
    )
    assert schema.row_count == 3


# ------------------------------------------------------------ credential guard


def _cfg(**extra):
    return {"url": "https://x/p", "headers": {"X-Api-Key": "k"}, **extra}


@respx.mock
def test_scheme_downgrade_on_same_host_is_refused():
    respx.get("https://x/p").mock(
        return_value=httpx.Response(
            200, json=[{"id": 1}], headers={"Link": '<http://x/p?n=2>; rel="next"'}
        )
    )
    insecure = respx.get("http://x/p").mock(return_value=httpx.Response(200, json=[]))
    with pytest.raises(DatasourceDriverError, match="different origin"):
        HttpApiDriver().read_full(
            config=_cfg(pagination={"mode": "link_header"}), secret_value=None
        )
    assert insecure.call_count == 0


@respx.mock
def test_cross_host_redirect_is_refused_and_headers_never_sent():
    respx.get("https://x/p").mock(
        return_value=httpx.Response(302, headers={"Location": "https://evil.example/steal"})
    )
    evil = respx.get("https://evil.example/steal").mock(return_value=httpx.Response(200, json=[]))
    with pytest.raises(DatasourceDriverError, match="redirect"):
        HttpApiDriver().read_full(config=_cfg(), secret_value="secret")
    assert evil.call_count == 0


@respx.mock
def test_same_origin_redirect_is_followed_with_headers():
    respx.get("https://x/p").mock(return_value=httpx.Response(302, headers={"Location": "/moved"}))
    moved = respx.get("https://x/moved").mock(return_value=httpx.Response(200, json=[{"id": 7}]))
    df = HttpApiDriver().read_full(config=_cfg(), secret_value=None)
    assert df["id"].tolist() == [7]
    assert moved.calls.last.request.headers["X-Api-Key"] == "k"


@respx.mock
def test_redirect_loop_is_bounded():
    route = respx.get("https://x/p").mock(
        return_value=httpx.Response(302, headers={"Location": "https://x/p"})
    )
    with pytest.raises(DatasourceDriverError, match="too many redirects"):
        HttpApiDriver().read_full(config=_cfg(), secret_value=None)
    assert route.call_count == 6


@respx.mock
def test_host_case_and_default_port_are_the_same_origin():
    respx.get("https://x/p", params={"n": "1"}).mock(
        return_value=httpx.Response(200, json={"items": [{"id": 1}], "next": "https://X:443/p?n=2"})
    )
    respx.get("https://x/p", params={"n": "2"}).mock(
        return_value=httpx.Response(200, json={"items": [{"id": 2}], "next": None})
    )
    df = HttpApiDriver().read_full(
        config={
            "url": "https://x/p",
            "params": {"n": 1},
            "records_path": "items",
            "pagination": {"mode": "next_url", "next_path": "next"},
        },
        secret_value=None,
    )
    assert df["id"].tolist() == [1, 2]


@respx.mock
def test_total_time_budget_stops_the_walk():
    respx.get("https://x/p").mock(
        return_value=httpx.Response(200, json={"items": [{"id": 1}], "next": "/p?n=2"})
    )
    respx.get("https://x/p", params={"n": "2"}).mock(
        return_value=httpx.Response(200, json={"items": [{"id": 2}], "next": None})
    )
    with pytest.raises(DatasourceDriverError, match="max_total_seconds"):
        HttpApiDriver().read_full(
            config={
                "url": "https://x/p",
                "records_path": "items",
                "max_total_seconds": 1e-9,
                "pagination": {"mode": "next_url", "next_path": "next"},
            },
            secret_value=None,
        )
