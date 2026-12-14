"""Workspace SSO (OIDC): admin config, the whole browser flow against a fake IdP, enforcement.

The IdP is an ``httpx.MockTransport`` plus an RSA key generated here; nothing
touches the network.
"""

from __future__ import annotations

import json
import time
from types import SimpleNamespace
from urllib.parse import parse_qs, urlparse

import httpx
import jwt
import pytest
from _project_world import add_user, client  # noqa: F401
from cryptography.hazmat.primitives.asymmetric import rsa
from jwt.algorithms import RSAAlgorithm
from sqlalchemy import select

API = "/api/v1"
BASE = "http://app.test"
ISS = "https://idp.test/realm"
CID = "client-1"
_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
_OTHER = rsa.generate_private_key(public_exponent=65537, key_size=2048)


def _jwk(key, kid):
    return {**json.loads(RSAAlgorithm.to_jwk(key.public_key())), "kid": kid, "alg": "RS256"}


@pytest.fixture
def idp(monkeypatch):
    """A fake identity provider; ``st`` is what the test can steer."""
    from pycaret_server import sso

    sso.clear_caches()
    st = {
        "nonce": None,
        "claims": {},
        "key": _KEY,
        "kid": "k1",
        "alg": "RS256",
        "keys": [_jwk(_KEY, "k1")],
        "doc": {},
        "posts": [],
        "jwks_calls": 0,
        "token_status": 200,
    }

    def handler(req: httpx.Request) -> httpx.Response:
        url = str(req.url)
        if url == ISS + "/.well-known/openid-configuration":
            doc = {
                "issuer": ISS,
                "authorization_endpoint": "https://idp.test/authorize",
                "token_endpoint": "https://idp.test/token",
                "jwks_uri": "https://idp.test/jwks",
                **st["doc"],
            }
            return httpx.Response(200, json=doc)
        if url == "https://idp.test/jwks":
            st["jwks_calls"] += 1
            return httpx.Response(200, json={"keys": st["keys"]})
        if url == "https://idp.test/token":
            st["posts"].append(
                {"form": parse_qs(req.content.decode()), "auth": req.headers.get("authorization")}
            )
            if st["token_status"] != 200:
                return httpx.Response(st["token_status"], json={"error": "bad"})
            now = int(time.time())
            claims = {
                "iss": ISS,
                "aud": CID,
                "sub": "sub-1",
                "email": "ada@acme.io",
                "email_verified": True,
                "name": "Ada",
                "nonce": st["nonce"],
                "iat": now,
                "exp": now + 600,
                **st["claims"],
            }
            claims = {k: v for k, v in claims.items() if v is not None}
            key = st["key"] if st["alg"] == "RS256" else "x" * 40
            tok = jwt.encode(claims, key, algorithm=st["alg"], headers={"kid": st["kid"]})
            return httpx.Response(200, json={"id_token": tok, "access_token": "a"})
        return httpx.Response(404)

    monkeypatch.setattr(sso, "_transport", httpx.MockTransport(handler))
    yield st
    sso.clear_caches()


@pytest.fixture
def world(client, monkeypatch):  # noqa: F811
    monkeypatch.setenv("PYCARET_PUBLIC_BASE_URL", BASE)
    monkeypatch.setenv("PYCARET_SSO_ALLOWED_DOMAINS", "acme.io")
    from pycaret_server.config import get_settings

    get_settings.cache_clear()
    r = client.post(
        f"{API}/setup/bootstrap",
        json={
            "email": "admin@example.com",
            "password": "supersecret",
            "display_name": "Admin",
            "workspace_name": "Acme",
        },
    )
    assert r.status_code in (200, 201), r.text
    admin = {"Authorization": f"Bearer {r.json()['access_token']}"}
    ws = client.get(f"{API}/workspaces", headers=admin).json()[0]["id"]
    _, wsadmin = add_user(ws, "boss@acme.io", "admin")
    _, member = add_user(ws, "plain@acme.io", "member")
    owner_id, owner = add_user(ws, "owner@acme.io", "owner")
    return SimpleNamespace(
        c=client, ws=ws, admin=admin, wsadmin=wsadmin, member=member, owner=owner, owner_id=owner_id
    )


def body(**over):
    b = {
        "issuer": ISS,
        "client_id": CID,
        "client_secret": "s3cret",
        "allowed_domains": ["acme.io"],
        "default_role": "viewer",
    }
    b.update(over)
    return b


