"""Temporary demo accounts (``POST /api/v1/auth/demo``, ``pycaret_server/demo.py``)."""

from __future__ import annotations

import sqlite3
from collections.abc import Generator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, func, select
from sqlalchemy.orm import sessionmaker
from starlette.websockets import WebSocketDisconnect

import pycaret_server

_SERVER_ROOT = Path(pycaret_server.__file__).resolve().parents[1]
PW = "correct-horse-battery"
DEMO = "/api/v1/auth/demo"
BODY = {"accept_terms": True}


def _make_client(tmp_path, monkeypatch, **env: str) -> Generator[TestClient]:
    db_file = tmp_path / "test.db"
    base = {
        "PYCARET_DATABASE_URL": f"sqlite:///{db_file}",
        "PYCARET_JWT_SECRET": "test-secret-only-please",
        "PYCARET_ARTIFACT_DIR": str(tmp_path / "artifacts"),
        "PYCARET_ALLOW_PUBLIC_SIGNUP": "true",
        "PYCARET_DEMO_ENABLED": "true",
        "PYCARET_RATE_LIMIT_DEMO_IP": "0",
        "PYCARET_DEMO_MAX_PER_IP": "1",  # the strict rule; shared networks have their own test
    }
    for k, v in {**base, **env}.items():
        monkeypatch.setenv(k, v)

    from pycaret_server.config import get_settings

    get_settings.cache_clear()
    from pycaret_server.db import session as sess_mod

    engine = create_engine(
        f"sqlite:///{db_file}", connect_args={"check_same_thread": False}, future=True
    )

    # Enforce foreign keys like Postgres does, so the purge's cascades and
    # RESTRICT references are exercised for real.
    @event.listens_for(engine, "connect")
    def _fk_on(dbapi_conn, _record):  # noqa: ANN001
        dbapi_conn.execute("PRAGMA foreign_keys=ON")

    sess_mod.engine = engine
    sess_mod.session_factory = sessionmaker(
        bind=engine, autocommit=False, autoflush=False, expire_on_commit=False
    )
    from pycaret_server.app import create_app
    from pycaret_server.db import Base

    Base.metadata.create_all(engine)
    with TestClient(create_app()) as c:
        yield c
    get_settings.cache_clear()


@pytest.fixture
def client(tmp_path, monkeypatch) -> Generator[TestClient]:
    yield from _make_client(tmp_path, monkeypatch)


def _db():
    from pycaret_server.db import session as sess_mod

    return sess_mod.session_factory()


def _auth(pair: dict) -> dict[str, str]:
    return {"Authorization": f"Bearer {pair['access_token']}"}


def _start(client: TestClient, **headers: str) -> dict:
    r = client.post(DEMO, json=BODY, headers=headers)
    assert r.status_code == 201, r.text
    return r.json()


def _expire(user_id: str, *, ago: timedelta = timedelta(minutes=1)) -> None:
    from pycaret_server.db import User

    with _db() as db:
        db.get(User, user_id).demo_expires_at = datetime.now(UTC) - ago
        db.commit()


def _me(client: TestClient, pair: dict) -> dict:
    r = client.get("/api/v1/auth/me", headers=_auth(pair))
    assert r.status_code == 200, r.text
    return r.json()


# ------------------------------------------------------------------ creation


def test_disabled_by_default(tmp_path, monkeypatch) -> None:
    for c in _make_client(tmp_path, monkeypatch, PYCARET_DEMO_ENABLED="false"):
        assert c.get("/api/v1/auth/config").json()["demo_enabled"] is False
        assert c.post(DEMO, json=BODY).status_code == 404


def test_config_advertises_demo(client) -> None:
    assert client.get("/api/v1/auth/config").json()["demo_enabled"] is True


def test_terms_must_be_accepted(client) -> None:
    assert client.post(DEMO, json={}).status_code == 422
    assert client.post(DEMO, json={"accept_terms": 1}).status_code == 422


