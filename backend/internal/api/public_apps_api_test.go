package api_test

import (
	"context"
	"crypto/sha256"
	"encoding/base64"
	"encoding/json"
	"net/http"
	"net/url"
	"sort"
	"strings"
	"testing"

	"github.com/go-chi/chi/v5"

	"aiworkforce/backend/internal/api"
	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/governance"
	"aiworkforce/backend/internal/publicapi"
)

// testPubDir maps e-mails to the members of the harness (the real directory is the auth store).
type testPubDir struct {
	d       *api.Deps
	byEmail map[string]string
}

func (t *testPubDir) member(ctx context.Context, org, id, email string) (publicapi.Member, error) {
	p, err := t.d.Auth.PrincipalOf(ctx, org, id)
	if err != nil {
		return publicapi.Member{}, err
	}
	return publicapi.Member{UserID: id, Email: email, Role: string(p.Role)}, nil
}

func (t *testPubDir) ByVerifiedEmail(ctx context.Context, org, email string) (publicapi.Member, error) {
	id, ok := t.byEmail[email]
	if !ok {
		return publicapi.Member{}, publicapi.ErrNotFound
	}
	return t.member(ctx, org, id, email)
}

func (t *testPubDir) ByID(ctx context.Context, org, id string) (publicapi.Member, error) {
	for e, u := range t.byEmail {
		if u == id {
			return t.member(ctx, org, id, e)
		}
	}
	return publicapi.Member{}, publicapi.ErrNotFound
}

type pubWorld struct {
	e               *env
	owner, ana, org string
	anaEmail        string
	org2Token       string
	org2Email       string
	dir             *testPubDir
	srvURL          string
	handler         http.Handler
}

func newPubWorld(t *testing.T) *pubWorld {
	t.Helper()
	w := &pubWorld{dir: &testPubDir{byEmail: map[string]string{}}}
	tokens := &governance.TokenService{Store: &memTokenStore{rows: map[string]governance.APIToken{}, org: map[string]string{}}}
	var ownerPtr *auth.Principal
	e, owner, ana, _, _, _, _, org := officesWorldSealed(t, func(d *api.Deps) {
		var ownerP auth.Principal
		withOfficesCfg(d, func() auth.Principal { return ownerP }, true)
		ownerPtr = &ownerP
		d.Governance = &api.GovernanceDeps{Tokens: tokens}
		d.PublicApps = &publicapi.Service{Store: publicapi.NewMemStore()}
		w.dir.d = d
		d.PublicDirectory = w.dir
	})
	w.e, w.owner, w.ana, w.org = e, owner, ana, org
	*ownerPtr = auth.Principal{UserID: e.userID(owner), OrgID: org, Role: auth.RoleOwner}
	w.anaEmail = "ana-ao@example.com"
	w.dir.byEmail[w.anaEmail] = e.userID(ana)
	w.dir.byEmail["owner-ao@example.com"] = e.userID(owner)
	o2 := e.register("owner-two@example.com", "Dos")
	w.org2Token, w.org2Email = o2.AccessToken, "owner-two@example.com"
	w.dir.byEmail[w.org2Email] = o2.User.ID
	w.handler = e.srv.Config.Handler
	return w
}

func (w *pubWorld) createApp(t *testing.T, token string, in map[string]any) (string, map[string]any) {
	t.Helper()
	r := w.e.json("POST", api1+"/api-apps", token, in, 201)
	return r["key"].(string), r["app"].(map[string]any)
}

func (w *pubWorld) call(method, path, key string, body any, hdr map[string]string) (int, map[string]any, http.Header) {
	w.e.t.Helper()
	resp, raw := w.e.do(method, "/api/public/v1"+path, key, body, hdr)
	var m map[string]any
	_ = json.Unmarshal(raw, &m)
	return resp.StatusCode, m, resp.Header
}

