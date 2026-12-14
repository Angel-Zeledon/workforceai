package sso

import (
	"context"
	"crypto/rand"
	"crypto/rsa"
	"crypto/tls"
	"crypto/x509"
	"crypto/x509/pkix"
	"encoding/base64"
	"errors"
	"fmt"
	"math/big"
	"net/url"
	"strings"
	"testing"
	"time"

	"aiworkforce/backend/internal/auth"
	"github.com/beevik/etree"
	dsig "github.com/russellhaering/goxmldsig"
)

const (
	samlBase    = "https://api.example.com/api/v1/sso/saml"
	testIdPName = "https://idp.example.com/entity"
	testSSOURL  = "https://idp.example.com/sso"
)

// testIdP is a throw-away identity provider: a key, a certificate and the means to sign responses.
type testIdP struct {
	key  *rsa.PrivateKey
	cert []byte // DER
}

func newTestIdP(t *testing.T, notBefore, notAfter time.Time) *testIdP {
	t.Helper()
	k, err := rsa.GenerateKey(rand.Reader, 2048)
	if err != nil {
		t.Fatal(err)
	}
	tpl := &x509.Certificate{SerialNumber: big.NewInt(time.Now().UnixNano()), Subject: pkix.Name{CommonName: "test idp"},
		NotBefore: notBefore, NotAfter: notAfter, KeyUsage: x509.KeyUsageDigitalSignature}
	der, err := x509.CreateCertificate(rand.Reader, tpl, tpl, &k.PublicKey, k)
	if err != nil {
		t.Fatal(err)
	}
	return &testIdP{key: k, cert: der}
}

func (i *testIdP) metadata() string {
	return fmt.Sprintf(`<?xml version="1.0"?><EntityDescriptor xmlns="urn:oasis:names:tc:SAML:2.0:metadata" entityID="%s">
<IDPSSODescriptor protocolSupportEnumeration="urn:oasis:names:tc:SAML:2.0:protocol">
<KeyDescriptor use="signing"><KeyInfo xmlns="http://www.w3.org/2000/09/xmldsig#"><X509Data><X509Certificate>%s</X509Certificate></X509Data></KeyInfo></KeyDescriptor>
<SingleSignOnService Binding="urn:oasis:names:tc:SAML:2.0:bindings:HTTP-Redirect" Location="%s"/>
</IDPSSODescriptor></EntityDescriptor>`, testIdPName, base64.StdEncoding.EncodeToString(i.cert), testSSOURL)
}

func (i *testIdP) signer() *dsig.SigningContext {
	ctx := dsig.NewDefaultSigningContext(dsig.TLSCertKeyStore(tls.Certificate{Certificate: [][]byte{i.cert}, PrivateKey: i.key}))
	ctx.Canonicalizer = dsig.MakeC14N10ExclusiveCanonicalizerWithPrefixList("")
	_ = ctx.SetSignatureMethod(dsig.RSASHA256SignatureMethod)
	return ctx
}

// resp describes one response; the zero values of the optional fields mean "the correct thing".
type resp struct {
	org          string // organization whose service provider the assertion is for
	assertionID  string
	inResponseTo string
	email        string
	attrs        map[string]string
	audience     string
	recipient    string
	destination  string
	notOnOrAfter time.Time
	notBefore    time.Time
	issuer       string
	sign         string // "assertion" (default), "response", "none"
	signer       *testIdP
}

var idCounter int

