package sso

import (
	"context"
	"crypto/x509"
	"encoding/base64"
	"encoding/xml"
	"errors"
	"io"
	"log/slog"
	"net/http"
	"net/url"
	"strings"
	"time"

	"aiworkforce/backend/internal/auth"
	"github.com/crewjam/saml"
	"github.com/crewjam/saml/samlsp"
	dsig "github.com/russellhaering/goxmldsig"
)

// SAML 2.0 single sign-on (docs/architecture/identity.md). The library does the XML work (signature verification with
// reference checking against wrapping, audience, recipient, destination, time window, InResponseTo); this file adds what
// belongs to us: one service provider per organization, the single-use request and assertion records, the attribute
// mapping into the directory and the same domain / gate rules the OIDC flow applies.
//
// Rules that are NOT optional:
//   - the assertion (or the whole response) must be signed by a key in the metadata the administrator gave; there is no
//     setting that accepts unsigned assertions;
//   - an assertion is accepted once (replay), only by the organization it was issued for (audience = that
//     organization's entity id; recipient and destination = that organization's assertion consumer URL);
//   - a login we started (RelayState) must come back as the response to OUR request; a response nobody asked for is
//     accepted only when the organization enabled IdP-initiated login.

// ErrSAML is any refusal of a SAML response (the detail stays in the log, the login page shows a short code).
var ErrSAML = errors.New("sso: the SAML response was refused")

const maxSAMLBody = 1 << 20

// ---- configuration (admin) ----

// SAMLInput is what an administrator submits. MetadataXML / MetadataURL empty keeps the stored metadata.
type SAMLInput struct {
	Enabled           bool      `json:"enabled"`
	MetadataXML       string    `json:"metadata_xml"`
	MetadataURL       string    `json:"metadata_url"`
	EmailAttr         string    `json:"email_attr"`
	NameAttr          string    `json:"name_attr"`
	DepartmentAttr    string    `json:"department_attr"`
	ManagerAttr       string    `json:"manager_attr"`
	DefaultRole       auth.Role `json:"default_role"`
	JIT               bool      `json:"jit"`
	AllowIDPInitiated bool      `json:"allow_idp_initiated"`
	// MetadataCert (PEM) is the certificate that signs the identity provider's metadata. Given, the metadata must be signed
	// by it, now and on every refresh. Empty keeps the one saved.
	MetadataCert string `json:"metadata_cert"`
}

// SAMLServiceProvider is what the administrator registers at the identity provider.
type SAMLServiceProvider struct {
	EntityID    string `json:"entity_id"`
	AcsURL      string `json:"acs_url"`
	MetadataURL string `json:"metadata_url"`
}

// SAMLView is the API representation of a SAMLConfig.
type SAMLView struct {
	Configured        bool                `json:"configured"`
	Enabled           bool                `json:"enabled"`
	IdPEntityID       string              `json:"idp_entity_id"`
	SSOURL            string              `json:"sso_url"`
	CertCount         int                 `json:"cert_count"`
	CertExpiresAt     time.Time           `json:"cert_expires_at,omitempty"`
	MetadataURL       string              `json:"metadata_url"`
	EmailAttr         string              `json:"email_attr"`
	NameAttr          string              `json:"name_attr"`
	DepartmentAttr    string              `json:"department_attr"`
	ManagerAttr       string              `json:"manager_attr"`
	DefaultRole       auth.Role           `json:"default_role"`
	JIT               bool                `json:"jit"`
	AllowIDPInitiated bool                `json:"allow_idp_initiated"`
	UpdatedAt         time.Time           `json:"updated_at,omitempty"`
	SP                SAMLServiceProvider `json:"sp"`
	// MetadataSigned: the stored metadata carried a valid signature. MetadataPinned: it was checked against a certificate the
	// administrator pinned (otherwise only against the certificates it declares itself: integrity, not origin).
	MetadataSigned bool `json:"metadata_signed"`
	MetadataPinned bool `json:"metadata_pinned"`
	// EncryptionReady: encrypted assertions can be decrypted (the service provider has a key and publishes its certificate).
	EncryptionReady bool      `json:"encryption_ready"`
	EncryptionCert  string    `json:"encryption_cert,omitempty"`
	EncryptionUntil time.Time `json:"encryption_expires_at,omitempty"`
}

func (s *Service) samlBase(orgID string) string {
	return strings.TrimRight(s.o.SAMLBase, "/") + "/" + url.PathEscape(orgID)
}

