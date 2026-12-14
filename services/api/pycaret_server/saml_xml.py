"""Small, hardened XML toolkit for SAML: parsing, Exclusive C14N, XML-DSig verification, XML-Enc decryption.

Own code on the standard library (``pyexpat``) and ``cryptography``. The
native ``xmlsec`` / ``lxml`` stacks the usual SAML libraries need are not
available in every install (air-gapped images, slim containers), so this
module implements exactly the subset SAML 2.0 Web SSO uses and refuses the
rest:

* **Parsing** -- no DTD (a ``<!DOCTYPE`` is refused outright, so no entity
  expansion or external entities), no processing instructions, bounded
  depth and size. Prefixes and ``xmlns`` declarations are kept so the tree
  can be canonicalized byte-for-byte.
* **Canonicalization** -- Exclusive XML Canonicalization 1.0 (with or without
  comments, with an ``InclusiveNamespaces`` prefix list): the method every
  mainstream identity provider signs with. Inclusive C14N is refused.
* **Signatures** -- enveloped signatures with exactly one same-document
  reference; RSA-SHA256/384/512 and ECDSA-SHA256/384/512; SHA-256/384/512
  digests. SHA-1 is refused. The key is never taken from the document:
  only the certificates configured for the identity provider count.
* **Decryption** -- ``EncryptedAssertion`` with RSA-OAEP key transport and
  AES-CBC / AES-GCM content encryption. RSA PKCS#1 v1.5 key transport is
  refused (padding-oracle prone).
"""

from __future__ import annotations

import base64
import hashlib
import hmac
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Any
from xml.parsers import expat

NS_XML = "http://www.w3.org/XML/1998/namespace"
NS_DS = "http://www.w3.org/2000/09/xmldsig#"
NS_XENC = "http://www.w3.org/2001/04/xmlenc#"
NS_XENC11 = "http://www.w3.org/2009/xmlenc11#"
NS_EXC_C14N = "http://www.w3.org/2001/10/xml-exc-c14n#"

EXC_C14N = "http://www.w3.org/2001/10/xml-exc-c14n#"
EXC_C14N_COMMENTS = "http://www.w3.org/2001/10/xml-exc-c14n#WithComments"
ENVELOPED = "http://www.w3.org/2000/09/xmldsig#enveloped-signature"

SIGNATURE_METHODS: dict[str, tuple[str, str]] = {
    "http://www.w3.org/2001/04/xmldsig-more#rsa-sha256": ("rsa", "sha256"),
    "http://www.w3.org/2001/04/xmldsig-more#rsa-sha384": ("rsa", "sha384"),
    "http://www.w3.org/2001/04/xmldsig-more#rsa-sha512": ("rsa", "sha512"),
    "http://www.w3.org/2001/04/xmldsig-more#ecdsa-sha256": ("ec", "sha256"),
    "http://www.w3.org/2001/04/xmldsig-more#ecdsa-sha384": ("ec", "sha384"),
    "http://www.w3.org/2001/04/xmldsig-more#ecdsa-sha512": ("ec", "sha512"),
}
DIGEST_METHODS: dict[str, str] = {
    "http://www.w3.org/2001/04/xmlenc#sha256": "sha256",
    "http://www.w3.org/2001/04/xmldsig-more#sha384": "sha384",
    "http://www.w3.org/2001/04/xmlenc#sha512": "sha512",
}
BLOCK_CIPHERS: dict[str, tuple[str, int]] = {
    "http://www.w3.org/2001/04/xmlenc#aes128-cbc": ("cbc", 16),
    "http://www.w3.org/2001/04/xmlenc#aes192-cbc": ("cbc", 24),
    "http://www.w3.org/2001/04/xmlenc#aes256-cbc": ("cbc", 32),
    "http://www.w3.org/2009/xmlenc11#aes128-gcm": ("gcm", 16),
    "http://www.w3.org/2009/xmlenc11#aes192-gcm": ("gcm", 24),
    "http://www.w3.org/2009/xmlenc11#aes256-gcm": ("gcm", 32),
}
KEY_TRANSPORT_OAEP = (
    "http://www.w3.org/2001/04/xmlenc#rsa-oaep-mgf1p",
    "http://www.w3.org/2009/xmlenc11#rsa-oaep",
)

