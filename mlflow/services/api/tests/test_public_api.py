"""Public REST API: API key scopes on every route, headers, docs, idempotency.

The scope tests are parametrised over every authenticated route of the app:
a key lacking the route's scope must get the scope 403 before the handler
runs, and a key holding it must get past the scope check (whatever the
handler then answers for the dummy ids).
"""

from __future__ import annotations

from collections.abc import Generator
from contextlib import contextmanager

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

API = "/api/v1"
PW = "correct-horse-battery"
ADMIN_EMAIL = "root@example.com"
USER_EMAIL = "ada@example.com"
DUMMY_ID = "00000000-0000-4000-8000-000000000000"
SCOPE_DENIED = ("lacks the required scope", "needs an interactive session")


@contextmanager
def _app_client(tmp_path, **env: str) -> Generator[TestClient]:
    with pytest.MonkeyPatch.context() as mp:
        db_file = tmp_path / "test.db"
        mp.setenv("PYCARET_DATABASE_URL", f"sqlite:///{db_file}")
        mp.setenv("PYCARET_JWT_SECRET", "test-secret-only-please-0123456789abcdef")
        mp.setenv("PYCARET_ARTIFACT_DIR", str(tmp_path / "artifacts"))
        mp.setenv("PYCARET_ALLOW_PUBLIC_SIGNUP", "true")
        for k, v in env.items():
            mp.setenv(k, v)
        from pycaret_server.config import get_settings

        get_settings.cache_clear()
        from pycaret_server.db import session as sess_mod

        mp.setattr(
            sess_mod,
            "engine",
            create_engine(
                f"sqlite:///{db_file}", connect_args={"check_same_thread": False}, future=True
            ),
        )
        mp.setattr(
            sess_mod,
            "session_factory",
            sessionmaker(
                bind=sess_mod.engine, autocommit=False, autoflush=False, expire_on_commit=False
            ),
        )
        from pycaret_server.app import create_app
        from pycaret_server.db import Base

        Base.metadata.create_all(sess_mod.engine)
        try:
            with TestClient(create_app()) as c:
                yield c
        finally:
            get_settings.cache_clear()