// SAMLServiceProviderOf returns the entity id and URLs of an organization's service provider.
func (s *Service) SAMLServiceProviderOf(orgID string) SAMLServiceProvider {
	b := s.samlBase(orgID)
	return SAMLServiceProvider{EntityID: b + "/metadata", AcsURL: b + "/acs", MetadataURL: b + "/metadata"}
}

func (s *Service) samlView(orgID string, c SAMLConfig, found bool) SAMLView {
	v := SAMLView{DefaultRole: auth.RoleMember, SP: s.SAMLServiceProviderOf(orgID)}
	if !found {
		return v
	}
	v.Configured, v.Enabled, v.IdPEntityID, v.MetadataURL = true, c.Enabled, c.IdPEntityID, c.MetadataURL
	v.EmailAttr, v.NameAttr, v.DepartmentAttr, v.ManagerAttr = c.EmailAttr, c.NameAttr, c.DepartmentAttr, c.ManagerAttr
	v.DefaultRole, v.JIT, v.AllowIDPInitiated, v.UpdatedAt = c.DefaultRole, c.JIT, c.AllowIDPInitiated, c.UpdatedAt
	v.MetadataSigned, v.MetadataPinned = c.MetadataSigned, strings.TrimSpace(c.MetadataCertPEM) != ""
	if len(c.SPKeyEnc) > 0 {
		if certs, err := parseCertsPEM(c.SPCertPEM); err == nil {
			v.EncryptionReady, v.EncryptionCert, v.EncryptionUntil = true, c.SPCertPEM, certs[0].NotAfter
		}
	}
	if ent, err := samlsp.ParseMetadata(c.IdPMetadata); err == nil {
		v.SSOURL = redirectLocation(ent)
		certs := idpCerts(ent)
		v.CertCount = len(certs)
		for _, ct := range certs {
			if v.CertExpiresAt.IsZero() || ct.NotAfter.Before(v.CertExpiresAt) {
				v.CertExpiresAt = ct.NotAfter
			}
		}
	}
	return v
}

// GetSAMLConfig returns the organization's SAML configuration view.
func (s *Service) GetSAMLConfig(ctx context.Context, orgID string) (SAMLView, error) {
	c, err := s.o.Store.GetSAML(ctx, orgID)
	if errors.Is(err, ErrNotFound) {
		return s.samlView(orgID, SAMLConfig{}, false), nil
	}
	return s.samlView(orgID, c, err == nil), err
}

func redirectLocation(ent *saml.EntityDescriptor) string {
	for _, d := range ent.IDPSSODescriptors {
		for _, e := range d.SingleSignOnServices {
			if e.Binding == saml.HTTPRedirectBinding {
				return e.Location
			}
		}
	}
	return ""
}

// idpCerts lists the certificates the IdP signs with (keys marked "encryption" only are not signing keys).
func idpCerts(ent *saml.EntityDescriptor) []*x509.Certificate {
	var out []*x509.Certificate
	for _, d := range ent.IDPSSODescriptors {
		for _, kd := range d.KeyDescriptors {
			if kd.Use != "" && kd.Use != "signing" {
				continue
			}
			for _, xc := range kd.KeyInfo.X509Data.X509Certificates {
				raw, err := base64.StdEncoding.DecodeString(strings.Join(strings.Fields(xc.Data), ""))
				if err != nil {
					continue
				}
				if ct, err := x509.ParseCertificate(raw); err == nil {
					out = append(out, ct)
				}
			}
		}
	}
	return out
}

// checkIdPMetadata validates what an administrator pasted or fetched. It returns a field message ("" = fine).
func (s *Service) checkIdPMetadata(raw []byte) (*saml.EntityDescriptor, string) {
	if len(raw) == 0 || len(raw) > maxSAMLBody {
		return nil, "the metadata is empty or too large"
	}
	ent, err := samlsp.ParseMetadata(raw)
	if err != nil || ent.EntityID == "" || len(ent.IDPSSODescriptors) == 0 {
		return nil, "the metadata is not the SAML metadata of an identity provider"
	}
	loc := redirectLocation(ent)
	if loc == "" {
		return nil, "the identity provider does not publish a sign-in address (HTTP-Redirect)"
	}
	if u, err := url.Parse(loc); err != nil || u.Host == "" || (u.Scheme != "https" && !(s.o.AllowHTTPIssuer && u.Scheme == "http")) {
		return nil, "the sign-in address of the identity provider must use https"
	}
	certs := idpCerts(ent)
	if len(certs) == 0 {
		return nil, "the metadata has no signing certificate"
	}
	now := s.o.Now()
	live := false
	for _, ct := range certs {
		if now.After(ct.NotBefore) && now.Before(ct.NotAfter) {
			live = true
		}
	}
	if !live {
		return nil, "every signing certificate in the metadata is expired"
	}
	return ent, ""
}