MAX_DEPTH = 64
MAX_NODES = 20000


class XmlError(Exception):
    """A refused document. ``code`` is stable (``saml_*``)."""

    def __init__(self, code: str, detail: str = "") -> None:
        super().__init__(detail or code)
        self.code = code
        self.detail = detail


# ------------------------------------------------------------------ tree


@dataclass(eq=False)
class Element:
    qname: str
    attrs: dict[str, str]  # qname -> value, xmlns declarations included, document order
    parent: Element | None = None
    children: list[Any] = field(default_factory=list)  # Element | Text | Comment

    # -- names ----------------------------------------------------------
    @property
    def prefix(self) -> str:
        return self.qname.split(":", 1)[0] if ":" in self.qname else ""

    @property
    def local(self) -> str:
        return self.qname.split(":", 1)[1] if ":" in self.qname else self.qname

    def declared(self) -> dict[str, str]:
        """Namespace declarations on this element (prefix -> uri; '' = default)."""
        out: dict[str, str] = {}
        for k, v in self.attrs.items():
            if k == "xmlns":
                out[""] = v
            elif k.startswith("xmlns:"):
                out[k[6:]] = v
        return out

    def in_scope(self) -> dict[str, str]:
        chain: list[Element] = []
        node: Element | None = self
        while node is not None:
            chain.append(node)
            node = node.parent
        scope: dict[str, str] = {"xml": NS_XML}
        for el in reversed(chain):
            scope.update(el.declared())
        return scope

    def resolve(self, prefix: str, scope: dict[str, str] | None = None) -> str:
        scope = scope if scope is not None else self.in_scope()
        if prefix == "xml":
            return NS_XML
        uri = scope.get(prefix, "")
        if prefix and not uri:
            raise XmlError("saml_xml_invalid", f"undeclared prefix {prefix!r}")
        return uri

    @property
    def ns(self) -> str:
        return self.resolve(self.prefix)

    def is_(self, ns: str, local: str) -> bool:
        return self.local == local and self.ns == ns

    # -- navigation -----------------------------------------------------
    def elements(self) -> list[Element]:
        return [c for c in self.children if isinstance(c, Element)]

    def find_all(self, ns: str, local: str) -> list[Element]:
        return [c for c in self.elements() if c.is_(ns, local)]

    def find(self, ns: str, local: str) -> Element | None:
        found = self.find_all(ns, local)
        return found[0] if found else None

    def one(self, ns: str, local: str, code: str = "saml_xml_invalid") -> Element:
        found = self.find_all(ns, local)
        if len(found) != 1:
            raise XmlError(code, f"expected exactly one {local}, found {len(found)}")
        return found[0]

    def iter(self) -> Iterator[Element]:
        yield self
        for c in self.elements():
            yield from c.iter()

    def text(self) -> str:
        """All descendant text (comments never split a value)."""
        parts: list[str] = []
        for c in self.children:
            if isinstance(c, Text):
                parts.append(c.data)
            elif isinstance(c, Element):
                parts.append(c.text())
        return "".join(parts)

    def get(self, name: str, default: str | None = None) -> str | None:
        """An unprefixed attribute (SAML protocol attributes are unqualified)."""
        return self.attrs.get(name, default)


@dataclass(eq=False)
class Text:
    data: str


@dataclass(eq=False)
class Comment:
    data: str