func (r resp) build(t *testing.T, idp *testIdP, now time.Time) (*etree.Document, *etree.Element) {
	t.Helper()
	if r.org == "" {
		r.org = "org-a"
	}
	if r.assertionID == "" {
		idCounter++
		r.assertionID = fmt.Sprintf("_a%d_%d", idCounter, time.Now().UnixNano())
	}
	acs, entity := samlBase+"/"+r.org+"/acs", samlBase+"/"+r.org+"/metadata"
	if r.audience == "" {
		r.audience = entity
	}
	if r.recipient == "" {
		r.recipient = acs
	}
	if r.destination == "" {
		r.destination = acs
	}
	if r.notOnOrAfter.IsZero() {
		r.notOnOrAfter = now.Add(5 * time.Minute)
	}
	if r.notBefore.IsZero() {
		r.notBefore = now.Add(-1 * time.Minute)
	}
	if r.issuer == "" {
		r.issuer = testIdPName
	}
	if r.email == "" {
		r.email = "ana@corp.com"
	}
	irt := ""
	if r.inResponseTo != "" {
		irt = fmt.Sprintf(` InResponseTo="%s"`, r.inResponseTo)
	}
	attrs := ""
	all := map[string]string{"email": r.email, "name": "Ana Perez"}
	for k, v := range r.attrs {
		all[k] = v
	}
	for k, v := range all {
		attrs += fmt.Sprintf(`<saml:Attribute Name="%s"><saml:AttributeValue>%s</saml:AttributeValue></saml:Attribute>`, k, v)
	}
	ts := func(x time.Time) string { return x.UTC().Format("2006-01-02T15:04:05Z") }
	x := fmt.Sprintf(`<samlp:Response xmlns:samlp="urn:oasis:names:tc:SAML:2.0:protocol" xmlns:saml="urn:oasis:names:tc:SAML:2.0:assertion" ID="_resp%s" Version="2.0" IssueInstant="%s" Destination="%s"%s>
<saml:Issuer>%s</saml:Issuer><samlp:Status><samlp:StatusCode Value="urn:oasis:names:tc:SAML:2.0:status:Success"/></samlp:Status>
<saml:Assertion ID="%s" Version="2.0" IssueInstant="%s"><saml:Issuer>%s</saml:Issuer>
<saml:Subject><saml:NameID Format="urn:oasis:names:tc:SAML:1.1:nameid-format:emailAddress">%s</saml:NameID>
<saml:SubjectConfirmation Method="urn:oasis:names:tc:SAML:2.0:cm:bearer"><saml:SubjectConfirmationData NotOnOrAfter="%s" Recipient="%s"%s/></saml:SubjectConfirmation></saml:Subject>
<saml:Conditions NotBefore="%s" NotOnOrAfter="%s"><saml:AudienceRestriction><saml:Audience>%s</saml:Audience></saml:AudienceRestriction></saml:Conditions>
<saml:AuthnStatement AuthnInstant="%s" SessionIndex="s1"><saml:AuthnContext><saml:AuthnContextClassRef>urn:oasis:names:tc:SAML:2.0:ac:classes:PasswordProtectedTransport</saml:AuthnContextClassRef></saml:AuthnContext></saml:AuthnStatement>
<saml:AttributeStatement>%s</saml:AttributeStatement></saml:Assertion></samlp:Response>`,
		r.assertionID, ts(now), r.destination, irt, r.issuer, r.assertionID, ts(now), r.issuer, r.email,
		ts(r.notOnOrAfter), r.recipient, irt, ts(r.notBefore), ts(r.notOnOrAfter), r.audience, ts(now), attrs)
	doc := etree.NewDocument()
	if err := doc.ReadFromString(x); err != nil {
		t.Fatal(err)
	}
	signer := r.signer
	if signer == nil {
		signer = idp
	}
	root := doc.Root()
	a := root.FindElement("./Assertion")
	a.CreateAttr("xmlns:saml", "urn:oasis:names:tc:SAML:2.0:assertion") // self-contained, as the library's own IdP emits it
	switch r.sign {
	case "none":
	case "response":
		signed, err := signer.signer().SignEnveloped(root)
		if err != nil {
			t.Fatal(err)
		}
		doc.SetRoot(signed)
		root = signed
		a = root.FindElement("./Assertion")
	default:
		signed, err := signer.signer().SignEnveloped(a)
		if err != nil {
			t.Fatal(err)
		}
		root.RemoveChild(a)
		root.AddChild(signed)
		a = signed
	}
	return doc, a
}

func (r resp) encode(t *testing.T, idp *testIdP, now time.Time) string {
	doc, _ := r.build(t, idp, now)
	s, err := doc.WriteToString()
	if err != nil {
		t.Fatal(err)
	}
	return base64.StdEncoding.EncodeToString([]byte(s))
}