def _bearer(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def _bootstrap(client: TestClient) -> dict:
    r = client.post(
        f"{API}/setup/bootstrap",
        json={"email": ADMIN_EMAIL, "password": PW, "workspace_name": "root-ws"},
    )
    assert r.status_code == 201, r.text
    return _bearer(r.json()["access_token"])


def _signup(client: TestClient, email: str = USER_EMAIL) -> dict:
    r = client.post(
        f"{API}/auth/signup", json={"email": email, "password": PW, "accept_terms": True}
    )
    assert r.status_code in (200, 201), r.text
    return _bearer(r.json()["access_token"])


def _mint(client: TestClient, headers: dict, scopes: list[str] | None) -> str:
    r = client.post(f"{API}/auth/api-keys", json={"name": "k", "scopes": scopes}, headers=headers)
    assert r.status_code == 201, r.text
    return r.json()["token"]


# ─────────────────────────────────────────────── route table (collection time)


def _authenticated_routes() -> list[tuple[str, str, frozenset[str]]]:
    from fastapi.routing import APIRoute

    from pycaret_server.app import create_app
    from pycaret_server.auth.deps import (
        get_current_user,
        get_current_user_allow_unverified,
        get_optional_user,
    )
    from pycaret_server.auth.scopes import required_scopes

    # Both entry points: the verified gate and the verify-flow dependency
    # (which the gate wraps), so routes using either one are covered.
    auth_deps = (get_current_user, get_current_user_allow_unverified, get_optional_user)

    def uses_auth(dependant) -> bool:
        return any(d.call in auth_deps or uses_auth(d) for d in dependant.dependencies)

    out = []
    for route in create_app().routes:
        if isinstance(route, APIRoute) and uses_auth(route.dependant):
            for method in sorted(route.methods):
                out.append((method, route.path, required_scopes(method, route.path, route)))
    return out


ROUTES = _authenticated_routes()

# Keys minted by the module fixture, by name -> stored scopes.
KEY_SCOPES: dict[str, list[str]] = {
    "read": ["read"],
    "predict": ["predict"],
    "write": ["read", "write"],
    "admin": ["admin"],
    "llm": ["llm"],
    "all": ["read", "write", "predict", "admin"],
}


@pytest.fixture(scope="module")
def world(tmp_path_factory) -> Generator[tuple[TestClient, dict[str, str]]]:
    with _app_client(tmp_path_factory.mktemp("scopes"), PYCARET_RATE_LIMIT_API_KEY="0") as c:
        admin = _bootstrap(c)
        keys = {name: _mint(c, admin, scopes) for name, scopes in KEY_SCOPES.items()}
        yield c, keys


def _granted(name: str) -> frozenset[str]:
    from pycaret_server.auth.scopes import granted_scopes

    return granted_scopes(KEY_SCOPES[name])


def _call(client: TestClient, method: str, path: str, key: str):
    url = path
    while "{" in url:
        start = url.index("{")
        url = url[:start] + DUMMY_ID + url[url.index("}", start) + 1 :]
    return client.request(method, url, headers={"X-API-Key": key})


def _scope_denied(r) -> bool:
    if r.status_code != 403:
        return False
    detail = r.json().get("detail")
    return isinstance(detail, str) and any(s in detail for s in SCOPE_DENIED)


def test_route_table_is_complete_and_pins_the_exceptions() -> None:
    table = {(m, p): s for m, p, s in ROUTES}
    assert len(table) > 150
    assert all(s for s in table.values())
    assert table[("POST", f"{API}/deployments/{{endpoint_slug}}/predict")] == {"predict"}
    assert table[("POST", f"{API}/runs/{{run_id}}/wait")] == {"read"}
    assert table[("POST", f"{API}/auth/api-keys")] == {"session"}
    assert table[("GET", f"{API}/admin/users")] == {"admin"}
    assert table[("GET", f"{API}/admin/queues")] == {"admin"}  # via require_admin
    assert table[("POST", f"{API}/experiments/{{experiment_id}}/runs")] == {"write"}
    assert table[("GET", f"{API}/runs/{{run_id}}/trials")] == {"read"}
    assert table[("GET", f"{API}/auth/me/export")] == {"session"}
    # A route that only takes the allow-unverified dependency is in the table.
    assert table[("GET", f"{API}/auth/me")] == {"read"}


def test_an_unlisted_route_falls_back_to_the_method_rule() -> None:
    from pycaret_server.auth.scopes import granted_scopes, required_scopes

    for method, path in (("GET", "/api/v1/new-thing"), ("POST", "/api/v1/new-thing")):
        needed = required_scopes(method, path)
        assert not needed & granted_scopes(["predict"]), "predict keys stay inference-only"
        assert not needed & granted_scopes(["admin"]), "admin keys stay admin-only"
    assert required_scopes("GET", "/api/v1/admin/new-thing") == {"admin"}


@pytest.mark.parametrize(
    ("method", "path", "needed"), ROUTES, ids=[f"{m} {p}" for m, p, _ in ROUTES]
)
def test_key_without_the_scope_is_refused(world, method, path, needed) -> None:
    client, keys = world
    denied = [n for n in KEY_SCOPES if not needed & _granted(n)]
    assert denied, f"every key may call {method} {path}"
    r = _call(client, method, path, keys[denied[0]])
    assert _scope_denied(r), (denied[0], r.status_code, r.text)


@pytest.mark.parametrize(
    ("method", "path", "needed"),
    [r for r in ROUTES if "session" not in r[2]],
    ids=[f"{m} {p}" for m, p, s in ROUTES if "session" not in s],
)
def test_key_with_the_scope_gets_past_the_check(world, method, path, needed) -> None:
    client, keys = world
    allowed = next(n for n in KEY_SCOPES if needed & _granted(n))
    r = _call(client, method, path, keys[allowed])
    assert not _scope_denied(r), (allowed, r.status_code, r.text)


# ─────────────────────────────────────────────── tenancy + credentials


@pytest.fixture
def client(tmp_path) -> Generator[TestClient]:
    with _app_client(tmp_path) as c:
        yield c


def test_x_api_key_and_legacy_header_are_both_accepted(client) -> None:
    key = _mint(client, _signup(client), ["read"])
    for header in ("X-API-Key", "X-PyCaret-Key"):
        r = client.get(f"{API}/auth/me", headers={header: key})
        assert r.status_code == 200, (header, r.text)
    r = client.get(f"{API}/auth/me")
    assert r.status_code == 401
    assert "X-API-Key" in r.json()["detail"]


def test_api_key_cannot_mint_keys_or_change_credentials(client) -> None:
    key = _mint(client, _signup(client), ["write"])
    h = {"X-API-Key": key}
    r = client.post(f"{API}/auth/api-keys", json={"name": "child"}, headers=h)
    assert r.status_code == 403 and "interactive session" in r.json()["detail"]
    assert client.delete(f"{API}/auth/me", headers=h).status_code == 403
    # Listing and revoking (e.g. a leaked key revoking itself) stay allowed.
    keys = client.get(f"{API}/auth/api-keys", headers=h)
    assert keys.status_code == 200
    assert (
        client.delete(f"{API}/auth/api-keys/{keys.json()[0]['id']}", headers=h).status_code == 204
    )
    assert client.get(f"{API}/auth/me", headers=h).status_code == 401


def test_only_a_superuser_may_mint_the_admin_scope(client) -> None:
    admin = _bootstrap(client)
    user = _signup(client)
    r = client.post(f"{API}/auth/api-keys", json={"name": "a", "scopes": ["admin"]}, headers=user)
    assert r.status_code == 422
    _mint(client, admin, ["read", "admin"])


def test_superuser_key_without_admin_scope_is_a_regular_member(client) -> None:
    from pycaret_server.db import User
    from pycaret_server.db import session as sess_mod

    admin = _bootstrap(client)
    other = _signup(client)
    other_ws = client.get(f"{API}/workspaces", headers=other).json()[0]["id"]

    plain = {"X-API-Key": _mint(client, admin, ["read", "write"])}
    names = {w["name"] for w in client.get(f"{API}/workspaces", headers=plain).json()}
    assert names == {"root-ws"}, "superuser bypass must not reach a key without admin"
    assert client.get(f"{API}/workspaces/{other_ws}", headers=plain).status_code in (403, 404)
    assert client.get(f"{API}/admin/users", headers=plain).status_code == 403

    admin_key = {"X-API-Key": _mint(client, admin, ["read", "admin"])}
    assert client.get(f"{API}/workspaces/{other_ws}", headers=admin_key).status_code == 200
    assert client.get(f"{API}/admin/users", headers=admin_key).status_code == 200

    with sess_mod.session_factory() as db:
        root = db.query(User).filter(User.email == ADMIN_EMAIL).one()
        assert root.is_superuser, "the flag is dropped for the request only, never persisted"


def test_read_key_cannot_write_but_wait_is_a_read(client) -> None:
    key = {"X-API-Key": _mint(client, _signup(client), ["read"])}
    r = client.post(f"{API}/workspaces", json={"name": "nope"}, headers=key)
    assert r.status_code == 403 and "'write'" in r.json()["detail"]
    assert client.post(f"{API}/runs/{DUMMY_ID}/wait", headers=key).status_code == 404


# ─────────────────────────────────────────────── rate limits


def test_api_key_rate_limit_headers_and_429(tmp_path) -> None:
    with _app_client(
        tmp_path, PYCARET_RATE_LIMIT_API_KEY="3", PYCARET_RATE_LIMIT_API_KEY_WINDOW_SECONDS="60"
    ) as client:
        session = _signup(client)
        key = {"X-API-Key": _mint(client, session, ["read"])}
        remaining = []
        for _ in range(3):
            r = client.get(f"{API}/auth/me", headers=key)
            assert r.status_code == 200
            assert r.headers["X-RateLimit-Limit"] == "3"
            assert int(r.headers["X-RateLimit-Reset"]) >= 1
            remaining.append(r.headers["X-RateLimit-Remaining"])
        assert remaining == ["2", "1", "0"]
        r = client.get(f"{API}/auth/me", headers=key)
        assert r.status_code == 429
        assert int(r.headers["Retry-After"]) >= 1
        assert r.headers["X-RateLimit-Remaining"] == "0"
        assert "detail" in r.json()
        # Interactive sessions are not counted against (or tagged with) the key budget.
        r = client.get(f"{API}/auth/me", headers=session)
        assert r.status_code == 200 and "X-RateLimit-Limit" not in r.headers


# ─────────────────────────────────────────────── OpenAPI + docs


def test_openapi_is_public_branded_and_documented(client) -> None:
    r = client.get(f"{API}/openapi.json")
    assert r.status_code == 200
    spec = r.json()
    assert spec["info"]["title"] == "mymlflow API"
    text = spec["info"]["description"].lower()
    assert "pycaret" not in text and "github" not in text
    assert client.get("/openapi.json").json()["info"]["title"] == "mymlflow API"

    schemes = spec["components"]["securitySchemes"]
    assert schemes["ApiKeyAuth"] == {
        "type": "apiKey",
        "in": "header",
        "name": "X-API-Key",
        "description": schemes["ApiKeyAuth"]["description"],
    }
    assert schemes["BearerAuth"]["scheme"] == "bearer"
    assert "Error" in spec["components"]["schemas"]

    tag_names = {t["name"] for t in spec["tags"]}
    for path, item in spec["paths"].items():
        for method, op in item.items():
            assert op.get("tags"), f"{method} {path} has no tag"
            assert set(op["tags"]) <= tag_names, f"{method} {path} tag lacks a description"
            assert op.get("summary"), f"{method} {path} has no summary"

    run = spec["paths"][f"{API}/experiments/{{experiment_id}}/runs"]["post"]
    assert run["requestBody"]["content"]["application/json"]["example"]["plan"] == "compare"
    assert {"401", "403", "429"} <= set(run["responses"])
    assert any(p["name"] == "Idempotency-Key" for p in run["parameters"])
    predict = spec["paths"][f"{API}/deployments/{{endpoint_slug}}/predict"]["post"]
    assert "rows" in predict["requestBody"]["content"]["application/json"]["example"]
    leaderboard = spec["paths"][f"{API}/runs/{{run_id}}/trials"]["get"]
    assert "items" in leaderboard["responses"]["200"]["content"]["application/json"]["example"]
    upload = spec["paths"][f"{API}/workspaces/{{workspace_id}}/data-sources/upload"]["post"]
    assert "curl" in upload["description"]


def test_docs_pages_are_served_under_api_and_at_the_root(client) -> None:
    for path in ("/api/docs", "/api/redoc", "/docs", "/redoc"):
        r = client.get(path)
        assert r.status_code == 200, path
        assert "/api/v1/openapi.json" in r.text


# ─────────────────────────────────────────────── idempotency


def test_create_run_with_idempotency_key_queues_once(client, monkeypatch) -> None:
    from pycaret_server.api import runs as runs_mod
    from pycaret_server.db import Run

    calls = []

    def fake_dispatch(db, experiment, payload, *, user_id, **_):
        calls.append(payload.plan)
        run = Run(experiment_id=experiment.id, status="queued", created_by=user_id)
        db.add(run)
        db.commit()
        db.refresh(run)
        return run

    monkeypatch.setattr(runs_mod, "dispatch_run", fake_dispatch)
    session = _signup(client)
    ws = client.get(f"{API}/workspaces", headers=session).json()[0]["id"]
    project = client.post(
        f"{API}/workspaces/{ws}/projects", json={"name": "p"}, headers=session
    ).json()["id"]
    exp = client.post(
        f"{API}/projects/{project}/experiments",
        json={"name": "e", "task": "classification", "target": "y"},
        headers=session,
    ).json()["id"]
    key = {"X-API-Key": _mint(client, session, ["write"])}
    body = {"plan": "compare", "sklearn_dataset": "iris"}
    url = f"{API}/experiments/{exp}/runs"

    first = client.post(url, json=body, headers={**key, "Idempotency-Key": "abc-1"})
    assert first.status_code == 202, first.text
    again = client.post(url, json=body, headers={**key, "Idempotency-Key": "abc-1"})
    assert again.status_code == 202
    assert again.json()["id"] == first.json()["id"]
    assert again.headers["Idempotent-Replayed"] == "true"
    assert calls == ["compare"]

    other = client.post(
        url, json={**body, "plan": "setup"}, headers={**key, "Idempotency-Key": "abc-1"}
    )
    assert other.status_code == 422
    fresh = client.post(url, json=body, headers={**key, "Idempotency-Key": "abc-2"})
    assert fresh.json()["id"] != first.json()["id"]
    plain = client.post(url, json=body, headers=key)
    assert plain.status_code == 202 and "Idempotent-Replayed" not in plain.headers
    assert len(calls) == 3


def test_batch_idempotency_compares_file_contents(client, monkeypatch) -> None:
    import uuid as _uuid
    from types import SimpleNamespace

    from pycaret_server.api import batch_predictions as bp

    jobs: dict[str, SimpleNamespace] = {}
    staged: list[bool] = []

    async def fake_queue(db, d, user, file, ignore, *, on_staged=None, extra=None):
        await file.read()
        if on_staged is not None:
            on_staged()
            staged.append(True)
        job = SimpleNamespace(id=str(_uuid.uuid4()))
        jobs[job.id] = job
        return job

    deployment = SimpleNamespace(id="dep-1", workspace_id="ws-1", status="active")
    monkeypatch.setattr(bp, "_get_deployment", lambda db, ref: deployment)
    monkeypatch.setattr(bp, "require_workspace_writer", lambda *a, **k: None)
    monkeypatch.setattr(bp, "_queue_batch_job", fake_queue)
    monkeypatch.setattr(bp, "_serialise", lambda b: {"id": b.id})
    monkeypatch.setattr(bp, "_find_batch", lambda db, batch_id: jobs.get(batch_id))

    key = {"X-API-Key": _mint(client, _signup(client), ["predict"])}
    url = f"{API}/deployments/dep-1/batch"

    def post(content: bytes):
        headers = {**key, "Idempotency-Key": "batch-1"}
        return client.post(url, files={"file": ("in.csv", content)}, headers=headers)

    first = post(b"a,b\n1,2\n")
    assert first.status_code == 202, first.text
    again = post(b"a,b\n1,2\n")
    assert again.json()["id"] == first.json()["id"]
    assert again.headers["Idempotent-Replayed"] == "true"
    assert post(b"a,b\n9,9\n").status_code == 422, "same file name, other contents"
    assert len(jobs) == 1 and staged == [True]

    # The replayed job was deleted: the key is reclaimed and a new job queued.
    jobs.clear()
    fresh = post(b"a,b\n1,2\n")
    assert fresh.status_code == 202 and fresh.json()["id"] != first.json()["id"]
    assert "Idempotent-Replayed" not in fresh.headers


def _fake_request(store):
    from types import SimpleNamespace

    return SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(idempotency_store=store)))


