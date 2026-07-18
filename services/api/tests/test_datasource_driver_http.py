"""Generic HTTP API driver tests.

``requests`` is monkeypatched at the module level
(``requests.request``) — the driver's lazy ``import requests`` re-
resolves the patched attribute at call time, so no real network call
happens. Covers: happy path with/without ``records_path``, header/auth
construction, and the JSONPath-lite error paths.
"""

from __future__ import annotations

import requests

from pycaret_server.datasources.base import DatasourceDriverError
from pycaret_server.datasources.http_driver import (
    HttpApiDriver,
    _build_headers,
    _extract_records,
)


class _FakeResponse:
    def __init__(self, json_body, *, ok=True, status=200):
        self._json_body = json_body
        self.ok = ok
        self.status_code = status

    def json(self):
        return self._json_body

    def raise_for_status(self):
        if not self.ok:
            raise requests.HTTPError(f"HTTP {self.status_code}")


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
    try:
        _extract_records({"a": 1}, None)
        raise AssertionError("expected error")
    except DatasourceDriverError:
        pass


def test_extract_records_dot_path():
    data = {"data": {"items": [{"id": 1}, {"id": 2}]}}
    assert _extract_records(data, "data.items") == [{"id": 1}, {"id": 2}]


def test_extract_records_missing_segment_raises():
    try:
        _extract_records({"data": {}}, "data.items")
        raise AssertionError("expected error")
    except DatasourceDriverError as exc:
        assert "items" in str(exc)


def test_extract_records_non_dict_segment_raises():
    try:
        _extract_records({"data": [1, 2]}, "data.items")
        raise AssertionError("expected error")
    except DatasourceDriverError:
        pass


def test_extract_records_non_list_result_raises():
    try:
        _extract_records({"data": {"items": {"not": "a list"}}}, "data.items")
        raise AssertionError("expected error")
    except DatasourceDriverError:
        pass


def test_read_full_happy_path(monkeypatch):
    payload = {"data": {"items": [{"id": 1, "name": "a"}, {"id": 2, "name": "b"}]}}
    captured = {}

    def _fake_request(method, url, headers=None, params=None, timeout=None):
        captured["method"] = method
        captured["url"] = url
        captured["headers"] = headers
        captured["timeout"] = timeout
        return _FakeResponse(payload)

    monkeypatch.setattr(requests, "request", _fake_request)

    driver = HttpApiDriver()
    config = {
        "url": "https://api.example.com/orders",
        "records_path": "data.items",
        "auth_scheme": "Bearer",
    }
    df = driver.read_full(config=config, secret_value="tok")

    assert captured["method"] == "GET"
    assert captured["url"] == "https://api.example.com/orders"
    assert captured["headers"] == {"Authorization": "Bearer tok"}
    assert list(df.columns) == ["id", "name"]
    assert len(df) == 2


def test_read_full_no_records_path_body_is_list(monkeypatch):
    payload = [{"id": 1}, {"id": 2}, {"id": 3}]
    monkeypatch.setattr(requests, "request", lambda *a, **kw: _FakeResponse(payload))

    driver = HttpApiDriver()
    df = driver.read_full(config={"url": "https://x/y"}, secret_value=None)
    assert len(df) == 3


def test_introspect_shapes_schema_description(monkeypatch):
    payload = {"items": [{"id": 1, "name": "a"}, {"id": 2, "name": None}]}
    monkeypatch.setattr(requests, "request", lambda *a, **kw: _FakeResponse(payload))

    driver = HttpApiDriver()
    schema = driver.introspect(
        config={"url": "https://x/y", "records_path": "items"},
        secret_value=None,
        sample_rows=1,
    )
    assert schema.row_count == 2
    assert len(schema.sample_rows) == 1
    assert {c["name"] for c in schema.columns} == {"id", "name"}


def test_test_connection_ok_and_error(monkeypatch):
    monkeypatch.setattr(requests, "request", lambda *a, **kw: _FakeResponse({"ok": True}))
    driver = HttpApiDriver()
    ok, err = driver.test_connection(config={"url": "https://x/y"}, secret_value=None)
    assert ok
    assert err is None

    def _fake_request_error(*_a, **_kw):
        return _FakeResponse(None, ok=False, status=401)

    monkeypatch.setattr(requests, "request", _fake_request_error)
    ok, err = driver.test_connection(config={"url": "https://x/y"}, secret_value=None)
    assert not ok
    assert err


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