def parse(data: bytes | str, *, max_bytes: int = 512 * 1024) -> Element:
    """Parse untrusted XML into an :class:`Element` tree (no DTD, no PIs)."""
    raw = data.encode("utf-8") if isinstance(data, str) else data
    if len(raw) > max_bytes:
        raise XmlError("saml_too_large", f"{len(raw)} bytes")
    parser = expat.ParserCreate(encoding=None)  # namespace processing off: keep prefixes
    try:
        parser.SetParamEntityParsing(expat.XML_PARAM_ENTITY_PARSING_NEVER)
    except AttributeError:  # pragma: no cover - very old expat
        pass
    parser.ordered_attributes = True
    parser.buffer_text = True
    root: list[Element] = []
    stack: list[Element] = []
    count = [0]

    def refuse(*_a: Any) -> None:
        raise XmlError("saml_xml_forbidden", "DTDs, entities and processing instructions are refused")

    def start(name: str, attrs: list[str]) -> None:
        count[0] += 1
        if count[0] > MAX_NODES or len(stack) >= MAX_DEPTH:
            raise XmlError("saml_too_large", "document too deep or too large")
        pairs = dict(zip(attrs[0::2], attrs[1::2], strict=True))
        if len(pairs) * 2 != len(attrs):
            raise XmlError("saml_xml_invalid", "duplicate attribute")
        el = Element(name, pairs, stack[-1] if stack else None)
        if stack:
            stack[-1].children.append(el)
        elif root:
            raise XmlError("saml_xml_invalid", "more than one root")
        else:
            root.append(el)
        stack.append(el)

    def end(_name: str) -> None:
        stack.pop()

    def chars(text: str) -> None:
        if stack:
            stack[-1].children.append(Text(text))

    def comment(text: str) -> None:
        if stack:
            stack[-1].children.append(Comment(text))

    parser.StartElementHandler = start
    parser.EndElementHandler = end
    parser.CharacterDataHandler = chars
    parser.CommentHandler = comment
    parser.StartDoctypeDeclHandler = refuse
    parser.EntityDeclHandler = refuse
    parser.UnparsedEntityDeclHandler = refuse
    parser.ExternalEntityRefHandler = refuse  # type: ignore[assignment]
    parser.ProcessingInstructionHandler = refuse
    try:
        parser.Parse(raw, True)
    except expat.ExpatError as e:
        raise XmlError("saml_xml_invalid", str(e)) from e
    if not root:
        raise XmlError("saml_xml_invalid", "empty document")
    # Every prefix must resolve (a dangling one could be bound later by a wrapper).
    for el in root[0].iter():
        scope = el.in_scope()
        el.resolve(el.prefix, scope)
        for k in el.attrs:
            if ":" in k and not k.startswith("xmlns:"):
                el.resolve(k.split(":", 1)[0], scope)
    return root[0]


# -------------------------------------------------------- exclusive c14n


