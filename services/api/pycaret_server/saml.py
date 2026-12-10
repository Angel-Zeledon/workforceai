"""SAML 2.0 Web SSO service provider: metadata, AuthnRequest, and the checks on a Response.

Own protocol layer on :mod:`pycaret_server.saml_xml` (hardened parser,
Exclusive C14N, XML-DSig, XML-Enc). One identity provider per workspace
(:class:`~pycaret_server.db.WorkspaceSamlConfig`). Bindings: HTTP-Redirect
for the AuthnRequest, HTTP-POST for the Response.

What a Response must pass (:func:`consume_response`), in order:

1. Size cap, hardened parse, unique ``ID`` values in the whole document.
2. Root is ``samlp:Response``; ``Destination`` (when present) is our ACS URL;
   top-level ``Issuer`` (when present) is the configured IdP entity id;
   ``StatusCode`` is Success.
3. ``InResponseTo`` equals the request id bound to this browser (signed
   cookie) for an SP-initiated sign-in; an unsolicited Response (no cookie,
   no ``InResponseTo``) only when the workspace allows IdP-initiated sign-in.
4. Exactly one ``Assertion`` or ``EncryptedAssertion`` as a direct child of
   the Response. Signature: a signed Response (its reference is the Response
   itself) covers it; otherwise the Assertion must carry its own enveloped
   signature. Keys only from the configured IdP certificates.
5. Assertion ``Issuer`` = IdP entity id; ``Conditions`` time window (with
   clock skew) and an ``AudienceRestriction`` naming our entity id; one
   bearer ``SubjectConfirmation`` whose ``Recipient`` is our ACS URL, whose
   ``NotOnOrAfter`` has not passed and whose ``InResponseTo`` (when present)
   matches; ``AuthnStatement/@SessionNotOnOrAfter`` not passed.
6. Replay: the assertion id is inserted in ``saml_replay_cache`` (unique key,
   shared by every API replica) until it expires.

The data read afterwards (NameID, attributes) comes from the verified node.
"""

from __future__ import annotations

import base64
import hashlib
import secrets
import time
import zlib
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlencode

import jwt
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from pycaret_server import saml_xml, sso
from pycaret_server.config import get_settings
from pycaret_server.db import SamlReplay, WorkspaceSamlConfig, WorkspaceSsoConfig
from pycaret_server.saml_xml import Element, XmlError

NS_SAMLP = "urn:oasis:names:tc:SAML:2.0:protocol"
NS_SAML = "urn:oasis:names:tc:SAML:2.0:assertion"
NS_MD = "urn:oasis:names:tc:SAML:2.0:metadata"
NS_DS = saml_xml.NS_DS
BINDING_REDIRECT = "urn:oasis:names:tc:SAML:2.0:bindings:HTTP-Redirect"
BINDING_POST = "urn:oasis:names:tc:SAML:2.0:bindings:HTTP-POST"
STATUS_SUCCESS = "urn:oasis:names:tc:SAML:2.0:status:Success"
CM_BEARER = "urn:oasis:names:tc:SAML:2.0:cm:bearer"
NAMEID_EMAIL = "urn:oasis:names:tc:SAML:1.1:nameid-format:emailAddress"
NAMEID_UNSPECIFIED = "urn:oasis:names:tc:SAML:1.1:nameid-format:unspecified"

#: Size caps (bytes): a Response (after base64), IdP metadata.
MAX_RESPONSE_BYTES = 256 * 1024
MAX_METADATA_BYTES = 512 * 1024
#: The SP-initiated flow cookie (request id + relay state), signed with the JWT secret.
COOKIE_NAME = "mymlflow_saml_flow"
COOKIE_PATH = "/api/v1/auth/saml"
FLOW_TTL_SECONDS = 600
#: Replay rows live at most this long when the assertion names no expiry.
REPLAY_DEFAULT_TTL = timedelta(hours=1)
#: At most this many IdP certificates per workspace (rotation keeps the old + the new).
MAX_IDP_CERTS = 4

