package publicapi

import (
	"context"
	"crypto/sha256"
	"encoding/base64"
	"errors"
	"net/http"
	"net/http/httptest"
	"net/url"
	"strings"
	"testing"
	"time"
)

var ctx = context.Background()

type dir struct{ byOrg map[string]map[string]Member }

func (d dir) ByVerifiedEmail(_ context.Context, org, email string) (Member, error) {
	for _, m := range d.byOrg[org] {
		if m.Email == email {
			return m, nil
		}
	}
	return Member{}, errors.New("no")
}
func (d dir) ByID(_ context.Context, org, id string) (Member, error) {
	if m, ok := d.byOrg[org][id]; ok {
		return m, nil
	}
	return Member{}, errors.New("no")
}

func newSvc() (*Service, *time.Time, dir) {
	now := time.Unix(1_800_000_000, 0).UTC()
	s := &Service{Store: NewMemStore()}
	s.Now = func() time.Time { return now }
	d := dir{byOrg: map[string]map[string]Member{
		"org-a": {"ana": {UserID: "ana", Email: "ana@a.com", Role: "member"}, "boss": {UserID: "boss", Email: "boss@a.com", Role: "owner"}},
		"org-b": {"bob": {UserID: "bob", Email: "bob@b.com", Role: "member"}},
	}}
	return s, &now, d
}

func mk(t *testing.T, s *Service, org string, in Input) (App, string) {
	t.Helper()
	if in.Name == "" {
		in.Name = "ERP"
	}
	a, key, err := s.Create(ctx, org, "admin", in)
	if err != nil {
		t.Fatal(err)
	}
	return a, key
}

func TestKeyOfOrgAOnlyEverResolvesToOrgA(t *testing.T) {
	s, _, _ := newSvc()
	a, key := mk(t, s, "org-a", Input{Scopes: []string{ScopeChatWrite}})
	mk(t, s, "org-b", Input{Name: "otra", Scopes: []string{ScopeChatWrite}})
	p, err := s.Authenticate(ctx, key)
	if err != nil || p.Org != "org-a" || p.App.ID != a.ID {
		t.Fatalf("%+v %v", p, err)
	}
	if _, err := s.Store.Get(ctx, "org-b", a.ID); !errors.Is(err, ErrNotFound) {
		t.Fatal("org B can read an app of org A")
	}
	if err := s.Revoke(ctx, "org-b", a.ID); !errors.Is(err, ErrNotFound) {
		t.Fatal("org B revoked an app of org A")
	}
	if l, _ := s.Store.List(ctx, "org-b"); len(l) != 1 || l[0].ID == a.ID {
		t.Fatal("list leaks across organizations")
	}
}

func TestCreateValidationAndScopeEscalation(t *testing.T) {
	s, _, _ := newSvc()
	for name, in := range map[string]Input{
		"no scopes":          {Name: "x"},
		"unknown scope":      {Name: "x", Scopes: []string{"admin:all"}},
		"members scope":      {Name: "x", Scopes: []string{"members:write"}},
		"bad redirect":       {Name: "x", Scopes: []string{ScopeChatWrite}, RedirectURIs: []string{"http://evil.example/cb"}},
		"javascript url":     {Name: "x", Scopes: []string{ScopeChatWrite}, RedirectURIs: []string{"javascript:alert(1)"}},
		"sandbox on behalf":  {Name: "x", Kind: KindSandbox, Scopes: []string{ScopeChatWrite}, OnBehalf: true},
		"absurd rpm":         {Name: "x", Scopes: []string{ScopeChatWrite}, RPM: 999999},
		"empty name":         {Scopes: []string{ScopeChatWrite}, Name: " "},
		"bad kind":           {Name: "x", Kind: "root", Scopes: []string{ScopeChatWrite}},
	} {
		if _, _, err := s.Create(ctx, "org-a", "admin", in); !errors.Is(err, ErrInvalid) {
			t.Errorf("%s: %v", name, err)
		}
	}
	if _, _, err := s.Create(ctx, "org-a", "admin", Input{Name: "ok", Scopes: []string{ScopeChatWrite}, RedirectURIs: []string{"http://localhost:3000/cb", "https://app.acme.com/cb"}}); err != nil {
		t.Fatal(err)
	}
}