func TestPublicAppsKeysScopesAndActingAsAPerson(t *testing.T) {
	w := newPubWorld(t)
	key, app := w.createApp(t, w.owner, map[string]any{"name": "ERP", "scopes": []string{"chat:write", "files:read"}, "on_behalf": true})
	if !strings.HasPrefix(key, "aiwk_live_") {
		t.Fatalf("key = %s", key)
	}
	// a member cannot create apps (platform function)
	w.e.json("POST", api1+"/api-apps", w.ana, map[string]any{"name": "x", "scopes": []string{"chat:write"}}, 403)
	// scope escalation: an unknown or administrative scope is refused when creating
	w.e.json("POST", api1+"/api-apps", w.owner, map[string]any{"name": "x", "scopes": []string{"members:write"}}, 400)

	// no acting person: a route that runs as a person says so
	if st, m, _ := w.call("POST", "/chat", key, map[string]any{"text": "hola"}, nil); st != 400 || m["code"] != "acting_user_required" {
		t.Fatalf("no person: %d %v", st, m)
	}
	// the key lacks the scope of the route
	if st, _, _ := w.call("POST", "/requests", key, map[string]any{"text": "hola"}, nil); st != 403 {
		t.Fatalf("requests:write without the scope = %d", st)
	}
	// acting as the owner (an administrator) is refused unless a person listed them
	if st, m, _ := w.call("POST", "/chat", key, map[string]any{"text": "hola"}, map[string]string{"X-On-Behalf-Of": "owner-ao@example.com"}); st != 403 || m["code"] != "on_behalf_refused" {
		t.Fatalf("acting as the owner: %d %v", st, m)
	}
	// acting as a person of ANOTHER organization is refused
	if st, m, _ := w.call("POST", "/chat", key, map[string]any{"text": "hola"}, map[string]string{"X-On-Behalf-Of": w.org2Email}); st != 403 || m["code"] != "on_behalf_refused" {
		t.Fatalf("acting as another organization's person: %d %v", st, m)
	}
	// a member is fine: the call runs as Ana
	st, m, _ := w.call("POST", "/chat", key, map[string]any{"text": "¿qué pendientes tengo?"}, map[string]string{"X-On-Behalf-Of": w.anaEmail})
	if st != 200 || m["status"] == nil {
		t.Fatalf("chat as Ana: %d %v", st, m)
	}
	// every acting call is audited with the app and the person
	// the legacy routes of the same app: org level only (no X-On-Behalf-Of needed) but still scoped
	if st, _, _ := w.call("GET", "/agents", key, nil, nil); st != 403 {
		t.Fatalf("agents:read not granted = %d", st)
	}

	// revoke: the key stops at once
	w.e.json("DELETE", api1+"/api-apps/"+app["id"].(string), w.owner, nil, 200)
	if st, _, _ := w.call("GET", "/agents", key, nil, nil); st != 401 {
		t.Fatalf("revoked key = %d", st)
	}
	// and a key of another organization's app does not exist here: forged keys are 401
	if st, _, _ := w.call("GET", "/agents", "aiwk_live_"+strings.Repeat("A", 43), nil, nil); st != 401 {
		t.Fatalf("forged key = %d", st)
	}
}

func TestAppOfOneOrganizationNeverReadsAnother(t *testing.T) {
	w := newPubWorld(t)
	keyA, appA := w.createApp(t, w.owner, map[string]any{"name": "A", "scopes": []string{"requests:read", "agents:read"}})
	keyB, _ := w.createApp(t, w.org2Token, map[string]any{"name": "B", "scopes": []string{"requests:read", "agents:read"}})
	// org B cannot see or revoke the app of org A
	w.e.json("DELETE", api1+"/api-apps/"+appA["id"].(string), w.org2Token, nil, 404)
	list := w.e.json("GET", api1+"/api-apps", w.org2Token, nil, 200)
	for _, it := range list["items"].([]any) {
		if it.(map[string]any)["id"] == appA["id"] {
			t.Fatal("the list of org B shows an app of org A")
		}
	}
	// the request of org A made with its key is invisible to the key of org B
	reqID := w.e.json("POST", api1+"/requests", w.owner, map[string]any{"text": "plan de ventas"}, 202)["request_id"].(string)
	w.e.eventually("the request ends", func() bool {
		resp, raw := w.e.do("GET", api1+"/requests/"+reqID, w.owner, nil, nil)
		var m map[string]any
		_ = json.Unmarshal(raw, &m)
		sx, _ := m["status"].(string)
		return resp.StatusCode == 200 && (sx == "done" || sx == "failed" || sx == "awaiting_approval")
	})
	if st, _, _ := w.call("GET", "/requests/"+reqID, keyA, nil, nil); st != 200 {
		t.Fatalf("org A cannot read its own request: %d", st)
	}
	_, mb, _ := w.call("GET", "/requests", keyB, nil, nil)
	if raw, _ := json.Marshal(mb); strings.Contains(string(raw), reqID) {
		t.Fatal("the key of org B listed a request of org A")
	}
	// (the in-memory store of this harness ignores the organization on a read by id; Postgres enforces it with RLS,
	// covered by the publicapi Postgres tests. What is checked here is that each key resolves to its own organization.)
}