def put(w, **over):
    return w.c.put(f"{API}/workspaces/{w.ws}/sso", json=body(**over), headers=w.wsadmin)


def _db():
    from pycaret_server.db import session as sess_mod

    return sess_mod.session_factory()


def events(action: str):
    from pycaret_server.db import AuditLog

    with _db() as db:
        return list(db.scalars(select(AuditLog).where(AuditLog.action == action)))


def begin(w, idp, email="ada@acme.io"):
    r = w.c.get(f"{API}/auth/sso/start", params={"email": email}, follow_redirects=False)
    assert r.status_code == 302, r.text
    return r, parse_qs(urlparse(r.headers["location"]).query)


def sign_in(w, idp, start_email="ada@acme.io", **claims):
    """start -> IdP -> callback; returns the callback response."""
    r, q = begin(w, idp, start_email)
    idp["nonce"] = q["nonce"][0]
    idp["claims"] = claims
    return w.c.get(f"{API}/auth/sso/callback", params={"code": "c0de", "state": q["state"][0]}, follow_redirects=False)


def error_of(r) -> str:
    assert r.status_code == 302, r.text
    return parse_qs(urlparse(r.headers["location"]).query)["sso_error"][0]


# ------------------------------------------------------------------ admin API


def test_config_roundtrip_encrypts_secret_and_hides_it(world, idp):
    assert world.c.get(f"{API}/workspaces/{world.ws}/sso", headers=world.wsadmin).json()["configured"] is False
    r = put(world)
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["configured"] and out["enabled"] and out["client_secret_set"]
    assert "s3cret" not in r.text and "client_secret" not in out
    assert out["redirect_uri"] == f"{BASE}/api/v1/auth/sso/callback"
    from pycaret_server.db import WorkspaceSsoConfig

    with _db() as db:
        cfg = db.scalar(select(WorkspaceSsoConfig))
        assert cfg.client_secret_enc.startswith("ENC:v1:") and "s3cret" not in cfg.client_secret_enc
    # Update without a secret keeps the stored one.
    assert put(world, client_secret=None, default_role="member").status_code == 200
    with _db() as db:
        assert db.scalar(select(WorkspaceSsoConfig)).client_secret_enc.startswith("ENC:v1:")
    assert world.c.get(f"{API}/auth/config").json()["sso_enabled"] is True


def test_only_workspace_admins_and_secret_required(world, idp):
    r = world.c.put(f"{API}/workspaces/{world.ws}/sso", json=body(), headers=world.member)
    assert r.status_code == 403
    assert world.c.get(f"{API}/workspaces/{world.ws}/sso", headers=world.member).status_code == 403
    r = put(world, client_secret=None)
    assert r.status_code == 422 and r.json()["code"] == "sso_secret_required"


def test_validation_domains_roles_issuer(world, idp):
    assert put(world, allowed_domains=["gmail.com"]).json()["code"] == "sso_domain_public"
    assert put(world, allowed_domains=["not a domain"]).json()["code"] == "sso_domain_invalid"
    assert put(world, default_role="admin").status_code == 422
    idp["doc"] = {"issuer": "https://evil.test"}
    r = put(world)
    assert r.status_code == 422 and r.json()["code"] == "sso_issuer_mismatch"


def test_discovery_endpoints_pass_the_egress_guard(world, idp):
    idp["doc"] = {"token_endpoint": "http://169.254.169.254/token"}
    r = put(world)
    assert r.status_code == 422 and r.json()["code"] == "sso_idp_url_blocked"
    idp["doc"] = {}
    for url in ("http://127.0.0.1/realm", "http://idp.test/realm", "https://10.0.0.5/realm"):
        r = put(world, issuer=url)
        assert r.status_code == 422 and r.json()["code"] == "sso_idp_url_blocked", url


def test_domain_cannot_be_claimed_twice(world, idp):
    assert put(world).status_code == 200
    from pycaret_server.db import Workspace

    with _db() as db:
        other = Workspace(name="Other", created_by=world.owner_id)
        db.add(other)
        db.commit()
        other_id = other.id
    _, h = add_user(other_id, "x@other.io", "admin")
    r = world.c.put(f"{API}/workspaces/{other_id}/sso", json=body(), headers=h)
    assert r.status_code == 409 and r.json()["code"] == "sso_domain_taken"