#: Attribute names tried when the admin did not name one (common IdP defaults).
EMAIL_ATTRIBUTES = (
    "email",
    "mail",
    "emailaddress",
    "http://schemas.xmlsoap.org/ws/2005/05/identity/claims/emailaddress",
    "urn:oid:0.9.2342.19200300.100.1.3",
)
NAME_ATTRIBUTES = (
    "displayName",
    "name",
    "http://schemas.microsoft.com/identity/claims/displayname",
    "urn:oid:2.16.840.1.113730.3.1.241",
)
GROUP_ATTRIBUTES = (
    "groups",
    "memberOf",
    "http://schemas.microsoft.com/ws/2008/06/identity/claims/groups",
)


class SamlError(sso.SsoError):
    """A refused SAML step; ``code`` is stable (``saml_*`` / ``sso_*``)."""


# ---------------------------------------------------------------- endpoints


def provider_key(workspace_id: str) -> str:
    return f"saml:{workspace_id}"


def _base() -> str:
    return sso.public_base() + "/api/v1/auth/saml/"


def sp_entity_id(workspace_id: str) -> str:
    """Our entity id: the SP metadata URL (unique per workspace, stable)."""
    return f"{_base()}{workspace_id}/metadata"


def acs_url(workspace_id: str) -> str:
    return f"{_base()}{workspace_id}/acs"


def login_url(workspace_id: str) -> str:
    return f"{_base()}{workspace_id}/login"


def skew() -> timedelta:
    return timedelta(seconds=get_settings().saml_clock_skew_seconds)


# ---------------------------------------------------------- SP key + metadata


def generate_sp_keypair(workspace_id: str) -> tuple[str, str]:
    """A fresh RSA-2048 key (encrypted with the server key) and its self-signed certificate.

    The certificate only publishes the key the IdP may encrypt assertions to;
    its dates are not checked by anyone, so it is long-lived.
    """
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.x509.oid import NameOID

    from pycaret_server import crypto

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, f"mymlflow SAML SP {workspace_id[:8]}")])
    now = datetime.now(UTC)
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(days=1))
        .not_valid_after(now + timedelta(days=3650))
        .sign(key, hashes.SHA256())
    )
    key_pem = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode("ascii")
    cert_pem = cert.public_bytes(serialization.Encoding.PEM).decode("ascii")
    return crypto.encrypt(key_pem), cert_pem


def sp_private_key(cfg: WorkspaceSamlConfig) -> Any:
    from cryptography.hazmat.primitives import serialization

    from pycaret_server import crypto

    return serialization.load_pem_private_key(crypto.decrypt(cfg.sp_private_key_enc).encode("ascii"), None)


def _x(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")


def sp_metadata_xml(cfg: WorkspaceSamlConfig) -> str:
    """SP metadata the admin hands to the IdP (entity id, ACS, encryption certificate)."""
    ws = cfg.workspace_id
    cert_b64 = saml_xml.certificate_b64(saml_xml.load_certificate(cfg.sp_cert_pem))
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        f'<md:EntityDescriptor xmlns:md="{NS_MD}" xmlns:ds="{NS_DS}" entityID="{_x(sp_entity_id(ws))}">'
        f'<md:SPSSODescriptor AuthnRequestsSigned="false" WantAssertionsSigned="true" '
        f'protocolSupportEnumeration="{NS_SAMLP}">'
        '<md:KeyDescriptor use="encryption"><ds:KeyInfo><ds:X509Data>'
        f"<ds:X509Certificate>{cert_b64}</ds:X509Certificate>"
        "</ds:X509Data></ds:KeyInfo></md:KeyDescriptor>"
        f"<md:NameIDFormat>{NAMEID_EMAIL}</md:NameIDFormat>"
        f'<md:AssertionConsumerService Binding="{BINDING_POST}" Location="{_x(acs_url(ws))}" index="0" isDefault="true"/>'
        "</md:SPSSODescriptor></md:EntityDescriptor>"
    )


