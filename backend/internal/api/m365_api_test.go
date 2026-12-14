package api_test

import (
	"archive/zip"
	"bytes"
	"context"
	"crypto"
	"crypto/rand"
	"crypto/rsa"
	"crypto/sha256"
	"encoding/base64"
	"encoding/json"
	"fmt"
	"io"
	"log/slog"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"

	"aiworkforce/backend/internal/api"
	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/events"
	"aiworkforce/backend/internal/infrastructure/memory"
	"aiworkforce/backend/internal/m365"
	"aiworkforce/backend/internal/roles"
)

type m365Env struct {
	*govEnv
	key   *rsa.PrivateKey
	store *m365.MemStore
	ms    *httptest.Server
}

type authDir struct{ svc *auth.Service }

func (d authDir) Member(ctx context.Context, org, uid string) (m365.Member, error) {
	p, err := d.svc.PrincipalOf(ctx, org, uid)
	if err != nil {
		return m365.Member{}, m365.ErrNotFound
	}
	return m365.Member{UserID: uid, Role: string(p.Role), Name: "Persona"}, nil
}

// MemberByVerifiedEmail: the test accounts are all verified.
func (d authDir) MemberByVerifiedEmail(ctx context.Context, org, email string) (m365.Member, error) {
	ms, err := d.svc.Directory(ctx, org)
	if err != nil {
		return m365.Member{}, err
	}
	for _, m := range ms {
		if strings.EqualFold(m.Email, email) {
			return d.Member(ctx, org, m.UserID)
		}
	}
	return m365.Member{}, m365.ErrNotFound
}

func newM365Env(t *testing.T) *m365Env {
	t.Helper()
	cfg := application.DefaultConfig()
	mem := memory.New()
	if err := mem.Seed(context.Background(), domain.SeedOrg(cfg.BudgetUSD), roles.SeedAgents()); err != nil {
		t.Fatal(err)
	}
	log := slog.New(slog.NewTextHandler(io.Discard, nil))
	hub := events.NewHub(log)
	rec := &application.Recorder{OrgID: cfg.OrgID, Store: mem, Pub: events.LocalBus{Hub: hub}, Log: log}
	appr := application.NewApprovals(cfg, mem, rec)
	q := &application.Queries{Store: mem, Cfg: cfg}
	svc, err := auth.NewService(auth.Config{Store: auth.NewMemoryStore(), Secret: []byte("0123456789abcdef0123456789abcdef-test"),
		PasswordParams: auth.PasswordParams{Memory: 8, Time: 1, Threads: 1, SaltLen: 16, KeyLen: 32}})
	if err != nil {
		t.Fatal(err)
	}
	k, _ := rsa.GenerateKey(rand.Reader, 2048)
	ms := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		fmt.Fprintf(w, `{"keys":[{"kty":"RSA","use":"sig","kid":"k1","alg":"RS256","n":%q,"e":"AQAB"}]}`, base64.RawURLEncoding.EncodeToString(k.N.Bytes()))
	}))
	t.Cleanup(ms.Close)
	st := m365.NewMemStore()
	m := &m365.Service{Store: st, Directory: authDir{svc}, Log: log,
		Verifier:  &m365.Verifier{Keys: &m365.Keys{}, BotAppID: "bot-app", AddinAudiences: []string{"addin-app"}, EntraKeysURL: ms.URL, BotKeysURL: ms.URL},
		Connector: &m365.Connector{AppID: "bot-app", AppSecret: "s", AnyServiceHost: true}, CardKey: []byte("k"), AppURL: "https://app.example",
		Audit: func(ctx context.Context, org string, a domain.AuditLog) { rec.Audit(application.WithOrg(ctx, org), a) }}
	d := api.Deps{Cfg: cfg, Queries: q, Approvals: appr, Store: mem, Runtime: proposalRuntime{}, Hub: hub, Log: log, Rec: rec,
		AuthEnabled: true, Auth: svc, AuthRoutes: auth.NewHandler(svc, auth.HandlerConfig{}).Routes(),
		M365: m, M365Config: api.M365Config{PublicURL: "https://api.example", AppURL: "https://app.example", BotAppID: "bot-app", AddinClientID: "addin-app"}}
	ts := httptest.NewServer(api.NewRouter(d))
	t.Cleanup(ts.Close)
	return &m365Env{govEnv: &govEnv{env: &env{t: t, srv: ts, svc: svc, store: mem, hub: hub, appr: appr}, mem: mem}, key: k, store: st, ms: ms}
}

