package connections_test

import (
	"bytes"
	"context"
	"encoding/base64"
	"net/url"
	"strings"
	"sync"
	"testing"
	"time"

	"aiworkforce/backend/internal/connections"
	"aiworkforce/backend/internal/connections/customapi"
	"aiworkforce/backend/internal/connections/mcp"
	"aiworkforce/backend/internal/vault"
)

type personalEnv struct {
	*env
	store   *connections.MemStore
	mu      sync.Mutex
	members map[string]bool
}

func newPersonalEnv(t *testing.T) *personalEnv {
	t.Helper()
	kw, _ := vault.NewEnvKeyWrapper(base64.StdEncoding.EncodeToString(bytes.Repeat([]byte{5}, 32)))
	pe := &personalEnv{store: connections.NewMemStore(), members: map[string]bool{"ana": true, "beto": true}}
	e := &env{clk: &clock{t: time.Date(2026, 12, 7, 9, 0, 0, 0, time.UTC)}, rec: &rec{}, v: vault.New(vault.NewMemRepo(), kw)}
	p, err := mcp.New()
	if err != nil {
		t.Fatal(err)
	}
	s, err := connections.NewService(connections.Config{Store: pe.store, Vault: e.v, Providers: map[string]connections.Provider{connections.MCPProvider: p},
		RedirectURL: redirect, Audit: e.rec.audit, Emit: e.rec.emit, Now: e.clk.now,
		IsMember: func(_ context.Context, _, u string) bool { pe.mu.Lock(); defer pe.mu.Unlock(); return pe.members[u] }})
	if err != nil {
		t.Fatal(err)
	}
	e.svc, pe.env = s, e
	return pe
}

func (pe *personalEnv) leave(u string) { pe.mu.Lock(); pe.members[u] = false; pe.mu.Unlock() }

// connect is a person's own login, from «Mis conexiones».
func (pe *personalEnv) connect(t *testing.T, f *fakeIdP, id, user string) string {
	t.Helper()
	u, err := pe.svc.PersonalStart(context.Background(), "org", id, user)
	if err != nil {
		t.Fatalf("start %s: %v", user, err)
	}
	code, state := f.issue(u, false)
	next, err := pe.svc.OAuthCallback(context.Background(), code, state, "")
	if err != nil {
		t.Fatalf("callback %s: %v", user, err)
	}
	if !strings.Contains(next, "connected=") {
		t.Fatalf("personal login of %s ended at %q", user, next)
	}
	return state
}

func (pe *personalEnv) setup(t *testing.T, f *fakeIdP, mode string) connections.Connection {
	t.Helper()
	c, err := pe.create(t, f, connections.CreateInput{})
	if err != nil {
		t.Fatal(err)
	}
	pe.login(t, f, c.ID) // the company's own login
	if _, err := pe.svc.SetCredMode(context.Background(), "org", c.ID, "admin", mode); err != nil {
		t.Fatal(err)
	}
	return c
}

func (pe *personalEnv) call(t *testing.T, id, user string) error {
	t.Helper()
	_, err := pe.svc.MCPDiscoverConnection(context.Background(), "org", id, user)
	return err
}

func TestMCPPersonalUsesTheCallersOwnToken(t *testing.T) {
	f := newFakeIdP(t)
	pe := newPersonalEnv(t)
	c := pe.setup(t, f, connections.CredPerson)
	if err := pe.call(t, c.ID, "ana"); err != nil {
		t.Fatal(err)
	}
	company := f.lastBearer()
	pe.connect(t, f, c.ID, "ana")
	pe.connect(t, f, c.ID, "beto")
	if err := pe.call(t, c.ID, "ana"); err != nil {
		t.Fatal(err)
	}
	ana := f.lastBearer()
	if err := pe.call(t, c.ID, "beto"); err != nil {
		t.Fatal(err)
	}
	beto := f.lastBearer()
	if ana == company || beto == company || ana == beto {
		t.Fatalf("company=%s ana=%s beto=%s: each person is served with their own login", company, ana, beto)
	}
	if err := pe.call(t, c.ID, "carla"); err != nil || f.lastBearer() != company { // never connected: the company's login
		t.Fatalf("carla: %v bearer=%s want company %s", err, f.lastBearer(), company)
	}
	// the list a person sees
	offers, _ := pe.svc.PersonalList(context.Background(), "org", "ana", nil)
	if len(offers) != 1 || !offers[0].Connected || offers[0].Required {
		t.Fatalf("ana's offers = %+v", offers)
	}
	offers, _ = pe.svc.PersonalList(context.Background(), "org", "carla", nil)
	if len(offers) != 1 || offers[0].Connected {
		t.Fatalf("carla's offers = %+v", offers)
	}
	if !pe.rec.has("connection.user_connected") {
		t.Fatalf("audit = %v", pe.rec.actions)
	}
}

