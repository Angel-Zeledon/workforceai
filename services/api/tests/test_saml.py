"""SAML 2.0 service provider: admin config, metadata, and every check on a posted Response.

The identity provider is simulated here: an RSA key + self-signed certificate,
and Responses signed with Exclusive C14N + RSA-SHA256 through the module's own
canonicalizer (``saml_xml`` itself is cross-checked against lxml in
``test_saml_xml.py``). Nothing touches the network.
"""

from __future__ import annotations

import base64
import hashlib
import zlib
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from urllib.parse import parse_qs, urlparse

import pytest
from _project_world import add_user, client  # noqa: F401
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cryptography.x509.oid import NameOID

API = "/api/v1"
BASE = "https://app.test"
IDP = "https://idp.test/entity"
SSO_URL = "https://idp.test/sso"
NS_P = "urn:oasis:names:tc:SAML:2.0:protocol"
NS_A = "urn:oasis:names:tc:SAML:2.0:assertion"
NS_DS = "http://www.w3.org/2000/09/xmldsig#"
EXC = "http://www.w3.org/2001/10/xml-exc-c14n#"


def _keypair(cn: str):
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, cn)])
    now = datetime.now(UTC)
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(days=1))
        .not_valid_after(now + timedelta(days=365))
        .sign(key, hashes.SHA256())
    )
    return key, cert.public_bytes(serialization.Encoding.PEM).decode()


IDP_KEY, IDP_CERT = _keypair("idp")
EVIL_KEY, _EVIL_CERT = _keypair("evil")


def _t(dt: datetime) -> str:
    return dt.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def sign(xml: str, element_id: str, key=IDP_KEY) -> str:
    """Insert an enveloped RSA-SHA256 / exc-c14n signature into the element with ``element_id``."""
    from pycaret_server import saml_xml

    root = saml_xml.parse(xml)
    target = next(e for e in root.iter() if e.get("ID") == element_id)
    digest = base64.b64encode(hashlib.sha256(saml_xml.canonicalize(target)).digest()).decode()
    signed_info = (
        f'<ds:SignedInfo xmlns:ds="{NS_DS}">'
        f'<ds:CanonicalizationMethod Algorithm="{EXC}"/>'
        '<ds:SignatureMethod Algorithm="http://www.w3.org/2001/04/xmldsig-more#rsa-sha256"/>'
        f'<ds:Reference URI="#{element_id}"><ds:Transforms>'
        '<ds:Transform Algorithm="http://www.w3.org/2000/09/xmldsig#enveloped-signature"/>'
        f'<ds:Transform Algorithm="{EXC}"/></ds:Transforms>'
        '<ds:DigestMethod Algorithm="http://www.w3.org/2001/04/xmlenc#sha256"/>'
        f"<ds:DigestValue>{digest}</ds:DigestValue></ds:Reference></ds:SignedInfo>"
    )
    c14n = saml_xml.canonicalize(saml_xml.parse(signed_info))
    value = base64.b64encode(key.sign(c14n, padding.PKCS1v15(), hashes.SHA256())).decode()
    decl = ' xmlns:ds="' + NS_DS + '"'
    inner = signed_info.replace(decl, "", 1)
    sig = (
        f'<ds:Signature xmlns:ds="{NS_DS}">{inner}'
        f"<ds:SignatureValue>{value}</ds:SignatureValue></ds:Signature>"
    )
    # Right after the element's Issuer (schema position); the c14n drops it anyway.
    marker = f'ID="{element_id}"'
    start = xml.index(marker)
    issuer_end = xml.index("</saml:Issuer>", start) + len("</saml:Issuer>")
    return xml[:issuer_end] + sig + xml[issuer_end:]


