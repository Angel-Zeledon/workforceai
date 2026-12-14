"""Two-factor authentication: RFC 6238 vectors, enrolment, the sign-in step, recovery codes, admin reset."""

from __future__ import annotations

import base64

import pytest
from _project_world import add_user, client  # noqa: F401

from pycaret_server import mfa

API = "/api/v1"
#: RFC 6238 appendix B: the SHA-1 seed "12345678901234567890".
RFC_SECRET = base64.b32encode(b"12345678901234567890").decode()


@pytest.mark.parametrize(
    ("t", "eight_digits"),
    [(59, "94287082"), (1111111109, "07081804"), (1111111111, "14050471"), (1234567890, "89005924"), (2000000000, "69279037")],
)
def test_rfc6238_vectors(t, eight_digits):
    # Six-digit codes are the last six digits of the RFC's eight-digit values.
    assert mfa.totp_code(RFC_SECRET, mfa.current_step(t)) == eight_digits[-6:]


def test_match_window_and_garbage():
    t = 1111111109
    code = mfa.totp_code(RFC_SECRET, mfa.current_step(t))
    assert mfa.match_totp(RFC_SECRET, code, now=t) == mfa.current_step(t)
    assert mfa.match_totp(RFC_SECRET, code, now=t + 30) == mfa.current_step(t)  # one step of drift
    assert mfa.match_totp(RFC_SECRET, code, now=t + 600) is None
    assert mfa.match_totp(RFC_SECRET, "12ab", now=t) is None


def test_otpauth_uri():
    uri = mfa.otpauth_uri("ABC", "ada@acme.io")
    assert uri.startswith("otpauth://totp/mymlflow:ada@acme.io?secret=ABC&issuer=mymlflow")


# ------------------------------------------------------------------- flows


def _bootstrap(c):
    r = c.post(
        f"{API}/setup/bootstrap",
        json={"email": "root@example.com", "password": "supersecret", "display_name": "Root", "workspace_name": "Acme"},
    )
    assert r.status_code in (200, 201), r.text
    admin = {"Authorization": f"Bearer {r.json()['access_token']}"}
    return admin, c.get(f"{API}/workspaces", headers=admin).json()[0]["id"]


def _enrol(c, h) -> tuple[str, list[str]]:
    r = c.post(f"{API}/auth/mfa/totp/setup", headers=h, json={"password": "wrong"})
    assert r.status_code == 403 and r.json()["code"] == "password_confirmation_required"
    r = c.post(f"{API}/auth/mfa/totp/setup", headers=h, json={"password": "supersecret"})
    assert r.status_code == 200, r.text
    secret = r.json()["secret"]
    assert r.json()["otpauth_uri"].startswith("otpauth://totp/")
    r = c.post(f"{API}/auth/mfa/totp/confirm", headers=h, json={"code": "000000"})
    assert r.status_code == 400 and r.json()["code"] == "mfa_code_invalid"
    code = mfa.totp_code(secret, mfa.current_step())
    r = c.post(f"{API}/auth/mfa/totp/confirm", headers=h, json={"code": code})
    assert r.status_code == 200, r.text
    codes = r.json()["recovery_codes"]
    assert len(codes) == 10
    return secret, codes


def _login(c, email):
    return c.post(f"{API}/auth/login", json={"email": email, "password": "supersecret"})


def test_enrol_then_sign_in_with_a_code(client):  # noqa: F811
    _admin, ws = _bootstrap(client)
    _uid, h = add_user(ws, "ada@example.com", "member")
    secret, _codes = _enrol(client, h)
    st = client.get(f"{API}/auth/mfa", headers=h).json()
    assert st["enabled"] and st["recovery_codes_left"] == 10 and st["factors"][0]["kind"] == "totp"

    r = _login(client, "ada@example.com")
    assert r.status_code == 401 and r.json()["code"] == "mfa_required"
    token = r.json()["params"]["mfa_token"]
    assert "totp" in r.json()["params"]["methods"]

    # The code used to confirm is spent (same 30 s step): refused.
    used = mfa.totp_code(secret, mfa.current_step())
    r = client.post(f"{API}/auth/login/mfa", json={"mfa_token": token, "code": used})
    assert r.status_code == 400 and r.json()["code"] == "mfa_code_invalid"
    nxt = mfa.totp_code(secret, mfa.current_step() + 1)
    r = client.post(f"{API}/auth/login/mfa", json={"mfa_token": token, "code": nxt})
    assert r.status_code == 200, r.text
    access = r.json()["access_token"]
    import jwt

    assert jwt.decode(access, options={"verify_signature": False})["mfa"] is True
    # Not twice.
    r = client.post(f"{API}/auth/login/mfa", json={"mfa_token": token, "code": nxt})
    assert r.status_code == 400