func (e *m365Env) entra(tid, oid, email string, mod func(map[string]any)) string {
	c := map[string]any{"iss": "https://login.microsoftonline.com/" + tid + "/v2.0", "aud": "addin-app", "tid": tid, "oid": oid, "preferred_username": email,
		"scp": "access_as_user", "exp": time.Now().Add(time.Hour).Unix()}
	if mod != nil {
		mod(c)
	}
	h, _ := json.Marshal(map[string]any{"alg": "RS256", "kid": "k1"})
	p, _ := json.Marshal(c)
	in := base64.RawURLEncoding.EncodeToString(h) + "." + base64.RawURLEncoding.EncodeToString(p)
	d := sha256.Sum256([]byte(in))
	sig, _ := rsa.SignPKCS1v15(rand.Reader, e.key, crypto.SHA256, d[:])
	return in + "." + base64.RawURLEncoding.EncodeToString(sig)
}

const (
	m365TenantA = "aaaaaaaa-1111-2222-3333-444444444444"
	m365TenantB = "bbbbbbbb-1111-2222-3333-444444444444"
)

func TestM365SettingsAreAPlatformFunctionAndTenantsAreUnique(t *testing.T) {
	e := newM365Env(t)
	ownerA := e.register("owner-a@corp-a.com", "A")
	ownerB := e.register("owner-b@corp-b.com", "B")
	memberA := e.member(ownerA, "member-a@corp-a.com", auth.RoleMember)

	if c := e.status("GET", "/api/v1/m365/settings", memberA, nil); c != 403 {
		t.Fatalf("a member reads the Microsoft 365 settings = %d", c)
	}
	if c := e.status("PUT", "/api/v1/m365/settings", memberA, map[string]any{"tenant_id": m365TenantA}); c != 403 {
		t.Fatalf("a member binds a tenant = %d", c)
	}
	if c := e.status("PUT", "/api/v1/m365/settings", ownerA.AccessToken, map[string]any{"tenant_id": "contoso.onmicrosoft.com"}); c != 400 {
		t.Fatalf("a tenant that is not a GUID = %d", c)
	}
	if c := e.status("PUT", "/api/v1/m365/settings", ownerA.AccessToken, map[string]any{"tenant_id": m365TenantA, "locale": "fr"}); c != 400 {
		t.Fatalf("an unknown language = %d", c)
	}
	_, raw := e.do("PUT", "/api/v1/m365/settings", ownerA.AccessToken, map[string]any{"tenant_id": strings.ToUpper(m365TenantA), "locale": "pt", "offices": []string{}}, nil)
	var v map[string]any
	_ = json.Unmarshal(raw, &v)
	if v["tenant_id"] != m365TenantA || v["bound"] != true || v["locale"] != "pt" || v["high_risk_in_app"] != true ||
		v["messages_url"] != "https://api.example/api/v1/channels/teams/messages" || v["bot_configured"] != true {
		t.Fatalf("view: %s", raw)
	}
	// the claim is PENDING until an administrator proves it: no packages yet
	if c := e.status("GET", "/api/v1/m365/teams-app", ownerA.AccessToken, nil); c != 400 {
		t.Fatalf("a package for an unproven tenant = %d", c)
	}
	if err := e.store.Verify(context.Background(), ownerA.OrgID, m365TenantA, "root@corp-a.com"); err != nil {
		t.Fatal(err)
	}
	// company B cannot take A's directory, and gets a worded refusal
	resp, raw := e.do("PUT", "/api/v1/m365/settings", ownerB.AccessToken, map[string]any{"tenant_id": m365TenantA}, nil)
	if resp.StatusCode != 409 || !strings.Contains(string(raw), "m365_tenant_taken") {
		t.Fatalf("a second company on the same tenant = %d %s", resp.StatusCode, raw)
	}
	if c := e.status("PUT", "/api/v1/m365/settings", ownerB.AccessToken, map[string]any{"tenant_id": m365TenantB}); c != 200 {
		t.Fatalf("B binds its own = %d", c)
	}
	// the packages are made for the organization and only for the platform function
	if c := e.status("GET", "/api/v1/m365/teams-app", memberA, nil); c != 403 {
		t.Fatalf("a member downloads the Teams app = %d", c)
	}
	resp, zb := e.do("GET", "/api/v1/m365/teams-app", ownerA.AccessToken, nil, nil)
	if resp.StatusCode != 200 || resp.Header.Get("Content-Type") != "application/zip" {
		t.Fatalf("teams app %d %s", resp.StatusCode, resp.Header.Get("Content-Type"))
	}
	zr, err := zip.NewReader(bytes.NewReader(zb), int64(len(zb)))
	if err != nil || len(zr.File) != 3 {
		t.Fatalf("teams zip: %v", err)
	}
	_, zb = e.do("GET", "/api/v1/m365/addin-manifests", ownerA.AccessToken, nil, nil)
	zr, err = zip.NewReader(bytes.NewReader(zb), int64(len(zb)))
	if err != nil || len(zr.File) != 4 {
		t.Fatalf("add-in zip: %v", err)
	}
	f, _ := zr.File[0].Open()
	body, _ := io.ReadAll(f)
	if !strings.Contains(string(body), "?org="+ownerA.OrgID) || strings.Contains(string(body), ownerB.OrgID) {
		t.Fatalf("the manifest must carry its own organization only: %s", body)
	}
	// the changes are in the audit log
	seen := map[string]bool{}
	for _, a := range e.mem.Audit() {
		seen[a.Action] = true
	}
	if !seen["m365.settings"] || !seen["m365.download"] || !seen["m365.claim_refused"] {
		t.Fatalf("audit lacks the Microsoft 365 entries: %v", seen)
	}
	// disconnect
	if c := e.status("DELETE", "/api/v1/m365/settings", ownerA.AccessToken, nil); c != 200 {
		t.Fatalf("disconnect = %d", c)
	}
	if c := e.status("GET", "/api/v1/m365/teams-app", ownerA.AccessToken, nil); c != 400 {
		t.Fatalf("a manifest without a tenant = %d", c)
	}
}