func (s *Service) fetchMetadata(ctx context.Context, raw string) ([]byte, string) {
	u, err := url.Parse(strings.TrimSpace(raw))
	if err != nil || u.Host == "" || (u.Scheme != "https" && !(s.o.AllowHTTPIssuer && u.Scheme == "http")) {
		return nil, "the address must be an https URL"
	}
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, u.String(), nil)
	if err != nil {
		return nil, "the address is not valid"
	}
	res, err := s.o.HTTP.Do(req)
	if err != nil {
		return nil, "the address could not be reached"
	}
	defer res.Body.Close()
	body, err := io.ReadAll(io.LimitReader(res.Body, maxSAMLBody+1))
	if err != nil || res.StatusCode != http.StatusOK || len(body) > maxSAMLBody {
		return nil, "the address did not return usable metadata"
	}
	return body, ""
}

// SaveSAMLConfig validates and stores the configuration.
func (s *Service) SaveSAMLConfig(ctx context.Context, orgID, actor string, in SAMLInput) (SAMLView, error) {
	ve := &ValidationError{Fields: map[string]string{}}
	if in.DefaultRole == "" {
		in.DefaultRole = auth.RoleMember
	}
	if !in.DefaultRole.Valid() || in.DefaultRole == auth.RoleOwner {
		ve.Fields["default_role"] = "must be admin, member or viewer"
	}
	for k, v := range map[string]string{"email_attr": in.EmailAttr, "name_attr": in.NameAttr, "department_attr": in.DepartmentAttr, "manager_attr": in.ManagerAttr} {
		if len(v) > 256 {
			ve.Fields[k] = "too long"
		}
	}
	old, err := s.o.Store.GetSAML(ctx, orgID)
	if err != nil && !errors.Is(err, ErrNotFound) {
		return SAMLView{}, err
	}
	meta, mURL := old.IdPMetadata, old.MetadataURL
	switch {
	case strings.TrimSpace(in.MetadataURL) != "":
		b, msg := s.fetchMetadata(ctx, in.MetadataURL)
		if msg != "" {
			ve.Fields["metadata_url"] = msg
		}
		meta, mURL = b, strings.TrimSpace(in.MetadataURL)
	case strings.TrimSpace(in.MetadataXML) != "":
		meta, mURL = []byte(strings.TrimSpace(in.MetadataXML)), ""
	}
	pinnedPEM, signed := old.MetadataCertPEM, old.MetadataSigned
	if p := strings.TrimSpace(in.MetadataCert); p != "" {
		if _, err := parseCertsPEM(p); err != nil {
			ve.Fields["metadata_cert"] = "this is not a certificate in PEM format"
		}
		pinnedPEM = p
	}
	fresh := strings.TrimSpace(in.MetadataURL) != "" || strings.TrimSpace(in.MetadataXML) != ""
	if ve.Fields["metadata_url"] == "" && ve.Fields["metadata_cert"] == "" && (fresh || pinnedPEM != old.MetadataCertPEM) && len(meta) > 0 {
		pinned, _ := parseCertsPEM(pinnedPEM)
		if !fresh { // only the pinned certificate changed: check what is stored against it (stored metadata has no signature left)
			if len(pinned) > 0 {
				ve.Fields["metadata_cert"] = "load the metadata again to check it against this certificate"
			}
		} else {
			clean, sg, msg := s.verifyMetadata(meta, pinned)
			if msg != "" {
				f := "metadata_xml"
				if strings.TrimSpace(in.MetadataURL) != "" {
					f = "metadata_url"
				}
				ve.Fields[f] = msg
			} else {
				if old.MetadataSigned && !sg {
					ve.Fields["metadata_xml"] = "the metadata used to be signed and now is not: refused"
				}
				meta, signed = clean, sg
			}
		}
	}
	var ent *saml.EntityDescriptor
	if ve.Fields["metadata_url"] == "" && len(ve.Fields) == 0 {
		var msg string
		if ent, msg = s.checkIdPMetadata(meta); msg != "" {
			f := "metadata_xml"
			if mURL != "" && strings.TrimSpace(in.MetadataURL) != "" {
				f = "metadata_url"
			}
			ve.Fields[f] = msg
		}
	}
	if len(ve.Fields) > 0 {
		return SAMLView{}, ve
	}
	c := SAMLConfig{OrgID: orgID, Enabled: in.Enabled, IdPEntityID: ent.EntityID, IdPMetadata: meta, MetadataURL: mURL,
		EmailAttr: strings.TrimSpace(in.EmailAttr), NameAttr: strings.TrimSpace(in.NameAttr), DepartmentAttr: strings.TrimSpace(in.DepartmentAttr),
		ManagerAttr: strings.TrimSpace(in.ManagerAttr), DefaultRole: in.DefaultRole, JIT: in.JIT, AllowIDPInitiated: in.AllowIDPInitiated,
		SPKeyEnc: old.SPKeyEnc, SPKeyPrevEnc: old.SPKeyPrevEnc, SPCertPEM: old.SPCertPEM, MetadataCertPEM: pinnedPEM, MetadataSigned: signed,
		UpdatedBy: actor, UpdatedAt: s.o.Now().UTC()}
	if err := s.ensureSPKey(ctx, &c, false); err != nil {
		return SAMLView{}, err
	}
	if err := s.o.Store.PutSAML(ctx, c); err != nil {
		return SAMLView{}, err
	}
	s.o.Audit(ctx, orgID, actor, "sso.saml_config_saved", map[string]any{"enabled": c.Enabled, "idp": c.IdPEntityID, "idp_initiated": c.AllowIDPInitiated})
	return s.GetSAMLConfig(ctx, orgID)
}