def response_xml(
    ws: str,
    *,
    in_response_to: str | None,
    email: str = "ada@acme.io",
    audience: str | None = None,
    recipient: str | None = None,
    destination: str | None = None,
    issuer: str = IDP,
    status: str = "urn:oasis:names:tc:SAML:2.0:status:Success",
    now: datetime | None = None,
    not_after: timedelta = timedelta(minutes=5),
    assertion_id: str = "_a1",
    groups: tuple[str, ...] = (),
    sign_assertion: bool = True,
    sign_response: bool = False,
    key=IDP_KEY,
    session_index: str | None = None,
) -> str:
    now = now or datetime.now(UTC)
    acs = f"{BASE}/api/v1/auth/saml/{ws}/acs"
    sp = f"{BASE}/api/v1/auth/saml/{ws}/metadata"
    irt = f' InResponseTo="{in_response_to}"' if in_response_to else ""
    sidx = f' SessionIndex="{session_index}"' if session_index else ""
    group_attr = (
        '<saml:Attribute Name="groups">'
        + "".join(f"<saml:AttributeValue>{g}</saml:AttributeValue>" for g in groups)
        + "</saml:Attribute>"
        if groups
        else ""
    )
    assertion = (
        f'<saml:Assertion xmlns:saml="{NS_A}" ID="{assertion_id}" Version="2.0" IssueInstant="{_t(now)}">'
        f"<saml:Issuer>{issuer}</saml:Issuer>"
        "<saml:Subject>"
        f'<saml:NameID Format="urn:oasis:names:tc:SAML:1.1:nameid-format:emailAddress">{email}</saml:NameID>'
        '<saml:SubjectConfirmation Method="urn:oasis:names:tc:SAML:2.0:cm:bearer">'
        f'<saml:SubjectConfirmationData{irt} NotOnOrAfter="{_t(now + not_after)}" '
        f'Recipient="{recipient or acs}"/>'
        "</saml:SubjectConfirmation></saml:Subject>"
        f'<saml:Conditions NotBefore="{_t(now - timedelta(minutes=1))}" NotOnOrAfter="{_t(now + not_after)}">'
        f"<saml:AudienceRestriction><saml:Audience>{audience or sp}</saml:Audience></saml:AudienceRestriction>"
        "</saml:Conditions>"
        f'<saml:AuthnStatement AuthnInstant="{_t(now)}"{sidx}><saml:AuthnContext>'
        "<saml:AuthnContextClassRef>urn:oasis:names:tc:SAML:2.0:ac:classes:Password</saml:AuthnContextClassRef>"
        "</saml:AuthnContext></saml:AuthnStatement>"
        "<saml:AttributeStatement>"
        f'<saml:Attribute Name="email"><saml:AttributeValue>{email}</saml:AttributeValue></saml:Attribute>'
        '<saml:Attribute Name="displayName"><saml:AttributeValue>Ada Lovelace</saml:AttributeValue></saml:Attribute>'
        f"{group_attr}</saml:AttributeStatement>"
        "</saml:Assertion>"
    )
    xml = (
        f'<samlp:Response xmlns:samlp="{NS_P}" xmlns:saml="{NS_A}" ID="_r1" Version="2.0" '
        f'IssueInstant="{_t(now)}" Destination="{destination or acs}"{irt}>'
        f"<saml:Issuer>{issuer}</saml:Issuer>"
        f'<samlp:Status><samlp:StatusCode Value="{status}"/></samlp:Status>'
        f"{assertion}</samlp:Response>"
    )
    if sign_assertion:
        xml = sign(xml, assertion_id, key)
    if sign_response:
        xml = sign(xml, "_r1", key)
    return xml


def b64(xml: str) -> str:
    return base64.b64encode(xml.encode()).decode()


@pytest.fixture
def world(client, monkeypatch):  # noqa: F811
    monkeypatch.setenv("PYCARET_PUBLIC_BASE_URL", BASE)
    monkeypatch.setenv("PYCARET_SSO_ALLOWED_DOMAINS", "acme.io")
    from pycaret_server.config import get_settings

    get_settings.cache_clear()
    r = client.post(
        f"{API}/setup/bootstrap",
        json={"email": "root@example.com", "password": "supersecret", "display_name": "Root", "workspace_name": "Acme"},
    )
    assert r.status_code in (200, 201), r.text
    admin = {"Authorization": f"Bearer {r.json()['access_token']}"}
    ws = client.get(f"{API}/workspaces", headers=admin).json()[0]["id"]
    _, wsadmin = add_user(ws, "boss@acme.io", "admin")
    _, member = add_user(ws, "plain@acme.io", "member")
    add_user(ws, "owner@acme.io", "owner")
    return SimpleNamespace(c=client, ws=ws, admin=admin, wsadmin=wsadmin, member=member)


