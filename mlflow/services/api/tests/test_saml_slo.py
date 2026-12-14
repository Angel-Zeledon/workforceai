"""SAML signed AuthnRequests and single logout (HTTP-Redirect), SP- and IdP-initiated.

Uses the IdP simulator of ``test_saml.py``: the IdP signs its redirect
messages (query signature, RSA-SHA256) with its key; ours are checked against
the SP certificate the admin API publishes.
"""

from __future__ import annotations

import base64
import zlib
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, unquote, urlencode, urlparse

import pytest
from _project_world import client  # noqa: F401
from cryptography import x509
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding
from test_saml import (  # noqa: F401 - fixtures + simulator
    API,
    BASE,
    EVIL_KEY,
    IDP,
    IDP_KEY,
    NS_A,
    NS_P,
    _t,
    acs,
    put,
    response_xml,
    start,
    world,
)

IDP_SLO = "https://idp.test/slo"
RSA_SHA256 = "http://www.w3.org/2001/04/xmldsig-more#rsa-sha256"


def deflate_b64(xml: str) -> str:
    c = zlib.compressobj(9, zlib.DEFLATED, -15)
    return base64.b64encode(c.compress(xml.encode()) + c.flush()).decode()


def inflate(b64: str) -> str:
    return zlib.decompress(base64.b64decode(b64), -15).decode()


def idp_query(param: str, xml: str, *, relay: str | None = None, key=IDP_KEY, signed: bool = True) -> str:
    pairs = [(param, deflate_b64(xml))]
    if relay is not None:
        pairs.append(("RelayState", relay))
    q = urlencode(pairs)
    if signed:
        q += "&" + urlencode({"SigAlg": RSA_SHA256})
        sig = key.sign(q.encode(), padding.PKCS1v15(), hashes.SHA256())
        q += "&" + urlencode({"Signature": base64.b64encode(sig).decode()})
    return q


def logout_request(ws: str, *, rid: str = "_lr1", name_id: str = "ada@acme.io", index: str | None = "s1",
                   issuer: str = IDP, destination: str | None = None, issued: datetime | None = None) -> str:
    sidx = f"<samlp:SessionIndex>{index}</samlp:SessionIndex>" if index else ""
    dest = destination or f"{BASE}/api/v1/auth/saml/{ws}/slo"
    return (
        f'<samlp:LogoutRequest xmlns:samlp="{NS_P}" xmlns:saml="{NS_A}" ID="{rid}" Version="2.0" '
        f'IssueInstant="{_t(issued or datetime.now(UTC))}" Destination="{dest}">'
        f"<saml:Issuer>{issuer}</saml:Issuer>"
        f"<saml:NameID>{name_id}</saml:NameID>{sidx}</samlp:LogoutRequest>"
    )


def logout_response(ws: str, in_response_to: str, *, status: str = "urn:oasis:names:tc:SAML:2.0:status:Success") -> str:
    return (
        f'<samlp:LogoutResponse xmlns:samlp="{NS_P}" xmlns:saml="{NS_A}" ID="_resp1" Version="2.0" '
        f'IssueInstant="{_t(datetime.now(UTC))}" Destination="{BASE}/api/v1/auth/saml/{ws}/slo" '
        f'InResponseTo="{in_response_to}">'
        f"<saml:Issuer>{IDP}</saml:Issuer>"
        f'<samlp:Status><samlp:StatusCode Value="{status}"/></samlp:Status></samlp:LogoutResponse>'
    )


def sign_in(w, *, assertion_id: str, index: str | None) -> str:
    """A SAML sign-in; returns the refresh token handed to the web app."""
    rid, relay, cookie = start(w)
    r = acs(w, response_xml(w.ws, in_response_to=rid, assertion_id=assertion_id, session_index=index),
            relay=relay, cookie=cookie)
    assert r.status_code == 302 and "#rt=" in r.headers["location"], r.headers["location"]
    return unquote(r.headers["location"].split("#rt=", 1)[1])


def revoked(refresh_token: str) -> bool:
    from sqlalchemy import select

    from pycaret_server.auth import hash_refresh_token
    from pycaret_server.db import Session as UserSession
    from pycaret_server.db import session as sess_mod

    with sess_mod.session_factory() as db:
        s = db.scalar(select(UserSession).where(UserSession.refresh_token_hash == hash_refresh_token(refresh_token)))
        assert s is not None
        return s.revoked_at is not None