type samlEnv struct {
	svc  *Service
	st   *MemStore
	idp  *testIdP
	now  time.Time
	gate func(ctx context.Context, org, email string) error
}

func newSAMLEnv(t *testing.T) *samlEnv {
	t.Helper()
	e := &samlEnv{st: NewMemStore(), now: time.Now()}
	e.idp = newTestIdP(t, e.now.Add(-time.Hour), e.now.Add(24*time.Hour))
	svc, err := New(Options{Store: e.st, Sealer: fakeSealer{on: true}, SAMLBase: samlBase, AppURL: "https://app.example.com",
		Gate: func(ctx context.Context, org, email string) error {
			if e.gate != nil {
				return e.gate(ctx, org, email)
			}
			return nil
		}, Now: func() time.Time { return time.Now() }})
	if err != nil {
		t.Fatal(err)
	}
	e.svc = svc
	for org, dom := range map[string]string{"org-a": "corp.com", "org-b": "other.com"} {
		ctx := context.Background()
		_ = e.st.AddDomain(ctx, Domain{OrgID: org, Domain: dom, CreatedAt: e.now})
		if err := e.st.MarkVerified(ctx, org, dom, e.now); err != nil {
			t.Fatal(err)
		}
		if _, err := svc.SaveSAMLConfig(ctx, org, "admin", SAMLInput{Enabled: true, MetadataXML: e.idp.metadata(), JIT: true,
			DepartmentAttr: "department", ManagerAttr: "manager"}); err != nil {
			t.Fatal(err)
		}
	}
	return e
}

// start runs SP-initiated Start for the address and returns the request id and relay state the IdP would get back.
func (e *samlEnv) start(t *testing.T, email string) (reqID, relay string) {
	t.Helper()
	u, err := e.svc.Start(context.Background(), email)
	if err != nil {
		t.Fatal(err)
	}
	pu, err := url.Parse(u)
	if err != nil || pu.Host != "idp.example.com" || pu.Query().Get("SAMLRequest") == "" {
		t.Fatalf("bad redirect %q", u)
	}
	relay = pu.Query().Get("RelayState")
	e.st.mu.Lock()
	p := e.st.pending[[2]string{KindState, hashOf(relay)}]
	e.st.mu.Unlock()
	return p.Nonce, relay
}

func (e *samlEnv) complete(org string, r resp, t *testing.T, relay string) (string, error) {
	t.Helper()
	if r.org == "" {
		r.org = org
	}
	return e.svc.CompleteSAML(context.Background(), org, r.encode(t, e.idp, time.Now()), relay)
}

func TestSAMLSPInitiatedLogin(t *testing.T) {
	e := newSAMLEnv(t)
	reqID, relay := e.start(t, "ana@corp.com")
	code, err := e.complete("org-a", resp{inResponseTo: reqID, attrs: map[string]string{"department": "Finanzas", "manager": "boss@corp.com"}}, t, relay)
	if err != nil {
		t.Fatalf("login refused: %v", err)
	}
	id, err := e.svc.Exchange(context.Background(), code)
	if err != nil {
		t.Fatal(err)
	}
	if id.Email != "ana@corp.com" || id.OrgID != "org-a" || id.Provider != "saml" || id.Name != "Ana Perez" || !id.JIT {
		t.Fatalf("identity %+v", id)
	}
	if id.Department == nil || *id.Department != "Finanzas" || id.Manager == nil || *id.Manager != "boss@corp.com" {
		t.Fatalf("directory attributes not passed on: %+v", id)
	}
	// The exchange code and the relay state are single use.
	if _, err := e.svc.Exchange(context.Background(), code); err == nil {
		t.Fatal("exchange code redeemed twice")
	}
	if _, err := e.complete("org-a", resp{inResponseTo: reqID}, t, relay); err == nil {
		t.Fatal("relay state used twice")
	}
}