# -------------------------------------------------------------- IdP metadata


@dataclass(frozen=True)
class IdpMetadata:
    entity_id: str
    sso_url: str
    certs: list[str]  # PEM


def cert_pem(cert: Any) -> str:
    from cryptography.hazmat.primitives import serialization

    return cert.public_bytes(serialization.Encoding.PEM).decode("ascii")


def parse_idp_metadata(xml: bytes | str) -> IdpMetadata:
    """Entity id, the HTTP-Redirect SSO URL and the signing certificates of an IdP metadata file."""
    try:
        root = saml_xml.parse(xml, max_bytes=MAX_METADATA_BYTES)
    except XmlError as e:
        raise SamlError("saml_metadata_invalid", e.detail) from e
    entity = root
    if root.is_(NS_MD, "EntitiesDescriptor"):
        entities = [e for e in root.elements() if e.is_(NS_MD, "EntityDescriptor")]
        entities = [e for e in entities if e.find(NS_MD, "IDPSSODescriptor") is not None]
        if len(entities) != 1:
            raise SamlError("saml_metadata_invalid", "expected one identity provider")
        entity = entities[0]
    if not entity.is_(NS_MD, "EntityDescriptor"):
        raise SamlError("saml_metadata_invalid", "not SAML metadata")
    idp = entity.find(NS_MD, "IDPSSODescriptor")
    entity_id = (entity.get("entityID") or "").strip()
    if idp is None or not entity_id:
        raise SamlError("saml_metadata_invalid", "no IDPSSODescriptor")
    services = idp.find_all(NS_MD, "SingleSignOnService")
    hit = next((s for s in services if s.get("Binding") == BINDING_REDIRECT and s.get("Location")), None)
    sso_url = (hit.get("Location") or "").strip() if hit is not None else ""
    if not sso_url:
        raise SamlError("saml_metadata_invalid", "no HTTP-Redirect SingleSignOnService")
    certs: list[str] = []
    for kd in idp.find_all(NS_MD, "KeyDescriptor"):
        if kd.get("use") not in (None, "signing"):
            continue
        for ki in kd.find_all(NS_DS, "KeyInfo"):
            for xd in ki.find_all(NS_DS, "X509Data"):
                for c in xd.find_all(NS_DS, "X509Certificate"):
                    try:
                        pem = cert_pem(saml_xml.load_certificate(c.text()))
                    except XmlError as e:
                        raise SamlError("saml_cert_invalid", e.detail) from e
                    if pem not in certs:
                        certs.append(pem)
    if not certs:
        raise SamlError("saml_metadata_invalid", "no signing certificate")
    return IdpMetadata(entity_id=entity_id, sso_url=sso_url, certs=certs[:MAX_IDP_CERTS])


def fetch_idp_metadata(url: str) -> IdpMetadata:
    """Download IdP metadata through the egress guard (https, public hosts only)."""
    import httpx

    sso.check_idp_url(url)
    try:
        with sso._client() as c:  # noqa: SLF001 - the shared, egress-guarded client
            r = c.get(url, headers={"Accept": "application/samlmetadata+xml, application/xml, text/xml"})
    except httpx.HTTPError as e:
        raise SamlError("sso_provider_unavailable", type(e).__name__) from e
    except Exception as e:  # noqa: BLE001 - egress refusal
        raise SamlError("sso_idp_url_blocked", type(e).__name__) from e
    if r.status_code != 200:
        raise SamlError("sso_provider_unavailable", f"answered {r.status_code}")
    if len(r.content) > MAX_METADATA_BYTES:
        raise SamlError("saml_metadata_invalid", "metadata too large")
    return parse_idp_metadata(r.content)