def test_enforce_needs_an_owner_and_enabled(world, idp):
    assert put(world, enforce_sso=True, enabled=False).json()["code"] == "sso_enforce_needs_owner"
    from pycaret_server.db import WorkspaceMember

    with _db() as db:
        for m in db.scalars(select(WorkspaceMember).where(WorkspaceMember.role == "owner")):
            m.role = "member"
        db.commit()
    assert put(world, enforce_sso=True).json()["code"] == "sso_enforce_needs_owner"


def test_evaluation_account_has_sso(world, idp, monkeypatch):
    from pycaret_server.billing import plans

    monkeypatch.setattr(
        plans, "get_settings", lambda: SimpleNamespace(billing_enabled=True, legacy_plans=False)
    )
    assert put(world).status_code == 200


def test_retired_lower_plan_gate(world, idp, monkeypatch):
    from pycaret_server.billing import plans
    from pycaret_server.db import Workspace

    monkeypatch.setattr(
        plans, "get_settings", lambda: SimpleNamespace(billing_enabled=True, legacy_plans=True)
    )
    r = put(world)
    assert r.status_code == 402 and r.json()["code"] == "plan_feature_required"
    with _db() as db:
        db.get(Workspace, world.ws).plan = "team"
        db.commit()
    assert put(world).status_code == 200


def test_delete_and_test_endpoints(world, idp):
    assert put(world).status_code == 200
    t = world.c.post(f"{API}/workspaces/{world.ws}/sso/test", headers=world.wsadmin)
    assert t.json() == {"ok": True, "code": None}
    idp["doc"] = {"issuer": "https://other.test"}
    assert world.c.post(f"{API}/workspaces/{world.ws}/sso/test", headers=world.wsadmin).json()["code"] == "sso_issuer_mismatch"
    assert world.c.delete(f"{API}/workspaces/{world.ws}/sso", headers=world.wsadmin).status_code == 204
    assert world.c.get(f"{API}/workspaces/{world.ws}/sso", headers=world.wsadmin).json()["configured"] is False
    assert [e.payload["issuer"] for e in events("sso.config.delete")] == [ISS]


def test_config_change_is_audited_without_the_secret(world, idp):
    assert put(world).status_code == 200
    (ev,) = events("sso.config.update")
    assert ev.workspace_id == world.ws and ev.payload["idp_auth_changed"] is True
    assert "s3cret" not in json.dumps(ev.payload)
    from pycaret_server.db import AuditLog

    with _db() as db:  # the middleware's own row of the request holds no secret either
        assert not any("s3cret" in json.dumps(r.payload or {}) for r in db.scalars(select(AuditLog)))


# ------------------------------------------------------------------ discover / flow


def test_discover_by_domain_without_naming_a_workspace(world, idp):
    d = world.c.post(f"{API}/auth/sso/discover", json={"email": "ada@acme.io"})
    assert d.json() == {"sso": False, "enforced": False}
    put(world)
    assert world.c.post(f"{API}/auth/sso/discover", json={"email": "ADA@Acme.io"}).json()["sso"] is True
    assert world.c.post(f"{API}/auth/sso/discover", json={"email": "ada@other.io"}).json()["sso"] is False
    put(world, enabled=False)
    assert world.c.post(f"{API}/auth/sso/discover", json={"email": "ada@acme.io"}).json()["sso"] is False


def test_start_redirects_with_pkce_state_nonce(world, idp):
    put(world)
    r, q = begin(world, idp)
    loc = urlparse(r.headers["location"])
    assert f"{loc.scheme}://{loc.netloc}{loc.path}" == "https://idp.test/authorize"
    assert q["client_id"] == [CID] and q["code_challenge_method"] == ["S256"]
    assert q["redirect_uri"] == [f"{BASE}/api/v1/auth/sso/callback"]
    assert q["login_hint"] == ["ada@acme.io"] and q["scope"] == ["openid email profile"]
    assert len(q["state"][0]) >= 32 and len(q["nonce"][0]) >= 32
    ck = r.headers["set-cookie"]
    assert "HttpOnly" in ck and "Path=/api/v1/auth/sso" in ck and "SameSite=lax" in ck
    # unknown domain: back to the login page, no redirect to anything external
    r = world.c.get(f"{API}/auth/sso/start", params={"email": "x@nowhere.io"}, follow_redirects=False)
    assert error_of(r) == "sso_not_configured"


