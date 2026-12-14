"""The own SAML XML toolkit: hardened parser, Exclusive C14N, XML-DSig rules, XML-Enc decryption."""

from __future__ import annotations

import base64
import os

import pytest
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from test_saml import IDP_CERT, IDP_KEY, NS_A, NS_DS, sign

from pycaret_server import saml_xml
from pycaret_server.saml_xml import XmlError

# W3C exc-c14n section 2.2 style: an unused outer prefix is not rendered.
DOC = (
    '<n0:local xmlns:n0="foo:bar" xmlns:n3="ftp://example.org">'
    '<n1:elem2 xmlns:n1="http://example.net" xml:lang="en">'
    '<n3:stuff xmlns:n3="ftp://example.org"/></n1:elem2></n0:local>'
)


def _elem2(root):
    return root.elements()[0]


def test_exclusive_c14n_drops_unused_ancestor_namespaces():
    root = saml_xml.parse(DOC)
    out = saml_xml.canonicalize(_elem2(root)).decode()
    assert out == (
        '<n1:elem2 xmlns:n1="http://example.net" xml:lang="en">'
        '<n3:stuff xmlns:n3="ftp://example.org"></n3:stuff></n1:elem2>'
    )


def test_inclusive_prefix_list_renders_the_prefix():
    root = saml_xml.parse(DOC)
    out = saml_xml.canonicalize(_elem2(root), inclusive_prefixes=["n3"]).decode()
    assert out.startswith('<n1:elem2 xmlns:n1="http://example.net" xmlns:n3="ftp://example.org"')


def test_attribute_order_escaping_and_comments():
    root = saml_xml.parse('<a xmlns="urn:x" z="1" b="&lt;&quot;&#9;"><!-- c -->t&amp;&gt;</a>')
    assert saml_xml.canonicalize(root).decode() == '<a xmlns="urn:x" b="&lt;&quot;&#x9;" z="1">t&amp;&gt;</a>'
    assert "<!-- c -->" in saml_xml.canonicalize(root, with_comments=True).decode()


@pytest.mark.parametrize(
    "bad",
    [
        '<!DOCTYPE a [<!ENTITY e "x">]><a>&e;</a>',
        '<?pi x?><a/>',
        "<a><b></a>",
        "<p:a/>",
    ],
)
def test_parser_refuses(bad):
    with pytest.raises(XmlError):
        saml_xml.parse(bad)


def test_parser_size_cap():
    with pytest.raises(XmlError) as e:
        saml_xml.parse("<a>" + "x" * 2000 + "</a>", max_bytes=1000)
    assert e.value.code == "saml_too_large"


def test_duplicate_ids_refused():
    root = saml_xml.parse('<a xmlns="urn:x"><b ID="1"/><c ID="1"/></a>')
    with pytest.raises(XmlError):
        saml_xml.assert_unique_ids(root)


def _signed_assertion(**kw) -> str:
    xml = (
        f'<saml:Assertion xmlns:saml="{NS_A}" ID="_x" Version="2.0">'
        "<saml:Issuer>i</saml:Issuer><saml:Subject>s</saml:Subject></saml:Assertion>"
    )
    return sign(xml, "_x", **kw)


def test_verify_roundtrip_and_tamper():
    cert = saml_xml.load_certificate(IDP_CERT)
    el = saml_xml.parse(_signed_assertion())
    saml_xml.verify_enveloped(el, [cert])
    el = saml_xml.parse(_signed_assertion().replace(">s<", ">t<"))
    with pytest.raises(XmlError) as e:
        saml_xml.verify_enveloped(el, [cert])
    assert e.value.code == "saml_signature_invalid"


def test_reference_must_be_the_element_itself():
    cert = saml_xml.load_certificate(IDP_CERT)
    xml = _signed_assertion().replace('URI="#_x"', 'URI="#_other"')
    with pytest.raises(XmlError):
        saml_xml.verify_enveloped(saml_xml.parse(xml), [cert])


def test_sha1_is_refused():
    cert = saml_xml.load_certificate(IDP_CERT)
    xml = _signed_assertion().replace(
        "http://www.w3.org/2001/04/xmldsig-more#rsa-sha256", "http://www.w3.org/2000/09/xmldsig#rsa-sha1"
    )
    with pytest.raises(XmlError) as e:
        saml_xml.verify_enveloped(saml_xml.parse(xml), [cert])
    assert e.value.code == "saml_signature_unsupported"


def test_lxml_agrees_on_c14n():
    etree = pytest.importorskip("lxml.etree")
    xml = _signed_assertion()
    ours = saml_xml.canonicalize(saml_xml.parse(DOC).elements()[0])
    theirs = etree.tostring(etree.fromstring(DOC)[0], method="c14n", exclusive=True)
    assert ours == theirs
    assert saml_xml.canonicalize(saml_xml.parse(xml)) == etree.tostring(
        etree.fromstring(xml.encode()), method="c14n", exclusive=True
    )


def test_decrypt_aes_gcm_rsa_oaep():
    from cryptography.hazmat.primitives.asymmetric import rsa

    sp_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    inner = f'<saml:Assertion xmlns:saml="{NS_A}" ID="_e"><saml:Issuer>i</saml:Issuer></saml:Assertion>'
    aes = os.urandom(32)
    nonce = os.urandom(12)
    blob = nonce + AESGCM(aes).encrypt(nonce, inner.encode(), None)
    wrapped = sp_key.public_key().encrypt(
        aes, padding.OAEP(mgf=padding.MGF1(hashes.SHA1()), algorithm=hashes.SHA1(), label=None)  # noqa: S303
    )
    xenc = "http://www.w3.org/2001/04/xmlenc#"
    doc = (
        f'<saml:EncryptedAssertion xmlns:saml="{NS_A}" xmlns:xenc="{xenc}" xmlns:ds="{NS_DS}">'
        '<xenc:EncryptedData><xenc:EncryptionMethod Algorithm="http://www.w3.org/2009/xmlenc11#aes256-gcm"/>'
        '<ds:KeyInfo><xenc:EncryptedKey><xenc:EncryptionMethod Algorithm="http://www.w3.org/2001/04/xmlenc#rsa-oaep-mgf1p"/>'
        f"<xenc:CipherData><xenc:CipherValue>{base64.b64encode(wrapped).decode()}</xenc:CipherValue></xenc:CipherData>"
        "</xenc:EncryptedKey></ds:KeyInfo>"
        f"<xenc:CipherData><xenc:CipherValue>{base64.b64encode(blob).decode()}</xenc:CipherValue></xenc:CipherData>"
        "</xenc:EncryptedData></saml:EncryptedAssertion>"
    )
    out = saml_xml.decrypt_element(saml_xml.parse(doc), sp_key)
    assert out.local == "Assertion" and out.get("ID") == "_e"
    # Wrong key: refused with one code, no detail leak.
    other = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    with pytest.raises(XmlError) as e:
        saml_xml.decrypt_element(saml_xml.parse(doc), other)
    assert e.value.code == "saml_decrypt_failed"
    assert IDP_KEY is not None