def normalise_certs(raw: list[str]) -> list[str]:
    """PEM certificates (accepts PEM or the bare base64 of metadata); refuses junk."""
    out: list[str] = []
    for item in raw:
        if not (item or "").strip():
            continue
        try:
            pem = cert_pem(saml_xml.load_certificate(item))
        except XmlError as e:
            raise SamlError("saml_cert_invalid", e.detail) from e
        if pem not in out:
            out.append(pem)
    if not out:
        raise SamlError("saml_cert_invalid", "at least one certificate is required")
    if len(out) > MAX_IDP_CERTS:
        raise SamlError("saml_cert_invalid", f"at most {MAX_IDP_CERTS} certificates")
    return out


def describe_cert(pem: str) -> dict[str, Any]:
    from cryptography.hazmat.primitives import hashes

    cert = saml_xml.load_certificate(pem)
    try:
        not_after = cert.not_valid_after_utc
    except AttributeError:  # cryptography < 42
        not_after = cert.not_valid_after.replace(tzinfo=UTC)
    return {
        "fingerprint_sha256": cert.fingerprint(hashes.SHA256()).hex(":").upper(),
        "subject": cert.subject.rfc4514_string()[:256],
        "not_after": not_after,
    }


# ------------------------------------------------------------- domains


def effective_domains(cfg: WorkspaceSamlConfig) -> list[str]:
    """The config's domains that the operator verified (``PYCARET_SSO_ALLOWED_DOMAINS``)."""
    ok = sso.operator_domains()
    return [d for d in (cfg.allowed_domains or []) if d in ok]


def find_config_for_domain(db: Session, domain: str) -> WorkspaceSamlConfig | None:
    for cfg in db.scalars(select(WorkspaceSamlConfig).where(WorkspaceSamlConfig.enabled.is_(True))):
        if domain in effective_domains(cfg):
            return cfg
    return None


def domain_conflict(db: Session, domains: list[str], workspace_id: str) -> str | None:
    """A domain already claimed by another SAML config, or by any OIDC config (one IdP per domain)."""
    for cfg in db.scalars(
        select(WorkspaceSamlConfig).where(
            WorkspaceSamlConfig.enabled.is_(True), WorkspaceSamlConfig.workspace_id != workspace_id
        )
    ):
        for d in cfg.allowed_domains or []:
            if d in domains:
                return d
    for oidc in db.scalars(select(WorkspaceSsoConfig).where(WorkspaceSsoConfig.enabled.is_(True))):
        for d in oidc.allowed_domains or []:
            if d in domains:
                return d
    return None


# ------------------------------------------------------------ AuthnRequest


@dataclass(frozen=True)
class Flow:
    workspace_id: str
    request_id: str
    relay_state: str


def new_flow(workspace_id: str) -> Flow:
    # An xs:ID must not start with a digit.
    return Flow(workspace_id, "_" + secrets.token_hex(20), secrets.token_urlsafe(24))


def encode_flow(flow: Flow) -> str:
    s = get_settings()
    return jwt.encode(
        {
            "typ": "saml_flow",
            "ws": flow.workspace_id,
            "rid": flow.request_id,
            "rs": flow.relay_state,
            "exp": int(time.time()) + FLOW_TTL_SECONDS,
        },
        s.jwt_secret,
        algorithm=s.jwt_algorithm,
    )


def decode_flow(cookie: str | None, workspace_id: str) -> Flow | None:
    """The SP-initiated flow bound to this browser, or ``None`` (none, expired, other workspace)."""
    if not cookie:
        return None
    s = get_settings()
    try:
        c = jwt.decode(cookie, s.jwt_secret, algorithms=[s.jwt_algorithm])
    except jwt.InvalidTokenError:
        return None
    if c.get("typ") != "saml_flow" or c.get("ws") != workspace_id:
        return None
    return Flow(str(c["ws"]), str(c["rid"]), str(c.get("rs") or ""))