def test_create_signs_in_with_seeded_project(client) -> None:
    before = datetime.now(UTC)
    body = _start(client)
    assert body["token_type"] == "bearer"
    info = body["demo"]
    expires = datetime.fromisoformat(info["expires_at"])
    expires = expires if expires.tzinfo else expires.replace(tzinfo=UTC)
    assert timedelta(hours=71, minutes=59) < expires - before <= timedelta(hours=72, minutes=1)

    me = _me(client, body)
    assert me["is_demo"] is True
    assert me["email"].startswith("demo-") and me["email"].endswith("@demo.invalid")
    assert me["email_verified_at"] is not None
    assert me["email_verification_pending"] is False
    assert me["is_superuser"] is False
    assert me["demo_expires_at"] is not None

    wss = client.get("/api/v1/workspaces", headers=_auth(body)).json()
    assert [w["id"] for w in wss] == [info["workspace_id"]]
    assert info["project_id"] and info["pipeline_spec_id"]
    proj = client.get(
        f"/api/v1/workspaces/{info['workspace_id']}/projects/{info['project_id']}",
        headers=_auth(body),
    )
    assert proj.status_code == 200, proj.text
    assert proj.json()["name"] == "Customer churn"
    spec = client.get(f"/api/v1/pipeline-specs/{info['pipeline_spec_id']}", headers=_auth(body))
    assert spec.status_code == 200
    # Nothing is trained synchronously.
    from pycaret_server.db import Run

    with _db() as db:
        assert db.scalar(select(func.count()).select_from(Run)) == 0


def test_demo_has_no_password_login(client) -> None:
    from pycaret_server.db import User

    body = _start(client)
    email = _me(client, body)["email"]
    with _db() as db:
        assert db.scalar(select(User.password_hash).where(User.email == email)) is None
    r = client.post("/api/v1/auth/login", json={"email": email, "password": PW})
    assert r.status_code in (401, 422)


def test_regular_users_are_untouched(client) -> None:
    r = client.post(
        "/api/v1/auth/signup",
        json={"email": "ada@example.com", "password": PW, "accept_terms": True},
    )
    assert r.status_code == 201, r.text
    pair = r.json()
    me = _me(client, pair)
    assert me["is_demo"] is False and me["demo_expires_at"] is None
    key = client.post("/api/v1/auth/api-keys", json={"name": "ci", "scopes": ["read"]}, headers=_auth(pair))
    assert key.status_code == 201, key.text


# ---------------------------------------------------------- one per network


def test_same_ip_gets_409(client) -> None:
    _start(client)
    r = client.post(DEMO, json=BODY)
    assert r.status_code == 409
    assert r.json()["detail"] == {
        "code": "demo_already_used",
        "message": "This network already started many demos recently. "
        "Create a free evaluation account with your email to keep going.",
    }


def test_a_shared_network_gets_several_demos_then_a_wait(tmp_path, monkeypatch) -> None:
    """Offices and carrier NAT share one IP: the limit is a count per window, not a ban."""
    from pycaret_server.db import DemoGrant

    for c in _make_client(tmp_path, monkeypatch, PYCARET_DEMO_MAX_PER_IP="3"):
        for _ in range(3):
            _start(c)
        r = c.post(DEMO, json=BODY)
        assert r.status_code == 409 and r.json()["detail"]["code"] == "demo_already_used"
        assert "evaluation account" in r.json()["detail"]["message"]
        with _db() as db:
            rows = db.scalars(select(DemoGrant)).all()
            assert len(rows) == 3 and len({g.ip_hash for g in rows}) == 3
            # One slot leaves the window: the network can start one more demo.
            rows[0].created_at = datetime.now(UTC) - timedelta(days=2)
            db.commit()
        _start(c)
        assert c.post(DEMO, json=BODY).status_code == 409


def test_only_an_hmac_of_the_ip_is_stored(client) -> None:
    from pycaret_server.db import DemoGrant
    from pycaret_server.demo import ip_hash

    _start(client)
    with _db() as db:
        rows = db.scalars(select(DemoGrant)).all()
    assert len(rows) == 1
    assert rows[0].ip_hash == ip_hash("testclient")
    assert "testclient" not in rows[0].ip_hash
    assert len(rows[0].ip_hash) == 64
    # Keyed: a plain SHA-256 of the address would be guessable.
    import hashlib

    assert rows[0].ip_hash != hashlib.sha256(b"testclient").hexdigest()