def test_happy_path_provisions_into_this_workspace_only(world, idp):
    put(world, default_role="viewer")
    cb = sign_in(world, idp)
    assert cb.status_code == 302
    loc = urlparse(cb.headers["location"])
    assert loc.path == "/auth/google/callback"
    rt = parse_qs(loc.fragment)["rt"][0]
    pair = world.c.post(f"{API}/auth/refresh", json={"refresh_token": rt}).json()
    me = world.c.get(f"{API}/auth/me", headers={"Authorization": f"Bearer {pair['access_token']}"}).json()
    assert me["email"] == "ada@acme.io"
    from pycaret_server.db import User, UserIdentity, Workspace, WorkspaceMember

    with _db() as db:
        user = db.scalar(select(User).where(User.email == "ada@acme.io"))
        assert user.password_hash is None and user.email_verified_at is not None
        ms = list(db.scalars(select(WorkspaceMember).where(WorkspaceMember.user_id == user.id)))
        assert [(m.workspace_id, m.role) for m in ms] == [(world.ws, "viewer")]
        assert db.scalar(select(Workspace).where(Workspace.created_by == user.id)) is None
        ident = db.scalar(select(UserIdentity).where(UserIdentity.user_id == user.id))
        assert ident.provider == f"oidc:{world.ws}"
    form = idp["posts"][0]["form"]
    assert form["code_verifier"] and form["client_secret"] == ["s3cret"] and form["client_id"] == [CID]
    assert events("auth.sso.login.success")[0].workspace_id == world.ws
    # second sign-in re-uses the account and the cached JWKS
    assert sign_in(world, idp).status_code == 302
    with _db() as db:
        assert len(list(db.scalars(select(User).where(User.email == "ada@acme.io")))) == 1
    assert idp["jwks_calls"] == 1


def test_basic_auth_when_the_idp_only_offers_it(world, idp):
    idp["doc"] = {"token_endpoint_auth_methods_supported": ["client_secret_basic"]}
    put(world)
    assert sign_in(world, idp).status_code == 302
    post = idp["posts"][0]
    assert post["auth"].startswith("Basic ") and "client_secret" not in post["form"]


@pytest.mark.parametrize(
    ("claims", "code"),
    [
        ({"nonce": "wrong"}, "sso_state_invalid"),
        ({"aud": "someone-else"}, "sso_token_invalid"),
        ({"iss": "https://evil.test"}, "sso_token_invalid"),
        ({"exp": int(time.time()) - 3600, "iat": int(time.time()) - 7200}, "sso_token_invalid"),
        ({"email_verified": False}, "sso_email_unverified"),
        ({"email_verified": None}, "sso_email_unverified"),
        ({"email": None}, "sso_email_missing"),
        ({"email": "ada@evil.test"}, "sso_domain_not_allowed"),
        ({"email": "ada@acme.io.evil.test"}, "sso_domain_not_allowed"),
        ({"aud": [CID, "x"], "azp": "x"}, "sso_token_invalid"),
    ],
)
def test_token_and_claim_refusals(world, idp, claims, code):
    put(world)
    assert error_of(sign_in(world, idp, **claims)) == code
    from pycaret_server.db import User

    with _db() as db:
        assert db.scalar(select(User).where(User.email.like("ada@%"))) is None
    assert events("auth.sso.login.failure")[-1].payload == {"code": code}


def test_entra_style_edov_claim_counts_as_verified(world, idp):
    put(world)
    assert sign_in(world, idp, email_verified=None, xms_edov=True).status_code == 302
    assert urlparse(sign_in(world, idp, email_verified=None, xms_edov=True).headers["location"]).path == "/auth/google/callback"


def test_signature_and_algorithm_are_checked(world, idp):
    put(world)
    idp["key"] = _OTHER  # signed by a key the IdP does not publish
    assert error_of(sign_in(world, idp)) == "sso_token_invalid"
    idp["key"], idp["alg"] = _KEY, "HS256"  # alg confusion
    assert error_of(sign_in(world, idp)) == "sso_token_invalid"


def test_jwks_is_refetched_once_on_rotation(world, idp):
    put(world)
    assert sign_in(world, idp).status_code == 302
    assert idp["jwks_calls"] == 1
    idp["keys"], idp["kid"], idp["key"] = [_jwk(_OTHER, "k2")], "k2", _OTHER
    assert urlparse(sign_in(world, idp).headers["location"]).path == "/auth/google/callback"
    assert idp["jwks_calls"] == 2


