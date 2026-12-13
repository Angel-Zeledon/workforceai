package connections_test

import (
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/base64"
	"encoding/json"
	"errors"
	"fmt"
	"net/http"
	"net/http/httptest"
	"net/url"
	"strings"
	"sync"
	"testing"
	"time"

	"aiworkforce/backend/internal/connections"
	"aiworkforce/backend/internal/connections/customapi"
	"aiworkforce/backend/internal/connections/mcp"
	"aiworkforce/backend/internal/connections/mcpoauth"
	"aiworkforce/backend/internal/vault"
)

// A fake company: one server that is at the same time the MCP server and its authorization server (RFC 9728, RFC
// 8414, RFC 7591, PKCE S256, refresh tokens with rotation, revocation). Tests drive "the browser" by hand.

type fakeIdP struct {
	t   *testing.T
	srv *httptest.Server

	mu          sync.Mutex
	register    bool // offers dynamic registration
	authMethods []string
	secret      string // the confidential client's secret (manual registration)
	failRefresh bool
	failRevoke  bool
	prmResource string // overrides the "resource" of the protected resource metadata
	authzURL    string // overrides authorization_endpoint
	tokenURL    string // overrides token_endpoint
	expiresIn   int

	n        int
	codes    map[string]codeInfo
	access   map[string]bool // valid access tokens
	refresh  map[string]bool // valid refresh tokens
	revoked  []string
	mcpCalls []string // bearer seen on each MCP request that was accepted
	grants   []string // grant_type of each token request
	regs     []map[string]any
}

type codeInfo struct{ challenge, redirect, client string }

func newFakeIdP(t *testing.T) *fakeIdP {
	f := &fakeIdP{t: t, register: true, authMethods: []string{"none"}, expiresIn: 3600,
		codes: map[string]codeInfo{}, access: map[string]bool{}, refresh: map[string]bool{}}
	mux := http.NewServeMux()
	mux.HandleFunc("/mcp", f.mcp)
	mux.HandleFunc("/.well-known/oauth-protected-resource/mcp", f.prm)
	mux.HandleFunc("/.well-known/oauth-authorization-server", f.asMeta)
	mux.HandleFunc("/register", f.reg)
	mux.HandleFunc("/token", f.token)
	mux.HandleFunc("/revoke", f.revoke)
	f.srv = httptest.NewServer(mux)
	t.Cleanup(f.srv.Close)
	return f
}

func (f *fakeIdP) base() string { return f.srv.URL }
func (f *fakeIdP) mcpURL() string {
	return f.srv.URL + "/mcp"
}

func (f *fakeIdP) next(prefix string) string {
	f.n++
	return fmt.Sprintf("%s-%d", prefix, f.n)
}

func (f *fakeIdP) prm(w http.ResponseWriter, r *http.Request) {
	f.mu.Lock()
	defer f.mu.Unlock()
	res := f.mcpURL()
	if f.prmResource != "" {
		res = f.prmResource
	}
	_ = json.NewEncoder(w).Encode(map[string]any{"resource": res, "authorization_servers": []string{f.base()}, "scopes_supported": []string{"orders.read", "orders.write"}})
}

func (f *fakeIdP) asMeta(w http.ResponseWriter, r *http.Request) {
	f.mu.Lock()
	defer f.mu.Unlock()
	m := map[string]any{"issuer": f.base(), "authorization_endpoint": f.base() + "/authorize", "token_endpoint": f.base() + "/token",
		"revocation_endpoint": f.base() + "/revoke", "code_challenge_methods_supported": []string{"S256"},
		"token_endpoint_auth_methods_supported": f.authMethods, "scopes_supported": []string{"orders.read", "orders.write", "offline_access"}}
	if f.register {
		m["registration_endpoint"] = f.base() + "/register"
	}
	if f.authzURL != "" {
		m["authorization_endpoint"] = f.authzURL
	}
	if f.tokenURL != "" {
		m["token_endpoint"] = f.tokenURL
	}
	_ = json.NewEncoder(w).Encode(m)
}