def _instant(dt: datetime) -> str:
    return dt.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def authn_request_xml(cfg: WorkspaceSamlConfig, flow: Flow, *, now: datetime | None = None) -> str:
    ws = cfg.workspace_id
    return (
        f'<samlp:AuthnRequest xmlns:samlp="{NS_SAMLP}" xmlns:saml="{NS_SAML}" '
        f'ID="{flow.request_id}" Version="2.0" IssueInstant="{_instant(now or datetime.now(UTC))}" '
        f'Destination="{_x(cfg.idp_sso_url)}" AssertionConsumerServiceURL="{_x(acs_url(ws))}" '
        f'ProtocolBinding="{BINDING_POST}">'
        f"<saml:Issuer>{_x(sp_entity_id(ws))}</saml:Issuer>"
        f'<samlp:NameIDPolicy Format="{NAMEID_UNSPECIFIED}" AllowCreate="true"/>'
        "</samlp:AuthnRequest>"
    )


def redirect_url(cfg: WorkspaceSamlConfig, flow: Flow, *, now: datetime | None = None) -> str:
    """The IdP URL with the deflated, base64 AuthnRequest (HTTP-Redirect binding)."""
    xml = authn_request_xml(cfg, flow, now=now).encode("utf-8")
    comp = zlib.compressobj(9, zlib.DEFLATED, -15)  # raw DEFLATE, as the binding requires
    deflated = comp.compress(xml) + comp.flush()
    query = urlencode({"SAMLRequest": base64.b64encode(deflated).decode("ascii"), "RelayState": flow.relay_state})
    sep = "&" if "?" in cfg.idp_sso_url else "?"
    return f"{cfg.idp_sso_url}{sep}{query}"


# --------------------------------------------------------------- Response


def _time(value: str | None, code: str = "saml_response_invalid") -> datetime | None:
    if value is None:
        return None
    v = value.strip()
    try:
        if v.endswith("Z"):
            v = v[:-1] + "+00:00"
        dt = datetime.fromisoformat(v)
    except ValueError as e:
        raise SamlError(code, f"bad time {value!r}") from e
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def _issuer(el: Element) -> str | None:
    found = el.find_all(NS_SAML, "Issuer")
    if len(found) > 1:
        raise SamlError("saml_response_invalid", "several Issuer elements")
    return found[0].text().strip() if found else None


@dataclass(frozen=True)
class Assertion:
    assertion_id: str
    name_id: str
    name_id_format: str | None
    attributes: dict[str, list[str]]
    not_on_or_after: datetime | None


def _attributes(assertion: Element) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for stmt in assertion.find_all(NS_SAML, "AttributeStatement"):
        for attr in stmt.find_all(NS_SAML, "Attribute"):
            name = attr.get("Name") or ""
            if not name:
                continue
            values = [v.text().strip() for v in attr.find_all(NS_SAML, "AttributeValue")]
            out.setdefault(name, []).extend(v for v in values if v)
    return out


def _first(attrs: dict[str, list[str]], names: tuple[str, ...]) -> list[str]:
    lowered = {k.lower(): v for k, v in attrs.items()}
    for n in names:
        if n in attrs and attrs[n]:
            return attrs[n]
        if n.lower() in lowered and lowered[n.lower()]:
            return lowered[n.lower()]
    return []


