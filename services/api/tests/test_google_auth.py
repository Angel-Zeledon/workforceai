"""Sign in with Google: the whole flow against a mocked token endpoint + JWKS."""

from __future__ import annotations

import json
import time
from collections.abc import Generator
from datetime import UTC, datetime
from urllib.parse import parse_qs, urlparse

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
from jwt.algorithms import RSAAlgorithm
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

CLIENT_ID = "client-123.apps.googleusercontent.com"
BASE = "http://app.test"
API = "/api/v1/auth"
_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
_OTHER_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
_JWK = {**json.loads(RSAAlgorithm.to_jwk(_KEY.public_key())), "kid": "k1", "alg": "RS256"}
COOKIE = "mlflow_google_oauth"


def _id_token(nonce: str, *, key=_KEY, **over) -> str:
    now = int(time.time())
    claims = {
        "iss": "https://accounts.google.com",
        "aud": CLIENT_ID,
        "sub": "sub-1",
        "email": "ada@example.com",
        "email_verified": True,
        "name": "Ada Lovelace",
        "nonce": nonce,
        "iat": now,
        "exp": now + 600,
    }
    claims.update(over)
    return jwt.encode(claims, key, algorithm="RS256", headers={"kid": "k1"})


@pytest.fixture
def make_client(tmp_path, monkeypatch):
    def _make(*, signup: bool = True, configured: bool = True) -> Generator[TestClient]:
        db_file = tmp_path / "test.db"
        monkeypatch.setenv("PYCARET_DATABASE_URL", f"sqlite:///{db_file}")
        monkeypatch.setenv("PYCARET_JWT_SECRET", "test-secret-only-please-0123456789abcdef")
        monkeypatch.setenv("PYCARET_ARTIFACT_DIR", str(tmp_path / "artifacts"))
        monkeypatch.setenv("PYCARET_ALLOW_PUBLIC_SIGNUP", "true" if signup else "false")
        monkeypatch.setenv("PYCARET_PUBLIC_BASE_URL", BASE)
        monkeypatch.delenv("PYCARET_SMTP_HOST", raising=False)
        monkeypatch.delenv("PYCARET_REQUIRE_EMAIL_VERIFICATION", raising=False)
        for name in ("PYCARET_GOOGLE_CLIENT_ID", "PYCARET_GOOGLE_CLIENT_SECRET"):
            # apply_env_aliases() writes these into os.environ; registering
            # them here makes monkeypatch remove them again at teardown.
            monkeypatch.setenv(name, "")
            monkeypatch.delenv(name)
        if configured:
            # Through the MLFLOW_ alias mechanism, as in production.
            monkeypatch.setenv("MLFLOW_GOOGLE_CLIENT_ID", CLIENT_ID)
            monkeypatch.setenv("MLFLOW_GOOGLE_CLIENT_SECRET", "shh")
        else:
            monkeypatch.delenv("MLFLOW_GOOGLE_CLIENT_ID", raising=False)
            monkeypatch.delenv("MLFLOW_GOOGLE_CLIENT_SECRET", raising=False)
        from pycaret_server.config import apply_env_aliases, get_settings

        apply_env_aliases()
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

    return _make


@pytest.fixture
def google(monkeypatch):
    """Mock Google; ``state['claims']`` overrides the id_token claims."""
    from pycaret_server import google_auth

    state: dict = {"claims": {}, "key": _KEY, "token_status": 200, "jwks_calls": 0, "posts": []}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "www.googleapis.com":
            state["jwks_calls"] += 1
            return httpx.Response(200, json={"keys": [_JWK]})
        state["posts"].append(parse_qs(request.content.decode()))
        if state["token_status"] != 200:
            return httpx.Response(state["token_status"], json={"error": "invalid_grant"})
        token = _id_token(state["nonce"], key=state["key"], **state["claims"])
        return httpx.Response(200, json={"id_token": token})

    monkeypatch.setattr(google_auth, "_transport", httpx.MockTransport(handler))
    google_auth.clear_jwks_cache()
    yield state
    google_auth.clear_jwks_cache()


def _cookie(r: httpx.Response) -> str:
    return r.headers["set-cookie"].split(f"{COOKIE}=")[1].split(";")[0]


def _start(c: TestClient, gstate: dict, **params) -> tuple[str, str]:
    r = c.get(f"{API}/google/start", params=params, follow_redirects=False)
    assert r.status_code == 302, r.text
    q = parse_qs(urlparse(r.headers["location"]).query)
    gstate["nonce"] = q["nonce"][0]
    return q["state"][0], _cookie(r)


def _callback(c: TestClient, state: str, cookie: str | None, **extra):
    params = {"code": "auth-code", "state": state, **extra}
    cookies = {COOKIE: cookie} if cookie else {}
    return c.get(f"{API}/google/callback", params=params, cookies=cookies, follow_redirects=False)


def _error(r) -> str | None:
    return parse_qs(urlparse(r.headers["location"]).query).get("google_error", [None])[0]


def _redeem(c: TestClient, r) -> dict:
    rt = parse_qs(urlparse(r.headers["location"]).fragment)["rt"][0]
    out = c.post(f"{API}/refresh", json={"refresh_token": rt})
    assert out.status_code == 200, out.text
    return out.json()


def _users():
    from pycaret_server.db import User, get_session

    with get_session() as db:
        return list(db.scalars(select(User)))


def test_config_and_off_when_unset(make_client):
    c = next(make_client(configured=False))
    assert c.get(f"{API}/config").json()["google_enabled"] is False
    assert c.get(f"{API}/google/start", follow_redirects=False).status_code == 404