func TestSAMLAvailableAndStartUseSAMLWhenNoOIDC(t *testing.T) {
	e := newSAMLEnv(t)
	if !e.svc.Available(context.Background(), "x@corp.com") || e.svc.Available(context.Background(), "x@nowhere.com") {
		t.Fatal("Available must be true only for a verified domain with SSO on")
	}
}

func TestSAMLIdPInitiated(t *testing.T) {
	e := newSAMLEnv(t)
	// Off by default: a response nobody asked for is refused.
	if _, err := e.complete("org-a", resp{}, t, ""); err == nil {
		t.Fatal("IdP-initiated accepted although the organization did not enable it")
	}
	c, _ := e.st.GetSAML(context.Background(), "org-a")
	c.AllowIDPInitiated = true
	_ = e.st.PutSAML(context.Background(), c)
	if _, err := e.complete("org-a", resp{}, t, ""); err != nil {
		t.Fatalf("IdP-initiated refused: %v", err)
	}
	// Still: an assertion that carries an InResponseTo nobody issued is refused.
	if _, err := e.complete("org-a", resp{inResponseTo: "_forged"}, t, ""); err == nil {
		t.Fatal("IdP-initiated with a foreign InResponseTo accepted")
	}
}

func TestSAMLRefusals(t *testing.T) {
	attacker := newTestIdP(t, time.Now().Add(-time.Hour), time.Now().Add(time.Hour))
	cases := []struct {
		name string
		r    func(reqID string) resp
	}{
		{"unsigned", func(id string) resp { return resp{inResponseTo: id, sign: "none"} }},
		{"signed with another key", func(id string) resp { return resp{inResponseTo: id, signer: attacker} }},
		{"response signed with another key", func(id string) resp { return resp{inResponseTo: id, signer: attacker, sign: "response"} }},
		{"expired assertion", func(id string) resp {
			return resp{inResponseTo: id, notBefore: time.Now().Add(-time.Hour), notOnOrAfter: time.Now().Add(-30 * time.Minute)}
		}},
		{"not yet valid", func(id string) resp {
			return resp{inResponseTo: id, notBefore: time.Now().Add(time.Hour), notOnOrAfter: time.Now().Add(2 * time.Hour)}
		}},
		{"audience of another organization", func(id string) resp { return resp{inResponseTo: id, audience: samlBase + "/org-b/metadata"} }},
		{"foreign audience", func(id string) resp { return resp{inResponseTo: id, audience: "https://evil.example.net/sp"} }},
		{"recipient of another organization", func(id string) resp { return resp{inResponseTo: id, recipient: samlBase + "/org-b/acs"} }},
		{"destination of another organization", func(id string) resp { return resp{inResponseTo: id, destination: samlBase + "/org-b/acs"} }},
		{"answers another request", func(string) resp { return resp{inResponseTo: "_someone_elses_request"} }},
		{"does not answer a request", func(string) resp { return resp{} }},
		{"issuer is not the identity provider", func(id string) resp { return resp{inResponseTo: id, issuer: "https://evil.example.net/idp"} }},
		{"address on a domain of another organization", func(id string) resp { return resp{inResponseTo: id, email: "ana@other.com"} }},
		{"address outside any verified domain", func(id string) resp { return resp{inResponseTo: id, email: "ana@nowhere.com"} }},
	}
	for _, c := range cases {
		t.Run(c.name, func(t *testing.T) {
			e := newSAMLEnv(t)
			id, relay := e.start(t, "ana@corp.com")
			if code, err := e.complete("org-a", c.r(id), t, relay); err == nil {
				t.Fatalf("accepted (code %q)", code)
			}
		})
	}
}