func (f *fakeIdP) reg(w http.ResponseWriter, r *http.Request) {
	f.mu.Lock()
	defer f.mu.Unlock()
	var body map[string]any
	_ = json.NewDecoder(r.Body).Decode(&body)
	f.regs = append(f.regs, body)
	w.WriteHeader(http.StatusCreated)
	_ = json.NewEncoder(w).Encode(map[string]any{"client_id": "dyn-client", "token_endpoint_auth_method": "none"})
}

// issue is what "the browser" does after the admin agrees: the authorization server hands out a code.
func (f *fakeIdP) issue(authURL string, wrongChallenge bool) (code, state string) {
	f.mu.Lock()
	defer f.mu.Unlock()
	u, err := url.Parse(authURL)
	if err != nil {
		f.t.Fatal(err)
	}
	q := u.Query()
	if q.Get("response_type") != "code" || q.Get("code_challenge_method") != "S256" || q.Get("code_challenge") == "" || q.Get("state") == "" {
		f.t.Fatalf("authorization request is not code + PKCE S256 + state: %s", authURL)
	}
	if q.Get("resource") != f.mcpURL() {
		f.t.Fatalf("resource indicator = %q, want %q", q.Get("resource"), f.mcpURL())
	}
	code = f.next("code")
	ch := q.Get("code_challenge")
	if wrongChallenge {
		ch = "tampered"
	}
	f.codes[code] = codeInfo{challenge: ch, redirect: q.Get("redirect_uri"), client: q.Get("client_id")}
	return code, q.Get("state")
}

func (f *fakeIdP) tokenErr(w http.ResponseWriter, code string) {
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(http.StatusBadRequest)
	_ = json.NewEncoder(w).Encode(map[string]any{"error": code, "error_description": "SERVER-TEXT-MUST-NOT-SURFACE"})
}

func (f *fakeIdP) token(w http.ResponseWriter, r *http.Request) {
	f.mu.Lock()
	defer f.mu.Unlock()
	_ = r.ParseForm()
	grant := r.PostForm.Get("grant_type")
	f.grants = append(f.grants, grant)
	if f.secret != "" { // a confidential client must authenticate (basic or post)
		id, sec, ok := r.BasicAuth()
		if !ok {
			id, sec = r.PostForm.Get("client_id"), r.PostForm.Get("client_secret")
		}
		if sec != f.secret || id == "" {
			w.WriteHeader(http.StatusUnauthorized)
			return
		}
	}
	if r.PostForm.Get("resource") != f.mcpURL() {
		f.tokenErr(w, "invalid_target")
		return
	}
	var scope = "orders.read"
	switch grant {
	case "authorization_code":
		ci, ok := f.codes[r.PostForm.Get("code")]
		delete(f.codes, r.PostForm.Get("code")) // single use
		sum := sha256.Sum256([]byte(r.PostForm.Get("code_verifier")))
		if !ok || ci.challenge != base64.RawURLEncoding.EncodeToString(sum[:]) || ci.redirect != r.PostForm.Get("redirect_uri") {
			f.tokenErr(w, "invalid_grant")
			return
		}
	case "refresh_token":
		rt := r.PostForm.Get("refresh_token")
		if f.failRefresh || !f.refresh[rt] {
			f.tokenErr(w, "invalid_grant")
			return
		}
		delete(f.refresh, rt) // rotation
	default:
		f.tokenErr(w, "unsupported_grant_type")
		return
	}
	at, rt := f.next("at"), f.next("rt")
	f.access[at], f.refresh[rt] = true, true
	_ = json.NewEncoder(w).Encode(map[string]any{"access_token": at, "token_type": "Bearer", "expires_in": f.expiresIn, "refresh_token": rt, "scope": scope})
}

func (f *fakeIdP) revoke(w http.ResponseWriter, r *http.Request) {
	f.mu.Lock()
	defer f.mu.Unlock()
	_ = r.ParseForm()
	if f.failRevoke {
		w.WriteHeader(http.StatusInternalServerError)
		return
	}
	tk := r.PostForm.Get("token")
	f.revoked = append(f.revoked, tk)
	delete(f.refresh, tk)
	delete(f.access, tk)
}