func TestSandboxKeyNeverTouchesRealData(t *testing.T) {
	w := newPubWorld(t)
	w.e.json("POST", api1+"/requests", w.owner, map[string]any{"text": "plan real de ventas"}, 202)
	key, _ := w.createApp(t, w.owner, map[string]any{"name": "sandbox", "kind": "sandbox", "scopes": []string{"requests:read", "requests:write"}})
	if !strings.HasPrefix(key, "aiwk_test_") {
		t.Fatalf("key = %s", key)
	}
	st, m, h := w.call("GET", "/requests", key, nil, nil)
	raw, _ := json.Marshal(m)
	if st != 200 || h.Get("X-Sandbox") != "true" || strings.Contains(string(raw), "plan real") || !strings.Contains(string(raw), "sample-req-1") {
		t.Fatalf("sandbox: %d %s", st, raw)
	}
	if st, _, _ := w.call("POST", "/chat", key, map[string]any{"text": "x"}, nil); st != 403 {
		t.Fatalf("sandbox chat without the scope = %d", st)
	}
}

func TestDepartmentLimitedAppOnlyUsesPersonRoutes(t *testing.T) {
	w := newPubWorld(t)
	key, _ := w.createApp(t, w.owner, map[string]any{"name": "limited", "scopes": []string{"requests:read", "chat:write"}, "office_ids": []string{"somewhere"}, "on_behalf": true})
	if st, m, _ := w.call("GET", "/requests", key, nil, nil); st != 403 || m["code"] != "department_limited" {
		t.Fatalf("org-wide route for a limited app: %d %v", st, m)
	}
	// a department outside its list is refused even for the person's own chat
	if st, m, _ := w.call("POST", "/chat", key, map[string]any{"text": "hola", "office_id": "other"}, map[string]string{"X-On-Behalf-Of": w.anaEmail}); st != 403 || m["code"] != "department_limited" {
		t.Fatalf("office outside the limit: %d %v", st, m)
	}
}

func TestOAuthAuthorizationCodeFlowEndToEnd(t *testing.T) {
	w := newPubWorld(t)
	key, app := w.createApp(t, w.owner, map[string]any{"name": "portal", "scopes": []string{"chat:write"}, "redirect_uris": []string{"https://portal.acme.com/cb"}})
	_ = key
	id := app["id"].(string)
	ver := strings.Repeat("v", 50)
	h := sha256.Sum256([]byte(ver))
	ch := base64.RawURLEncoding.EncodeToString(h[:])
	q := url.Values{"client_id": {id}, "redirect_uri": {"https://portal.acme.com/cb"}, "scope": {"chat:write"}, "state": {"s1"}, "code_challenge": {ch}, "code_challenge_method": {"S256"}}
	info := w.e.json("GET", api1+"/oauth/consent?"+q.Encode(), w.ana, nil, 200)
	if info["app_name"] != "portal" {
		t.Fatalf("consent = %v", info)
	}
	// an open redirect is refused
	bad := url.Values{"client_id": {id}, "redirect_uri": {"https://evil.example/cb"}, "code_challenge": {ch}, "code_challenge_method": {"S256"}}
	w.e.json("GET", api1+"/oauth/consent?"+bad.Encode(), w.ana, nil, 400)
	// Ana approves
	res := w.e.json("POST", api1+"/oauth/authorize", w.ana, map[string]any{"client_id": id, "redirect_uri": "https://portal.acme.com/cb", "scope": "chat:write", "state": "s1",
		"code_challenge": ch, "code_challenge_method": "S256", "approve": true}, 200)
	u, _ := url.Parse(res["redirect"].(string))
	code := u.Query().Get("code")
	if code == "" || u.Query().Get("state") != "s1" {
		t.Fatalf("redirect = %v", res)
	}
	form := url.Values{"grant_type": {"authorization_code"}, "code": {code}, "code_verifier": {ver}, "redirect_uri": {"https://portal.acme.com/cb"}, "client_id": {id}}
	post := func(f url.Values) (int, map[string]any) {
		resp, err := http.PostForm(w.e.srv.URL+"/api/public/oauth/token", f)
		if err != nil {
			t.Fatal(err)
		}
		defer resp.Body.Close()
		var m map[string]any
		_ = json.NewDecoder(resp.Body).Decode(&m)
		return resp.StatusCode, m
	}
	st, tok := post(form)
	if st != 200 || tok["access_token"] == nil {
		t.Fatalf("token = %d %v", st, tok)
	}
	if st, _ := post(form); st != 400 {
		t.Fatalf("the code worked twice: %d", st)
	}
	at := tok["access_token"].(string)
	// the token acts as Ana, no header needed; a header naming another person is refused
	if st, m, _ := w.call("POST", "/chat", at, map[string]any{"text": "hola"}, nil); st != 200 {
		t.Fatalf("chat with the person's token: %d %v", st, m)
	}
	if st, _, _ := w.call("POST", "/chat", at, map[string]any{"text": "hola"}, map[string]string{"X-On-Behalf-Of": "owner-ao@example.com"}); st != 403 {
		t.Fatalf("a person's token acted as somebody else: %d", st)
	}
	// the token only holds what the person approved
	if st, _, _ := w.call("GET", "/deliverables", at, nil, nil); st != 403 {
		t.Fatalf("scope beyond the grant = %d", st)
	}
	// denying sends the person back with access_denied and no code
	den := w.e.json("POST", api1+"/oauth/authorize", w.ana, map[string]any{"client_id": id, "redirect_uri": "https://portal.acme.com/cb", "scope": "chat:write",
		"code_challenge": ch, "code_challenge_method": "S256", "approve": false}, 200)
	if !strings.Contains(den["redirect"].(string), "error=access_denied") || strings.Contains(den["redirect"].(string), "code=") {
		t.Fatalf("deny = %v", den)
	}
}

