package sso

import (
	"context"
	"crypto/rand"
	"crypto/rsa"
	"crypto/x509"
	"crypto/x509/pkix"
	"encoding/pem"
	"errors"
	"math/big"
	"time"

	"github.com/beevik/etree"
	"github.com/crewjam/saml"
	"github.com/crewjam/saml/samlsp"
	dsig "github.com/russellhaering/goxmldsig"
)

// Two protections that need keys:
//
//   - The identity provider's METADATA may be signed. When the administrator pins the certificate that signs it, the
//     signature is required and checked against that certificate on every load and refresh; when the metadata is signed
//     and nothing is pinned, the signature is checked against the signing certificates the metadata itself declares
//     (integrity only: it proves the file was not altered on the way, not who made it, and the card says so). What is
//     stored is the validated element, never the raw bytes, so a signed element cannot be wrapped inside another document.
//   - ENCRYPTED assertions: the service provider has its own RSA key per organization (sealed in the vault). Its
//     certificate is published in the SP metadata as the encryption key. The response must still be signed by the identity
//     provider; assertions encrypted with CBC are decrypted only when the response itself is signed (padding-oracle guard).

const spKeyPurpose = "saml:sp-key"

func parseCertsPEM(s string) ([]*x509.Certificate, error) {
	var out []*x509.Certificate
	rest := []byte(s)
	for {
		var b *pem.Block
		b, rest = pem.Decode(rest)
		if b == nil {
			break
		}
		if b.Type != "CERTIFICATE" {
			continue
		}
		c, err := x509.ParseCertificate(b.Bytes)
		if err != nil {
			return nil, err
		}
		out = append(out, c)
	}
	if len(out) == 0 {
		return nil, errors.New("no certificate")
	}
	return out, nil
}

func isDsigSignature(e *etree.Element) bool {
	return e.Tag == "Signature" && e.NamespaceURI() == "http://www.w3.org/2000/09/xmldsig#"
}

// verifyMetadata checks the signature of the metadata root. It returns the metadata to keep (the validated element when
// signed, the input otherwise), whether it was signed, and a message for the administrator ("" = fine).
func (s *Service) verifyMetadata(raw []byte, pinned []*x509.Certificate) ([]byte, bool, string) {
	doc := etree.NewDocument()
	if err := doc.ReadFromBytes(raw); err != nil || doc.Root() == nil {
		return raw, false, "" // not XML: checkIdPMetadata gives the message
	}
	root := doc.Root()
	signed := false
	for _, c := range root.ChildElements() {
		if isDsigSignature(c) {
			signed = true
		}
	}
	if !signed {
		if len(pinned) > 0 {
			return nil, false, "the metadata is not signed, and you asked to verify it against a certificate"
		}
		return raw, false, ""
	}
	trusted := pinned
	if len(trusted) == 0 {
		if ent, err := samlsp.ParseMetadata(raw); err == nil {
			trusted = idpCerts(ent)
		}
		if len(trusted) == 0 {
			return nil, true, "the metadata is signed but declares no certificate to check the signature with"
		}
	}
	vc := dsig.NewDefaultValidationContext(&dsig.MemoryX509CertificateStore{Roots: trusted})
	vc.Clock = dsig.NewFakeClockAt(s.o.Now())
	validated, err := vc.Validate(root)
	if err != nil || validated == nil {
		return nil, true, "the signature of the metadata is not valid"
	}
	out := etree.NewDocument()
	out.SetRoot(validated.Copy())
	b, err := out.WriteToBytes()
	if err != nil {
		return nil, true, "the metadata could not be read"
	}
	return b, true, ""
}

