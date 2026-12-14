"""Uploads are authenticated and size-checked before any body byte is read."""

from __future__ import annotations

import asyncio
import re
from collections.abc import Generator

import jwt
import pytest
from fastapi.params import Form
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from pycaret_server import upload_gate

API = "/api/v1"
PW = "supersecret"
# Routes taking File/Form that may be called without a user credential.
# Empty on purpose: adding one here is a security decision.
PUBLIC_FORM_ROUTES: set[tuple[str, str]] = set()


@pytest.fixture
def client(tmp_path, monkeypatch) -> Generator[TestClient]:
    db_file = tmp_path / "test.db"
    monkeypatch.setenv("PYCARET_DATABASE_URL", f"sqlite:///{db_file}")
    monkeypatch.setenv("PYCARET_JWT_SECRET", "test-secret-only-please-0123456789abcdef")
    monkeypatch.setenv("PYCARET_ARTIFACT_DIR", str(tmp_path / "artifacts"))
    from pycaret_server.config import get_settings

    get_settings.cache_clear()
    from pycaret_server.db import session as sess_mod

    engine = create_engine(
        f"sqlite:///{db_file}", connect_args={"check_same_thread": False}, future=True
    )
    monkeypatch.setattr(sess_mod, "engine", engine)
    monkeypatch.setattr(
        sess_mod,
        "session_factory",
        sessionmaker(bind=engine, autocommit=False, autoflush=False, expire_on_commit=False),
    )
    from pycaret_server.app import create_app
    from pycaret_server.db import Base

    Base.metadata.create_all(engine)
    with TestClient(create_app()) as c:
        yield c
    get_settings.cache_clear()


@pytest.fixture
def world(client):
    r = client.post(
        f"{API}/setup/bootstrap",
        json={"email": "admin@example.com", "password": PW, "workspace_name": "Default"},
    )
    assert r.status_code == 201, r.text
    headers = {"Authorization": f"Bearer {r.json()['access_token']}"}
    ws = client.get(f"{API}/workspaces", headers=headers).json()[0]["id"]
    return client, headers, ws


def _call(
    app,
    path: str,
    headers: dict[str, str],
    *,
    method: str = "POST",
    ctype: str = "multipart/form-data; boundary=x",
):
    """Run one request through the ASGI app with a body that counts bytes read."""
    state = {"read": 0}
    sent: list[dict] = []
    hdrs = [(k.lower().encode(), v.encode()) for k, v in {"content-type": ctype, **headers}.items()]

    async def receive():
        # A few chunks, then the client goes away (never an unbounded body).
        if state["read"] >= 8 * 1024:
            return {"type": "http.disconnect"}
        state["read"] += 1024
        return {"type": "http.request", "body": b"x" * 1024, "more_body": True}

    async def send(message):
        sent.append(message)

    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": method,
        "scheme": "http",
        "path": path,
        "raw_path": path.encode(),
        "query_string": b"",
        "root_path": "",
        "headers": hdrs,
        "client": ("1.2.3.4", 5),
        "server": ("test", 80),
    }

    async def run():
        await asyncio.wait_for(app(scope, receive, send), 3)

    try:
        asyncio.run(run())
    except Exception:  # noqa: BLE001 - the app may fail on the truncated body
        pass  # the caller checks ``read`` and the response, if any
    start = next((m for m in sent if m["type"] == "http.response.start"), None)
    body = b"".join(m.get("body", b"") for m in sent if m["type"] == "http.response.body")
    return state, start, body


def _upload_routes() -> list[tuple[str, str]]:
    from pycaret_server.app import create_app

    def has_form(dep) -> bool:
        return any(isinstance(p.field_info, Form) for p in dep.body_params) or any(
            has_form(d) for d in dep.dependencies
        )

    out = []
    for route in create_app().routes:
        if isinstance(route, APIRoute) and has_form(route.dependant):
            out.extend((m, route.path) for m in sorted(route.methods))
    return out


UPLOAD_ROUTES = _upload_routes()


def _fill(path: str) -> str:
    return re.sub(r"\{[^}]+\}", "x", path)


def test_audit_every_file_form_route_is_protected_or_allowlisted():
    assert len(UPLOAD_ROUTES) >= 7, UPLOAD_ROUTES
    for method, path in UPLOAD_ROUTES:
        if (method, path) in PUBLIC_FORM_ROUTES:
            continue
        p = _fill(path)
        for ctype in ("multipart/form-data", "application/x-www-form-urlencoded"):
            assert upload_gate.is_gated(method, p, ctype), (method, path)
        assert not upload_gate.is_public_body_route(p), (method, path)