func TestRevokedAndForgedKeysAreRefused(t *testing.T) {
	s, _, _ := newSvc()
	a, key := mk(t, s, "org-a", Input{Scopes: []string{ScopeChatWrite}})
	_, sbKey := mk(t, s, "org-a", Input{Name: "sb", Kind: KindSandbox, Scopes: []string{ScopeChatWrite}})
	if !strings.HasPrefix(sbKey, PrefixSandbox) || !strings.HasPrefix(key, PrefixLive) {
		t.Fatal("prefixes")
	}
	for _, bad := range []string{"", "aiwk_live_short", key + "x", strings.Replace(key, "aiwk_live_", "aiwk_test_", 1), "Bearer " + key} {
		if _, err := s.Authenticate(ctx, bad); !errors.Is(err, ErrUnauthorized) {
			t.Errorf("%q accepted", bad)
		}
	}
	if err := s.Revoke(ctx, "org-a", a.ID); err != nil {
		t.Fatal(err)
	}
	if _, err := s.Authenticate(ctx, key); !errors.Is(err, ErrUnauthorized) {
		t.Fatal("a revoked key still works")
	}
	if _, err := s.Authenticate(ctx, sbKey); err != nil {
		t.Fatal(err)
	}
}

func TestOnBehalfRules(t *testing.T) {
	s, _, d := newSvc()
	_, svcKey := mk(t, s, "org-a", Input{Scopes: []string{ScopeChatWrite}})
	_, obKey := mk(t, s, "org-a", Input{Name: "ob", Scopes: []string{ScopeChatWrite}, OnBehalf: true})
	_, listedKey := mk(t, s, "org-a", Input{Name: "listed", Scopes: []string{ScopeChatWrite}, OnBehalf: true, OnBehalfUsers: []string{"ana", "boss"}})
	pr := func(k string) Principal {
		p, err := s.Authenticate(ctx, k)
		if err != nil {
			t.Fatal(err)
		}
		return p
	}
	// no header: no acting person
	if m, err := s.ActingUser(ctx, pr(svcKey), "", d); err != nil || m.UserID != "" {
		t.Fatalf("%+v %v", m, err)
	}
	// an app not allowed to act on behalf of anybody
	if _, err := s.ActingUser(ctx, pr(svcKey), "ana@a.com", d); !errors.Is(err, ErrOnBehalf) {
		t.Fatal("acted on behalf without being allowed")
	}
	// allowed, a regular member
	if m, err := s.ActingUser(ctx, pr(obKey), "ana@a.com", d); err != nil || m.UserID != "ana" {
		t.Fatalf("%+v %v", m, err)
	}
	// a person of another organization, by e-mail and by id
	for _, who := range []string{"bob@b.com", "bob"} {
		if _, err := s.ActingUser(ctx, pr(obKey), who, d); !errors.Is(err, ErrOnBehalf) {
			t.Errorf("acted as a person of another organization (%s)", who)
		}
	}
	// never an administrator, unless a person put them on the list
	if _, err := s.ActingUser(ctx, pr(obKey), "boss@a.com", d); !errors.Is(err, ErrOnBehalf) {
		t.Fatal("an app acted as the owner without being listed")
	}
	if m, err := s.ActingUser(ctx, pr(listedKey), "boss@a.com", d); err != nil || m.UserID != "boss" {
		t.Fatalf("listed owner refused: %v", err)
	}
	// a listed app cannot act as anybody else
	d.byOrg["org-a"]["eve"] = Member{UserID: "eve", Email: "eve@a.com", Role: "member"}
	if _, err := s.ActingUser(ctx, pr(listedKey), "eve@a.com", d); !errors.Is(err, ErrOnBehalf) {
		t.Fatal("acted as somebody outside the list")
	}
	// a sandbox key can never act for a person
	_, sb := mk(t, s, "org-a", Input{Name: "sb", Kind: KindSandbox, Scopes: []string{ScopeChatWrite}})
	if _, err := s.ActingUser(ctx, pr(sb), "ana@a.com", d); !errors.Is(err, ErrOnBehalf) {
		t.Fatal("sandbox acted for a person")
	}
}

func pkce() (verifier, challenge string) {
	verifier = strings.Repeat("v", 50)
	h := sha256.Sum256([]byte(verifier))
	return verifier, base64.RawURLEncoding.EncodeToString(h[:])
}

func authz(t *testing.T, s *Service, app App, user, scope string) (code, verifier string) {
	t.Helper()
	v, ch := pkce()
	to, err := s.Authorize(ctx, "org-a", user, AuthorizeInput{ClientID: app.ID, RedirectURI: "https://app.acme.com/cb", Scope: scope, State: "xyz",
		CodeChallenge: ch, CodeChallengeMethod: "S256"})
	if err != nil {
		t.Fatal(err)
	}
	u, _ := url.Parse(to)
	if u.Query().Get("state") != "xyz" {
		t.Fatal("state lost")
	}
	return u.Query().Get("code"), v
}