// newSPKey makes a key and a self-signed certificate for the organization's service provider.
func (s *Service) newSPKey(entityID string) (*rsa.PrivateKey, string, error) {
	k, err := rsa.GenerateKey(rand.Reader, 2048)
	if err != nil {
		return nil, "", err
	}
	serial, err := rand.Int(rand.Reader, new(big.Int).Lsh(big.NewInt(1), 62))
	if err != nil {
		return nil, "", err
	}
	now := s.o.Now().UTC()
	tpl := &x509.Certificate{SerialNumber: serial, Subject: pkix.Name{CommonName: entityID, Organization: []string{"SAML service provider"}},
		NotBefore: now.Add(-time.Hour), NotAfter: now.AddDate(10, 0, 0), KeyUsage: x509.KeyUsageKeyEncipherment | x509.KeyUsageDataEncipherment}
	der, err := x509.CreateCertificate(rand.Reader, tpl, tpl, &k.PublicKey, k)
	if err != nil {
		return nil, "", err
	}
	return k, string(pem.EncodeToMemory(&pem.Block{Type: "CERTIFICATE", Bytes: der})), nil
}

// ensureSPKey gives the configuration an encryption key when it has none (and the vault can seal one).
func (s *Service) ensureSPKey(ctx context.Context, c *SAMLConfig, rotate bool) error {
	if s.o.Sealer == nil || !s.o.Sealer.Enabled() {
		return nil
	}
	if len(c.SPKeyEnc) > 0 && !rotate {
		return nil
	}
	k, certPEM, err := s.newSPKey(s.SAMLServiceProviderOf(c.OrgID).EntityID)
	if err != nil {
		return err
	}
	sealed, err := s.o.Sealer.Seal(ctx, c.OrgID, spKeyPurpose, x509.MarshalPKCS1PrivateKey(k))
	if err != nil {
		return err
	}
	if rotate {
		c.SPKeyPrevEnc = c.SPKeyEnc // the provider may still encrypt to the old certificate for a while
	}
	c.SPKeyEnc, c.SPCertPEM = sealed, certPEM
	return nil
}

func (s *Service) unsealSPKey(ctx context.Context, org string, sealed []byte) *rsa.PrivateKey {
	if len(sealed) == 0 || s.o.Sealer == nil || !s.o.Sealer.Enabled() {
		return nil
	}
	der, err := s.o.Sealer.Unseal(ctx, org, spKeyPurpose, sealed)
	if err != nil {
		return nil
	}
	k, err := x509.ParsePKCS1PrivateKey(der)
	if err != nil {
		return nil
	}
	return k
}

// attachKeys gives the service provider its decryption keys and publishes its encryption certificate.
func (s *Service) attachKeys(ctx context.Context, sp *saml.ServiceProvider, c SAMLConfig) {
	k := s.unsealSPKey(ctx, c.OrgID, c.SPKeyEnc)
	if k == nil {
		return
	}
	if certs, err := parseCertsPEM(c.SPCertPEM); err == nil {
		sp.EncryptionCertificate = certs[0]
	}
	sp.EncryptionKey = k
	if prev := s.unsealSPKey(ctx, c.OrgID, c.SPKeyPrevEnc); prev != nil {
		sp.DecryptionKeys = []*rsa.PrivateKey{prev}
	}
	sp.RequireSignedResponseForCBC = true
}

// RotateSAMLEncryptionKey makes a new encryption key; the old one still decrypts until the next rotation.
func (s *Service) RotateSAMLEncryptionKey(ctx context.Context, orgID, actor string) (SAMLView, error) {
	c, err := s.o.Store.GetSAML(ctx, orgID)
	if err != nil {
		return SAMLView{}, err
	}
	if s.o.Sealer == nil || !s.o.Sealer.Enabled() {
		return SAMLView{}, &ValidationError{Fields: map[string]string{"encryption": "the server has no encryption key to protect the private key with"}}
	}
	if err := s.ensureSPKey(ctx, &c, true); err != nil {
		return SAMLView{}, err
	}
	c.UpdatedBy, c.UpdatedAt = actor, s.o.Now().UTC()
	if err := s.o.Store.PutSAML(ctx, c); err != nil {
		return SAMLView{}, err
	}
	s.o.Audit(ctx, orgID, actor, "sso.saml_encryption_key_rotated", nil)
	return s.GetSAMLConfig(ctx, orgID)
}