def sp_cert(w):
    pem = w.c.get(f"{API}/workspaces/{w.ws}/saml", headers=w.wsadmin).json()["sp_cert_pem"]
    return x509.load_pem_x509_certificate(pem.encode())


def check_our_signature(w, url: str, param: str) -> None:
    """Our query signature verifies with the published SP certificate."""
    raw = urlparse(url).query
    signed, _, sig_part = raw.rpartition("&Signature=")
    assert signed.split("&")[0].startswith(param + "=")
    assert f"&SigAlg={urlencode({'': RSA_SHA256})[1:]}" in signed
    sig = base64.b64decode(unquote(sig_part))
    sp_cert(w).public_key().verify(sig, signed.encode(), padding.PKCS1v15(), hashes.SHA256())
    with pytest.raises(InvalidSignature):
        sp_cert(w).public_key().verify(sig, signed.encode() + b"x", padding.PKCS1v15(), hashes.SHA256())


def slo(w, query: str):
    return w.c.get(f"{API}/auth/saml/{w.ws}/slo?{query}", follow_redirects=False)


def login_error(r) -> str | None:
    q = parse_qs(urlparse(r.headers.get("location", "")).query)
    return q.get("sso_error", [None])[0]


# ------------------------------------------------------------ signed requests


def test_authn_requests_are_signed(world):
    put(world)
    r = world.c.get(f"{API}/auth/saml/{world.ws}/login", follow_redirects=False)
    check_our_signature(world, r.headers["location"], "SAMLRequest")
    cfg = world.c.get(f"{API}/workspaces/{world.ws}/saml", headers=world.wsadmin).json()
    assert cfg["sign_requests"] is True and cfg["slo_url"] == f"{BASE}/api/v1/auth/saml/{world.ws}/slo"


def test_unsigned_requests_when_turned_off(world):
    put(world, sign_requests=False)
    r = world.c.get(f"{API}/auth/saml/{world.ws}/login", follow_redirects=False)
    q = parse_qs(urlparse(r.headers["location"]).query)
    assert "SAMLRequest" in q and "Signature" not in q and "SigAlg" not in q


def test_slo_url_must_be_https(world):
    r = put(world, idp_slo_url="http://idp.test/slo")
    assert r.status_code == 422 and r.json()["code"] == "saml_slo_url_invalid"
    r = put(world, idp_slo_url=IDP_SLO)
    assert r.status_code == 200 and r.json()["idp_slo_url"] == IDP_SLO
    assert put(world, idp_slo_url="").json()["idp_slo_url"] is None


# ------------------------------------------------------------ SP-initiated


def test_sp_initiated_logout_round_trip(world):
    put(world, idp_slo_url=IDP_SLO)
    rt = sign_in(world, assertion_id="_a1", index="s1")
    r = world.c.post(f"{API}/auth/logout/sso", json={"refresh_token": rt})
    assert r.status_code == 200, r.text
    url = r.json()["redirect_url"]
    assert url.startswith(IDP_SLO + "?SAMLRequest=")
    assert revoked(rt)
    check_our_signature(world, url, "SAMLRequest")
    q = parse_qs(urlparse(url).query)
    xml = inflate(q["SAMLRequest"][0])
    assert "LogoutRequest" in xml and ">ada@acme.io</saml:NameID>" in xml
    assert "<samlp:SessionIndex>s1</samlp:SessionIndex>" in xml and f'Destination="{IDP_SLO}"' in xml
    rid = xml.split(' ID="', 1)[1].split('"', 1)[0]
    relay = q["RelayState"][0]

    # The IdP answers; the browser lands on the sign-in page.
    r = slo(world, idp_query("SAMLResponse", logout_response(world.ws, rid), relay=relay))
    assert r.status_code == 302 and r.headers["location"] == f"{BASE}/login?signed_out=1"
    # An answer to some other request is refused.
    r = slo(world, idp_query("SAMLResponse", logout_response(world.ws, "_other"), relay=relay))
    assert login_error(r) == "saml_logout_invalid"
    # A failed IdP logout is reported (the local session is gone anyway).
    r = slo(world, idp_query("SAMLResponse", logout_response(
        world.ws, rid, status="urn:oasis:names:tc:SAML:2.0:status:Responder"), relay=relay))
    assert login_error(r) == "saml_logout_failed"


def test_logout_without_idp_slo_just_signs_out(world):
    put(world)
    rt = sign_in(world, assertion_id="_a1", index="s1")
    r = world.c.post(f"{API}/auth/logout/sso", json={"refresh_token": rt})
    assert r.status_code == 200 and r.json()["redirect_url"] is None
    assert revoked(rt)