def consume_response(
    db: Session,
    cfg: WorkspaceSamlConfig,
    saml_response_b64: str,
    flow: Flow | None,
    *,
    now: datetime | None = None,
) -> Assertion:
    """Verify a posted ``SAMLResponse`` (see the module docstring) and record its id (caller commits)."""
    now = now or datetime.now(UTC)
    tolerance = skew()
    ws = cfg.workspace_id
    if not saml_response_b64 or len(saml_response_b64) > MAX_RESPONSE_BYTES * 4 // 3 + 8:
        raise SamlError("saml_too_large" if saml_response_b64 else "saml_response_invalid", "size")
    try:
        raw = base64.b64decode("".join(saml_response_b64.split()), validate=True)
    except (ValueError, TypeError) as e:
        raise SamlError("saml_response_invalid", "not base64") from e
    try:
        root = saml_xml.parse(raw, max_bytes=MAX_RESPONSE_BYTES)
        saml_xml.assert_unique_ids(root)
    except XmlError as e:
        raise SamlError(e.code, e.detail) from e
    if not root.is_(NS_SAMLP, "Response"):
        raise SamlError("saml_response_invalid", "not a Response")
    if root.get("Version") != "2.0":
        raise SamlError("saml_response_invalid", "version")

    destination = root.get("Destination")
    if destination is not None and destination != acs_url(ws):
        raise SamlError("saml_destination_mismatch", destination[:200])
    top_issuer = _issuer(root)
    if top_issuer is not None and top_issuer != cfg.idp_entity_id:
        raise SamlError("saml_issuer_mismatch", top_issuer[:200])

    status_el = root.find(NS_SAMLP, "Status")
    code_el = status_el.find(NS_SAMLP, "StatusCode") if status_el is not None else None
    if code_el is None or code_el.get("Value") != STATUS_SUCCESS:
        raise SamlError("saml_status_not_success", (code_el.get("Value") if code_el else "") or "")

    in_response_to = root.get("InResponseTo")
    if flow is not None:
        if in_response_to != flow.request_id:
            raise SamlError("saml_in_response_to_mismatch", "InResponseTo does not match this browser's request")
    else:
        if in_response_to is not None:
            # Solicited by a request this browser has no record of (expired or other browser).
            raise SamlError("saml_in_response_to_mismatch", "no pending request in this browser")
        if not cfg.allow_idp_initiated:
            raise SamlError("saml_idp_initiated_not_allowed", "unsolicited response")

    try:
        certs = [saml_xml.load_certificate(c) for c in (cfg.idp_certs or [])]
    except XmlError as e:
        raise SamlError("saml_cert_invalid", e.detail) from e
    if not certs:
        raise SamlError("saml_not_configured", "no IdP certificate")

    response_signed = False
    try:
        if saml_xml.signature_of(root) is not None:
            saml_xml.verify_enveloped(root, certs)
            response_signed = True

        plain = root.find_all(NS_SAML, "Assertion")
        encrypted = root.find_all(NS_SAML, "EncryptedAssertion")
        if len(plain) + len(encrypted) != 1:
            raise SamlError("saml_response_invalid", "expected exactly one assertion")
        if encrypted:
            assertion = saml_xml.decrypt_element(encrypted[0], sp_private_key(cfg))
            if not assertion.is_(NS_SAML, "Assertion"):
                raise SamlError("saml_response_invalid", "encrypted content is not an Assertion")
            saml_xml.assert_unique_ids(assertion)
        else:
            assertion = plain[0]
        if saml_xml.signature_of(assertion) is not None:
            saml_xml.verify_enveloped(assertion, certs)
        elif not response_signed:
            raise SamlError("saml_signature_missing", "neither the response nor the assertion is signed")
    except XmlError as e:
        raise SamlError(e.code, e.detail) from e

    assertion_id = assertion.get("ID") or ""
    if not assertion_id or assertion.get("Version") != "2.0":
        raise SamlError("saml_response_invalid", "assertion ID / version")
    if _issuer(assertion) != cfg.idp_entity_id:
        raise SamlError("saml_issuer_mismatch", "assertion issuer")

    # Conditions: time window + audience.
    conditions = assertion.find_all(NS_SAML, "Conditions")
    if len(conditions) != 1:
        raise SamlError("saml_response_invalid", "expected one Conditions")
    cond = conditions[0]
    not_before = _time(cond.get("NotBefore"))
    not_after = _time(cond.get("NotOnOrAfter"))
    if not_before is not None and now + tolerance < not_before:
        raise SamlError("saml_assertion_expired", "not yet valid")
    if not_after is not None and now - tolerance >= not_after:
        raise SamlError("saml_assertion_expired", "expired")
    audiences = [
        a.text().strip()
        for r in cond.find_all(NS_SAML, "AudienceRestriction")
        for a in r.find_all(NS_SAML, "Audience")
    ]
    if sp_entity_id(ws) not in audiences:
        raise SamlError("saml_audience_mismatch", "our entity id is not an audience")

    # Subject + bearer confirmation.
    subject = assertion.one(NS_SAML, "Subject", "saml_response_invalid")
    name_id_el = subject.find(NS_SAML, "NameID")
    if name_id_el is None or not name_id_el.text().strip():
        raise SamlError("saml_response_invalid", "no NameID")
    confirmed_until: datetime | None = None
    reason = "saml_response_invalid"
    for sc in subject.find_all(NS_SAML, "SubjectConfirmation"):
        if sc.get("Method") != CM_BEARER:
            continue
        data = sc.find(NS_SAML, "SubjectConfirmationData")
        if data is None:
            continue
        if data.get("Recipient") != acs_url(ws):
            reason = "saml_recipient_mismatch"
            continue
        until = _time(data.get("NotOnOrAfter"))
        if until is None or now - tolerance >= until:
            reason = "saml_assertion_expired"
            continue
        nb = _time(data.get("NotBefore"))
        if nb is not None:  # a bearer confirmation must not carry NotBefore
            continue
        irt = data.get("InResponseTo")
        if flow is not None and irt is not None and irt != flow.request_id:
            reason = "saml_in_response_to_mismatch"
            continue
        if flow is None and irt is not None:
            reason = "saml_in_response_to_mismatch"
            continue
        confirmed_until = until
        break
    if confirmed_until is None:
        raise SamlError(reason, "no valid bearer SubjectConfirmation")

    for stmt in assertion.find_all(NS_SAML, "AuthnStatement"):
        session_end = _time(stmt.get("SessionNotOnOrAfter"))
        if session_end is not None and now - tolerance >= session_end:
            raise SamlError("saml_assertion_expired", "IdP session over")

    record_assertion(db, cfg.idp_entity_id, assertion_id, confirmed_until, now=now)
    return Assertion(
        assertion_id=assertion_id,
        name_id=name_id_el.text().strip(),
        name_id_format=name_id_el.get("Format"),
        attributes=_attributes(assertion),
        not_on_or_after=not_after,
    )