func (f *fakeIdP) mcp(w http.ResponseWriter, r *http.Request) {
	f.mu.Lock()
	bearer := strings.TrimPrefix(r.Header.Get("Authorization"), "Bearer ")
	ok := f.access[bearer] && bearer != ""
	if ok {
		f.mcpCalls = append(f.mcpCalls, bearer)
	}
	f.mu.Unlock()
	if !ok {
		w.Header().Set("WWW-Authenticate", fmt.Sprintf(`Bearer resource_metadata="%s/.well-known/oauth-protected-resource/mcp", scope="orders.read"`, f.base()))
		w.WriteHeader(http.StatusUnauthorized)
		return
	}
	var req struct {
		ID     *int   `json:"id"`
		Method string `json:"method"`
	}
	_ = json.NewDecoder(r.Body).Decode(&req)
	w.Header().Set("Content-Type", "application/json")
	switch req.Method {
	case "initialize":
		_ = json.NewEncoder(w).Encode(map[string]any{"jsonrpc": "2.0", "id": req.ID, "result": map[string]any{"protocolVersion": "2025-03-26"}})
	case "tools/list":
		_ = json.NewEncoder(w).Encode(map[string]any{"jsonrpc": "2.0", "id": req.ID, "result": map[string]any{"tools": []map[string]any{
			{"name": "list_orders", "description": "Orders"}, {"name": "refund", "description": "Refund an order"}}}})
	default:
		w.WriteHeader(http.StatusAccepted)
	}
}

func (f *fakeIdP) expireAccess() {
	f.mu.Lock()
	f.access = map[string]bool{}
	f.mu.Unlock()
}

func (f *fakeIdP) lastBearer() string {
	f.mu.Lock()
	defer f.mu.Unlock()
	if len(f.mcpCalls) == 0 {
		return ""
	}
	return f.mcpCalls[len(f.mcpCalls)-1]
}

func (f *fakeIdP) count(grant string) int {
	f.mu.Lock()
	defer f.mu.Unlock()
	n := 0
	for _, g := range f.grants {
		if g == grant {
			n++
		}
	}
	return n
}

// ---- the app side ----

type clock struct {
	mu sync.Mutex
	t  time.Time
}

func (c *clock) now() time.Time { c.mu.Lock(); defer c.mu.Unlock(); return c.t }
func (c *clock) add(d time.Duration) {
	c.mu.Lock()
	c.t = c.t.Add(d)
	c.mu.Unlock()
}

type rec struct {
	mu      sync.Mutex
	actions []string
	events  []string
}

func (r *rec) audit(_ context.Context, _, _, action, _, _ string, _ map[string]any) {
	r.mu.Lock()
	r.actions = append(r.actions, action)
	r.mu.Unlock()
}
func (r *rec) emit(_ context.Context, _, typ string, p map[string]any) {
	r.mu.Lock()
	r.events = append(r.events, fmt.Sprint(typ, ":", p["to"]))
	r.mu.Unlock()
}
func (r *rec) has(a string) bool {
	r.mu.Lock()
	defer r.mu.Unlock()
	for _, x := range r.actions {
		if x == a {
			return true
		}
	}
	return false
}
func (r *rec) hasEvent(e string) bool {
	r.mu.Lock()
	defer r.mu.Unlock()
	for _, x := range r.events {
		if x == e {
			return true
		}
	}
	return false
}

const redirect = "https://app.example.test/api/v1/connections/oauth/callback"

type env struct {
	svc *connections.Service
	clk *clock
	rec *rec
	v   *vault.Vault
}