def test_public_allowlist_is_not_gated():
    for p in (
        "/api/v1/auth/login",
        "/api/v1/public/contact",
        "/api/v1/billing/stripe/webhook",
        "/api/v1/deployments/abc/predict",
        "/api/v1/external-deployments/abc/predictions",
    ):
        assert not upload_gate.is_gated("POST", p, "multipart/form-data"), p
    assert not upload_gate.is_gated("GET", "/api/v1/workspaces", "multipart/form-data")
    assert not upload_gate.is_gated("POST", "/api/v1/runs", "application/json")
    assert upload_gate.is_gated("PUT", "/api/v1/anything", "application/octet-stream")


@pytest.mark.parametrize(("method", "path"), UPLOAD_ROUTES)
def test_unauthenticated_upload_is_refused_without_reading_the_body(client, method, path):
    state, start, body = _call(client.app, _fill(path), {}, method=method)
    assert state["read"] == 0
    assert start["status"] == 401
    hdrs = {k.lower(): v for k, v in start["headers"]}
    assert hdrs[b"connection"] == b"close"
    assert b"missing_credentials" in body


@pytest.mark.parametrize(
    ("headers", "code"),
    [
        ({"authorization": "Bearer not-a-jwt"}, "invalid_access_token"),
        ({"x-api-key": "pck_nope"}, "invalid_api_key"),
        ({"x-pycaret-key": "pck_nope"}, "invalid_api_key"),
    ],
)
def test_bad_credentials_are_refused_without_reading(client, headers, code):
    state, start, body = _call(client.app, f"{API}/workspaces/x/data-sources/upload", headers)
    assert state["read"] == 0
    assert start["status"] == 401
    assert code.encode() in body


def _mint(**kw) -> str:
    from pycaret_server.auth.tokens import create_access_token
    from pycaret_server.db import User
    from pycaret_server.db import session as sess_mod

    with sess_mod.session_factory() as db:
        user = db.query(User).first()
        return create_access_token(user_id=user.id, email=user.email, **kw)


def test_expired_and_revoked_tokens(world):
    client, _headers, ws = world
    path = f"{API}/workspaces/{ws}/data-sources/upload"
    cases = (
        (_mint(ttl_minutes=-5), b"access_token_expired"),
        (_mint(token_version=99), b"access_token_revoked"),
    )
    for tok, code in cases:
        state, start, body = _call(client.app, path, {"authorization": f"Bearer {tok}"})
        assert state["read"] == 0 and start["status"] == 401 and code in body


def test_refresh_token_is_not_an_access_token(world):
    client, _headers, ws = world
    from pycaret_server.config import get_settings

    s = get_settings()

    claims = jwt.decode(_mint(), s.jwt_secret, algorithms=[s.jwt_algorithm])
    claims["typ"] = "refresh"
    bad = jwt.encode(claims, s.jwt_secret, algorithm=s.jwt_algorithm)
    state, start, body = _call(
        client.app, f"{API}/workspaces/{ws}/data-sources/upload", {"authorization": f"Bearer {bad}"}
    )
    assert state["read"] == 0 and start["status"] == 401 and b"wrong_token_type" in body


def test_valid_token_reaches_the_app_and_streams(world):
    client, headers, ws = world
    url = f"{API}/workspaces/{ws}/data-sources/upload"
    r = client.post(
        url,
        headers=headers,
        files={"file": ("d.csv", b"a,b\n1,2\n3,4\n", "text/csv")},
        data={"name": "gate-csv"},
    )
    assert r.status_code == 201, r.text
    r = client.post(
        url,
        files={"file": ("d.csv", b"a,b\n1,2\n", "text/csv")},
        data={"name": "nope"},
    )
    assert r.status_code == 401
    assert r.json()["code"] == "missing_credentials"


def test_valid_api_key_reaches_the_app(world):
    client, headers, ws = world
    k = client.post(
        f"{API}/auth/api-keys", json={"name": "k", "scopes": ["read", "write"]}, headers=headers
    )
    assert k.status_code == 201, k.text
    r = client.post(
        f"{API}/workspaces/{ws}/data-sources/upload",
        headers={"X-API-Key": k.json()["token"]},
        files={"file": ("d.csv", b"a,b\n1,2\n3,4\n", "text/csv")},
        data={"name": "gate-key"},
    )
    assert r.status_code == 201, r.text