func TestOAuthAuthorizationCodeWithPKCE(t *testing.T) {
	s, now, d := newSvc()
	app, _ := mk(t, s, "org-a", Input{Scopes: []string{ScopeChatWrite, ScopeFilesRead}, RedirectURIs: []string{"https://app.acme.com/cb"}})
	code, ver := authz(t, s, app, "ana", "chat:write")
	in := TokenInput{GrantType: "authorization_code", Code: code, CodeVerifier: ver, RedirectURI: "https://app.acme.com/cb", ClientID: app.ID}
	// wrong verifier, wrong redirect: the code is burnt either way (a stolen code cannot be retried)
	bad := in
	bad.CodeVerifier = strings.Repeat("w", 50)
	if _, err := s.Exchange(ctx, bad); !errors.Is(err, ErrInvalidGrant) {
		t.Fatalf("wrong verifier: %v", err)
	}
	if _, err := s.Exchange(ctx, in); !errors.Is(err, ErrInvalidGrant) {
		t.Fatal("a code worked after a failed attempt")
	}
	code, ver = authz(t, s, app, "ana", "chat:write")
	in.Code, in.CodeVerifier = code, ver
	ts, err := s.Exchange(ctx, in)
	if err != nil || ts.Scope != "chat:write" || ts.ExpiresIn != 3600 {
		t.Fatalf("%+v %v", ts, err)
	}
	if _, err := s.Exchange(ctx, in); !errors.Is(err, ErrInvalidGrant) {
		t.Fatal("a code worked twice")
	}
	// the access token acts as the person, with the narrowed scope
	p, err := s.Authenticate(ctx, ts.AccessToken)
	if err != nil || p.UserID != "ana" || len(p.Scopes) != 1 || p.Scopes[0] != ScopeChatWrite {
		t.Fatalf("%+v %v", p, err)
	}
	// a header naming somebody else is refused for a person's token; a person's own address is fine
	if _, err := s.ActingUser(ctx, p, "boss@a.com", d); !errors.Is(err, ErrOnBehalf) {
		t.Fatal("OAuth token acted as another person")
	}
	if m, err := s.ActingUser(ctx, p, "", d); err != nil || m.UserID != "ana" {
		t.Fatal("OAuth token lost its person")
	}
	// expiry
	*now = now.Add(2 * time.Hour)
	if _, err := s.Authenticate(ctx, ts.AccessToken); !errors.Is(err, ErrUnauthorized) {
		t.Fatal("an expired access token works")
	}
}

func TestOAuthRefusals(t *testing.T) {
	s, now, _ := newSvc()
	app, _ := mk(t, s, "org-a", Input{Scopes: []string{ScopeChatWrite}, RedirectURIs: []string{"https://app.acme.com/cb"}})
	_, ch := pkce()
	base := AuthorizeInput{ClientID: app.ID, RedirectURI: "https://app.acme.com/cb", Scope: "chat:write", CodeChallenge: ch, CodeChallengeMethod: "S256"}
	cases := map[string]func(*AuthorizeInput){
		"open redirect":         func(i *AuthorizeInput) { i.RedirectURI = "https://evil.example/cb" },
		"redirect prefix trick": func(i *AuthorizeInput) { i.RedirectURI = "https://app.acme.com/cb/../../x" },
		"plain PKCE":            func(i *AuthorizeInput) { i.CodeChallengeMethod = "plain" },
		"no challenge":          func(i *AuthorizeInput) { i.CodeChallenge = "" },
		"scope escalation":      func(i *AuthorizeInput) { i.Scope = "chat:write files:write" },
		"unknown app":           func(i *AuthorizeInput) { i.ClientID = "nope" },
	}
	for name, mut := range cases {
		in := base
		mut(&in)
		if _, err := s.Authorize(ctx, "org-a", "ana", in); err == nil {
			t.Errorf("%s accepted", name)
		}
	}
	// the app of org A cannot be authorized from org B
	if _, err := s.Authorize(ctx, "org-b", "bob", base); err == nil {
		t.Fatal("authorized an app of another organization")
	}
	// an expired code
	code, ver := authz(t, s, app, "ana", "chat:write")
	*now = now.Add(6 * time.Minute)
	if _, err := s.Exchange(ctx, TokenInput{GrantType: "authorization_code", Code: code, CodeVerifier: ver, RedirectURI: "https://app.acme.com/cb", ClientID: app.ID}); !errors.Is(err, ErrInvalidGrant) {
		t.Fatal("expired code accepted")
	}
	if _, err := s.Exchange(ctx, TokenInput{GrantType: "password"}); !errors.Is(err, ErrUnsupported) {
		t.Fatal("password grant")
	}
}