func newEnv(t *testing.T, transport http.RoundTripper) *env {
	t.Helper()
	kw, _ := vault.NewEnvKeyWrapper(base64.StdEncoding.EncodeToString(bytes.Repeat([]byte{5}, 32)))
	e := &env{clk: &clock{t: time.Date(2026, 12, 7, 9, 0, 0, 0, time.UTC)}, rec: &rec{}, v: vault.New(vault.NewMemRepo(), kw)}
	p, err := mcp.New()
	if err != nil {
		t.Fatal(err)
	}
	s, err := connections.NewService(connections.Config{Store: connections.NewMemStore(), Vault: e.v, Providers: map[string]connections.Provider{connections.MCPProvider: p},
		RedirectURL: redirect, Audit: e.rec.audit, Emit: e.rec.emit, Now: e.clk.now, SourceTransport: transport})
	if err != nil {
		t.Fatal(err)
	}
	e.svc = s
	return e
}

func oauthSource(base string, scopes ...string) *connections.Source {
	return &connections.Source{BaseURL: base, Auth: connections.SourceAuth{Style: connections.AuthOAuth}, OAuth: &connections.MCPOAuth{Scopes: scopes}}
}

func (e *env) create(t *testing.T, f *fakeIdP, in connections.CreateInput) (connections.Connection, error) {
	t.Helper()
	if in.Provider == "" {
		in.Provider, in.Kind, in.Label, in.Capabilities, in.Actor = connections.MCPProvider, "oauth2", "ERP", []string{"mcp.read"}, "admin"
	}
	if in.Source == nil {
		in.Source = oauthSource(f.mcpURL(), "orders.read")
	}
	return e.svc.Create(context.Background(), "org", in)
}

// login is the whole dance: the admin clicks "connect", the browser goes to the authorization server and comes back.
func (e *env) login(t *testing.T, f *fakeIdP, id string) string {
	t.Helper()
	ctx := context.Background()
	u, _, err := e.svc.OAuthStart(ctx, "org", id, "admin")
	if err != nil {
		t.Fatalf("start: %v", err)
	}
	code, state := f.issue(u, false)
	next, err := e.svc.OAuthCallback(ctx, code, state, "")
	if err != nil {
		t.Fatalf("callback: %v", err)
	}
	return next
}

func (e *env) get(t *testing.T, id string) connections.Connection {
	t.Helper()
	c, err := e.svc.Get(context.Background(), "org", id)
	if err != nil {
		t.Fatal(err)
	}
	return c
}

func mustNotLeak(t *testing.T, c connections.Connection, secrets ...string) {
	t.Helper()
	b, _ := json.Marshal(c)
	for _, s := range secrets {
		if s != "" && strings.Contains(string(b), s) {
			t.Fatalf("the connection's JSON carries %q", s)
		}
	}
}

// ---- tests ----

func TestMCPOAuthDetectsALoginAndOffersScopes(t *testing.T) {
	f := newFakeIdP(t)
	e := newEnv(t, nil)
	res, err := e.svc.MCPOAuthDetect(context.Background(), "org", "admin", f.mcpURL())
	if err != nil {
		t.Fatal(err)
	}
	if !res.Required || !res.CanRegister || res.IssuerHost == "" {
		t.Fatalf("probe = %+v", res)
	}
	// what the server asked for (its challenge) comes first; offline_access is proposed for the refresh token
	if strings.Join(res.Recommended, " ") != "orders.read offline_access" {
		t.Fatalf("recommended = %v", res.Recommended)
	}
	if len(res.ScopesSupported) < 3 {
		t.Fatalf("supported = %v", res.ScopesSupported)
	}
	if !e.rec.has("connection.mcp_oauth_detected") {
		t.Fatal("the probe is not audited")
	}
	// a server that takes a key and no login says so
	plain := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) { w.WriteHeader(http.StatusAccepted) }))
	defer plain.Close()
	res, err = e.svc.MCPOAuthDetect(context.Background(), "org", "admin", plain.URL+"/mcp")
	if err != nil || res.Required {
		t.Fatalf("a keyed server = %+v, %v", res, err)
	}
}