def test_public_routes_still_work_without_credentials(client):
    r = client.post(f"{API}/auth/login", json={"email": "a@b.co", "password": "x"})
    assert r.json().get("code") != "missing_credentials"
    r = client.post(f"{API}/auth/login", data={"email": "a@b.co", "password": "x"})
    assert r.json().get("code") != "missing_credentials"


def test_content_length_over_cap_is_413_before_reading(world):
    client, headers, ws = world
    path = f"{API}/workspaces/{ws}/data-sources/upload"
    cap = upload_gate.body_cap(path)
    state, start, body = _call(client.app, path, {**headers, "content-length": str(cap + 1)})
    assert state["read"] == 0
    assert start["status"] == 413
    assert b"upload_exceeds_value_mb_cap" in body
    state, _start, _ = _call(client.app, path, {**headers, "content-length": "1000"})
    assert state["read"] > 0  # under the cap the app is reached


def test_default_cap_applies_to_other_routes_and_auth_comes_first(world):
    client, headers, ws = world
    path = f"{API}/workspaces/{ws}/something-else"
    big = str(upload_gate.DEFAULT_CAP + 1)
    octet = "application/octet-stream"
    state, start, _ = _call(client.app, path, {**headers, "content-length": big}, ctype=octet)
    assert state["read"] == 0 and start["status"] == 413
    state, start, _ = _call(client.app, path, {"content-length": big}, ctype=octet)
    assert state["read"] == 0 and start["status"] == 401


def test_json_bodies_are_not_touched(client):
    r = client.post(f"{API}/workspaces", json={"name": "x"})
    assert r.status_code == 401  # by the dependency, as before


def test_image_routes_have_their_own_caps_and_the_public_predict_patterns(world):
    client, headers, ws = world
    up = f"{API}/workspaces/{ws}/image-sources"
    mib = 1024 * 1024
    assert upload_gate.is_gated("POST", up, "multipart/form-data")
    assert upload_gate.body_cap(up) >= 500 * mib  # the largest plan ZIP, not the 8 MiB default
    assert upload_gate.body_cap(up) < 600 * mib  # and not the old 1.1 GB
    for p in (
        f"{API}/deployments/some-slug/predict-image",
        f"{API}/inference/{ws}/model/predict-image",
    ):
        assert upload_gate.is_public_body_route(p), p
        assert not upload_gate.is_gated("POST", p, "multipart/form-data"), p
        assert upload_gate.body_cap(p) > upload_gate.DEFAULT_CAP, p
    # the sample route takes no body at all (its name is a query parameter)
    assert upload_gate.body_cap(f"{up}/sample") == upload_gate.DEFAULT_CAP

    # anonymous: refused before a byte is read; signed in: a real ZIP size reaches the route
    state, start, _ = _call(client.app, up, {"content-length": str(100 * mib)})
    assert state["read"] == 0 and start["status"] == 401
    # (150 MB is under the free plan's 200 MB, which the route applies itself; the audit middleware no longer
    # reads the body for it, so what proves "not the gate" is the gate's own code)
    state, start, body = _call(client.app, up, {**headers, "content-length": str(150 * mib)})
    assert b"upload_exceeds_value_mb_cap" not in body, "a 150 MB ZIP must not be refused"
    cap = upload_gate.body_cap(up)
    state, start, body = _call(client.app, up, {**headers, "content-length": str(cap + 1)})
    assert state["read"] == 0 and start["status"] == 413


def test_tracking_routes_are_gated_whatever_the_content_type():
    for ctype in ("application/json", "application/octet-stream", "text/plain", ""):
        assert upload_gate.is_gated("PUT", "/api/v1/tracking/runs/x/files/a.json", ctype), ctype
        assert upload_gate.is_gated("POST", "/api/v1/tracking/runs/x/log-batch", ctype), ctype
        assert upload_gate.is_gated("POST", "/api/2.0/mlflow/runs/log-batch", ctype), ctype
    assert not upload_gate.is_gated("GET", "/api/v1/tracking/runs/x", "application/json")
    assert not upload_gate.is_public_body_route("/api/v1/tracking/runs/x/files/a")
    assert not upload_gate.is_public_body_route("/api/2.0/mlflow/runs/create")
    from pycaret_server.config import get_settings

    cap = get_settings().tracking_max_file_bytes
    assert upload_gate.body_cap("/api/v1/tracking/runs/x/files/a/b.bin") == cap
    assert upload_gate.body_cap("/api/2.0/mlflow/runs/log-batch") < cap