func TestMCPPersonalRequiredNeverFallsBackToTheCompany(t *testing.T) {
	f := newFakeIdP(t)
	pe := newPersonalEnv(t)
	c := pe.setup(t, f, connections.CredPersonRequired)
	if err := pe.call(t, c.ID, "beto"); err == nil {
		t.Fatal("without an account of their own the call must be refused")
	}
	if err := pe.call(t, c.ID, ""); err == nil { // a call that works for nobody in particular
		t.Fatal("a call with no person must be refused too")
	}
	if got := pe.get(t, c.ID); got.Status != connections.StatusActive {
		t.Fatalf("one person without a login must not put the connection to needs_reauth: %s", got.Status)
	}
	pe.connect(t, f, c.ID, "beto")
	if err := pe.call(t, c.ID, "beto"); err != nil {
		t.Fatal(err)
	}
	if err := pe.call(t, c.ID, "ana"); err == nil {
		t.Fatal("ana has no account of her own: Beto's must not serve her")
	}
}

func TestMCPPersonalOtherPersonsRowIsNeverUsed(t *testing.T) {
	f := newFakeIdP(t)
	pe := newPersonalEnv(t)
	c := pe.setup(t, f, connections.CredPersonRequired)
	pe.connect(t, f, c.ID, "ana")
	ctx := context.Background()
	row, err := pe.store.GetUserToken(ctx, "org", c.ID, "ana")
	if err != nil {
		t.Fatal(err)
	}
	row.UserID = "beto" // Ana's sealed token copied under Beto's name
	_ = pe.store.PutUserToken(ctx, row)
	if err := pe.call(t, c.ID, "beto"); err == nil {
		t.Fatal("a row copied under another name must not be opened")
	}
	if _, err := pe.store.GetUserToken(ctx, "org", c.ID, "beto"); err == nil {
		t.Fatal("the unreadable row stays in the store")
	}
	if err := pe.call(t, c.ID, "ana"); err != nil { // Ana's own is untouched
		t.Fatal(err)
	}
}

func TestMCPPersonalLeaverIsNotServedAndIsRevoked(t *testing.T) {
	f := newFakeIdP(t)
	pe := newPersonalEnv(t)
	c := pe.setup(t, f, connections.CredPersonRequired)
	pe.connect(t, f, c.ID, "ana")
	pe.connect(t, f, c.ID, "beto")
	pe.leave("ana") // the directory flow has not (yet) run: the check at use is what protects
	if err := pe.call(t, c.ID, "ana"); err == nil {
		t.Fatal("a person who left is never served with their token")
	}
	if n, _ := pe.store.CountConnectionTokens(context.Background(), "org", c.ID); n != 1 {
		t.Fatalf("ana's token should be gone and beto's kept: %d rows", n)
	}
	// the leaver flow
	n, err := pe.svc.RevokeUser(context.Background(), "org", "beto")
	if err != nil || n != 1 {
		t.Fatalf("revoke = %d, %v", n, err)
	}
	f.mu.Lock()
	revoked := len(f.revoked)
	f.mu.Unlock()
	if revoked == 0 || !pe.rec.has("connection.user_tokens_revoked") {
		t.Fatalf("revoked at the server: %d, audit %v", revoked, pe.rec.actions)
	}
	if _, err := pe.svc.PersonalStart(context.Background(), "org", c.ID, "ana"); err == nil {
		t.Fatal("a person who left cannot start a login")
	}
}