func TestMCPOAuthFullFlowWithDynamicRegistration(t *testing.T) {
	f := newFakeIdP(t)
	e := newEnv(t, nil)
	c, err := e.create(t, f, connections.CreateInput{})
	if err != nil {
		t.Fatal(err)
	}
	if c.Status != connections.StatusPending || c.OAuthClientID != "dyn-client" || c.Source.OAuth.Registered != "dynamic" {
		t.Fatalf("created = %+v / %+v", c, c.Source.OAuth)
	}
	if c.Source.OAuth.Resource != f.mcpURL() || c.Source.OAuth.Issuer != f.base() || len(c.Source.OAuth.Scopes) != 1 {
		t.Fatalf("oauth = %+v", c.Source.OAuth)
	}
	f.mu.Lock()
	reg := f.regs[0]
	f.mu.Unlock()
	if uris, _ := reg["redirect_uris"].([]any); len(uris) != 1 || uris[0] != redirect {
		t.Fatalf("registered redirect = %v: it must be the app's fixed one", reg["redirect_uris"])
	}

	// the redirect address is the app's, whatever else is asked
	u, _, err := e.svc.OAuthStart(context.Background(), "org", c.ID, "admin")
	if err != nil {
		t.Fatal(err)
	}
	pu, _ := url.Parse(u)
	if pu.Query().Get("redirect_uri") != redirect || pu.Query().Get("scope") != "orders.read" || pu.Query().Get("client_id") != "dyn-client" {
		t.Fatalf("auth url = %s", u)
	}
	code, state := f.issue(u, false)

	// a state nobody issued is refused, and so is a state used twice
	if _, err := e.svc.OAuthCallback(context.Background(), code, "not-the-state", ""); !errors.Is(err, connections.ErrInvalid) {
		t.Fatalf("unknown state = %v", err)
	}
	next, err := e.svc.OAuthCallback(context.Background(), code, state, "")
	if err != nil || !strings.Contains(next, "connected=1") {
		t.Fatalf("callback = %q, %v", next, err)
	}
	if _, err := e.svc.OAuthCallback(context.Background(), code, state, ""); !errors.Is(err, connections.ErrInvalid) {
		t.Fatalf("a state is single use: %v", err)
	}

	got := e.get(t, c.ID)
	if got.Status != connections.StatusActive || got.AccountLabel == "" || len(got.GrantedCapabilities) != 1 || got.Credential == nil {
		t.Fatalf("connected = %+v", got)
	}
	mustNotLeak(t, got, "at-", "rt-", "code-")
	if got.Credential != nil && got.Credential.Hint != "" {
		t.Fatalf("hint of an OAuth token: %q", got.Credential.Hint)
	}
	if !e.rec.has("connection.mcp_oauth_started") || !e.rec.has("connection.connected") {
		t.Fatalf("audit = %v", e.rec.actions)
	}

	// tools are discovered with the login, and the read-only marks still work
	d, err := e.svc.MCPDiscoverConnection(context.Background(), "org", c.ID, "admin")
	if err != nil || len(d.Tools) != 2 {
		t.Fatalf("discover = %+v, %v", d, err)
	}
	if !strings.HasPrefix(f.lastBearer(), "at-") {
		t.Fatalf("the server saw %q", f.lastBearer())
	}
	saved, err := e.svc.MCPSaveTools(context.Background(), "org", c.ID, "admin", []string{"list_orders"})
	if err != nil {
		t.Fatal(err)
	}
	ro := map[string]bool{}
	for _, tl := range saved.Source.Tools {
		ro[tl.Name] = tl.ReadOnly
	}
	if !ro["list_orders"] || ro["refund"] {
		t.Fatalf("read-only marks = %v", ro)
	}
	if f.count("authorization_code") != 1 || f.count("refresh_token") != 0 {
		t.Fatalf("grants = %v", f.grants)
	}
}