def put(w, **over):
    body = {
        "idp_entity_id": IDP,
        "idp_sso_url": SSO_URL,
        "idp_certs": [IDP_CERT],
        "allowed_domains": ["acme.io"],
        "default_role": "viewer",
        "enabled": True,
        **over,
    }
    return w.c.put(f"{API}/workspaces/{w.ws}/saml", headers=w.wsadmin, json=body)


def start(w) -> tuple[str, str, str]:
    """SP-initiated: (request id, relay state, flow cookie)."""
    r = w.c.get(f"{API}/auth/saml/{w.ws}/login", follow_redirects=False)
    assert r.status_code == 302, r.text
    loc = urlparse(r.headers["location"])
    assert f"{loc.scheme}://{loc.netloc}{loc.path}" == SSO_URL
    q = parse_qs(loc.query)
    xml = zlib.decompress(base64.b64decode(q["SAMLRequest"][0]), -15).decode()
    assert "AuthnRequest" in xml and f"/api/v1/auth/saml/{w.ws}/acs" in xml
    rid = xml.split(' ID="', 1)[1].split('"', 1)[0]
    cookie = r.cookies.get("mymlflow_saml_flow") or r.headers["set-cookie"].split("mymlflow_saml_flow=", 1)[1].split(";", 1)[0]
    set_cookie = r.headers["set-cookie"].lower()
    assert "httponly" in set_cookie and "samesite=none" in set_cookie and "secure" in set_cookie
    return rid, q["RelayState"][0], cookie


def acs(w, xml: str, *, relay: str = "", cookie: str | None = None):
    headers = {"Cookie": f"mymlflow_saml_flow={cookie}"} if cookie else {}
    return w.c.post(
        f"{API}/auth/saml/{w.ws}/acs",
        data={"SAMLResponse": b64(xml), "RelayState": relay},
        headers=headers,
        follow_redirects=False,
    )


def error_of(r) -> str | None:
    loc = r.headers.get("location", "")
    q = parse_qs(urlparse(loc).query)
    return q.get("sso_error", [None])[0]


# ------------------------------------------------------------------ admin


def test_admin_config_roundtrip(world):
    assert world.c.get(f"{API}/workspaces/{world.ws}/saml", headers=world.wsadmin).json() is None
    r = put(world)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["sp_entity_id"] == f"{BASE}/api/v1/auth/saml/{world.ws}/metadata"
    assert body["acs_url"].endswith("/acs") and body["idp_certs"][0]["fingerprint_sha256"]
    assert "PRIVATE" not in r.text
    # Omitting the certificates keeps them.
    r = put(world, idp_certs=None)
    assert r.status_code == 200 and len(r.json()["idp_certs"]) == 1


def test_service_provider_values_before_any_config(world):
    url = f"{API}/workspaces/{world.ws}/saml/service-provider"
    r = world.c.get(url, headers=world.wsadmin)
    assert r.status_code == 200, r.text
    sp = r.json()
    assert sp["sp_entity_id"] == sp["metadata_url"] == f"{BASE}/api/v1/auth/saml/{world.ws}/metadata"
    assert sp["acs_url"] == f"{BASE}/api/v1/auth/saml/{world.ws}/acs"
    assert sp["login_url"].startswith(f"{BASE}/api/v1/auth/saml/{world.ws}/")
    # The same values the saved configuration reports.
    saved = put(world).json()
    assert {k: saved[k] for k in sp} == sp
    assert world.c.get(url, headers=world.member).status_code == 403


def test_members_cannot_configure(world):
    r = world.c.put(f"{API}/workspaces/{world.ws}/saml", headers=world.member, json={})
    assert r.status_code in (403, 422)
    assert world.c.get(f"{API}/workspaces/{world.ws}/saml", headers=world.member).status_code == 403