func TestAddinAuthentication(t *testing.T) {
	e := newM365Env(t)
	ownerA := e.register("owner-a@corp-a.com", "A")
	ownerB := e.register("owner-b@corp-b.com", "B")
	e.member(ownerA, "ana@corp-a.com", auth.RoleMember)
	for _, p := range []struct {
		tok *auth.Session
		t   string
	}{{ownerA, m365TenantA}, {ownerB, m365TenantB}} {
		if c := e.status("PUT", "/api/v1/m365/settings", p.tok.AccessToken, map[string]any{"tenant_id": p.t}); c != 200 {
			t.Fatal(c)
		}
		if err := e.store.Verify(context.Background(), p.tok.OrgID, p.t, "root"); err != nil {
			t.Fatal(err)
		}
	}
	get := func(path, bearer string) (int, string) {
		resp, raw := e.do("GET", path, bearer, nil, nil)
		return resp.StatusCode, string(raw)
	}
	me := "/api/v1/m365/addin/me"
	// Office SSO of a person of A: an administrator's agents are listed, as the person
	c, body := get(me, e.entra(m365TenantA, "oid-ana", "ana@corp-a.com", nil))
	if c != 200 || !strings.Contains(body, `"method":"sso"`) {
		t.Fatalf("a person of A through SSO = %d %s", c, body)
	}
	// the org hint of the manifest: right one passes, another company's is refused (token reuse across organizations)
	if c, _ := get(me+"?org="+ownerA.OrgID, e.entra(m365TenantA, "oid-ana", "ana@corp-a.com", nil)); c != 200 {
		t.Fatalf("own hint = %d", c)
	}
	if c, body := get(me+"?org="+ownerB.OrgID, e.entra(m365TenantA, "oid-ana", "ana@corp-a.com", nil)); c != 403 || !strings.Contains(body, "m365_other_company") {
		t.Fatalf("A's token on B's add-in = %d %s", c, body)
	}
	// tenant B's token with A's person data lands nowhere in A
	if c, _ := get(me+"?org="+ownerA.OrgID, e.entra(m365TenantB, "oid-ana", "ana@corp-a.com", nil)); c != 403 {
		t.Fatalf("B's token on A's add-in = %d", c)
	}
	// an unbound tenant, an unknown person, bad tokens
	if c, body := get(me, e.entra("cccccccc-1111-2222-3333-444444444444", "o", "x@y.com", nil)); c != 403 || !strings.Contains(body, "m365_not_connected") {
		t.Fatalf("unbound tenant = %d %s", c, body)
	}
	if c, body := get(me, e.entra(m365TenantA, "oid-zed", "zed@corp-a.com", nil)); c != 403 || !strings.Contains(body, "m365_no_account") {
		t.Fatalf("a person without an account = %d %s", c, body)
	}
	if c, _ := get(me, e.entra(m365TenantA, "oid-ana", "ana@corp-a.com", func(m map[string]any) { m["aud"] = "other-app" })); c != 401 {
		t.Fatalf("token for another application = %d", c)
	}
	if c, _ := get(me, e.entra(m365TenantA, "oid-ana", "ana@corp-a.com", func(m map[string]any) { m["exp"] = time.Now().Add(-time.Hour).Unix() })); c != 401 {
		t.Fatalf("expired token = %d", c)
	}
	if c, _ := get(me, ""); c != 401 {
		t.Fatalf("no token = %d", c)
	}
	if c, _ := get(me, "not-a-token"); c != 401 {
		t.Fatalf("garbage = %d", c)
	}
	// the fallback: the app's own session; it also needs the organization to have connected Microsoft 365 and respects the hint
	if c, body := get(me, ownerA.AccessToken); c != 200 || !strings.Contains(body, `"method":"session"`) {
		t.Fatalf("session fallback = %d %s", c, body)
	}
	if c, _ := get(me+"?org="+ownerB.OrgID, ownerA.AccessToken); c != 403 {
		t.Fatalf("session of A on B's add-in = %d", c)
	}
	if c := e.status("PUT", "/api/v1/m365/settings", ownerA.AccessToken, map[string]any{"enabled": false}); c != 200 {
		t.Fatal(c)
	}
	if c, _ := get(me, ownerA.AccessToken); c != 403 {
		t.Fatalf("a disabled organization's session = %d", c)
	}
	if c, _ := get(me, e.entra(m365TenantA, "oid-ana", "ana@corp-a.com", nil)); c != 403 {
		t.Fatalf("a disabled organization's SSO = %d", c)
	}
	// every ask is validated before anything is posted
	body2 := map[string]any{"host": "outlook", "task": "draft", "selection": "", "text": "responde"}
	resp, raw := e.do("POST", "/api/v1/m365/addin/ask", e.entra(m365TenantB, "oid-b", "owner-b@corp-b.com", nil), body2, nil)
	if resp.StatusCode != 400 {
		t.Fatalf("a draft with no thread = %d %s", resp.StatusCode, raw)
	}
	body2["task"] = "send" // there is no such task: the add-ins cannot send
	resp, _ = e.do("POST", "/api/v1/m365/addin/ask", e.entra(m365TenantB, "oid-b", "owner-b@corp-b.com", nil), body2, nil)
	if resp.StatusCode != 400 {
		t.Fatalf("an unknown task = %d", resp.StatusCode)
	}
}

func TestTeamsEndpointRefusesWithoutBotToken(t *testing.T) {
	e := newM365Env(t)
	resp, _ := e.do("POST", "/api/v1/channels/teams/messages", "", map[string]any{"type": "message", "serviceUrl": "https://smba.trafficmanager.net/emea/", "conversation": map[string]any{"id": "a:1"}}, nil)
	if resp.StatusCode != 401 {
		t.Fatalf("an unsigned activity = %d", resp.StatusCode)
	}
	resp, _ = e.do("POST", "/api/v1/channels/teams/messages", "abc.def.ghi", map[string]any{"type": "message", "serviceUrl": "https://smba.trafficmanager.net/emea/", "conversation": map[string]any{"id": "a:1"}}, nil)
	if resp.StatusCode != 401 {
		t.Fatalf("a forged activity = %d", resp.StatusCode)
	}
}