def _esc_text(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace("\r", "&#xD;")


def _esc_attr(s: str) -> str:
    return (
        s.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace('"', "&quot;")
        .replace("\t", "&#x9;")
        .replace("\n", "&#xA;")
        .replace("\r", "&#xD;")
    )


def canonicalize(
    apex: Element,
    *,
    inclusive_prefixes: list[str] | None = None,
    with_comments: bool = False,
    exclude: Element | None = None,
) -> bytes:
    """Exclusive XML Canonicalization 1.0 of the subtree at ``apex``.

    ``exclude`` drops one descendant (the enveloped-signature transform).
    """
    inclusive = set(inclusive_prefixes or [])
    out: list[str] = []

    def render(el: Element, scope: dict[str, str], rendered: dict[str, str]) -> None:
        scope = {**scope, **el.declared()}
        # Prefixes visibly utilized by the element name and its attributes.
        used = {el.prefix}
        attrs: list[tuple[str, str, str, str]] = []  # (ns uri, local, qname, value)
        for k, v in el.attrs.items():
            if k == "xmlns" or k.startswith("xmlns:"):
                continue
            if ":" in k:
                p, local = k.split(":", 1)
                used.add(p)
                attrs.append((el.resolve(p, scope), local, k, v))
            else:
                attrs.append(("", k, k, v))
        candidates = used | {p for p in inclusive if p != "#default"}
        if "#default" in inclusive:
            candidates.add("")
        ns_out: list[tuple[str, str]] = []
        new_rendered = dict(rendered)
        for p in candidates:
            if p == "xml":
                continue
            uri = scope.get(p, "")
            if p and not uri:
                if p in used:
                    raise XmlError("saml_xml_invalid", f"undeclared prefix {p!r}")
                continue  # an InclusiveNamespaces prefix not in scope here
            if p == "":
                if rendered.get("", "") == uri:
                    continue
            elif rendered.get(p) == uri:
                continue
            ns_out.append((p, uri))
            new_rendered[p] = uri
        ns_out.sort(key=lambda t: t[0])
        attrs.sort(key=lambda t: (t[0], t[1]))
        out.append("<" + el.qname)
        for p, uri in ns_out:
            out.append(f' xmlns="{_esc_attr(uri)}"' if p == "" else f' xmlns:{p}="{_esc_attr(uri)}"')
        for _uri, _local, qname, value in attrs:
            out.append(f' {qname}="{_esc_attr(value)}"')
        out.append(">")
        for c in el.children:
            if isinstance(c, Text):
                out.append(_esc_text(c.data))
            elif isinstance(c, Comment):
                if with_comments:
                    out.append(f"<!--{c.data}-->")
            elif c is not exclude:
                render(c, scope, new_rendered)
        out.append(f"</{el.qname}>")

    parent_scope = apex.parent.in_scope() if apex.parent is not None else {"xml": NS_XML}
    render(apex, parent_scope, {"": ""})
    return "".join(out).encode("utf-8")


# ------------------------------------------------------------- signatures


def _b64(text: str) -> bytes:
    try:
        return base64.b64decode("".join(text.split()), validate=True)
    except (ValueError, TypeError) as e:
        raise XmlError("saml_signature_invalid", "bad base64") from e


def _hash(name: str):  # noqa: ANN202 - cryptography hash instance
    from cryptography.hazmat.primitives import hashes

    return {"sha256": hashes.SHA256(), "sha384": hashes.SHA384(), "sha512": hashes.SHA512()}[name]


def _c14n_params(method_el: Element) -> tuple[bool, list[str]]:
    alg = method_el.get("Algorithm")
    if alg not in (EXC_C14N, EXC_C14N_COMMENTS):
        raise XmlError("saml_signature_unsupported", f"canonicalization {alg!r}")
    prefixes: list[str] = []
    inc = method_el.find(NS_EXC_C14N, "InclusiveNamespaces")
    if inc is not None:
        prefixes = (inc.get("PrefixList") or "").split()
    return alg == EXC_C14N_COMMENTS, prefixes


def signature_of(element: Element) -> Element | None:
    """The ``ds:Signature`` that is a direct child of ``element`` (at most one)."""
    sigs = element.find_all(NS_DS, "Signature")
    if len(sigs) > 1:
        raise XmlError("saml_signature_invalid", "more than one signature")
    return sigs[0] if sigs else None


def verify_enveloped(element: Element, certificates: list[Any]) -> None:
    """Verify the enveloped signature of ``element`` against ``certificates``.

    The signature must be a direct child of ``element`` and reference exactly
    ``element`` (by its ``ID``): what was checked is exactly what the caller
    reads, which is what defeats signature-wrapping attacks.
    """
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives.asymmetric import ec, padding, rsa
    from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature

    sig = signature_of(element)
    if sig is None:
        raise XmlError("saml_signature_missing", "not signed")
    element_id = element.get("ID")
    if not element_id:
        raise XmlError("saml_signature_invalid", "signed element has no ID")
    signed_info = sig.one(NS_DS, "SignedInfo", "saml_signature_invalid")
    with_comments, prefixes = _c14n_params(
        signed_info.one(NS_DS, "CanonicalizationMethod", "saml_signature_invalid")
    )
    method = signed_info.one(NS_DS, "SignatureMethod", "saml_signature_invalid").get("Algorithm")
    if method not in SIGNATURE_METHODS:
        raise XmlError("saml_signature_unsupported", f"signature method {method!r}")
    key_type, hash_name = SIGNATURE_METHODS[method]
    ref = signed_info.one(NS_DS, "Reference", "saml_signature_invalid")
    if ref.get("URI") != "#" + element_id:
        raise XmlError("saml_signature_invalid", "the signature does not cover this element")

    # Transforms: enveloped-signature, then exclusive c14n (nothing else).
    transforms_el = ref.find(NS_DS, "Transforms")
    transforms = transforms_el.elements() if transforms_el is not None else []
    algs = [t.get("Algorithm") for t in transforms]
    if any(not t.is_(NS_DS, "Transform") for t in transforms) or not algs:
        raise XmlError("saml_signature_invalid", "bad transforms")
    if algs[0] != ENVELOPED or len(algs) > 2:
        raise XmlError("saml_signature_unsupported", f"transforms {algs!r}")
    ref_comments, ref_prefixes = False, []
    if len(algs) == 2:
        ref_comments, ref_prefixes = _c14n_params(transforms[1])
    else:
        raise XmlError("saml_signature_unsupported", "no exclusive canonicalization transform")

    digest_alg = ref.one(NS_DS, "DigestMethod", "saml_signature_invalid").get("Algorithm")
    if digest_alg not in DIGEST_METHODS:
        raise XmlError("saml_signature_unsupported", f"digest {digest_alg!r}")
    expected = _b64(ref.one(NS_DS, "DigestValue", "saml_signature_invalid").text())
    actual = hashlib.new(
        DIGEST_METHODS[digest_alg],
        canonicalize(element, inclusive_prefixes=ref_prefixes, with_comments=ref_comments, exclude=sig),
    ).digest()
    if not hmac.compare_digest(expected, actual):
        raise XmlError("saml_signature_invalid", "digest mismatch")

    signed = canonicalize(signed_info, inclusive_prefixes=prefixes, with_comments=with_comments)
    value = _b64(sig.one(NS_DS, "SignatureValue", "saml_signature_invalid").text())
    for cert in certificates:
        pub = cert.public_key()
        try:
            if key_type == "rsa" and isinstance(pub, rsa.RSAPublicKey):
                pub.verify(value, signed, padding.PKCS1v15(), _hash(hash_name))
                return
            if key_type == "ec" and isinstance(pub, ec.EllipticCurvePublicKey):
                half = len(value) // 2
                if len(value) % 2 or not half:
                    continue
                der = encode_dss_signature(
                    int.from_bytes(value[:half], "big"), int.from_bytes(value[half:], "big")
                )
                pub.verify(der, signed, ec.ECDSA(_hash(hash_name)))
                return
        except InvalidSignature:
            continue
    raise XmlError("saml_signature_invalid", "no configured certificate verifies the signature")


# -------------------------------------------------------------- decryption


def decrypt_element(encrypted_parent: Element, private_key: Any) -> Element:
    """Decrypt the ``xenc:EncryptedData`` child of ``encrypted_parent`` into an element.

    The plaintext is parsed in the namespace context of ``encrypted_parent``,
    as if it stood in its place.
    """
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import padding
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    data = encrypted_parent.one(NS_XENC, "EncryptedData", "saml_decrypt_failed")
    method = data.one(NS_XENC, "EncryptionMethod", "saml_decrypt_failed").get("Algorithm")
    if method not in BLOCK_CIPHERS:
        raise XmlError("saml_decrypt_failed", f"content cipher {method!r}")
    mode, key_len = BLOCK_CIPHERS[method]

    # The wrapped key sits in the EncryptedData's KeyInfo or next to it.
    candidates: list[Element] = []
    key_info = data.find(NS_DS, "KeyInfo")
    if key_info is not None:
        candidates += key_info.find_all(NS_XENC, "EncryptedKey")
    candidates += encrypted_parent.find_all(NS_XENC, "EncryptedKey")
    if len(candidates) != 1:
        raise XmlError("saml_decrypt_failed", "expected one EncryptedKey")
    ek = candidates[0]
    ek_method_el = ek.one(NS_XENC, "EncryptionMethod", "saml_decrypt_failed")
    ek_method = ek_method_el.get("Algorithm")
    if ek_method not in KEY_TRANSPORT_OAEP:
        raise XmlError("saml_decrypt_failed", f"key transport {ek_method!r}")
    digest = "sha1"
    dm = ek_method_el.find(NS_DS, "DigestMethod")
    if dm is not None:
        digest = {
            "http://www.w3.org/2000/09/xmldsig#sha1": "sha1",
            "http://www.w3.org/2001/04/xmlenc#sha256": "sha256",
            "http://www.w3.org/2001/04/xmlenc#sha512": "sha512",
        }.get(dm.get("Algorithm") or "", "")
        if not digest:
            raise XmlError("saml_decrypt_failed", "OAEP digest")
    mgf = digest if ek_method == KEY_TRANSPORT_OAEP[1] else "sha1"
    mgf_el = ek_method_el.find(NS_XENC11, "MGF")
    if mgf_el is not None:
        mgf = {
            "http://www.w3.org/2009/xmlenc11#mgf1sha1": "sha1",
            "http://www.w3.org/2009/xmlenc11#mgf1sha256": "sha256",
            "http://www.w3.org/2009/xmlenc11#mgf1sha512": "sha512",
        }.get(mgf_el.get("Algorithm") or "", "")
        if not mgf:
            raise XmlError("saml_decrypt_failed", "OAEP MGF")
    elif ek_method == KEY_TRANSPORT_OAEP[1]:
        mgf = "sha1"  # xmlenc11#rsa-oaep defaults to MGF1 with SHA-1

    def h(name: str):  # noqa: ANN202
        return {"sha1": hashes.SHA1(), "sha256": hashes.SHA256(), "sha512": hashes.SHA512()}[name]  # noqa: S303 - OAEP SHA-1 is standard and safe here

    wrapped = _b64(
        ek.one(NS_XENC, "CipherData", "saml_decrypt_failed")
        .one(NS_XENC, "CipherValue", "saml_decrypt_failed")
        .text()
    )
    try:
        key = private_key.decrypt(
            wrapped, padding.OAEP(mgf=padding.MGF1(h(mgf)), algorithm=h(digest), label=None)
        )
    except ValueError as e:
        raise XmlError("saml_decrypt_failed", "key unwrap failed") from e
    if len(key) != key_len:
        raise XmlError("saml_decrypt_failed", "wrong key length")
    blob = _b64(
        data.one(NS_XENC, "CipherData", "saml_decrypt_failed")
        .one(NS_XENC, "CipherValue", "saml_decrypt_failed")
        .text()
    )
    try:
        if mode == "gcm":
            if len(blob) < 12 + 16:
                raise XmlError("saml_decrypt_failed", "ciphertext too short")
            plain = AESGCM(key).decrypt(blob[:12], blob[12:], None)
        else:
            if len(blob) < 32 or len(blob) % 16:
                raise XmlError("saml_decrypt_failed", "bad CBC length")
            dec = Cipher(algorithms.AES(key), modes.CBC(blob[:16])).decryptor()
            padded = dec.update(blob[16:]) + dec.finalize()
            pad = padded[-1]
            if not 1 <= pad <= 16:
                raise XmlError("saml_decrypt_failed", "bad padding")
            plain = padded[:-pad]
    except XmlError:
        raise
    except Exception as e:  # noqa: BLE001 - InvalidTag etc.
        raise XmlError("saml_decrypt_failed", type(e).__name__) from e

    # Parse in the parent's namespace context, then detach from the wrapper.
    scope = encrypted_parent.in_scope()
    decls = "".join(
        f' xmlns="{_esc_attr(u)}"' if p == "" else f' xmlns:{p}="{_esc_attr(u)}"'
        for p, u in sorted(scope.items())
        if p != "xml"
    )
    try:
        text = plain.decode("utf-8")
    except UnicodeDecodeError as e:
        raise XmlError("saml_decrypt_failed", "plaintext is not UTF-8") from e
    if text.lstrip().startswith("<?xml"):
        text = text.split("?>", 1)[1]
    wrapper = parse(f"<w{decls}>{text}</w>")
    inner = wrapper.elements()
    if len(inner) != 1:
        raise XmlError("saml_decrypt_failed", "expected one element")
    return inner[0]


# ------------------------------------------------------------ certificates


def load_certificate(pem_or_b64: str) -> Any:
    """An X.509 certificate from PEM or the bare base64 found in metadata."""
    from cryptography import x509

    text = (pem_or_b64 or "").strip()
    try:
        if "BEGIN CERTIFICATE" in text:
            return x509.load_pem_x509_certificate(text.encode("ascii"))
        return x509.load_der_x509_certificate(base64.b64decode("".join(text.split()), validate=True))
    except (ValueError, TypeError) as e:
        raise XmlError("saml_certificate_invalid", str(e)[:120]) from e


def certificate_b64(cert: Any) -> str:
    from cryptography.hazmat.primitives import serialization

    return base64.b64encode(cert.public_bytes(serialization.Encoding.DER)).decode("ascii")


def assert_unique_ids(root: Element) -> None:
    """Refuse a document in which two elements share an ``ID`` (a wrapping-attack staple)."""
    seen: set[str] = set()
    for el in root.iter():
        for name in ("ID", "Id", "id"):
            v = el.attrs.get(name)
            if v is None:
                continue
            if v in seen:
                raise XmlError("saml_xml_invalid", "duplicate ID")
            seen.add(v)