def test_bad_certificate_and_unverified_domain(world):
    assert put(world, idp_certs=["not a cert"]).json()["code"] == "saml_cert_invalid"
    r = put(world, allowed_domains=["other.io"])
    assert r.status_code == 422 and r.json()["code"] == "sso_domain_unverified"


def test_domain_is_one_idp_installation_wide(world):
    from _project_world import add_user as _add

    assert put(world).status_code == 200
    r = world.c.post(f"{API}/workspaces", headers=world.admin, json={"name": "Other"})
    other = r.json()["id"]
    _, h = _add(other, "boss2@acme.io", "admin")
    r = world.c.put(
        f"{API}/workspaces/{other}/saml",
        headers=h,
        json={"idp_entity_id": IDP, "idp_sso_url": SSO_URL, "idp_certs": [IDP_CERT], "allowed_domains": ["acme.io"]},
    )
    assert r.status_code == 409 and r.json()["code"] == "sso_domain_taken"


def test_sp_metadata(world):
    put(world)
    r = world.c.get(f"{API}/auth/saml/{world.ws}/metadata")
    assert r.status_code == 200 and "EntityDescriptor" in r.text
    assert f'entityID="{BASE}/api/v1/auth/saml/{world.ws}/metadata"' in r.text
    assert "AssertionConsumerService" in r.text and "X509Certificate" in r.text
    # Signed requests (default) and single logout are announced.
    assert 'AuthnRequestsSigned="true"' in r.text and 'use="signing"' in r.text
    assert f'Location="{BASE}/api/v1/auth/saml/{world.ws}/slo"' in r.text
    put(world, sign_requests=False)
    r = world.c.get(f"{API}/auth/saml/{world.ws}/metadata")
    assert 'AuthnRequestsSigned="false"' in r.text


def test_idp_metadata_import(world):
    from pycaret_server import saml_xml

    cert_b64 = saml_xml.certificate_b64(saml_xml.load_certificate(IDP_CERT))
    md = (
        f'<md:EntityDescriptor xmlns:md="urn:oasis:names:tc:SAML:2.0:metadata" xmlns:ds="{NS_DS}" entityID="{IDP}">'
        '<md:IDPSSODescriptor protocolSupportEnumeration="urn:oasis:names:tc:SAML:2.0:protocol">'
        f'<md:KeyDescriptor use="signing"><ds:KeyInfo><ds:X509Data><ds:X509Certificate>{cert_b64}'
        "</ds:X509Certificate></ds:X509Data></ds:KeyInfo></md:KeyDescriptor>"
        '<md:SingleSignOnService Binding="urn:oasis:names:tc:SAML:2.0:bindings:HTTP-POST" Location="https://idp.test/post"/>'
        '<md:SingleLogoutService Binding="urn:oasis:names:tc:SAML:2.0:bindings:HTTP-Redirect" Location="https://idp.test/slo"/>'
        f'<md:SingleSignOnService Binding="urn:oasis:names:tc:SAML:2.0:bindings:HTTP-Redirect" Location="{SSO_URL}"/>'
        "</md:IDPSSODescriptor></md:EntityDescriptor>"
    )
    r = world.c.post(f"{API}/workspaces/{world.ws}/saml/metadata", headers=world.wsadmin, json={"xml": md})
    assert r.status_code == 200, r.text
    assert r.json()["idp_entity_id"] == IDP and r.json()["idp_sso_url"] == SSO_URL
    assert len(r.json()["idp_certs"]) == 1
    assert r.json()["idp_slo_url"] == "https://idp.test/slo"
    r = world.c.post(f"{API}/workspaces/{world.ws}/saml/metadata", headers=world.wsadmin, json={})
    assert r.json()["code"] == "saml_metadata_source_required"
    r = world.c.post(
        f"{API}/workspaces/{world.ws}/saml/metadata",
        headers=world.wsadmin,
        json={"xml": '<!DOCTYPE x [<!ENTITY e "boom">]><x>&e;</x>'},
    )
    assert r.json()["code"] == "saml_metadata_invalid"


# ---------------------------------------------------------------- sign-in