def test_recovery_codes_are_single_use(client):  # noqa: F811
    _admin, ws = _bootstrap(client)
    _uid, h = add_user(ws, "ada@example.com", "member")
    _secret, codes = _enrol(client, h)
    token = _login(client, "ada@example.com").json()["params"]["mfa_token"]
    r = client.post(f"{API}/auth/login/mfa", json={"mfa_token": token, "recovery_code": codes[0]})
    assert r.status_code == 200, r.text
    token = _login(client, "ada@example.com").json()["params"]["mfa_token"]
    r = client.post(f"{API}/auth/login/mfa", json={"mfa_token": token, "recovery_code": codes[0]})
    assert r.status_code == 400
    assert client.get(f"{API}/auth/mfa", headers=h).json()["recovery_codes_left"] == 9
    # Regenerating replaces the set.
    r = client.post(f"{API}/auth/mfa/recovery-codes", headers=h, json={"password": "supersecret"})
    assert r.status_code == 200 and len(r.json()["recovery_codes"]) == 10
    token = _login(client, "ada@example.com").json()["params"]["mfa_token"]
    r = client.post(f"{API}/auth/login/mfa", json={"mfa_token": token, "recovery_code": codes[1]})
    assert r.status_code == 400


def test_bad_mfa_token(client):  # noqa: F811
    r = client.post(f"{API}/auth/login/mfa", json={"mfa_token": "nope", "code": "123456"})
    assert r.status_code == 401 and r.json()["code"] in ("mfa_token_invalid", "mfa_token_expired")


def test_attempts_per_token_are_limited(client, monkeypatch):  # noqa: F811
    monkeypatch.setenv("PYCARET_RATE_LIMIT_ENABLED", "true")
    from pycaret_server.config import get_settings

    get_settings.cache_clear()
    _admin, ws = _bootstrap(client)
    _uid, h = add_user(ws, "ada@example.com", "member")
    _enrol(client, h)
    token = _login(client, "ada@example.com").json()["params"]["mfa_token"]
    codes = [client.post(f"{API}/auth/login/mfa", json={"mfa_token": token, "code": "000000"}).status_code for _ in range(7)]
    assert 429 in codes


def test_remove_factor_disables(client):  # noqa: F811
    _admin, ws = _bootstrap(client)
    _uid, h = add_user(ws, "ada@example.com", "member")
    _enrol(client, h)
    fid = client.get(f"{API}/auth/mfa", headers=h).json()["factors"][0]["id"]
    r = client.post(f"{API}/auth/mfa/factors/{fid}/remove", headers=h, json={"password": "supersecret"})
    assert r.status_code == 200 and r.json()["enabled"] is False and r.json()["recovery_codes_left"] == 0
    assert _login(client, "ada@example.com").status_code == 200


def test_admin_reset(client):  # noqa: F811
    admin, ws = _bootstrap(client)
    uid, h = add_user(ws, "ada@example.com", "member")
    _enrol(client, h)
    _other, member = add_user(ws, "bob@example.com", "admin")
    assert client.post(f"{API}/admin/users/{uid}/mfa/reset", headers=member).status_code == 403
    r = client.post(f"{API}/admin/users/{uid}/mfa/reset", headers=admin)
    assert r.status_code == 200 and r.json()["removed_factors"] == 1
    # Old access tokens are revoked; the password alone signs in again.
    assert client.get(f"{API}/auth/mfa", headers=h).status_code == 401
    assert _login(client, "ada@example.com").status_code == 200
    assert client.post(f"{API}/admin/users/nope/mfa/reset", headers=admin).status_code == 404


def test_api_key_of_an_enrolled_user_counts_as_mfa(client):  # noqa: F811
    from pycaret_server import authz

    assert authz.mfa_satisfied(authz.STRENGTH_KEY_ENROLLED, None)
    assert not authz.mfa_satisfied(authz.STRENGTH_KEY, None)
    assert not authz.mfa_satisfied(authz.STRENGTH_PASSWORD, None)
