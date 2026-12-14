"""Passkeys: registration, password-less sign-in, and security keys as a second factor.

A software authenticator (ES256 via ``cryptography``) produces real
attestation objects and assertions, so the whole WebAuthn path is exercised:
client data, RP id hash, flags (user present / verified), COSE key, signature,
counter, the single-use challenge and the user handle.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import struct

import jwt
import pytest
from _project_world import add_user, client  # noqa: F401
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec

API = "/api/v1"
BASE = "https://app.test"
RP_ID = "app.test"


def b64u(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def b64u_dec(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


# --- tiny CBOR encoder (ints, byte/text strings, maps): what authenticators emit


def _head(major: int, n: int) -> bytes:
    if n < 24:
        return bytes([major << 5 | n])
    if n < 256:
        return bytes([major << 5 | 24, n])
    if n < 65536:
        return bytes([major << 5 | 25]) + struct.pack(">H", n)
    return bytes([major << 5 | 26]) + struct.pack(">I", n)


def cbor(v) -> bytes:
    if isinstance(v, bool):
        raise TypeError("not needed")
    if isinstance(v, int):
        return _head(0, v) if v >= 0 else _head(1, -1 - v)
    if isinstance(v, bytes):
        return _head(2, len(v)) + v
    if isinstance(v, str):
        raw = v.encode()
        return _head(3, len(raw)) + raw
    if isinstance(v, dict):
        return _head(5, len(v)) + b"".join(cbor(k) + cbor(x) for k, x in v.items())
    raise TypeError(type(v))


UP, UV, AT = 0x01, 0x04, 0x40


class Authenticator:
    """One ES256 credential; ``counter=None`` models passkeys that never count."""

    def __init__(self, *, counter: int | None = 0):
        self.key = ec.generate_private_key(ec.SECP256R1())
        self.cred_id = os.urandom(16)
        self.counter = counter
        self.user_handle: str | None = None

    def _cose(self) -> bytes:
        n = self.key.public_key().public_numbers()
        return cbor({1: 2, 3: -7, -1: 1, -2: n.x.to_bytes(32, "big"), -3: n.y.to_bytes(32, "big")})

    def _count(self) -> int:
        if self.counter is None:
            return 0
        self.counter += 1
        return self.counter

    @staticmethod
    def _client(typ: str, challenge: str, origin: str = BASE) -> bytes:
        return json.dumps({"type": typ, "challenge": challenge, "origin": origin}).encode()

    def create(self, options: dict, *, flags: int = UP | UV, origin: str = BASE) -> dict:
        self.user_handle = options["user"]["id"]
        rp_hash = hashlib.sha256(options["rp"]["id"].encode()).digest()
        attested = bytes(16) + struct.pack(">H", len(self.cred_id)) + self.cred_id + self._cose()
        auth = rp_hash + bytes([flags | AT]) + struct.pack(">I", self._count()) + attested
        client = self._client("webauthn.create", options["challenge"], origin)
        return {
            "id": b64u(self.cred_id),
            "rawId": b64u(self.cred_id),
            "type": "public-key",
            "response": {
                "clientDataJSON": b64u(client),
                "attestationObject": b64u(cbor({"fmt": "none", "attStmt": {}, "authData": auth})),
            },
        }

    def get(
        self,
        options: dict,
        *,
        flags: int = UP | UV,
        origin: str = BASE,
        user_handle: str | None = "same",
    ) -> dict:
        rp_hash = hashlib.sha256(options["rpId"].encode()).digest()
        auth = rp_hash + bytes([flags]) + struct.pack(">I", self._count())
        client = self._client("webauthn.get", options["challenge"], origin)
        sig = self.key.sign(auth + hashlib.sha256(client).digest(), ec.ECDSA(hashes.SHA256()))
        response = {
            "clientDataJSON": b64u(client),
            "authenticatorData": b64u(auth),
            "signature": b64u(sig),
        }
        if user_handle == "same":
            response["userHandle"] = self.user_handle
        elif user_handle is not None:
            response["userHandle"] = user_handle
        return {"id": b64u(self.cred_id), "rawId": b64u(self.cred_id), "type": "public-key", "response": response}


# ------------------------------------------------------------------ world


@pytest.fixture
def w(client, monkeypatch):  # noqa: F811
    monkeypatch.setenv("PYCARET_PUBLIC_BASE_URL", BASE)
    from pycaret_server.config import get_settings

    get_settings.cache_clear()
    r = client.post(
        f"{API}/setup/bootstrap",
        json={"email": "root@example.com", "password": "supersecret", "display_name": "Root", "workspace_name": "Acme"},
    )
    assert r.status_code in (200, 201), r.text
    admin = {"Authorization": f"Bearer {r.json()['access_token']}"}
    ws = client.get(f"{API}/workspaces", headers=admin).json()[0]["id"]
    uid, h = add_user(ws, "ana@example.com", "member")
    yield client, ws, uid, h
    get_settings.cache_clear()


def register(c, h, a: Authenticator, *, passkey: bool = True, flags: int = UP | UV):
    r = c.post(f"{API}/auth/mfa/webauthn/register/options", headers=h, json={"password": "supersecret", "passkey": passkey})
    assert r.status_code == 200, r.text
    body = r.json()
    cred = a.create(body["options"], flags=flags)
    return body, c.post(
        f"{API}/auth/mfa/webauthn/register/verify",
        headers=h,
        json={"state": body["state"], "name": "Laptop", "credential": cred},
    )


def passkey_login(c, a: Authenticator, **kw):
    r = c.post(f"{API}/auth/passkey/options", json={})
    assert r.status_code == 200, r.text
    opts = r.json()
    cred = a.get(opts["options"], **kw)
    return opts, cred, c.post(f"{API}/auth/passkey/login", json={"state": opts["state"], "credential": cred})


def claims(token: str) -> dict:
    return jwt.decode(token, options={"verify_signature": False})


# ------------------------------------------------------------------ tests


def test_register_a_passkey(w):
    c, _ws, _uid, h = w
    a = Authenticator()
    body, r = register(c, h, a)
    sel = body["options"]["authenticatorSelection"]
    assert sel["residentKey"] == "required" and sel["userVerification"] == "required"
    assert r.status_code == 200, r.text
    assert r.json()["factor"]["passkey"] is True and r.json()["factor"]["kind"] == "webauthn"
    assert len(r.json()["recovery_codes"]) == 10
    status = c.get(f"{API}/auth/mfa", headers=h).json()
    assert [f["passkey"] for f in status["factors"]] == [True]


def test_security_key_options_stay_preferred(w):
    c, _ws, _uid, h = w
    body, r = register(c, h, Authenticator(), passkey=False, flags=UP)
    assert body["options"]["authenticatorSelection"]["residentKey"] == "preferred"
    assert r.status_code == 200 and r.json()["factor"]["passkey"] is False


def test_passkey_registration_needs_user_verification(w):
    c, _ws, _uid, h = w
    _body, r = register(c, h, Authenticator(), flags=UP)
    assert r.status_code == 400 and r.json()["code"] == "webauthn_invalid"


def test_sign_in_with_a_passkey_and_no_password(w):
    c, _ws, uid, h = w
    a = Authenticator(counter=None)  # many passkeys never count
    assert register(c, h, a)[1].status_code == 200
    opts, _cred, r = passkey_login(c, a)
    assert opts["options"]["userVerification"] == "required" and opts["options"]["allowCredentials"] == []
    assert opts["options"]["rpId"] == RP_ID
    assert r.status_code == 200, r.text
    tok = r.json()["access_token"]
    assert claims(tok)["sub"] == uid and claims(tok)["mfa"] is True and claims(tok)["am"] == "passkey"
    me = c.get(f"{API}/auth/me", headers={"Authorization": f"Bearer {tok}"})
    assert me.status_code == 200 and me.json()["email"] == "ana@example.com"
    assert r.json()["refresh_token"]


def test_a_passkey_answer_is_single_use(w):
    c, _ws, _uid, h = w
    a = Authenticator(counter=None)
    register(c, h, a)
    opts, cred, r = passkey_login(c, a)
    assert r.status_code == 200
    again = c.post(f"{API}/auth/passkey/login", json={"state": opts["state"], "credential": cred})
    assert again.status_code == 400 and again.json()["code"] == "passkey_invalid"


def test_a_security_key_cannot_replace_the_password(w):
    c, _ws, _uid, h = w
    a = Authenticator()
    assert register(c, h, a, passkey=False)[1].status_code == 200
    _o, _c, r = passkey_login(c, a)
    assert r.status_code == 400 and r.json()["code"] == "passkey_invalid"


@pytest.mark.parametrize(
    "kw",
    [
        {"flags": UP},  # no user verification
        {"origin": "https://evil.test"},
        {"user_handle": b64u(b"someone-else")},
    ],
    ids=["no-uv", "origin", "user-handle"],
)
def test_passkey_answers_that_are_refused(w, kw):
    c, _ws, _uid, h = w
    a = Authenticator()
    register(c, h, a)
    _o, _c, r = passkey_login(c, a, **kw)
    assert r.status_code == 400 and r.json()["code"] == "passkey_invalid"


def test_a_forged_signature_is_refused(w):
    c, _ws, _uid, h = w
    a = Authenticator()
    register(c, h, a)
    opts = c.post(f"{API}/auth/passkey/options", json={}).json()
    cred = a.get(opts["options"])
    cred["response"]["signature"] = b64u(b"\x30\x06\x02\x01\x01\x02\x01\x01")
    r = c.post(f"{API}/auth/passkey/login", json={"state": opts["state"], "credential": cred})
    assert r.status_code == 400 and r.json()["code"] == "passkey_invalid"


def test_inactive_accounts_cannot_use_a_passkey(w):
    c, _ws, uid, h = w
    a = Authenticator()
    register(c, h, a)
    from pycaret_server.db import User
    from pycaret_server.db import session as sess_mod

    with sess_mod.session_factory() as db:
        db.get(User, uid).is_active = False
        db.commit()
    _o, _c, r = passkey_login(c, a)
    assert r.status_code == 403 and r.json()["code"] == "user_inactive"


def test_passkey_also_works_as_the_second_factor(w):
    c, _ws, _uid, h = w
    a = Authenticator()
    register(c, h, a)
    r = c.post(f"{API}/auth/login", json={"email": "ana@example.com", "password": "supersecret"})
    assert r.status_code == 401 and r.json()["code"] == "mfa_required"
    token = r.json()["params"]["mfa_token"]
    assert "webauthn" in r.json()["params"]["methods"]
    o = c.post(f"{API}/auth/login/mfa/webauthn/options", json={"mfa_token": token})
    assert o.status_code == 200, o.text
    o = o.json()
    assert o["options"]["allowCredentials"][0]["id"] == b64u(a.cred_id)
    cred = a.get(o["options"], flags=UP)  # a second factor needs presence only
    r = c.post(f"{API}/auth/login/mfa", json={"mfa_token": token, "webauthn": {"state": o["state"], "credential": cred}})
    assert r.status_code == 200, r.text
    assert claims(r.json()["access_token"])["mfa"] is True


def test_passkeys_need_the_public_address(client, monkeypatch):  # noqa: F811
    monkeypatch.delenv("PYCARET_PUBLIC_BASE_URL", raising=False)
    monkeypatch.delenv("PYCARET_WEBAUTHN_RP_ID", raising=False)
    from pycaret_server.config import get_settings

    get_settings.cache_clear()
    r = client.post(f"{API}/auth/passkey/options", json={})
    assert r.status_code == 409 and r.json()["code"] == "webauthn_not_available"
    get_settings.cache_clear()