def test_sp_initiated_sign_in_provisions_the_user(world):
    put(world)
    rid, relay, cookie = start(world)
    r = acs(world, response_xml(world.ws, in_response_to=rid), relay=relay, cookie=cookie)
    assert r.status_code == 302
    assert r.headers["location"].startswith(f"{BASE}/auth/google/callback#rt="), r.headers["location"]
    from sqlalchemy import select

    from pycaret_server.db import User, UserIdentity, WorkspaceMember
    from pycaret_server.db import Session as UserSession
    from pycaret_server.db import session as sess_mod

    with sess_mod.session_factory() as db:
        u = db.scalar(select(User).where(User.email == "ada@acme.io"))
        assert u is not None and u.password_hash is None and u.display_name == "Ada Lovelace"
        m = db.scalar(select(WorkspaceMember).where(WorkspaceMember.user_id == u.id))
        assert m.role == "viewer"
        ident = db.scalar(select(UserIdentity).where(UserIdentity.user_id == u.id))
        assert ident.provider == f"saml:{world.ws}"
        s = db.scalar(select(UserSession).where(UserSession.user_id == u.id))
        assert s.auth_method == "sso" and s.mfa is False


def test_signed_response_is_enough(world):
    put(world)
    rid, relay, cookie = start(world)
    xml = response_xml(world.ws, in_response_to=rid, sign_assertion=False, sign_response=True)
    r = acs(world, xml, relay=relay, cookie=cookie)
    assert r.headers["location"].startswith(f"{BASE}/auth/google/callback#rt="), error_of(r)


def test_replay_is_refused(world):
    put(world)
    rid, relay, cookie = start(world)
    xml = response_xml(world.ws, in_response_to=rid)
    assert "#rt=" in acs(world, xml, relay=relay, cookie=cookie).headers["location"]
    assert error_of(acs(world, xml, relay=relay, cookie=cookie)) == "saml_replay"


@pytest.mark.parametrize(
    ("over", "code"),
    [
        ({"audience": "https://someone-else"}, "saml_audience_mismatch"),
        ({"recipient": "https://app.test/elsewhere"}, "saml_recipient_mismatch"),
        ({"destination": "https://app.test/elsewhere"}, "saml_destination_mismatch"),
        ({"issuer": "https://evil.test"}, "saml_issuer_mismatch"),
        ({"status": "urn:oasis:names:tc:SAML:2.0:status:Requester"}, "saml_status_not_success"),
        ({"now": datetime.now(UTC) - timedelta(hours=2)}, "saml_assertion_expired"),
        ({"key": EVIL_KEY}, "saml_signature_invalid"),
        ({"sign_assertion": False}, "saml_signature_missing"),
    ],
)
def test_response_checks(world, over, code):
    put(world)
    rid, relay, cookie = start(world)
    r = acs(world, response_xml(world.ws, in_response_to=rid, **over), relay=relay, cookie=cookie)
    assert error_of(r) == code


def test_clock_skew_is_tolerated(world):
    put(world)
    rid, relay, cookie = start(world)
    # Issued "in the future" by 60 s (< the 120 s default skew).
    xml = response_xml(world.ws, in_response_to=rid, now=datetime.now(UTC) + timedelta(seconds=60) + timedelta(minutes=1))
    r = acs(world, xml, relay=relay, cookie=cookie)
    assert "#rt=" in r.headers["location"], error_of(r)


def test_tampered_assertion_is_refused(world):
    put(world)
    rid, relay, cookie = start(world)
    xml = response_xml(world.ws, in_response_to=rid).replace("ada@acme.io", "eve@acme.io")
    assert error_of(acs(world, xml, relay=relay, cookie=cookie)) == "saml_signature_invalid"


def test_signature_wrapping_is_refused(world):
    """A second, unsigned assertion next to the signed one: refused before any data is read."""
    put(world)
    rid, relay, cookie = start(world)
    good = response_xml(world.ws, in_response_to=rid)
    evil = response_xml(world.ws, in_response_to=rid, email="eve@acme.io", assertion_id="_evil", sign_assertion=False)
    evil_assertion = evil[evil.index("<saml:Assertion") : evil.index("</saml:Assertion>") + len("</saml:Assertion>")]
    wrapped = good.replace("</samlp:Status>", "</samlp:Status>" + evil_assertion, 1)
    assert error_of(acs(world, wrapped, relay=relay, cookie=cookie)) == "saml_response_invalid"
    # Same ID twice anywhere in the document.
    dup = good.replace("</samlp:Status>", '</samlp:Status><x xmlns="urn:x" ID="_a1"/>', 1)
    assert error_of(acs(world, dup, relay=relay, cookie=cookie)) == "saml_xml_invalid"