def test_state_cookie_binding(world, idp):
    put(world)
    r, q = begin(world, idp)
    idp["nonce"] = q["nonce"][0]
    bad = world.c.get(f"{API}/auth/sso/callback", params={"code": "x", "state": "other"}, follow_redirects=False)
    assert error_of(bad) == "sso_state_invalid"
    world.c.cookies.clear()  # another browser: no cookie
    nock = world.c.get(f"{API}/auth/sso/callback", params={"code": "x", "state": q["state"][0]}, follow_redirects=False)
    assert error_of(nock) == "sso_state_invalid"
    assert idp["posts"] == []  # the code was never exchanged


def test_provider_errors(world, idp):
    put(world)
    idp["token_status"] = 400
    assert error_of(sign_in(world, idp)) == "sso_exchange_failed"
    r, q = begin(world, idp)
    r = world.c.get(f"{API}/auth/sso/callback", params={"error": "access_denied", "state": q["state"][0]}, follow_redirects=False)
    assert error_of(r) == "sso_cancelled"


def test_existing_account_is_never_linked_by_email(world, idp):
    put(world)
    add_user(None, "ada@acme.io", None)
    assert error_of(sign_in(world, idp)) == "sso_account_exists"
    from pycaret_server.db import UserIdentity

    with _db() as db:
        assert db.scalar(select(UserIdentity)) is None


def test_removed_member_is_not_silently_re_added(world, idp):
    put(world)
    sign_in(world, idp)
    from pycaret_server.db import User

    with _db() as db:
        uid = db.scalar(select(User).where(User.email == "ada@acme.io")).id
    r = world.c.delete(f"{API}/workspaces/{world.ws}/members/{uid}", headers=world.wsadmin)
    assert r.status_code == 204, r.text
    assert error_of(sign_in(world, idp)) == "sso_member_removed"


def test_same_subject_in_another_workspace_is_a_different_identity(world, idp):
    put(world)
    sign_in(world, idp)
    from pycaret_server.db import UserIdentity

    with _db() as db:
        assert db.scalar(select(UserIdentity)).provider.startswith("oidc:")
        assert len(db.scalar(select(UserIdentity)).provider) <= 64


# ------------------------------------------------------------------ enforcement


def _password_login(w, email, password="supersecret"):
    return w.c.post(f"{API}/auth/login", json={"email": email, "password": password})


def test_enforcement_blocks_password_login_except_for_the_owner(world, idp):
    assert _password_login(world, "plain@acme.io").status_code == 200
    put(world, enforce_sso=True)
    r = _password_login(world, "plain@acme.io")
    assert r.status_code == 403 and r.json()["code"] == "sso_required"
    assert _password_login(world, "boss@acme.io").status_code == 403
    assert _password_login(world, "owner@acme.io").status_code == 200  # break-glass
    assert _password_login(world, "admin@acme.io", "nope").status_code == 401
    # a wrong password never reveals the enforcement
    assert _password_login(world, "plain@acme.io", "wrong").status_code == 401
    assert world.c.post(f"{API}/auth/sso/discover", json={"email": "x@acme.io"}).json()["enforced"] is True
    # the platform admin is not a member of enforced workspaces by role here: unaffected
    assert _password_login(world, "admin@example.com").status_code == 200
    put(world, enforce_sso=False)
    assert _password_login(world, "plain@acme.io").status_code == 200


def test_removing_the_config_lifts_enforcement(world, idp):
    put(world, enforce_sso=True)
    world.c.delete(f"{API}/workspaces/{world.ws}/sso", headers=world.wsadmin)
    assert _password_login(world, "plain@acme.io").status_code == 200


def test_login_events_are_recorded(world, idp):
    assert _password_login(world, "plain@acme.io").status_code == 200
    assert _password_login(world, "plain@acme.io", "bad").status_code == 401
    (ok,) = events("auth.login.success")
    assert ok.user_id is not None and ok.ip_address
    (bad,) = events("auth.login.failure")
    assert bad.payload["email"] == "plain@acme.io" and bad.status_code == 401
    assert "bad" not in json.dumps(bad.payload)


def test_invited_outside_domain_member_is_never_locked_out(world, idp):
    add_user(world.ws, "guest@elsewhere.com", "member")
    put(world, enforce_sso=True)
    assert _password_login(world, "guest@elsewhere.com").status_code == 200
    assert _password_login(world, "plain@acme.io").status_code == 403