func TestMCPOAuthRefreshesOnExpiryAndRotatesTheRefreshToken(t *testing.T) {
	f := newFakeIdP(t)
	e := newEnv(t, nil)
	c, _ := e.create(t, f, connections.CreateInput{})
	e.login(t, f, c.ID)
	ctx := context.Background()
	if _, err := e.svc.MCPDiscoverConnection(ctx, "org", c.ID, "admin"); err != nil {
		t.Fatal(err)
	}
	first := f.lastBearer()

	e.clk.add(2 * time.Hour) // the access token (1 h) is expired
	if _, err := e.svc.MCPDiscoverConnection(ctx, "org", c.ID, "admin"); err != nil {
		t.Fatalf("after expiry: %v", err)
	}
	if f.count("refresh_token") != 1 || f.lastBearer() == first {
		t.Fatalf("refreshes = %d, bearer %q (was %q)", f.count("refresh_token"), f.lastBearer(), first)
	}
	// the rotated refresh token was kept: a second expiry still works
	e.clk.add(2 * time.Hour)
	if _, err := e.svc.MCPDiscoverConnection(ctx, "org", c.ID, "admin"); err != nil {
		t.Fatalf("second refresh: %v", err)
	}
	if f.count("refresh_token") != 2 {
		t.Fatalf("refreshes = %d", f.count("refresh_token"))
	}
	if e.get(t, c.ID).Status != connections.StatusActive {
		t.Fatal("a healthy refresh changes nothing")
	}
}

func TestMCPOAuthRenewsATokenTheServerRejectedEarly(t *testing.T) {
	f := newFakeIdP(t)
	e := newEnv(t, nil)
	c, _ := e.create(t, f, connections.CreateInput{})
	e.login(t, f, c.ID)
	ctx := context.Background()
	if _, err := e.svc.MCPDiscoverConnection(ctx, "org", c.ID, "admin"); err != nil {
		t.Fatal(err)
	}
	f.expireAccess() // revoked on the server long before its stated expiry
	if _, err := e.svc.MCPDiscoverConnection(ctx, "org", c.ID, "admin"); err != nil {
		t.Fatalf("the 401 must be absorbed by one refresh: %v", err)
	}
	if f.count("refresh_token") != 1 || e.get(t, c.ID).Status != connections.StatusActive {
		t.Fatalf("refreshes = %d, status = %s", f.count("refresh_token"), e.get(t, c.ID).Status)
	}
}

func TestMCPOAuthRefreshFailureNeedsAPersonToLogInAgain(t *testing.T) {
	f := newFakeIdP(t)
	e := newEnv(t, nil)
	c, _ := e.create(t, f, connections.CreateInput{})
	e.login(t, f, c.ID)
	ctx := context.Background()

	f.mu.Lock()
	f.failRefresh = true
	f.mu.Unlock()
	e.clk.add(2 * time.Hour)
	_, err := e.svc.MCPDiscoverConnection(ctx, "org", c.ID, "admin")
	var pe *connections.ProviderError
	if !errors.As(err, &pe) || pe.Code != connections.CodeReauthRequired {
		t.Fatalf("err = %v", err)
	}
	if strings.Contains(err.Error(), "SERVER-TEXT") {
		t.Fatal("server text surfaced")
	}
	got := e.get(t, c.ID)
	if got.Status != connections.StatusNeedsReauth {
		t.Fatalf("status = %s", got.Status)
	}
	if !e.rec.has("connection.mcp_oauth_refresh_failed") || !e.rec.hasEvent("connection.status_changed:needs_reauth") {
		t.Fatalf("audit = %v, events = %v", e.rec.actions, e.rec.events)
	}
	// the transport says it too, for the gateway (which marks the connection itself)
	h := e.svc.Handle(got)
	req, _ := http.NewRequest(http.MethodPost, f.mcpURL(), strings.NewReader("{}"))
	if _, err := h.HTTP.Do(req); !errors.As(err, &pe) || pe.Code != connections.CodeReauthRequired {
		t.Fatalf("transport err = %v", err)
	}

	// the admin logs in again: back to active, and the new login is the one in use
	f.mu.Lock()
	f.failRefresh = false
	f.mu.Unlock()
	e.login(t, f, c.ID)
	if e.get(t, c.ID).Status != connections.StatusActive {
		t.Fatalf("after login = %s", e.get(t, c.ID).Status)
	}
	if _, err := e.svc.MCPDiscoverConnection(ctx, "org", c.ID, "admin"); err != nil {
		t.Fatalf("after login: %v", err)
	}
}