def test_untrusted_forwarded_for_cannot_dodge_the_rule(client) -> None:
    _start(client, **{"X-Forwarded-For": "203.0.113.1"})
    r = client.post(DEMO, json=BODY, headers={"X-Forwarded-For": "198.51.100.7"})
    assert r.status_code == 409
    assert r.json()["detail"]["code"] == "demo_already_used"


def test_trusted_proxy_hops(tmp_path, monkeypatch) -> None:
    env = {"PYCARET_TRUST_FORWARDED_FOR": "true", "PYCARET_FORWARDED_FOR_HOPS": "1"}
    for c in _make_client(tmp_path, monkeypatch, **env):
        _start(c, **{"X-Forwarded-For": "203.0.113.1"})
        # Another real client behind the same proxy gets its own demo.
        _start(c, **{"X-Forwarded-For": "198.51.100.7"})
        # A client prepending a fake address still resolves to its real one.
        spoof = c.post(DEMO, json=BODY, headers={"X-Forwarded-For": "192.0.2.9, 203.0.113.1"})
        assert spoof.status_code == 409
        # The same IPv6 /64 is one network.
        _start(c, **{"X-Forwarded-For": "2001:db8:1:2::1"})
        again = c.post(DEMO, json=BODY, headers={"X-Forwarded-For": "2001:db8:1:2::abcd"})
        assert again.status_code == 409


def test_two_hops_use_the_second_entry_from_the_right(tmp_path, monkeypatch) -> None:
    env = {"PYCARET_TRUST_FORWARDED_FOR": "true", "PYCARET_FORWARDED_FOR_HOPS": "2"}
    for c in _make_client(tmp_path, monkeypatch, **env):
        _start(c, **{"X-Forwarded-For": "203.0.113.1, 10.0.0.2"})
        r = c.post(DEMO, json=BODY, headers={"X-Forwarded-For": "6.6.6.6, 203.0.113.1, 10.0.0.9"})
        assert r.status_code == 409


def test_grant_is_reusable_after_the_window(client) -> None:
    from pycaret_server.db import DemoGrant

    _start(client)
    with _db() as db:
        g = db.scalars(select(DemoGrant)).one()
        g.created_at = datetime.now(UTC) - timedelta(days=366)
        db.commit()
    _start(client)
    with _db() as db:
        assert db.scalar(select(func.count()).select_from(DemoGrant)) == 1


def test_global_hourly_cap(tmp_path, monkeypatch) -> None:
    env = {"PYCARET_TRUST_FORWARDED_FOR": "true", "PYCARET_DEMO_MAX_PER_HOUR": "1"}
    for c in _make_client(tmp_path, monkeypatch, **env):
        _start(c, **{"X-Forwarded-For": "203.0.113.1"})
        r = c.post(DEMO, json=BODY, headers={"X-Forwarded-For": "198.51.100.7"})
        assert r.status_code == 429
        assert r.json()["detail"]["code"] == "demo_capacity"
        assert r.headers["Retry-After"]


def test_per_ip_request_limit(tmp_path, monkeypatch) -> None:
    for c in _make_client(tmp_path, monkeypatch, PYCARET_RATE_LIMIT_DEMO_IP="2"):
        codes = [c.post(DEMO, json=BODY).status_code for _ in range(3)]
        assert codes == [201, 409, 429]


# -------------------------------------------------------------------- expiry


def _expired_code(r) -> str:
    assert r.status_code == 401, r.text
    return r.json()["detail"]["code"]


def test_expired_demo_is_refused_on_bearer_routes(client) -> None:
    body = _start(client)
    me = _me(client, body)
    _expire(me["id"])
    assert _expired_code(client.get("/api/v1/workspaces", headers=_auth(body))) == "demo_expired"
    assert _expired_code(client.get("/api/v1/auth/me", headers=_auth(body))) == "demo_expired"


