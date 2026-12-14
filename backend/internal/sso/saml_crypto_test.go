package sso

import (
	"context"
	"crypto/x509"
	"encoding/base64"
	"encoding/pem"
	"strings"
	"testing"
	"time"

	"github.com/beevik/etree"
	"github.com/crewjam/saml/xmlenc"
)

func (i *testIdP) certPEM() string {
	return string(pem.EncodeToMemory(&pem.Block{Type: "CERTIFICATE", Bytes: i.cert}))
}

// signedMetadata is the identity provider's metadata with an enveloped signature by signer.
func (i *testIdP) signedMetadata(t *testing.T, signer *testIdP) string {
	t.Helper()
	doc := etree.NewDocument()
	if err := doc.ReadFromString(strings.Replace(i.metadata(), `<EntityDescriptor `, `<EntityDescriptor ID="_md1" `, 1)); err != nil {
		t.Fatal(err)
	}
	signed, err := signer.signer().SignEnveloped(doc.Root())
	if err != nil {
		t.Fatal(err)
	}
	doc.SetRoot(signed)
	s, err := doc.WriteToString()
	if err != nil {
		t.Fatal(err)
	}
	return s
}

func TestSAMLMetadataSignature(t *testing.T) {
	e := newSAMLEnv(t)
	ctx := context.Background()
	other := newTestIdP(t, e.now.Add(-time.Hour), e.now.Add(24*time.Hour))
	save := func(in SAMLInput) (SAMLView, error) { return e.svc.SaveSAMLConfig(ctx, "org-a", "admin", in) }

	// signed by the provider's own declared certificate: accepted (integrity), and said so
	v, err := save(SAMLInput{Enabled: true, MetadataXML: e.idp.signedMetadata(t, e.idp)})
	if err != nil || !v.MetadataSigned || v.MetadataPinned {
		t.Fatalf("self-signed metadata: %+v %v", v, err)
	}
	// the stored metadata is the validated element, without the signature
	c, _ := e.st.GetSAML(ctx, "org-a")
	if strings.Contains(string(c.IdPMetadata), "Signature") {
		t.Fatal("the stored metadata should be the validated element")
	}
	// tampered after signing
	tampered := strings.Replace(e.idp.signedMetadata(t, e.idp), testSSOURL, "https://evil.example.com/sso", 1)
	if _, err := save(SAMLInput{Enabled: true, MetadataXML: tampered}); err == nil {
		t.Fatal("tampered metadata accepted")
	}
	// signed by somebody else with a certificate the metadata does not declare
	if _, err := save(SAMLInput{Enabled: true, MetadataXML: e.idp.signedMetadata(t, other)}); err == nil {
		t.Fatal("metadata signed by a certificate it does not declare was accepted")
	}
	// pinned: the right certificate works, the wrong one does not, unsigned does not
	if v, err := save(SAMLInput{Enabled: true, MetadataXML: e.idp.signedMetadata(t, e.idp), MetadataCert: e.idp.certPEM()}); err != nil || !v.MetadataPinned || !v.MetadataSigned {
		t.Fatalf("pinned: %+v %v", v, err)
	}
	if _, err := save(SAMLInput{Enabled: true, MetadataXML: e.idp.signedMetadata(t, e.idp), MetadataCert: other.certPEM()}); err == nil {
		t.Fatal("metadata signed by another certificate than the pinned one was accepted")
	}
	if _, err := save(SAMLInput{Enabled: true, MetadataXML: e.idp.metadata()}); err == nil {
		t.Fatal("with a pinned certificate unsigned metadata must be refused (downgrade)")
	}
	if _, err := save(SAMLInput{Enabled: true, MetadataXML: e.idp.metadata(), MetadataCert: "garbage"}); err == nil {
		t.Fatal("a pinned value that is not a certificate")
	}
	// a signature wrapped inside another element does not count as signing the document
	wrapped := strings.Replace(e.idp.signedMetadata(t, e.idp), `<IDPSSODescriptor`, `<Extensions><x/></Extensions><IDPSSODescriptor`, 1)
	if _, err := save(SAMLInput{Enabled: true, MetadataXML: wrapped}); err == nil {
		t.Fatal("metadata altered after signing accepted")
	}
}