func TestMCPOAuthPKCEMismatchStoresNothing(t *testing.T) {
	f := newFakeIdP(t)
	e := newEnv(t, nil)
	c, _ := e.create(t, f, connections.CreateInput{})
	u, _, err := e.svc.OAuthStart(context.Background(), "org", c.ID, "admin")
	if err != nil {
		t.Fatal(err)
	}
	code, state := f.issue(u, true) // the code is bound to another challenge: the verifier we hold cannot match
	next, err := e.svc.OAuthCallback(context.Background(), code, state, "")
	if err != nil || !strings.Contains(next, "error=") {
		t.Fatalf("callback = %q, %v", next, err)
	}
	got := e.get(t, c.ID)
	if got.Status == connections.StatusActive || got.Credential != nil {
		t.Fatalf("a failed login stored something: %+v", got)
	}
	// and a denied consent is a plain failure, not a connection
	u, _, _ = e.svc.OAuthStart(context.Background(), "org", c.ID, "admin")
	_, state = f.issue(u, false)
	next, _ = e.svc.OAuthCallback(context.Background(), "", state, "access_denied")
	if !strings.Contains(next, "consent_denied") || e.get(t, c.ID).Status == connections.StatusActive {
		t.Fatalf("denied = %q", next)
	}
}

func TestMCPOAuthAsksForAClientWhenTheServerCannotRegisterOne(t *testing.T) {
	f := newFakeIdP(t)
	f.register, f.authMethods, f.secret = false, []string{"client_secret_basic"}, "s3cret-of-the-company-app"
	e := newEnv(t, nil)
	if _, err := e.create(t, f, connections.CreateInput{}); err == nil || !strings.Contains(err.Error(), "oauth_client_required") {
		t.Fatalf("without a client: %v", err)
	}
	sec := vault.SecretFromString(f.secret)
	c, err := e.create(t, f, connections.CreateInput{OAuthClientID: "company-app", OAuthClientSecret: &sec})
	if err != nil {
		t.Fatal(err)
	}
	if c.Source.OAuth.Registered != "manual" || c.Source.OAuth.AuthMethod != "client_secret_basic" {
		t.Fatalf("oauth = %+v", c.Source.OAuth)
	}
	mustNotLeak(t, c, f.secret)
	if len(c.OAuthClientSecretEnc) == 0 || bytes.Contains(c.OAuthClientSecretEnc, []byte(f.secret)) {
		t.Fatal("the client secret must be stored sealed")
	}
	e.login(t, f, c.ID) // the token endpoint rejects a wrong or missing secret
	if e.get(t, c.ID).Status != connections.StatusActive {
		t.Fatal("not connected")
	}
}

func TestMCPOAuthDisconnectRevokesAtTheServer(t *testing.T) {
	f := newFakeIdP(t)
	e := newEnv(t, nil)
	c, _ := e.create(t, f, connections.CreateInput{})
	e.login(t, f, c.ID)
	f.mu.Lock()
	f.failRevoke = true
	f.mu.Unlock()
	got, err := e.svc.Revoke(context.Background(), "org", c.ID, c.Label, "admin")
	if err != nil {
		t.Fatal(err)
	}
	if !got.PendingProviderRevocation {
		t.Fatal("a revocation the server refused must be retried later")
	}
	f.mu.Lock()
	f.failRevoke = false
	f.mu.Unlock()
	e.svc.SweepRevocations(context.Background(), "org")
	got = e.get(t, c.ID)
	f.mu.Lock()
	revoked := len(f.revoked)
	f.mu.Unlock()
	if got.PendingProviderRevocation || revoked == 0 || got.Credential != nil && got.Status != connections.StatusRevoked {
		t.Fatalf("after sweep: %+v revoked=%d", got, revoked)
	}
	if !e.rec.has("connection.revoked") || !e.rec.has("connection.mcp_oauth_disconnected") {
		t.Fatalf("audit = %v", e.rec.actions)
	}
	if _, err := e.svc.MCPDiscoverConnection(context.Background(), "org", c.ID, "admin"); err == nil {
		t.Fatal("a disconnected connection must not be usable")
	}
}