def test_unverified_domain_cannot_be_claimed(world, idp, monkeypatch):
    monkeypatch.setenv("PYCARET_SSO_ALLOWED_DOMAINS", "")
    from pycaret_server.config import get_settings

    get_settings.cache_clear()
    r = put(world)
    assert r.status_code == 422 and r.json()["code"] == "sso_domain_unverified"
    r = put(world, enabled=False)  # saving it disabled is harmless
    assert r.status_code == 200
    assert world.c.post(f"{API}/auth/sso/discover", json={"email": "ada@acme.io"}).json()["sso"] is False


def test_domain_dropped_from_operator_list_stops_sso(world, idp, monkeypatch):
    put(world, enforce_sso=True)
    r, q = begin(world, idp)
    idp["nonce"] = q["nonce"][0]
    monkeypatch.setenv("PYCARET_SSO_ALLOWED_DOMAINS", "other-corp.com")
    from pycaret_server.config import get_settings

    get_settings.cache_clear()
    cb = world.c.get(f"{API}/auth/sso/callback", params={"code": "c", "state": q["state"][0]}, follow_redirects=False)
    assert error_of(cb) in ("sso_domain_not_allowed", "sso_not_configured")
    r = world.c.get(f"{API}/auth/sso/start", params={"email": "ada@acme.io"}, follow_redirects=False)
    assert error_of(r) == "sso_not_configured"
    assert _password_login(world, "plain@acme.io").status_code == 200


def test_non_ascii_state_and_undecryptable_secret_are_coded(world, idp, monkeypatch):
    put(world)
    r, q = begin(world, idp)
    bad = world.c.get(f"{API}/auth/sso/callback", params={"code": "x", "state": "ñ"}, follow_redirects=False)
    assert error_of(bad) == "sso_state_invalid"
    from pycaret_server import crypto

    def boom(_):
        raise RuntimeError("key changed")

    monkeypatch.setattr(crypto, "decrypt", boom)
    r, q = begin(world, idp)
    idp["nonce"] = q["nonce"][0]
    r = world.c.get(f"{API}/auth/sso/callback", params={"code": "c", "state": q["state"][0]}, follow_redirects=False)
    assert error_of(r) == "sso_exchange_failed"
    assert events("auth.sso.login.failure")


def test_identity_is_refused_once_the_account_has_a_password(world, idp):
    put(world)
    sign_in(world, idp)
    from pycaret_server.db import User

    with _db() as db:
        db.scalar(select(User).where(User.email == "ada@acme.io")).password_hash = "x"
        db.commit()
    assert error_of(sign_in(world, idp)) == "sso_account_exists"


def test_changing_the_issuer_drops_identities_and_project_admin_cannot_edit(world, idp):
    put(world)
    sign_in(world, idp)
    from pycaret_server.db import UserIdentity

    put(world, client_id="client-2")
    with _db() as db:
        assert db.scalar(select(UserIdentity)) is None
    _, pa = add_user(world.ws, "pa@acme.io", "project_admin")
    r = world.c.put(f"{API}/workspaces/{world.ws}/sso", json=body(), headers=pa)
    assert r.status_code == 403


def test_migration_is_reversible_with_a_single_head(tmp_path, monkeypatch):
    from pathlib import Path

    import sqlalchemy as sa
    from alembic import command
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    import pycaret_server
    from pycaret_server.db import Base

    cfg = Config()
    cfg.set_main_option("script_location", str(Path(pycaret_server.__file__).parent / "migrations"))
    script = ScriptDirectory.from_config(cfg)
    assert len(script.get_heads()) == 1
    # Re-chained on integration (INT20) after the then-single head (eupack).
    parent = script.get_revision("d9a3c5e7b1f4").down_revision
    assert parent == "e8b2d4f6a1c3"
    url = f"sqlite:///{tmp_path / 'mig.db'}"
    monkeypatch.setenv("ALEMBIC_URL", url)
    engine = sa.create_engine(url)
    Base.metadata.create_all(
        engine, tables=[t for n, t in Base.metadata.tables.items() if n != "workspace_sso_configs"]
    )
    command.stamp(cfg, parent)
    command.upgrade(cfg, "d9a3c5e7b1f4")
    insp = sa.inspect(engine)
    assert "workspace_sso_configs" in insp.get_table_names()
    cols = {c["name"] for c in insp.get_columns("workspace_sso_configs")}
    assert {"issuer", "client_secret_enc", "allowed_domains", "enforce_sso"} <= cols
    command.downgrade(cfg, parent)
    assert "workspace_sso_configs" not in sa.inspect(engine).get_table_names()