// RefreshSAMLMetadata fetches the metadata again from the stored address (the identity provider rotated its certificate).
func (s *Service) RefreshSAMLMetadata(ctx context.Context, orgID, actor string) (SAMLView, error) {
	c, err := s.o.Store.GetSAML(ctx, orgID)
	if err != nil {
		return SAMLView{}, err
	}
	if c.MetadataURL == "" {
		return SAMLView{}, &ValidationError{Fields: map[string]string{"metadata_url": "this setup was loaded from a file; upload the new file instead"}}
	}
	return s.SaveSAMLConfig(ctx, orgID, actor, SAMLInput{Enabled: c.Enabled, MetadataURL: c.MetadataURL, EmailAttr: c.EmailAttr, NameAttr: c.NameAttr,
		DepartmentAttr: c.DepartmentAttr, ManagerAttr: c.ManagerAttr, DefaultRole: c.DefaultRole, JIT: c.JIT, AllowIDPInitiated: c.AllowIDPInitiated})
}

// DeleteSAMLConfig removes the SAML setup (and the enforcement that depended on it when OIDC is not there either).
func (s *Service) DeleteSAMLConfig(ctx context.Context, orgID, actor string) error {
	if err := s.o.Store.DeleteSAML(ctx, orgID); err != nil {
		return err
	}
	if oc, err := s.o.Store.GetConfig(ctx, orgID); err != nil || !oc.Enabled {
		if p, _ := s.o.Store.GetPolicy(ctx, orgID); p.EnforceSSO {
			p.EnforceSSO, p.UpdatedBy, p.UpdatedAt = false, actor, s.o.Now().UTC()
			_ = s.o.Store.PutPolicy(ctx, p)
		}
	}
	s.o.Audit(ctx, orgID, actor, "sso.saml_config_deleted", nil)
	return nil
}

// ---- the service provider ----

type samlReplay struct {
	ctx context.Context
	s   *Service
	org string
}

// Consume implements saml.AssertionReplayCache over the single-use table: the first presentation wins, any later one
// (until the assertion would be refused anyway for age) is a replay.
func (r samlReplay) Consume(id string, expiresAt time.Time) error {
	now := r.s.o.Now()
	if min := now.Add(10 * time.Minute); expiresAt.Before(min) {
		expiresAt = min
	}
	ok, err := r.s.o.Store.ClaimOnce(r.ctx, KindAssertion, hashOf(r.org+"\x00"+id), r.org, now, expiresAt.Add(5*time.Minute))
	if err != nil {
		return err
	}
	if !ok {
		return saml.ErrAssertionReplayed
	}
	return nil
}