def test_expired_demo_cannot_refresh(client) -> None:
    from pycaret_server.db import Session as UserSession

    body = _start(client)
    _expire(_me(client, body)["id"])
    r = client.post("/api/v1/auth/refresh", json={"refresh_token": body["refresh_token"]})
    assert _expired_code(r) == "demo_expired"
    with _db() as db:
        assert all(s.revoked_at is not None for s in db.scalars(select(UserSession)))
    # Another tab presenting the same (now revoked) token learns the same.
    r = client.post("/api/v1/auth/refresh", json={"refresh_token": body["refresh_token"]})
    assert _expired_code(r) == "demo_expired"


def test_demo_session_never_outlives_the_demo(client) -> None:
    from pycaret_server.db import Session as UserSession
    from pycaret_server.db import User

    body = _start(client)
    with _db() as db:
        s = db.scalars(select(UserSession)).one()
        u = db.get(User, s.user_id)
        assert s.expires_at.replace(tzinfo=UTC) <= u.demo_expires_at.replace(tzinfo=UTC)
    r = client.post("/api/v1/auth/refresh", json={"refresh_token": body["refresh_token"]})
    assert r.status_code == 200


def test_expired_demo_cannot_log_in(client) -> None:
    from pycaret_server.auth import hash_password
    from pycaret_server.db import User

    body = _start(client)
    me = _me(client, body)
    # A real demo has no password and a reserved address login refuses; give
    # this one both, to prove the login path checks expiry on its own.
    with _db() as db:
        u = db.get(User, me["id"])
        u.password_hash = hash_password(PW)
        u.email = "demo-login@example.com"
        db.commit()
    creds = {"email": "demo-login@example.com", "password": PW}
    assert client.post("/api/v1/auth/login", json=creds).status_code == 200
    _expire(me["id"])
    r = client.post("/api/v1/auth/login", json=creds)
    assert _expired_code(r) == "demo_expired"


def test_expired_demo_api_key_is_refused(client) -> None:
    import hashlib

    from pycaret_server.db import ApiKey

    body = _start(client)
    me = _me(client, body)
    with _db() as db:
        db.add(
            ApiKey(
                user_id=me["id"],
                name="smuggled",
                prefix="pck_test",
                token_hash=hashlib.sha256(b"pck_demo_key").hexdigest(),
            )
        )
        db.commit()
    assert (
        client.get("/api/v1/workspaces", headers={"X-API-Key": "pck_demo_key"}).status_code == 200
    )
    _expire(me["id"])
    r = client.get("/api/v1/workspaces", headers={"X-API-Key": "pck_demo_key"})
    assert _expired_code(r) == "demo_expired"


def test_expired_demo_websocket_is_closed(client) -> None:
    body = _start(client)
    _expire(_me(client, body)["id"])
    with pytest.raises(WebSocketDisconnect) as exc:
        with client.websocket_connect(f"/api/v1/runs/nope/events/ws?token={body['access_token']}"):
            pass
    assert exc.value.code == 4401


# -------------------------------------------------------------- restrictions


def test_every_restricted_route_exists() -> None:
    from pycaret_server.app import create_app
    from pycaret_server.demo import RESTRICTED_ROUTES

    app = create_app()
    present = {
        (m, getattr(r, "path", "").removeprefix("/api/v1"))
        for r in app.routes
        for m in getattr(r, "methods", None) or ()
    }
    missing = [k for k in RESTRICTED_ROUTES if k not in present]
    assert missing == []