func TestSAMLReplay(t *testing.T) {
	e := newSAMLEnv(t)
	c, _ := e.st.GetSAML(context.Background(), "org-a")
	c.AllowIDPInitiated = true
	_ = e.st.PutSAML(context.Background(), c)
	enc := resp{assertionID: "_replayed_1"}.encode(t, e.idp, time.Now())
	if _, err := e.svc.CompleteSAML(context.Background(), "org-a", enc, ""); err != nil {
		t.Fatal(err)
	}
	if _, err := e.svc.CompleteSAML(context.Background(), "org-a", enc, ""); err == nil {
		t.Fatal("the same assertion was accepted twice")
	}
	// Replay with a fresh relay state: an SP-initiated login cannot reuse an assertion either.
	id, relay := e.start(t, "ana@corp.com")
	enc2 := resp{assertionID: "_replayed_2", inResponseTo: id}.encode(t, e.idp, time.Now())
	if _, err := e.svc.CompleteSAML(context.Background(), "org-a", enc2, relay); err != nil {
		t.Fatal(err)
	}
	id, relay = e.start(t, "ana@corp.com")
	_ = id
	if _, err := e.svc.CompleteSAML(context.Background(), "org-a", enc2, relay); err == nil {
		t.Fatal("an assertion answered a second login")
	}
}

func TestSAMLRelayStateOfAnotherOrganization(t *testing.T) {
	e := newSAMLEnv(t)
	reqID, relay := e.start(t, "ana@corp.com") // state of org-a
	// Presented at org-b's endpoint, with an assertion org-b's identity provider setup would accept.
	if _, err := e.svc.CompleteSAML(context.Background(), "org-b", resp{org: "org-b", email: "bob@other.com", inResponseTo: reqID}.encode(t, e.idp, time.Now()), relay); err == nil {
		t.Fatal("a login started for one organization finished at another")
	}
}

func TestSAMLDisabledAndUnknownOrganization(t *testing.T) {
	e := newSAMLEnv(t)
	c, _ := e.st.GetSAML(context.Background(), "org-a")
	c.Enabled = false
	_ = e.st.PutSAML(context.Background(), c)
	if _, err := e.complete("org-a", resp{}, t, ""); err == nil {
		t.Fatal("login through a disabled configuration")
	}
	if _, err := e.complete("org-zzz", resp{org: "org-zzz"}, t, ""); err == nil {
		t.Fatal("login for an organization without SAML")
	}
	if e.svc.Available(context.Background(), "x@corp.com") {
		t.Fatal("SSO offered although disabled")
	}
}

func TestSAMLGateStopsDeprovisionedAccount(t *testing.T) {
	e := newSAMLEnv(t)
	e.gate = func(context.Context, string, string) error { return errors.New("deactivated") }
	id, relay := e.start(t, "ana@corp.com")
	if _, err := e.complete("org-a", resp{inResponseTo: id}, t, relay); err == nil {
		t.Fatal("a deprovisioned account signed in")
	}
}

func TestSAMLExchangeRechecksConfiguration(t *testing.T) {
	e := newSAMLEnv(t)
	id, relay := e.start(t, "ana@corp.com")
	code, err := e.complete("org-a", resp{inResponseTo: id}, t, relay)
	if err != nil {
		t.Fatal(err)
	}
	c, _ := e.st.GetSAML(context.Background(), "org-a")
	c.Enabled = false
	_ = e.st.PutSAML(context.Background(), c)
	if _, err := e.svc.Exchange(context.Background(), code); err == nil {
		t.Fatal("exchange succeeded after SAML was switched off")
	}
}

// ---- XML signature wrapping ----