// encrypted builds a response whose assertion is encrypted to the service provider's published certificate.
func (e *samlEnv) encrypted(t *testing.T, org string, r resp, cipher xmlenc.BlockCipher, signResponse bool, certPEM string) string {
	t.Helper()
	r.org = org
	doc, a := r.build(t, e.idp, time.Now())
	root := doc.Root()
	sub := etree.NewDocument()
	sub.SetRoot(a.Copy())
	plain, err := sub.WriteToBytes()
	if err != nil {
		t.Fatal(err)
	}
	b, _ := pem.Decode([]byte(certPEM))
	cert, err := x509.ParseCertificate(b.Bytes)
	if err != nil {
		t.Fatal(err)
	}
	enc := xmlenc.OAEP()
	enc.BlockCipher = cipher
	enc.DigestMethod = &xmlenc.SHA1
	el, err := enc.Encrypt(cert, plain, nil)
	if err != nil {
		t.Fatal(err)
	}
	root.RemoveChild(a)
	ea := root.CreateElement("saml:EncryptedAssertion")
	ea.CreateAttr("xmlns:saml", "urn:oasis:names:tc:SAML:2.0:assertion")
	ea.AddChild(el)
	if signResponse {
		signed, err := e.idp.signer().SignEnveloped(root)
		if err != nil {
			t.Fatal(err)
		}
		doc.SetRoot(signed)
	}
	s, err := doc.WriteToString()
	if err != nil {
		t.Fatal(err)
	}
	return base64.StdEncoding.EncodeToString([]byte(s))
}

func TestSAMLEncryptedAssertions(t *testing.T) {
	e := newSAMLEnv(t)
	ctx := context.Background()
	v, err := e.svc.GetSAMLConfig(ctx, "org-a")
	if err != nil || !v.EncryptionReady || v.EncryptionCert == "" {
		t.Fatalf("the service provider has an encryption key after saving: %+v %v", v, err)
	}
	md, _ := e.svc.SAMLServiceProviderMetadata(ctx, "org-a")
	if !strings.Contains(string(md), `use="encryption"`) || strings.Contains(string(md), "PRIVATE") {
		t.Fatalf("the metadata publishes the encryption certificate: %s", md)
	}
	c, _ := e.st.GetSAML(ctx, "org-a")
	if strings.Contains(string(c.SPKeyEnc), "RSA PRIVATE") || !strings.HasPrefix(string(c.SPKeyEnc), "sealed:org-a:"+spKeyPurpose) {
		t.Fatal("the private key is stored sealed under the organization")
	}
	login := func(org, certPEM string, cipher xmlenc.BlockCipher, signResp bool) error {
		reqID, relay := e.start(t, "ana@corp.com")
		_, err := e.svc.CompleteSAML(ctx, org, e.encrypted(t, org, resp{inResponseTo: reqID}, cipher, signResp, certPEM), relay)
		return err
	}
	if err := login("org-a", v.EncryptionCert, xmlenc.AES256GCM, false); err != nil {
		t.Fatalf("an encrypted assertion (GCM, signed inside) must work: %v", err)
	}
	// CBC without a signed response is the padding-oracle case: refused before decrypting
	if err := login("org-a", v.EncryptionCert, xmlenc.AES128CBC, false); err == nil {
		t.Fatal("CBC encryption under an unsigned response must be refused")
	}
	if err := login("org-a", v.EncryptionCert, xmlenc.AES128CBC, true); err != nil {
		t.Fatalf("CBC under a signed response is accepted: %v", err)
	}
	// encrypted to ANOTHER organization's key: this organization cannot read it
	vb, _ := e.svc.GetSAMLConfig(ctx, "org-b")
	if err := login("org-a", vb.EncryptionCert, xmlenc.AES256GCM, false); err == nil {
		t.Fatal("an assertion encrypted to another organization's key was accepted")
	}
	// rotation: the old certificate still works for a while, the new one too
	nv, err := e.svc.RotateSAMLEncryptionKey(ctx, "org-a", "admin")
	if err != nil || nv.EncryptionCert == v.EncryptionCert {
		t.Fatalf("rotate: %v", err)
	}
	if err := login("org-a", nv.EncryptionCert, xmlenc.AES256GCM, false); err != nil {
		t.Fatalf("new key: %v", err)
	}
	if err := login("org-a", v.EncryptionCert, xmlenc.AES256GCM, false); err != nil {
		t.Fatalf("previous key still decrypts during the changeover: %v", err)
	}
	// an unsigned inner assertion stays refused even when well encrypted
	reqID, relay := e.start(t, "ana@corp.com")
	if _, err := e.svc.CompleteSAML(ctx, "org-a", e.encrypted(t, "org-a", resp{inResponseTo: reqID, sign: "none"}, xmlenc.AES256GCM, false, nv.EncryptionCert), relay); err == nil {
		t.Fatal("an unsigned assertion hidden inside encryption was accepted")
	}
}