func TestMCPPersonalStateIsSingleUseAndBoundToThePerson(t *testing.T) {
	f := newFakeIdP(t)
	pe := newPersonalEnv(t)
	c := pe.setup(t, f, connections.CredPerson)
	ctx := context.Background()
	u, err := pe.svc.PersonalStart(ctx, "org", c.ID, "ana")
	if err != nil {
		t.Fatal(err)
	}
	code, state := f.issue(u, false)
	if _, err := pe.svc.OAuthCallback(ctx, code, state, ""); err != nil {
		t.Fatal(err)
	}
	if _, err := pe.svc.OAuthCallback(ctx, code, state, ""); err == nil {
		t.Fatal("a state is single use")
	}
	// the login ended up as ana's, not the company's or anybody else's
	if _, err := pe.store.GetUserToken(ctx, "org", c.ID, "ana"); err != nil {
		t.Fatal(err)
	}
	if _, err := pe.store.GetUserToken(ctx, "org", c.ID, "beto"); err == nil {
		t.Fatal("beto must have nothing")
	}
	// a company-mode connection takes no personal logins
	if _, err := pe.svc.SetCredMode(ctx, "org", c.ID, "admin", connections.CredCompany); err != nil {
		t.Fatal(err)
	}
	if _, err := pe.svc.PersonalStart(ctx, "org", c.ID, "beto"); err == nil {
		t.Fatal("a connection on the company's login takes no personal accounts")
	}
	_ = url.QueryEscape
}

func TestMCPPersonalDisconnectAndRevokeClosePersonalLogins(t *testing.T) {
	f := newFakeIdP(t)
	pe := newPersonalEnv(t)
	c := pe.setup(t, f, connections.CredPerson)
	pe.connect(t, f, c.ID, "ana")
	pe.connect(t, f, c.ID, "beto")
	ctx := context.Background()
	if err := pe.svc.PersonalDisconnect(ctx, "org", c.ID, "ana"); err != nil {
		t.Fatal(err)
	}
	f.mu.Lock()
	n := len(f.revoked)
	f.mu.Unlock()
	if n != 1 {
		t.Fatalf("disconnect should close ana's login at the server: %d", n)
	}
	if _, err := pe.svc.Revoke(ctx, "org", c.ID, c.Label, "admin"); err != nil {
		t.Fatal(err)
	}
	if k, _ := pe.store.CountConnectionTokens(ctx, "org", c.ID); k != 0 {
		t.Fatalf("revoking the connection must end every personal login: %d left", k)
	}
}

func TestCustomAPIPersonalOAuth(t *testing.T) {
	f := newFakeIdP(t)
	pe := newPersonalEnv(t)
	ca, err := customapi.New()
	if err != nil {
		t.Fatal(err)
	}
	pe.svc.Providers[connections.SourceProvider] = ca
	ctx := context.Background()
	src := &connections.Source{BaseURL: f.base(), Auth: connections.SourceAuth{Style: connections.AuthOAuth},
		OAuth: &connections.MCPOAuth{AuthorizationEndpoint: f.base() + "/authorize", TokenEndpoint: f.base() + "/token", Resource: f.mcpURL(), CredMode: connections.CredPersonRequired}}
	c, err := pe.svc.Create(ctx, "org", connections.CreateInput{Provider: connections.SourceProvider, Kind: "oauth2", Label: "Billing API", Mode: connections.ModeLive,
		Capabilities: []string{"api.read"}, Actor: "admin", Source: src, OAuthClientID: "app-1"})
	if err != nil {
		t.Fatalf("create: %v", err)
	}
	if connections.CredModeOf(c) != connections.CredPersonRequired {
		t.Fatalf("mode = %s", connections.CredModeOf(c))
	}
	pe.connect(t, f, c.ID, "ana")
	offers, _ := pe.svc.PersonalList(ctx, "org", "ana", nil)
	if len(offers) != 1 || !offers[0].Connected || offers[0].Provider != connections.SourceProvider {
		t.Fatalf("offers = %+v", offers)
	}
	if _, err := pe.store.GetUserToken(ctx, "org", c.ID, "beto"); err == nil {
		t.Fatal("beto has nothing")
	}
}