def test_every_demo_limit_names_a_reason_the_web_app_explains() -> None:
    """A demo limit read as "You do not have permission" plus an English sentence."""
    import json
    import re
    from pathlib import Path

    from pycaret_server import demo

    root = Path(__file__).resolve().parents[1] / "pycaret_server"
    locales = Path(__file__).resolve().parents[3] / "apps" / "web" / "src" / "i18n" / "locales"
    known = {
        lang: json.loads((locales / lang / "errors.json").read_text(encoding="utf8"))["demo"]
        for lang in ("en", "es")
    }
    limits = [*demo.RESTRICTED_ROUTES.values(), *(why for _, _, why in demo.RESTRICTED_PREFIXES)]
    used = {demo.restricted(limit).detail["reason"] for limit in limits}
    for path in root.rglob("*.py"):
        used |= set(re.findall(r'\b_?Limit\(\s*"([a-z_]+)"', path.read_text(encoding="utf8")))
    assert len(used) > 35 and None not in used
    for lang, texts in known.items():
        assert not used - set(texts), f"{lang}: no text for {used - set(texts)}"
    big = demo.restricted(demo.Limit("dataset_limit", "at most 5", limit=5))
    assert big.detail == {
        "code": "demo_restricted", "message": "at most 5", "reason": "dataset_limit", "limit": 5,
    }


def _restricted(r) -> None:
    assert r.status_code == 403, r.text
    assert r.json()["detail"]["code"] == "demo_restricted"
    assert r.json()["detail"]["message"]


_RESTRICTED_CALLS = [
    ("POST", "/auth/api-keys", {"name": "ci", "scopes": ["read"]}),
    ("POST", "/projects/{project}/autofe-jobs", {"data_source_id": "x", "target": "y"}),
    ("PUT", "/auth/me/notifications", {"run_finished": True}),
    ("POST", "/workspaces", {"name": "another"}),
    ("POST", "/workspaces/{ws}/members", {"email": "x@example.com", "role": "member"}),
    ("POST", "/projects/{project}/members", {"user_id": "u", "role": "viewer"}),
    ("POST", "/workspaces/{ws}/connections", {"name": "pg", "kind": "postgres"}),
    ("POST", "/workspaces/{ws}/data-sources", {"name": "s3", "kind": "s3", "config": {}}),
    ("POST", "/workspaces/{ws}/data-sources/from-connection", {}),
    ("POST", "/workspaces/{ws}/data-sources/from-url", {"url": "https://example.com/a.csv"}),
    ("POST", "/workspaces/{ws}/secrets", {"name": "k", "value": "v"}),
    ("POST", "/workspaces/{ws}/git-repositories", {}),
    ("PUT", "/workspaces/{ws}/llm/settings", {"provider": "anthropic"}),
    ("POST", "/workspaces/{ws}/llm/test-connection", {}),
    ("POST", "/llm/suggest-pipeline", {}),
    ("POST", "/llm/analyze-dataset", {}),
    ("POST", "/workspaces/{ws}/external-deployments", {}),
    ("POST", "/workspaces/{ws}/webhooks", {"url": "https://example.com", "events": []}),
    ("POST", "/workspaces/{ws}/alert-rules", {}),
    ("POST", "/workspaces/{ws}/schedules", {}),
    ("POST", "/notebooks/nb/sessions", {}),
    ("POST", "/workspaces/{ws}/billing/checkout", {"plan": "pro"}),
]


def test_restricted_actions(client) -> None:
    body = _start(client)
    info = body["demo"]
    for method, path, json in _RESTRICTED_CALLS:
        url = "/api/v1" + path.format(ws=info["workspace_id"], project=info["project_id"])
        r = client.request(method, url, json=json, headers=_auth(body))
        assert r.status_code == 403, (method, path, r.text)
        assert r.json()["detail"]["code"] == "demo_restricted", (method, path)


def test_demo_deployments_stay_in_app(client) -> None:
    from pycaret_server.api.deployments import _validated_auth_mode
    from pycaret_server.db import User

    body = _start(client)
    me = _me(client, body)
    with _db() as db:
        user = db.get(User, me["id"])
        ws = body["demo"]["workspace_id"]
        for mode in ("public", "api-key"):
            with pytest.raises(Exception) as exc:
                _validated_auth_mode(db, user, ws, {"auth_mode": mode})
            assert exc.value.detail["code"] == "demo_restricted"
        assert _validated_auth_mode(db, user, ws, {"auth_mode": "workspace"}) == "workspace"