def test_logout_of_a_password_session_has_no_redirect(world):
    r = world.c.post(f"{API}/auth/login", json={"email": "boss@acme.io", "password": "supersecret"})
    assert r.status_code == 200, r.text
    rt = r.json()["refresh_token"]
    r = world.c.post(f"{API}/auth/logout/sso", json={"refresh_token": rt})
    assert r.status_code == 200 and r.json()["redirect_url"] is None
    assert revoked(rt)
    # Unknown tokens answer the same way (nothing to reveal).
    r = world.c.post(f"{API}/auth/logout/sso", json={"refresh_token": "nope"})
    assert r.status_code == 200 and r.json()["redirect_url"] is None


# ------------------------------------------------------------ IdP-initiated


def test_idp_initiated_logout_ends_the_named_session(world):
    put(world, idp_slo_url=IDP_SLO)
    rt1 = sign_in(world, assertion_id="_a1", index="s1")
    rt2 = sign_in(world, assertion_id="_a2", index="s2")
    r = slo(world, idp_query("SAMLRequest", logout_request(world.ws, index="s1"), relay="idp-state"))
    assert r.status_code == 302, r.text
    assert revoked(rt1) and not revoked(rt2)
    loc = r.headers["location"]
    assert loc.startswith(IDP_SLO + "?SAMLResponse=")
    check_our_signature(world, loc, "SAMLResponse")
    q = parse_qs(urlparse(loc).query)
    xml = inflate(q["SAMLResponse"][0])
    assert 'InResponseTo="_lr1"' in xml and "status:Success" in xml and q["RelayState"] == ["idp-state"]
    # The same request again is a replay.
    r = slo(world, idp_query("SAMLRequest", logout_request(world.ws, index="s1")))
    assert login_error(r) == "saml_logout_invalid"


def test_idp_logout_without_session_index_ends_every_session(world):
    put(world, idp_slo_url=IDP_SLO)
    rt1 = sign_in(world, assertion_id="_a1", index="s1")
    rt2 = sign_in(world, assertion_id="_a2", index=None)
    r = slo(world, idp_query("SAMLRequest", logout_request(world.ws, rid="_lr9", index=None)))
    assert r.status_code == 302 and revoked(rt1) and revoked(rt2)


def test_idp_logout_without_our_slo_registered_lands_on_login(world):
    put(world)
    rt = sign_in(world, assertion_id="_a1", index="s1")
    r = slo(world, idp_query("SAMLRequest", logout_request(world.ws)))
    assert r.headers["location"] == f"{BASE}/login?signed_out=1" and revoked(rt)


@pytest.mark.parametrize(
    "case",
    ["unsigned", "evil-key", "issuer", "destination", "old", "future", "tampered", "both-params"],
)
def test_idp_logout_requests_that_are_refused(world, case):
    put(world, idp_slo_url=IDP_SLO)
    rt = sign_in(world, assertion_id="_a1", index="s1")
    ws = world.ws
    xml = logout_request(ws)
    if case == "unsigned":
        q = idp_query("SAMLRequest", xml, signed=False)
    elif case == "evil-key":
        q = idp_query("SAMLRequest", xml, key=EVIL_KEY)
    elif case == "issuer":
        q = idp_query("SAMLRequest", logout_request(ws, issuer="https://evil.test"))
    elif case == "destination":
        q = idp_query("SAMLRequest", logout_request(ws, destination="https://elsewhere.test/slo"))
    elif case == "old":
        q = idp_query("SAMLRequest", logout_request(ws, issued=datetime.now(UTC) - timedelta(hours=1)))
    elif case == "future":
        q = idp_query("SAMLRequest", logout_request(ws, issued=datetime.now(UTC) + timedelta(hours=1)))
    elif case == "tampered":
        signed = idp_query("SAMLRequest", xml)
        other = urlencode({"SAMLRequest": deflate_b64(logout_request(ws, name_id="boss@acme.io"))})
        q = other + "&" + signed.split("&", 1)[1]
    else:
        q = idp_query("SAMLRequest", xml) + "&" + urlencode({"SAMLResponse": deflate_b64(xml)})
    r = slo(world, q)
    assert r.status_code == 302 and login_error(r) == "saml_logout_invalid", r.headers.get("location")
    assert not revoked(rt)


def test_slo_needs_an_enabled_config(world):
    r = slo(world, idp_query("SAMLRequest", logout_request(world.ws)))
    assert login_error(r) == "saml_not_configured"