def test_happy_path_creates_user_and_signs_in(make_client, google):
    c = next(make_client())
    assert c.get(f"{API}/config").json()["google_enabled"] is True
    r = c.get(
        f"{API}/google/start",
        params={"intent": "signup", "terms": "true"},
        follow_redirects=False,
    )
    loc = urlparse(r.headers["location"])
    q = parse_qs(loc.query)
    assert loc.netloc == "accounts.google.com"
    assert q["redirect_uri"] == [f"{BASE}/api/v1/auth/google/callback"]
    assert q["code_challenge_method"] == ["S256"] and q["client_id"] == [CLIENT_ID]
    assert "HttpOnly" in r.headers["set-cookie"]
    google["nonce"] = q["nonce"][0]
    cb = _callback(c, q["state"][0], _cookie(r))
    assert cb.status_code == 302
    assert urlparse(cb.headers["location"]).path == "/auth/google/callback"
    tokens = _redeem(c, cb)
    me = c.get(f"{API}/me", headers={"Authorization": f"Bearer {tokens['access_token']}"}).json()
    assert me["email"] == "ada@example.com"
    (user,) = _users()
    assert user.email_verified_at is not None and user.password_hash is None
    assert user.terms_accepted_at is not None
    post = google["posts"][0]
    assert post["code_verifier"] and post["client_secret"] == ["shh"]
    assert google["jwks_calls"] == 1


def test_links_existing_verified_user(make_client, google):
    c = next(make_client())
    from pycaret_server.auth import hash_password
    from pycaret_server.db import User, UserIdentity, get_session

    with get_session() as db:
        db.add(
            User(
                email="ada@example.com",
                password_hash=hash_password("x" * 12),
                email_verified_at=datetime.now(UTC),
            )
        )
        db.commit()
    st, ck = _start(c, google)
    _redeem(c, _callback(c, st, ck))
    with get_session() as db:
        assert len(list(db.scalars(select(User)))) == 1
        assert db.scalar(select(UserIdentity)).subject == "sub-1"
    # the next sign-in goes through the linked subject, even with another email
    google["claims"] = {"email": "new@example.com"}
    st, ck = _start(c, google)
    _redeem(c, _callback(c, st, ck))
    assert len(_users()) == 1
    assert google["jwks_calls"] == 1  # cached across sign-ins


def test_unverified_existing_account_is_not_linked(make_client, google):
    c = next(make_client())
    from pycaret_server.auth import hash_password
    from pycaret_server.db import User, UserIdentity, get_session

    with get_session() as db:
        db.add(User(email="ada@example.com", password_hash=hash_password("x" * 12)))
        db.commit()
    st, ck = _start(c, google)
    r = _callback(c, st, ck)
    assert _error(r) == "link_unverified" and "rt=" not in r.headers["location"]
    with get_session() as db:
        assert db.scalar(select(UserIdentity)) is None


def test_google_email_not_verified_rejected(make_client, google):
    c = next(make_client())
    google["claims"] = {"email_verified": False}
    st, ck = _start(c, google, intent="signup", terms="true")
    r = _callback(c, st, ck)
    assert _error(r) == "email_unverified"
    assert "/signup" in r.headers["location"] and _users() == []


def test_state_mismatch_and_missing_cookie(make_client, google):
    c = next(make_client())
    st, ck = _start(c, google)
    assert _error(_callback(c, "other-state", ck)) == "state_invalid"
    assert _error(_callback(c, st, None)) == "state_invalid"
    _, ck2 = _start(c, google)  # a cookie from another flow
    assert _error(_callback(c, st, ck2)) == "state_invalid"
    assert _users() == []


def test_nonce_mismatch(make_client, google):
    c = next(make_client())
    st, ck = _start(c, google)
    google["nonce"] = "not-the-nonce"
    assert _error(_callback(c, st, ck)) == "state_invalid"
    assert _users() == []


@pytest.mark.parametrize(
    "over",
    [
        {"aud": "someone-else"},
        {"iss": "https://evil.example.com"},
        {"exp": int(time.time()) - 3600},
    ],
)
def test_bad_id_token_claims(make_client, google, over):
    c = next(make_client())
    google["claims"] = over
    st, ck = _start(c, google, intent="signup", terms="true")
    assert _error(_callback(c, st, ck)) == "token_invalid"
    assert _users() == []


def test_bad_signature_rejected(make_client, google):
    c = next(make_client())
    google["key"] = _OTHER_KEY
    st, ck = _start(c, google, intent="signup", terms="true")
    assert _error(_callback(c, st, ck)) == "token_invalid"
    assert _users() == []


def test_signup_disabled_creates_nothing(make_client, google):
    c = next(make_client(signup=False))
    st, ck = _start(c, google, terms="true")
    assert _error(_callback(c, st, ck)) == "signup_disabled"
    assert _users() == []


def test_signup_disabled_still_signs_in_existing(make_client, google):
    c = next(make_client(signup=False))
    from pycaret_server.db import User, get_session

    with get_session() as db:
        db.add(User(email="ada@example.com", email_verified_at=datetime.now(UTC)))
        db.commit()
    st, ck = _start(c, google)
    _redeem(c, _callback(c, st, ck))


def test_new_account_requires_terms(make_client, google):
    c = next(make_client())
    st, ck = _start(c, google, intent="signup")
    assert _error(_callback(c, st, ck)) == "terms_required"


def test_token_endpoint_failure_and_cancel(make_client, google):
    c = next(make_client())
    google["token_status"] = 400
    st, ck = _start(c, google)
    assert _error(_callback(c, st, ck)) == "exchange_failed"
    st, ck = _start(c, google)
    r = c.get(
        f"{API}/google/callback",
        params={"error": "access_denied", "state": st},
        cookies={COOKIE: ck},
        follow_redirects=False,
    )
    assert _error(r) == "cancelled"