def test_workspace_deployment_mode_is_not_refused_by_the_policy(client) -> None:
    body = _start(client)
    r = client.post(
        "/api/v1/pipelines/nope/deployments",
        json={"endpoint_slug": "x", "auth_mode": "workspace"},
        headers=_auth(body),
    )
    assert r.status_code == 404  # reaches the route: only the missing pipeline stops it


def _csv(n_bytes: int) -> bytes:
    head = b"a,b\n"
    row = b"1,2\n"
    return head + row * max(1, (n_bytes - len(head)) // len(row))


def test_upload_size_cap(tmp_path, monkeypatch) -> None:
    for c in _make_client(tmp_path, monkeypatch, PYCARET_DEMO_MAX_UPLOAD_BYTES="2000"):
        body = _start(c)
        url = f"/api/v1/workspaces/{body['demo']['workspace_id']}/data-sources/upload"
        small = c.post(
            url,
            headers=_auth(body),
            files={"file": ("s.csv", _csv(400), "text/csv")},
            data={"name": "small"},
        )
        assert small.status_code == 201, small.text
        big = c.post(
            url,
            headers=_auth(body),
            files={"file": ("b.csv", _csv(5000), "text/csv")},
            data={"name": "big"},
        )
        _restricted(big)


def test_upload_size_cap_without_content_length(client) -> None:
    from pycaret_server.billing.plans import check_dataset_upload
    from pycaret_server.config import get_settings
    from pycaret_server.demo import RESTRICTED_CODE

    body = _start(client)
    with _db() as db, pytest.raises(Exception) as exc:
        check_dataset_upload(
            db, body["demo"]["workspace_id"], get_settings().demo_max_upload_bytes + 1
        )
    assert exc.value.detail["code"] == RESTRICTED_CODE


def test_dataset_count_cap(tmp_path, monkeypatch) -> None:
    for c in _make_client(tmp_path, monkeypatch, PYCARET_DEMO_MAX_DATASETS="2"):
        body = _start(c)  # the seeded sample is dataset 1
        url = f"/api/v1/workspaces/{body['demo']['workspace_id']}/data-sources/upload"
        files = {"file": ("s.csv", _csv(200), "text/csv")}
        assert (
            c.post(url, headers=_auth(body), files=files, data={"name": "two"}).status_code == 201
        )
        files = {"file": ("t.csv", _csv(200), "text/csv")}
        _restricted(c.post(url, headers=_auth(body), files=files, data={"name": "three"}))


def _submit(client: TestClient, body: dict):
    info = body["demo"]
    exps = client.get(
        f"/api/v1/projects/{info['project_id']}/experiments", headers=_auth(body)
    ).json()
    return client.post(
        f"/api/v1/experiments/{exps[0]['id']}/runs",
        json={"plan": "setup", "sklearn_dataset": "iris", "target": "target"},
        headers=_auth(body),
    )


def test_run_budget(client) -> None:
    from pycaret_server.config import get_settings
    from pycaret_server.db import User

    body = _start(client)
    me = _me(client, body)
    with _db() as db:
        db.get(User, me["id"]).demo_runs_used = get_settings().demo_max_runs
        db.commit()
    r = _submit(client, body)
    _restricted(r)
    assert "training runs" in r.json()["detail"]["message"]


def test_one_training_at_a_time(client) -> None:
    from pycaret_server.db import Experiment, Project, Run

    body = _start(client)
    me = _me(client, body)
    with _db() as db:
        exp = db.scalar(
            select(Experiment).join(Project).where(Project.id == body["demo"]["project_id"])
        )
        db.add(Run(experiment_id=exp.id, status="running", created_by=me["id"], snapshot={}))
        db.commit()
    r = _submit(client, body)
    _restricted(r)
    assert "one model at a time" in r.json()["detail"]["message"]


def test_claim_spends_the_budget_once_per_training(client) -> None:
    from pycaret_server.db import User
    from pycaret_server.demo import claim_training

    body = _start(client)
    me = _me(client, body)
    with _db() as db:
        assert claim_training(db, body["demo"]["workspace_id"]) is True
        db.commit()
        assert db.get(User, me["id"]).demo_runs_used == 1


def test_mail_to_reserved_domains_is_never_sent(monkeypatch) -> None:
    from pycaret_server import mailer
    from pycaret_server.config import get_settings

    monkeypatch.setenv("PYCARET_SMTP_HOST", "smtp.example.com")
    get_settings.cache_clear()
    sent: list[object] = []
    monkeypatch.setattr(mailer, "deliver", lambda msg: sent.append(msg))
    try:
        assert mailer.send_email("demo-1@demo.invalid", "s", "t", "<p>t</p>") is False
        assert mailer.send_email("ada@example.com", "s", "t", "<p>t</p>") is True
    finally:
        get_settings.cache_clear()
    assert len(sent) == 1


# --------------------------------------------------------------------- purge


def _count(db, model) -> int:
    return int(db.scalar(select(func.count()).select_from(model)) or 0)


def test_purge_cascades_and_keeps_the_grant(tmp_path, monkeypatch) -> None:
    env = {"PYCARET_TRUST_FORWARDED_FOR": "true"}
    for c in _make_client(tmp_path, monkeypatch, **env):
        from pycaret_server import db as dbm
        from pycaret_server.demo import purge_expired

        old = _start(c, **{"X-Forwarded-For": "203.0.113.1"})
        fresh = _start(c, **{"X-Forwarded-For": "198.51.100.7"})
        recent = _start(c, **{"X-Forwarded-For": "192.0.2.5"})
        url = f"/api/v1/workspaces/{old['demo']['workspace_id']}/data-sources/upload"
        up = c.post(
            url,
            headers=_auth(old),
            files={"file": ("s.csv", _csv(300), "text/csv")},
            data={"name": "mine"},
        )
        assert up.status_code == 201, up.text
        stored = up.json()["config"]["path"]
        from pycaret_server.datasources.uploads import local_file

        local = local_file(stored)
        assert local is not None and local.exists()
        signup = c.post(
            "/api/v1/auth/signup",
            json={"email": "ada@example.com", "password": PW, "accept_terms": True},
        )
        assert signup.status_code == 201

        old_id = _me(c, old)["id"]
        _expire(old_id, ago=timedelta(days=4))  # past the 3-day grace
        _expire(_me(c, recent)["id"], ago=timedelta(days=1))  # expired, within grace

        with _db() as db:
            ws_before = _count(db, dbm.Workspace)
            assert purge_expired(db) == 1

        with _db() as db:
            assert db.get(dbm.User, old_id) is None
            assert db.get(dbm.Workspace, old["demo"]["workspace_id"]) is None
            assert _count(db, dbm.Workspace) == ws_before - 1
            for model in (dbm.Project, dbm.Experiment, dbm.PipelineSpec, dbm.Dataset):
                left = db.scalars(select(model)).all()
                assert all(getattr(row, "created_by", None) != old_id for row in left), (
                    model.__name__
                )
            assert (
                db.scalar(
                    select(func.count())
                    .select_from(dbm.DataSource)
                    .where(dbm.DataSource.workspace_id == old["demo"]["workspace_id"])
                )
                == 0
            )
            for model in (dbm.Session, dbm.WorkspaceMember):
                assert all(row.user_id != old_id for row in db.scalars(select(model)))
            # The network stays barred: the grant outlives the account.
            assert _count(db, dbm.DemoGrant) == 3
            # Others are untouched.
            assert db.scalar(select(dbm.User).where(dbm.User.email == "ada@example.com"))
            assert db.get(dbm.User, _me(c, fresh)["id"]) is not None
        assert not local.exists()
        # Bundled sample CSVs are never deleted.
        from pycaret_server.api.sample_data import _datasets_dir

        assert (_datasets_dir() / "employee.csv").exists()
        again = c.post(DEMO, json=BODY, headers={"X-Forwarded-For": "203.0.113.1"})
        assert again.status_code == 409


def test_purge_forgets_grants_after_the_window(client) -> None:
    from pycaret_server.db import DemoGrant
    from pycaret_server.demo import purge_expired

    _start(client)
    with _db() as db:
        db.scalars(select(DemoGrant)).one().created_at = datetime.now(UTC) - timedelta(days=400)
        db.commit()
        purge_expired(db)
        assert _count(db, DemoGrant) == 0


def test_purge_falls_back_to_anonymising(client) -> None:
    """A demo that created rows in someone else's workspace is deactivated, not deleted."""
    from pycaret_server.db import Project, User, Workspace, WorkspaceMember
    from pycaret_server.demo import purge_expired

    owner = client.post(
        "/api/v1/auth/signup",
        json={"email": "ada@example.com", "password": PW, "accept_terms": True},
    ).json()
    owner_ws = client.get("/api/v1/workspaces", headers=_auth(owner)).json()[0]["id"]
    body = _start(client)
    demo_id = _me(client, body)["id"]
    with _db() as db:
        db.add(WorkspaceMember(workspace_id=owner_ws, user_id=demo_id, role="member"))
        db.add(Project(workspace_id=owner_ws, name="by demo", created_by=demo_id))
        db.commit()
    _expire(demo_id, ago=timedelta(days=10))
    with _db() as db:
        assert purge_expired(db) == 1
        u = db.get(User, demo_id)
        assert u is not None and u.is_active is False
        assert u.email == f"deleted-{demo_id}@invalid"
        assert db.get(Workspace, body["demo"]["workspace_id"]) is None
        assert db.get(Workspace, owner_ws) is not None
        assert db.scalar(select(WorkspaceMember).where(WorkspaceMember.user_id == demo_id)) is None


def test_purge_job_is_scheduled(client) -> None:
    from pycaret_server.scheduler import DEMO_PURGE_JOB_ID, get_scheduler

    assert get_scheduler().get_job(DEMO_PURGE_JOB_ID) is not None


# ----------------------------------------------------------------- migration


def test_migration_is_the_single_head(tmp_path, monkeypatch) -> None:
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    from pycaret_server.db.bootstrap import _run_alembic

    cfg = Config(str(_SERVER_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(_SERVER_ROOT / "pycaret_server" / "migrations"))
    script = ScriptDirectory.from_config(cfg)
    assert len(script.get_heads()) == 1
    assert script.get_revision("c8f4d2a6e9b1").down_revision == "c9a4e1f7b305"

    db_file = tmp_path / "mig.db"
    url = f"sqlite:///{db_file}"
    monkeypatch.setenv("ALEMBIC_URL", url)
    _run_alembic("upgrade", "c9a4e1f7b305", url=url)
    con = sqlite3.connect(db_file)
    con.execute(
        "INSERT INTO users (id, email, is_active, is_superuser, token_version, created_at, "
        "updated_at) VALUES ('u1', 'old@example.com', 1, 1, 0, '2026-11-01 00:00:00', "
        "'2026-11-01 00:00:00')"
    )
    con.commit()
    con.close()
    _run_alembic("upgrade", "head", url=url)
    con = sqlite3.connect(db_file)
    row = con.execute("SELECT is_demo, demo_runs_used FROM users WHERE id = 'u1'").fetchone()
    tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    con.close()
    assert tuple(row) == (0, 0)
    assert "demo_grants" in tables
    _run_alembic("downgrade", "c9a4e1f7b305", url=url)
    con = sqlite3.connect(db_file)
    cols = {r[1] for r in con.execute("PRAGMA table_info(users)")}
    tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    con.close()
    assert "is_demo" not in cols and "demo_grants" not in tables


def test_demo_can_use_the_gallery_and_synthetic_copies(client) -> None:
    """Fetching a URL is blocked for a demo; built-in samples and copies are not."""
    body = _start(client)
    ws = body["demo"]["workspace_id"]
    r = client.post(
        f"/api/v1/workspaces/{ws}/data-sources/from-gallery",
        json={"sample_id": "two_moons"},
        headers=_auth(body),
    )
    assert r.status_code == 201, r.text
    r2 = client.post(
        f"/api/v1/data-sources/{r.json()['id']}/synthetic",
        json={"rows": 200},
        headers=_auth(body),
    )
    assert r2.status_code == 201, r2.text
    assert r2.json()["name"].endswith("(synthetic)")