func TestMCPOAuthRefusesUnsafeDiscoveredAddresses(t *testing.T) {
	cases := map[string]func(f *fakeIdP){
		"authorization endpoint over plain http to the metadata address": func(f *fakeIdP) { f.authzURL = "http://169.254.169.254/authorize" },
		"token endpoint on a private literal":                            func(f *fakeIdP) { f.tokenURL = "https://10.0.0.5/token" },
		"resource of another server":                                     func(f *fakeIdP) { f.prmResource = "https://other.example.test/mcp" },
	}
	for name, mod := range cases {
		t.Run(name, func(t *testing.T) {
			f := newFakeIdP(t)
			mod(f)
			e := newEnv(t, nil)
			_, err := e.create(t, f, connections.CreateInput{})
			var pe *connections.ProviderError
			if !errors.As(err, &pe) || (pe.Code != mcpoauth.CodeInsecureURL && pe.Code != mcpoauth.CodeResourceMatches) {
				t.Fatalf("err = %v", err)
			}
		})
	}
}

func TestMCPOAuthDiscoveryGoesThroughTheNetworkGuard(t *testing.T) {
	f := newFakeIdP(t) // listens on 127.0.0.1: private for the guard
	e := newEnv(t, customapi.Transport(false))
	_, err := e.svc.MCPOAuthDetect(context.Background(), "org", "admin", f.mcpURL())
	var pe *connections.ProviderError
	if !errors.As(err, &pe) || pe.Code != "address_not_allowed" {
		t.Fatalf("err = %v", err)
	}
	if _, err := e.create(t, f, connections.CreateInput{}); !errors.As(err, &pe) || pe.Code != "address_not_allowed" {
		t.Fatalf("create err = %v", err)
	}
}

func TestMCPOAuthSourceRules(t *testing.T) {
	f := newFakeIdP(t)
	e := newEnv(t, nil)
	// a login connection is not a key connection, and the other way round
	if _, err := e.create(t, f, connections.CreateInput{Provider: connections.MCPProvider, Kind: "api_key", Label: "ERP", Capabilities: []string{"mcp.read"}, Actor: "admin"}); !errors.Is(err, connections.ErrInvalid) {
		t.Fatalf("kind api_key + oauth source: %v", err)
	}
	// an https address is required (localhost is the development exception)
	bad := oauthSource("http://mcp.example.test/mcp")
	if _, err := e.create(t, f, connections.CreateInput{Source: bad}); !errors.Is(err, connections.ErrInvalid) {
		t.Fatalf("plain http: %v", err)
	}
	// scopes must be legal tokens
	if _, err := e.create(t, f, connections.CreateInput{Source: oauthSource(f.mcpURL(), "bad scope\"x")}); !errors.Is(err, connections.ErrInvalid) {
		t.Fatalf("bad scope: %v", err)
	}
	// the browser cannot write the discovered part: whatever it sends is replaced by what the server discovers
	src := oauthSource(f.mcpURL(), "orders.read")
	src.OAuth.TokenEndpoint = "https://evil.example.test/token"
	c, err := e.create(t, f, connections.CreateInput{Source: src})
	if err != nil || c.Source.OAuth.TokenEndpoint != f.base()+"/token" {
		t.Fatalf("token endpoint = %+v, %v", c.Source, err)
	}
	// an existing login cannot be pointed somewhere else by editing it
	moved := *c.Source
	moved.BaseURL = f.base() + "/other"
	if _, err := e.svc.Patch(context.Background(), "org", c.ID, connections.PatchInput{Source: &moved, Actor: "admin"}); !errors.Is(err, connections.ErrInvalid) {
		t.Fatalf("patch of the address: %v", err)
	}
	// a pasted key cannot be added to a login connection
	sec := vault.SecretFromString("0123456789abcdef")
	if _, err := e.svc.RotateCredential(context.Background(), "org", c.ID, sec, "admin", false); err == nil {
		t.Fatal("a key was accepted on an OAuth connection")
	}
}