// victimAssertion is a correctly signed assertion the attacker legitimately holds (their own login). The attacker tries
// to make the service provider read a DIFFERENT, unsigned one. Whatever happens, the person signed in must never be the
// victim.
func TestSAMLSignatureWrapping(t *testing.T) {
	const victim = "ceo@corp.com"
	e := newSAMLEnv(t)
	c, _ := e.st.GetSAML(context.Background(), "org-a")
	c.AllowIDPInitiated = true
	_ = e.st.PutSAML(context.Background(), c)
	now := time.Now()

	try := func(t *testing.T, name string, mutate func(doc *etree.Document, signed, evil *etree.Element)) {
		t.Run(name, func(t *testing.T) {
			doc, signed := resp{email: "attacker@corp.com", assertionID: "_good_" + name}.build(t, e.idp, now)
			_, evilSrc := resp{email: victim, assertionID: "_evil_" + name, sign: "none"}.build(t, e.idp, now)
			evil := evilSrc.Copy()
			mutate(doc, signed, evil)
			s, err := doc.WriteToString()
			if err != nil {
				t.Fatal(err)
			}
			code, err := e.svc.CompleteSAML(context.Background(), "org-a", base64.StdEncoding.EncodeToString([]byte(s)), "")
			if err != nil {
				return // refused: good
			}
			id, err := e.svc.Exchange(context.Background(), code)
			if err != nil {
				return
			}
			if strings.EqualFold(id.Email, victim) {
				t.Fatalf("SIGNATURE WRAPPING: signed in as the victim %s", id.Email)
			}
			if id.Email != "attacker@corp.com" {
				t.Fatalf("unexpected identity %q", id.Email)
			}
		})
	}
	try(t, "evil_before_signed", func(doc *etree.Document, signed, evil *etree.Element) {
		root := doc.Root()
		root.InsertChildAt(signed.Index(), evil)
	})
	try(t, "evil_after_signed", func(doc *etree.Document, signed, evil *etree.Element) {
		doc.Root().AddChild(evil)
	})
	try(t, "signed_inside_evil_advice", func(doc *etree.Document, signed, evil *etree.Element) {
		root := doc.Root()
		root.RemoveChild(signed)
		adv := etree.NewElement("saml:Advice")
		adv.AddChild(signed)
		evil.AddChild(adv)
		root.AddChild(evil)
	})
	try(t, "signed_inside_evil_extensions", func(doc *etree.Document, signed, evil *etree.Element) {
		root := doc.Root()
		root.RemoveChild(signed)
		ext := etree.NewElement("samlp:Extensions")
		ext.AddChild(signed)
		root.AddChild(ext)
		root.AddChild(evil)
	})
	try(t, "evil_takes_signed_id", func(doc *etree.Document, signed, evil *etree.Element) {
		evil.CreateAttr("ID", signed.SelectAttrValue("ID", ""))
		doc.Root().InsertChildAt(signed.Index(), evil)
	})
	try(t, "evil_subject_in_signed_assertion", func(doc *etree.Document, signed, evil *etree.Element) {
		// Changing the signed content invalidates the digest.
		signed.FindElement(".//NameID").SetText(victim)
		for _, v := range signed.FindElements(".//Attribute[@Name='email']/AttributeValue") {
			v.SetText(victim)
		}
	})
	try(t, "signature_moved_to_evil", func(doc *etree.Document, signed, evil *etree.Element) {
		sig := signed.FindElement("./Signature")
		signed.RemoveChild(sig)
		evil.AddChild(sig)
		doc.Root().RemoveChild(signed)
		doc.Root().AddChild(evil)
	})
	try(t, "comment_in_nameid", func(doc *etree.Document, signed, evil *etree.Element) {
		// The classic "ceo@corp.com<!---->.evil" truncation: a comment inside the NameID of the signed assertion.
		n := signed.FindElement(".//NameID")
		n.SetText("attacker@corp.com")
		n.CreateComment("x")
		n.CreateCharData(".evil")
	})
}

func TestSAMLRejectsDoctypeAndHugeInput(t *testing.T) {
	e := newSAMLEnv(t)
	c, _ := e.st.GetSAML(context.Background(), "org-a")
	c.AllowIDPInitiated = true
	_ = e.st.PutSAML(context.Background(), c)
	bomb := `<?xml version="1.0"?><!DOCTYPE r [<!ENTITY a "aaaaaaaaaa"><!ENTITY b "&a;&a;&a;&a;&a;&a;&a;&a;&a;&a;">]><samlp:Response xmlns:samlp="urn:oasis:names:tc:SAML:2.0:protocol">&b;</samlp:Response>`
	if _, err := e.svc.CompleteSAML(context.Background(), "org-a", base64.StdEncoding.EncodeToString([]byte(bomb)), ""); err == nil {
		t.Fatal("DOCTYPE accepted")
	}
	if _, err := e.svc.CompleteSAML(context.Background(), "org-a", base64.StdEncoding.EncodeToString([]byte(strings.Repeat("a", maxSAMLBody+10))), ""); err == nil {
		t.Fatal("oversized response accepted")
	}
	if _, err := e.svc.CompleteSAML(context.Background(), "org-a", "not base64 !!", ""); err == nil {
		t.Fatal("garbage accepted")
	}
}

