"""One stable public URL per deployment, callable from anywhere.

``POST /api/v1/deployments/{slug}/predict`` with ``X-API-Key`` (scope
``predict``) for ``api-key`` mode, no credential for ``public`` mode, CORS for
any origin on those two modes only (never with credentials), plus the
``/deployments/{id}/endpoint`` helper the web app renders.
"""

from __future__ import annotations

import pytest
from _project_world import World, client, make_world  # noqa: F401
from fastapi.testclient import TestClient
from test_security_deploy_authz import _deployment, fake_predict  # noqa: F401

PREDICT = "/api/v1/deployments/{slug}/predict"
ROWS = {"rows": [{"x": 1}]}


@pytest.fixture
def world(client) -> World:  # noqa: F811
    return make_world(client)


def _mint_key(w: World, scopes: list[str]) -> str:
    r = w.client.post(
        "/api/v1/auth/api-keys", json={"name": "ext", "scopes": scopes}, headers=w.h("editor")
    )
    assert r.status_code in (200, 201), r.text
    return r.json()["token"]


def _anon(w: World) -> TestClient:
    """A client with no cookies and no default headers."""
    return TestClient(w.client.app)


def test_api_key_mode_predict_key_from_a_cookieless_client(world: World, fake_predict) -> None:  # noqa: F811
    _deployment(world, "ak-ext", "api-key")
    key = _mint_key(world, ["predict"])
    r = _anon(world).post(PREDICT.format(slug="ak-ext"), json=ROWS, headers={"X-API-Key": key})
    assert r.status_code == 200, r.text
    assert r.json()["predictions"]
    assert fake_predict == [1]


def test_api_key_mode_without_credentials_is_401(world: World, fake_predict) -> None:  # noqa: F811
    _deployment(world, "ak-ext", "api-key")
    r = _anon(world).post(PREDICT.format(slug="ak-ext"), json=ROWS)
    assert r.status_code == 401, r.text
    # An unknown slug looks the same, so slugs cannot be probed.
    r = _anon(world).post(PREDICT.format(slug="nope"), json=ROWS)
    assert r.status_code == 401, r.text
    assert fake_predict == []


def test_api_key_mode_wrong_scope_is_403(world: World, fake_predict) -> None:  # noqa: F811
    _deployment(world, "ak-ext", "api-key")
    key = _mint_key(world, ["read"])
    r = _anon(world).post(PREDICT.format(slug="ak-ext"), json=ROWS, headers={"X-API-Key": key})
    assert r.status_code == 403, r.text
    assert fake_predict == []


def test_public_mode_needs_no_credentials(world: World, fake_predict) -> None:  # noqa: F811
    _deployment(world, "pub-ext", "public")
    r = _anon(world).post(PREDICT.format(slug="pub-ext"), json=ROWS)
    assert r.status_code == 200, r.text
    # A broken credential is not silently downgraded to anonymous.
    r = _anon(world).post(
        PREDICT.format(slug="pub-ext"), json=ROWS, headers={"X-API-Key": "pck_bogus"}
    )
    assert r.status_code == 401, r.text


def test_public_alias_route_needs_no_credentials(world: World, fake_predict) -> None:  # noqa: F811
    _deployment(world, "pub-alias", "public", model_name="churn")
    r = _anon(world).post(f"/api/v1/inference/{world.ws}/churn/predict", json=ROWS)
    assert r.status_code == 200, r.text


@pytest.mark.parametrize("mode", ["public", "api-key"])
def test_cors_preflight_and_response_for_open_modes(world: World, fake_predict, mode) -> None:  # noqa: F811
    _deployment(world, "cors-dep", mode)
    url = PREDICT.format(slug="cors-dep")
    r = _anon(world).options(
        url,
        headers={
            "Origin": "https://example.org",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type,x-api-key",
        },
    )
    assert r.status_code == 200, r.text
    assert r.headers["access-control-allow-origin"] == "*"
    assert "x-api-key" in r.headers["access-control-allow-headers"]
    assert "access-control-allow-credentials" not in r.headers
    if mode == "public":
        r = _anon(world).post(url, json=ROWS, headers={"Origin": "https://example.org"})
        assert r.status_code == 200, r.text
        assert r.headers["access-control-allow-origin"] == "*"
        assert "access-control-allow-credentials" not in r.headers


def test_cors_not_opened_for_workspace_mode_or_other_routes(world: World, fake_predict) -> None:  # noqa: F811
    _deployment(world, "ws-dep", "workspace")
    r = _anon(world).options(
        PREDICT.format(slug="ws-dep"),
        headers={"Origin": "https://example.org", "Access-Control-Request-Method": "POST"},
    )
    assert r.headers.get("access-control-allow-origin") != "*"
    r = _anon(world).options(
        "/api/v1/workspaces",
        headers={"Origin": "https://example.org", "Access-Control-Request-Method": "GET"},
    )
    assert r.headers.get("access-control-allow-origin") != "*"


def test_endpoint_info_and_openapi(world: World, monkeypatch) -> None:  # noqa: F811
    monkeypatch.setenv("PYCARET_PUBLIC_URL", "https://app.example.test/")
    from pycaret_server.config import get_settings

    get_settings.cache_clear()
    dep_id = _deployment(world, "info-dep", "api-key")
    r = world.client.get(f"/api/v1/deployments/{dep_id}/endpoint", headers=world.h("editor"))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["url"] == "https://app.example.test/api/v1/deployments/info-dep/predict"
    assert body["method"] == "POST"
    assert body["required_scope"] == "predict"
    assert body["cors"] is True
    assert body["example_request"] == {"rows": [{}]}  # no origin run -> no columns
    # Outsiders cannot read it.
    r = world.client.get(f"/api/v1/deployments/{dep_id}/endpoint", headers=world.h("outsider"))
    assert r.status_code in (403, 404)

    spec = world.client.get("/api/v1/openapi.json").json()
    op = spec["paths"]["/api/v1/deployments/{endpoint_slug}/predict"]["post"]
    assert {} in op["security"]
    schema = op["requestBody"]["content"]["application/json"]["schema"]
    assert schema["anyOf"] == [{"required": ["rows"]}, {"required": ["columns", "values"]}]
    assert "example" in op["requestBody"]["content"]["application/json"]
    assert "PredictResponse" in str(op["responses"]["200"])