def test_idempotency_keys_are_isolated_per_user() -> None:
    from pycaret_server import idempotency
    from pycaret_server.idempotency import MemoryStore

    req = _fake_request(MemoryStore())
    a = idempotency.begin(req, user_id="alice", route="runs:e1", key="k", fingerprint={"x": 1})
    a.complete("run-alice")
    b = idempotency.begin(req, user_id="bob", route="runs:e1", key="k", fingerprint={"x": 2})
    assert b.replay_id is None, "bob must neither see nor collide with alice's record"
    b.complete("run-bob")
    again = idempotency.begin(req, user_id="alice", route="runs:e1", key="k", fingerprint={"x": 1})
    assert again.replay_id == "run-alice"


def test_concurrent_claims_have_one_winner_and_a_dead_claim_expires() -> None:
    import threading

    from fastapi import HTTPException

    from pycaret_server import idempotency
    from pycaret_server.config import get_settings
    from pycaret_server.idempotency import MemoryStore

    now = [1000.0]
    req = _fake_request(MemoryStore(clock=lambda: now[0]))
    results: list[object] = []
    barrier = threading.Barrier(8)

    def worker() -> None:
        barrier.wait()
        try:
            results.append(idempotency.begin(req, user_id="u", route="r", key="k", fingerprint=1))
        except HTTPException as exc:
            results.append(exc.status_code)

    threads = [threading.Thread(target=worker) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    codes = sorted(r for r in results if isinstance(r, int))
    assert len(results) - len(codes) == 1 and codes == [409] * 7

    # The winner "crashed" (never completed): its claim lapses after the
    # pending TTL, not after 24 h, and a retry then owns the key.
    now[0] += get_settings().idempotency_pending_ttl_seconds + 1
    retry = idempotency.begin(req, user_id="u", route="r", key="k", fingerprint=1)
    assert retry.replay_id is None
    retry.complete("res-1")
    now[0] += 3600  # a completed key outlives the pending TTL
    replay = idempotency.begin(req, user_id="u", route="r", key="k", fingerprint=1)
    assert replay.replay_id == "res-1"


def test_memory_store_is_bounded() -> None:
    from pycaret_server.idempotency import MemoryStore

    store = MemoryStore(max_rows=100)
    for i in range(1000):
        store.claim(f"k{i}", "v", 3600)
    assert len(store) == 100
    assert store.claim("k999", "other", 3600) == "v", "the newest rows are kept"


def test_redis_errors_fail_closed_with_503() -> None:
    from fastapi import HTTPException

    from pycaret_server import idempotency
    from pycaret_server.idempotency import RedisStore

    class Down:
        def set(self, *a, **k):
            raise ConnectionError("down")

        get = delete = set

    with pytest.raises(HTTPException) as exc:
        idempotency.begin(
            _fake_request(RedisStore(Down())), user_id="u", route="r", key="k", fingerprint=1
        )
    assert exc.value.status_code == 503


def test_unverified_users_keys_are_refused(tmp_path, monkeypatch) -> None:
    from pycaret_server import mailer

    monkeypatch.setattr(mailer, "deliver", lambda msg: None)
    with _app_client(
        tmp_path,
        PYCARET_SMTP_HOST="smtp.test",
        PYCARET_PUBLIC_BASE_URL="http://app.test",
        PYCARET_REQUIRE_EMAIL_VERIFICATION="true",
    ) as client:
        from pycaret_server.api.api_keys import _mint_token
        from pycaret_server.db import ApiKey, User
        from pycaret_server.db import session as sess_mod

        r = client.post(
            f"{API}/auth/signup",
            json={"email": USER_EMAIL, "password": PW, "accept_terms": True},
        )
        assert r.status_code == 202 and r.json()["verification_required"], r.text
        plaintext, prefix, digest = _mint_token()
        with sess_mod.session_factory() as db:
            user = db.query(User).filter(User.email == USER_EMAIL).one()
            assert user.email_verified_at is None
            db.add(ApiKey(name="k", token_hash=digest, prefix=prefix, user_id=user.id))
            db.commit()
        h = {"X-API-Key": plaintext}
        for path in (f"{API}/auth/me", f"{API}/workspaces"):
            r = client.get(path, headers=h)
            assert r.status_code == 403, (path, r.text)
            assert r.json()["detail"]["code"] == "email_unverified"


def test_superuser_drop_survives_rollback_and_refresh(client) -> None:
    from pycaret_server.auth.scopes import drop_superuser_bypass
    from pycaret_server.db import User
    from pycaret_server.db import session as sess_mod

    _bootstrap(client)
    with sess_mod.session_factory() as db:
        user = db.query(User).filter(User.email == ADMIN_EMAIL).one()
        drop_superuser_bypass(user)
        assert user.is_superuser is False
        db.rollback()  # expires the instance; the next access reloads it
        assert user.is_superuser is False
        db.refresh(user)
        assert user.is_superuser is False
        db.expire(user)
        assert user.is_superuser is False
        user.display_name = "still root"
        db.commit()
    with sess_mod.session_factory() as db:
        assert db.query(User).filter(User.email == ADMIN_EMAIL).one().is_superuser is True


def test_bound_key_check_reads_the_x_api_key_header(client) -> None:
    from starlette.requests import Request

    from pycaret_server.api.api_keys import _mint_token
    from pycaret_server.api.deployments import _key_workspace_mismatch
    from pycaret_server.db import ApiKey, User
    from pycaret_server.db import session as sess_mod

    session = _signup(client)
    ws = client.get(f"{API}/workspaces", headers=session).json()[0]["id"]
    plaintext, prefix, digest = _mint_token()
    with sess_mod.session_factory() as db:
        user = db.query(User).filter(User.email == USER_EMAIL).one()
        db.add(ApiKey(name="k", token_hash=digest, prefix=prefix, user_id=user.id, workspace_id=ws))
        db.commit()
        for header in (b"x-api-key", b"x-pycaret-key"):
            req = Request({"type": "http", "headers": [(header, plaintext.encode())]})
            assert _key_workspace_mismatch(req, db, "another-workspace") is True
            assert _key_workspace_mismatch(req, db, ws) is False