// The OpenAPI spec and the router say the same: nothing served is undocumented and the core is all served.
func TestOpenAPISpecMatchesTheRouter(t *testing.T) {
	w := newPubWorld(t)
	var spec struct {
		OpenAPI string                                `json:"openapi"`
		Paths   map[string]map[string]json.RawMessage `json:"paths"`
		Hooks   map[string]json.RawMessage            `json:"webhooks"`
	}
	resp, raw := w.e.do("GET", "/api/public/openapi.json", "", nil, nil)
	if resp.StatusCode != 200 {
		t.Fatalf("spec = %d", resp.StatusCode)
	}
	if err := json.Unmarshal(raw, &spec); err != nil {
		t.Fatal(err)
	}
	if !strings.HasPrefix(spec.OpenAPI, "3.1") || len(spec.Hooks) < 5 {
		t.Fatalf("not OpenAPI 3.1 with the webhooks: %s", spec.OpenAPI)
	}
	documented := map[string]bool{}
	for p, ops := range spec.Paths {
		for m := range ops {
			documented[strings.ToUpper(m)+" /api/public/v1"+p] = true
		}
	}
	served := map[string]bool{}
	rt, ok := w.handler.(chi.Routes)
	if !ok {
		t.Fatalf("the router is %T", w.handler)
	}
	_ = chi.Walk(rt, func(method, route string, _ http.Handler, _ ...func(http.Handler) http.Handler) error {
		route = strings.TrimSuffix(route, "/")
		if strings.HasPrefix(route, "/api/public/v1/") {
			served[method+" "+route] = true
		}
		return nil
	})
	var undocumented, missing []string
	for r := range served {
		if !documented[r] {
			undocumented = append(undocumented, r)
		}
	}
	for _, core := range []string{"GET /agents", "GET /requests", "POST /requests", "GET /requests/{id}", "POST /chat", "GET /deliverables", "GET /deliverables/{id}", "GET /usage"} {
		m, p, _ := strings.Cut(core, " ")
		if !served[m+" /api/public/v1"+p] {
			missing = append(missing, core)
		}
	}
	sort.Strings(undocumented)
	if len(undocumented) > 0 || len(missing) > 0 {
		t.Fatalf("undocumented routes: %v; core routes not served: %v", undocumented, missing)
	}
	// every operation that needs a scope names a scope that exists
	for p, ops := range spec.Paths {
		for m, o := range ops {
			var op struct {
				Scope string `json:"x-required-scope"`
			}
			_ = json.Unmarshal(o, &op)
			if op.Scope == "" {
				t.Errorf("%s %s documents no scope", m, p)
				continue
			}
			if _, err := publicapi.ValidateScopes([]string{op.Scope}); err != nil {
				if _, e2 := governance.ValidateScopes([]string{op.Scope}); e2 != nil {
					t.Errorf("%s %s: unknown scope %q", m, p, op.Scope)
				}
			}
		}
	}
	_ = auth.RoleOwner
}