func TestRefreshRotationAndReuseDetection(t *testing.T) {
	s, _, _ := newSvc()
	app, _ := mk(t, s, "org-a", Input{Scopes: []string{ScopeChatWrite, ScopeFilesRead}, RedirectURIs: []string{"https://app.acme.com/cb"}})
	code, ver := authz(t, s, app, "ana", "chat:write files:read")
	ts, err := s.Exchange(ctx, TokenInput{GrantType: "authorization_code", Code: code, CodeVerifier: ver, RedirectURI: "https://app.acme.com/cb", ClientID: app.ID})
	if err != nil {
		t.Fatal(err)
	}
	r1, err := s.Exchange(ctx, TokenInput{GrantType: "refresh_token", RefreshToken: ts.RefreshToken, ClientID: app.ID})
	if err != nil || r1.AccessToken == ts.AccessToken {
		t.Fatalf("%+v %v", r1, err)
	}
	// the old refresh token comes back (it leaked): refused, and the whole family dies
	if _, err := s.Exchange(ctx, TokenInput{GrantType: "refresh_token", RefreshToken: ts.RefreshToken, ClientID: app.ID}); !errors.Is(err, ErrInvalidGrant) {
		t.Fatal("a rotated refresh token worked")
	}
	if _, err := s.Authenticate(ctx, r1.AccessToken); !errors.Is(err, ErrUnauthorized) {
		t.Fatal("the family survived the reuse")
	}
	if _, err := s.Exchange(ctx, TokenInput{GrantType: "refresh_token", RefreshToken: r1.RefreshToken, ClientID: app.ID}); !errors.Is(err, ErrInvalidGrant) {
		t.Fatal("the newest refresh token survived the reuse")
	}
}

func TestRevokingTheAppKillsThePeoplesTokensAndScopesNarrowLive(t *testing.T) {
	s, _, _ := newSvc()
	app, _ := mk(t, s, "org-a", Input{Scopes: []string{ScopeChatWrite}, RedirectURIs: []string{"https://app.acme.com/cb"}})
	code, ver := authz(t, s, app, "ana", "chat:write")
	ts, _ := s.Exchange(ctx, TokenInput{GrantType: "authorization_code", Code: code, CodeVerifier: ver, RedirectURI: "https://app.acme.com/cb", ClientID: app.ID})
	if _, err := s.Authenticate(ctx, ts.AccessToken); err != nil {
		t.Fatal(err)
	}
	if err := s.Revoke(ctx, "org-a", app.ID); err != nil {
		t.Fatal(err)
	}
	if _, err := s.Authenticate(ctx, ts.AccessToken); !errors.Is(err, ErrUnauthorized) {
		t.Fatal("token of a revoked app works")
	}
	if _, err := s.Exchange(ctx, TokenInput{GrantType: "refresh_token", RefreshToken: ts.RefreshToken, ClientID: app.ID}); err == nil {
		t.Fatal("refresh of a revoked app works")
	}
}

func TestSandboxServesSamplesAndChecksScopes(t *testing.T) {
	do := func(method, path string, scopes ...string) *httptest.ResponseRecorder {
		w := httptest.NewRecorder()
		Sandbox(w, httptest.NewRequest(method, "/api/public/v1"+path, nil), scopes)
		return w
	}
	if w := do("GET", "/requests", ScopeRequestsRead); w.Code != 200 || w.Header().Get("X-Sandbox") != "true" || !strings.Contains(w.Body.String(), "sample-req-1") {
		t.Fatalf("%d %s", w.Code, w.Body.String())
	}
	if w := do("POST", "/chat", ScopeRequestsRead); w.Code != http.StatusForbidden {
		t.Fatalf("chat without scope = %d", w.Code)
	}
	if w := do("POST", "/chat", ScopeChatWrite); w.Code != 200 {
		t.Fatalf("chat = %d", w.Code)
	}
	if w := do("DELETE", "/members/1", ScopeChatWrite); w.Code != 404 {
		t.Fatalf("unknown route = %d", w.Code)
	}
}