def record_assertion(
    db: Session, issuer: str, assertion_id: str, until: datetime | None, *, now: datetime
) -> None:
    """Insert the assertion id once; a second sight on any replica is a replay."""
    db.execute(delete(SamlReplay).where(SamlReplay.expires_at < now))
    key = hashlib.sha256(f"{issuer}\x00{assertion_id}".encode()).hexdigest()
    expires = min(until or now + REPLAY_DEFAULT_TTL, now + REPLAY_DEFAULT_TTL) + skew()
    # The caller rolls the transaction back on any refusal (a replay included).
    try:
        db.add(SamlReplay(assertion_key=key, expires_at=expires))
        db.flush()
    except IntegrityError as e:
        raise SamlError("saml_replay", "assertion already used") from e


def identity_from(cfg: WorkspaceSamlConfig, a: Assertion) -> sso.Identity:
    """The account identity from a verified assertion (attribute names from the config or defaults)."""
    attrs = a.attributes
    emails = _first(attrs, (cfg.email_attribute,) if cfg.email_attribute else EMAIL_ATTRIBUTES)
    email = emails[0] if emails else None
    if email is None and ("@" in a.name_id) and a.name_id_format in (None, NAMEID_EMAIL, NAMEID_UNSPECIFIED):
        email = a.name_id
    names = _first(attrs, (cfg.name_attribute,) if cfg.name_attribute else NAME_ATTRIBUTES)
    groups = _first(attrs, (cfg.groups_attribute,) if cfg.groups_attribute else GROUP_ATTRIBUTES)
    return sso.Identity(
        subject=a.name_id[:255],
        email=email.strip().lower() if email else None,
        # The IdP vouches for addresses of the operator-verified domains it serves.
        email_verified=True,
        name=(names[0][:128] if names else None),
        groups=tuple(g[:256] for g in groups[:200]),
    )