def test_in_response_to_must_match_this_browser(world):
    put(world)
    _rid, relay, cookie = start(world)
    r = acs(world, response_xml(world.ws, in_response_to="_someone_elses"), relay=relay, cookie=cookie)
    assert error_of(r) == "saml_in_response_to_mismatch"
    rid, relay, cookie = start(world)
    r = acs(world, response_xml(world.ws, in_response_to=rid), relay="tampered", cookie=cookie)
    assert error_of(r) == "saml_flow_invalid"


def test_idp_initiated_only_when_allowed(world):
    put(world)
    assert error_of(acs(world, response_xml(world.ws, in_response_to=None))) == "saml_idp_initiated_not_allowed"
    put(world, allow_idp_initiated=True)
    r = acs(world, response_xml(world.ws, in_response_to=None, assertion_id="_a2"))
    assert "#rt=" in r.headers["location"], error_of(r)
    # Solicited response without the browser's cookie: refused even when IdP-initiated is allowed.
    r = acs(world, response_xml(world.ws, in_response_to="_x", assertion_id="_a3"))
    assert error_of(r) == "saml_in_response_to_mismatch"


def test_domain_not_allowed(world):
    put(world)
    rid, relay, cookie = start(world)
    r = acs(world, response_xml(world.ws, in_response_to=rid, email="ada@other.io"), relay=relay, cookie=cookie)
    assert error_of(r) == "sso_domain_not_allowed"


def test_existing_password_account_is_never_taken_over(world):
    put(world)
    rid, relay, cookie = start(world)
    r = acs(world, response_xml(world.ws, in_response_to=rid, email="plain@acme.io"), relay=relay, cookie=cookie)
    assert error_of(r) == "sso_account_exists"


def test_groups_choose_the_role(world):
    put(world)
    r = world.c.put(
        f"{API}/workspaces/{world.ws}/group-mappings",
        headers=world.wsadmin,
        json={"mappings": [{"group": "ml-team", "role": "ml_engineer"}]},
    )
    assert r.status_code == 200, r.text
    rid, relay, cookie = start(world)
    acs(world, response_xml(world.ws, in_response_to=rid, groups=("ml-team",)), relay=relay, cookie=cookie)
    from sqlalchemy import select

    from pycaret_server.db import User, WorkspaceMember
    from pycaret_server.db import session as sess_mod

    with sess_mod.session_factory() as db:
        uid = db.scalar(select(User.id).where(User.email == "ada@acme.io"))
        assert db.scalar(select(WorkspaceMember.role).where(WorkspaceMember.user_id == uid)) == "ml_engineer"


def test_discover_and_start_route_to_saml(world):
    put(world)
    r = world.c.post(f"{API}/auth/sso/discover", json={"email": "x@acme.io"})
    assert r.json() == {"sso": True, "enforced": False}
    r = world.c.get(f"{API}/auth/sso/start", params={"email": "x@acme.io"}, follow_redirects=False)
    assert r.status_code == 302 and r.headers["location"].startswith(SSO_URL + "?SAMLRequest=")


def test_enforced_saml_blocks_password_sign_in(world):
    put(world, enforce_sso=True)
    r = world.c.post(f"{API}/auth/login", json={"email": "plain@acme.io", "password": "supersecret"})
    assert r.status_code == 403, r.text
    # The owner keeps password sign-in (break-glass).
    r = world.c.post(f"{API}/auth/login", json={"email": "owner@acme.io", "password": "supersecret"})
    assert r.status_code == 200, r.text


def test_disabled_config_refuses(world):
    put(world, enabled=False, enforce_sso=False)
    r = world.c.get(f"{API}/auth/saml/{world.ws}/login", follow_redirects=False)
    assert error_of(r) == "saml_not_configured"