func (s *Service) newSP(orgID string) (*saml.ServiceProvider, error) {
	spi := s.SAMLServiceProviderOf(orgID)
	acs, err := url.Parse(spi.AcsURL)
	if err != nil {
		return nil, err
	}
	md, err := url.Parse(spi.MetadataURL)
	if err != nil {
		return nil, err
	}
	return &saml.ServiceProvider{
		EntityID: spi.EntityID, MetadataURL: *md, AcsURL: *acs,
		AssertionConsumerServiceBindings: []string{saml.HTTPPostBinding},
		MetadataOmitValidUntil:           true,
		Clock:                            dsig.NewFakeClockAt(s.o.Now()),
		RejectUnknownConditions:          true,
	}, nil
}

func (s *Service) samlSP(ctx context.Context, c SAMLConfig) (*saml.ServiceProvider, error) {
	idp, err := samlsp.ParseMetadata(c.IdPMetadata)
	if err != nil {
		return nil, err
	}
	sp, err := s.newSP(c.OrgID)
	if err != nil {
		return nil, err
	}
	sp.IDPMetadata = idp
	sp.AllowIDPInitiated = c.AllowIDPInitiated
	sp.ReplayCache = samlReplay{ctx: ctx, s: s, org: c.OrgID}
	s.attachKeys(ctx, sp, c)
	return sp, nil
}

// SAMLServiceProviderMetadata is the service provider metadata XML of an organization (no secret in it).
func (s *Service) SAMLServiceProviderMetadata(ctx context.Context, orgID string) ([]byte, error) {
	sp, err := s.newSP(orgID)
	if err != nil {
		return nil, err
	}
	if c, err := s.o.Store.GetSAML(ctx, orgID); err == nil {
		s.attachKeys(ctx, sp, c) // publishes the encryption certificate (never the key)
	}
	return xml.MarshalIndent(sp.Metadata(), "", "  ")
}

// SAMLConfigured says whether the organization has a SAML setup (the public metadata is served only then).
func (s *Service) SAMLConfigured(ctx context.Context, orgID string) bool {
	_, err := s.o.Store.GetSAML(ctx, orgID)
	return err == nil
}

func (s *Service) samlFor(ctx context.Context, email string) (SAMLConfig, error) {
	dom := domainOf(email)
	if dom == "" {
		return SAMLConfig{}, ErrNoSSO
	}
	org, err := s.o.Store.OrgForVerifiedDomain(ctx, dom)
	if err != nil {
		return SAMLConfig{}, ErrNoSSO
	}
	c, err := s.o.Store.GetSAML(ctx, org)
	if err != nil || !c.Enabled {
		return SAMLConfig{}, ErrNoSSO
	}
	return c, nil
}

// startSAML records the request we send (its id is what the response must answer) and returns the redirect URL.
func (s *Service) startSAML(ctx context.Context, c SAMLConfig, email string) (string, error) {
	sp, err := s.samlSP(ctx, c)
	if err != nil {
		return "", ErrProvider
	}
	loc := sp.GetSSOBindingLocation(saml.HTTPRedirectBinding)
	if loc == "" {
		return "", ErrProvider
	}
	req, err := sp.MakeAuthenticationRequest(loc, saml.HTTPRedirectBinding, saml.HTTPPostBinding)
	if err != nil {
		return "", ErrProvider
	}
	relay := randToken(32)
	if err := s.o.Store.SavePending(ctx, Pending{Kind: KindState, Hash: hashOf(relay), OrgID: c.OrgID, Nonce: req.ID,
		Identity: auth.FederatedIdentity{Email: strings.ToLower(strings.TrimSpace(email)), Provider: "saml"}, ExpiresAt: s.o.Now().Add(stateTTL)}); err != nil {
		return "", err
	}
	u, err := req.Redirect(relay, sp)
	if err != nil {
		return "", ErrProvider
	}
	q := u.Query()
	q.Set("login_hint", strings.ToLower(strings.TrimSpace(email)))
	u.RawQuery = q.Encode()
	return u.String(), nil
}