func TestSAMLResponseSignedAtResponseLevel(t *testing.T) {
	e := newSAMLEnv(t)
	id, relay := e.start(t, "ana@corp.com")
	if _, err := e.complete("org-a", resp{inResponseTo: id, sign: "response"}, t, relay); err != nil {
		t.Fatalf("a response signed as a whole must work: %v", err)
	}
}

// ---- configuration ----

func TestSAMLConfigValidationAndMetadata(t *testing.T) {
	e := newSAMLEnv(t)
	ctx := context.Background()
	expired := newTestIdP(t, e.now.Add(-48*time.Hour), e.now.Add(-time.Hour))
	for name, in := range map[string]SAMLInput{
		"junk":            {MetadataXML: "<nope/>"},
		"expired cert":    {MetadataXML: expired.metadata()},
		"owner role":      {MetadataXML: e.idp.metadata(), DefaultRole: auth.RoleOwner},
		"http url":        {MetadataURL: "http://idp.example.com/metadata"},
		"private address": {MetadataURL: "https://127.0.0.1/metadata"},
	} {
		if _, err := e.svc.SaveSAMLConfig(ctx, "org-a", "admin", in); err == nil {
			t.Errorf("%s accepted", name)
		} else if _, ok := err.(*ValidationError); !ok {
			t.Errorf("%s: %T %v", name, err, err)
		}
	}
	v, err := e.svc.GetSAMLConfig(ctx, "org-a")
	if err != nil || !v.Configured || v.IdPEntityID != testIdPName || v.SSOURL != testSSOURL || v.CertCount != 1 || v.SP.AcsURL != samlBase+"/org-a/acs" {
		t.Fatalf("view %+v %v", v, err)
	}
	md, err := e.svc.SAMLServiceProviderMetadata(context.Background(), "org-a")
	if err != nil || !strings.Contains(string(md), samlBase+"/org-a/acs") || !strings.Contains(string(md), `entityID="`+samlBase+`/org-a/metadata"`) {
		t.Fatalf("sp metadata %s %v", md, err)
	}
	if strings.Contains(string(md), "PRIVATE") {
		t.Fatal("private material in metadata")
	}
}

func TestSAMLEnforceSSOIsSharedWithOIDC(t *testing.T) {
	e := newSAMLEnv(t)
	ctx := context.Background()
	// Only SAML is set up: enforcement is allowed.
	if _, err := e.svc.SetPolicy(ctx, "org-a", "admin", false, true); err != nil {
		t.Fatalf("enforce with SAML only: %v", err)
	}
	// Removing the OIDC setup (there is none) keeps it; removing SAML switches enforcement off (nobody could sign in).
	if err := e.svc.DeleteSAMLConfig(ctx, "org-a", "admin"); err != nil {
		t.Fatal(err)
	}
	if p, _ := e.svc.GetPolicy(ctx, "org-a"); p.EnforceSSO {
		t.Fatal("enforcement stayed on without any SSO method")
	}
	if _, err := e.svc.SetPolicy(ctx, "org-a", "admin", false, true); err == nil {
		t.Fatal("enforcement allowed with no SSO at all")
	}
	// With OIDC enabled, deleting SAML keeps enforcement.
	_ = e.st.PutConfig(ctx, Config{OrgID: "org-b", Enabled: true, Issuer: "https://login.example.com", ClientID: "c", DefaultRole: auth.RoleMember})
	if _, err := e.svc.SetPolicy(ctx, "org-b", "admin", false, true); err != nil {
		t.Fatal(err)
	}
	if err := e.svc.DeleteSAMLConfig(ctx, "org-b", "admin"); err != nil {
		t.Fatal(err)
	}
	if p, _ := e.svc.GetPolicy(ctx, "org-b"); !p.EnforceSSO {
		t.Fatal("enforcement dropped although OIDC still signs people in")
	}
}