// CompleteSAML finishes a login from the assertion consumer endpoint of an organization (HTTP-POST binding). On
// success it returns the single-use exchange code, exactly like Complete does for OIDC.
func (s *Service) CompleteSAML(ctx context.Context, orgID, samlResponse, relayState string) (string, error) {
	if orgID == "" || samlResponse == "" || len(samlResponse) > maxSAMLBody*2 || len(relayState) > 256 {
		return "", ErrBadState
	}
	raw, err := base64.StdEncoding.DecodeString(samlResponse)
	if err != nil || len(raw) > maxSAMLBody {
		return "", ErrSAML
	}
	c, err := s.o.Store.GetSAML(ctx, orgID)
	if err != nil || !c.Enabled {
		return "", ErrNoSSO
	}
	var possible []string
	var reqID string
	if relayState != "" {
		// SP-initiated: the record is single use, belongs to THIS organization, and its request id is the only
		// InResponseTo that is acceptable.
		p, perr := s.o.Store.ConsumePending(ctx, KindState, hashOf(relayState), s.o.Now())
		if perr != nil || p.OrgID != orgID || p.Identity.Provider != "saml" {
			return "", ErrBadState
		}
		reqID = p.Nonce
		possible = []string{reqID}
	} else if !c.AllowIDPInitiated {
		return "", ErrBadState
	}
	sp, err := s.samlSP(ctx, c)
	if err != nil {
		return "", ErrProvider
	}
	a, err := sp.ParseXMLResponse(raw, possible, sp.AcsURL)
	if err != nil {
		var ir *saml.InvalidResponseError
		if errors.As(err, &ir) {
			slog.Warn("sso: SAML response refused", "org", orgID, "reason", ir.PrivateErr) // never shown to the person
		}
		return "", ErrSAML
	}
	if a.Issuer.Value != c.IdPEntityID || a.Subject == nil {
		return "", ErrSAML
	}
	if reqID != "" && !answers(a, reqID) {
		return "", ErrSAML // a response that does not answer our request (an assertion meant for another login)
	}
	email, name, dept, mgr := samlClaims(a, c)
	if email == "" {
		return "", ErrEmailUnverified
	}
	id, err := s.federated(ctx, Config{OrgID: c.OrgID, JIT: c.JIT, DefaultRole: c.DefaultRole}, email, name, "saml")
	if err != nil {
		return "", err
	}
	id.Department, id.Manager = dept, mgr
	ex := randToken(32)
	if err := s.o.Store.SavePending(ctx, Pending{Kind: KindExchange, Hash: hashOf(ex), OrgID: c.OrgID, Identity: id, ExpiresAt: s.o.Now().Add(exchangeTTL)}); err != nil {
		return "", err
	}
	s.o.Audit(ctx, c.OrgID, email, "sso.saml_login", map[string]any{"idp_initiated": reqID == ""})
	return ex, nil
}

func answers(a *saml.Assertion, reqID string) bool {
	for _, sc := range a.Subject.SubjectConfirmations {
		if sc.SubjectConfirmationData != nil && sc.SubjectConfirmationData.InResponseTo == reqID {
			return true
		}
	}
	return false
}

var (
	samlEmailNames = []string{"email", "mail", "emailaddress", "urn:oid:0.9.2342.19200300.100.1.3",
		"http://schemas.xmlsoap.org/ws/2005/05/identity/claims/emailaddress", "http://schemas.xmlsoap.org/claims/emailaddress"}
	samlNameNames = []string{"name", "displayname", "http://schemas.xmlsoap.org/ws/2005/05/identity/claims/name", "urn:oid:2.16.840.1.113730.3.1.241"}
)

func samlAttr(a *saml.Assertion, names ...string) (string, bool) {
	for _, n := range names {
		if n == "" {
			continue
		}
		for _, st := range a.AttributeStatements {
			for _, at := range st.Attributes {
				if strings.EqualFold(at.Name, n) || (at.FriendlyName != "" && strings.EqualFold(at.FriendlyName, n)) {
					for _, v := range at.Values {
						if t := strings.TrimSpace(v.Value); t != "" {
							return t, true
						}
					}
				}
			}
		}
	}
	return "", false
}

// samlClaims reads what the (verified) assertion says. Only a mapped attribute that is present reaches the directory.
func samlClaims(a *saml.Assertion, c SAMLConfig) (email, name string, dept, mgr *string) {
	if c.EmailAttr != "" {
		email, _ = samlAttr(a, c.EmailAttr)
	} else {
		email, _ = samlAttr(a, samlEmailNames...)
		if email == "" && a.Subject.NameID != nil && strings.Contains(a.Subject.NameID.Value, "@") {
			email = a.Subject.NameID.Value
		}
	}
	email = strings.ToLower(strings.TrimSpace(email))
	if c.NameAttr != "" {
		name, _ = samlAttr(a, c.NameAttr)
	} else {
		name, _ = samlAttr(a, samlNameNames...)
	}
	if c.DepartmentAttr != "" {
		if v, ok := samlAttr(a, c.DepartmentAttr); ok {
			dept = &v
		}
	}
	if c.ManagerAttr != "" {
		if v, ok := samlAttr(a, c.ManagerAttr); ok {
			mgr = &v
		}
	}
	return
}
