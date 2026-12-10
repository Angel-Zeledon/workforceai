package api_test

import (
	"context"
	"encoding/json"
	"strings"
	"sync"
	"testing"
	"time"

	"aiworkforce/backend/internal/agentid"
	"aiworkforce/backend/internal/api"
	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/governance"
	"aiworkforce/backend/internal/sessiontrace"
	"aiworkforce/backend/internal/slo"
)

// ---- fakes ----

// testIDDir reads the agents of the harness the way cmd/server does (the store and the offices model).
type testIDDir struct {
	d      *api.Deps
	mu     sync.Mutex
	paused map[string]bool
}

func (t *testIDDir) pause(id string, on bool) {
	t.mu.Lock()
	t.paused[id] = on
	t.mu.Unlock()
}

func (t *testIDDir) Facts(ctx context.Context, org, kind, id string) (agentid.Facts, error) {
	if kind != agentid.KindInternal {
		return agentid.Facts{}, agentid.ErrNotFound
	}
	a, err := t.d.Store.GetAgent(ctx, org, id)
	if err != nil {
		return agentid.Facts{}, agentid.ErrNotFound
	}
	f := agentid.Facts{ID: id, Kind: kind, Name: a.Name, Purpose: a.Description, Permissions: a.Permissions, Version: 2}
	if m, err := t.d.Offices.Model(ctx, org); err == nil {
		f.OfficeID = m.Agent(id).OfficeID
		if o, ok := m.Office(f.OfficeID); ok {
			f.OfficeName = o.Name
		}
	}
	t.mu.Lock()
	if t.paused[id] {
		f.Inactive = "paused"
	}
	t.mu.Unlock()
	return f, nil
}

type orgSource struct{ samples map[string][]slo.Sample }

func (o orgSource) Samples(_ context.Context, org string, since time.Time) ([]slo.Sample, []slo.Wait, error) {
	var out []slo.Sample
	for _, s := range o.samples[org] {
		if !s.At.Before(since) {
			out = append(out, s)
		}
	}
	return out, nil, nil
}

type worldDir struct{ w *obsWorld }

func (d worldDir) Departments(_ context.Context, org string) (map[string]slo.Dept, error) {
	if org == d.w.org {
		return map[string]slo.Dept{d.w.ventas: {Name: "Ventas"}, d.w.soporte: {Name: "Soporte"}}, nil
	}
	return map[string]slo.Dept{"dep-org2": {Name: "Secreto Dos"}}, nil
}

func (d worldDir) Agents(_ context.Context, org string) (map[string]slo.AgentRef, error) {
	if org == d.w.org {
		return map[string]slo.AgentRef{"sales": {Name: "Ventas Bot", OfficeID: d.w.ventas}, "legal": {Name: "Legal Bot", OfficeID: d.w.soporte}}, nil
	}
	return map[string]slo.AgentRef{"zed": {Name: "Agente Dos", OfficeID: "dep-org2"}}, nil
}

func runs(agent, office string, ok, fail int) []slo.Sample {
	var out []slo.Sample
	now := time.Now().UTC()
	for i := 0; i < ok+fail; i++ {
		out = append(out, slo.Sample{AgentID: agent, OfficeID: office, At: now.Add(-time.Duration(i) * time.Minute), OK: i >= fail, LatencyMS: 1500, CostUSD: 0.02, ErrorKind: slo.ErrTimeout})
	}
	return out
}

// obsWorld: the offices world (Ventas led by ana, Soporte led by marta, luis in none) plus a platform administrator (ti),
// a compliance one (comp), and a second organization.
type obsWorld struct {
	e                                 *env
	owner, ana, marta, luis, ti, comp string
	ventas, soporte, org              string
	ownerSess                         *auth.Session
	tokens                            *governance.TokenService
	dir                               *testIDDir
	ids                               *agentid.Service
	src                               orgSource
	org2                              *auth.Session
	askers                            sync.Map // request id -> user id (the harness keeps no run records)
}

func newObsWorld(t *testing.T) *obsWorld {
	t.Helper()
	w := &obsWorld{tokens: &governance.TokenService{Store: &memTokenStore{rows: map[string]governance.APIToken{}, org: map[string]string{}}},
		src: orgSource{samples: map[string][]slo.Sample{}}}
	var ownerP auth.Principal
	w.e, w.owner, w.ana, w.marta, w.luis, w.ventas, w.soporte, w.org = officesWorldSealed(t, func(d *api.Deps) {
		withOfficesCfg(d, func() auth.Principal { return ownerP }, true)
		d.Governance = &api.GovernanceDeps{Tokens: w.tokens}
		w.dir = &testIDDir{d: d, paused: map[string]bool{}}
		w.ids = agentid.New(agentid.Config{Store: agentid.NewMemStore(), Directory: w.dir})
		d.AgentID = w.ids
		d.Sessions = &sessiontrace.Builder{Store: d.Store}
		d.RequestedBy = func(_ context.Context, _, id string) string {
			v, _ := w.askers.Load(id)
			u, _ := v.(string)
			return u
		}
		d.SLO = slo.New(slo.Config{Store: slo.NewMemStore(), Source: w.src, Directory: worldDir{w}})
	})
	e := w.e
	uid := e.userID(w.owner)
	ownerP = auth.Principal{UserID: uid, OrgID: w.org, Role: auth.RoleOwner}
	w.ownerSess = &auth.Session{OrgID: w.org}
	w.ownerSess.User.ID = uid
	w.ownerSess.AccessToken = w.owner
	w.ti = e.member(w.ownerSess, "ti-ob@example.com", auth.RoleAdmin)
	setFunctions(e, w.owner, w.ti, "platform")
	w.comp = e.member(w.ownerSess, "comp-ob@example.com", auth.RoleAdmin)
	setFunctions(e, w.owner, w.comp, "compliance")
	e.json("PUT", api1+"/agents/sales/job", w.owner, map[string]any{"department_id": w.ventas}, 200)
	e.json("PUT", api1+"/agents/legal/job", w.owner, map[string]any{"department_id": w.soporte}, 200)
	e.json("PUT", api1+"/offices/"+w.ventas+"/members/"+e.userID(w.luis), w.owner, map[string]any{"role": "member"}, 200)
	w.org2 = e.register("owner2-ob@example.com", "OwnerDos")
	return w
}

func setFunctions(e *env, owner, token string, fns ...string) {
	e.json("PUT", api1+"/members/"+e.userID(token)+"/functions", owner, map[string]any{"functions": fns}, 200)
}

func (w *obsWorld) apiToken(t *testing.T, org, user string, scopes ...string) string {
	t.Helper()
	_, plain, err := w.tokens.Create(context.Background(), org, user, "test", scopes, 0)
	if err != nil {
		t.Fatal(err)
	}
	return plain
}

func (w *obsWorld) pub(method, path, token string, body any) (int, string) {
	w.e.t.Helper()
	resp, raw := w.e.do(method, "/api/public/v1"+path, token, body, nil)
	return resp.StatusCode, string(raw)
}

func jsonOf(t *testing.T, raw string) map[string]any {
	t.Helper()
	var m map[string]any
	if err := json.Unmarshal([]byte(raw), &m); err != nil {
		t.Fatalf("not json: %s", raw)
	}
	return m
}

// ask makes a person ask for work and waits until it ends.
func (w *obsWorld) ask(t *testing.T, token, text, office string) string {
	t.Helper()
	body := map[string]any{"text": text}
	if office != "" {
		body["office_id"] = office
	}
	r := w.e.json("POST", api1+"/requests", token, body, 202)
	id, _ := r["request_id"].(string)
	if id == "" {
		t.Fatalf("request = %v", r)
	}
	w.askers.Store(id, w.e.userID(token))
	w.e.eventually("the request ends", func() bool {
		resp, raw := w.e.do("GET", api1+"/requests/"+id, token, nil, nil)
		var m map[string]any
		_ = json.Unmarshal(raw, &m)
		s, _ := m["status"].(string)
		return resp.StatusCode == 200 && (s == "done" || s == "failed" || s == "awaiting_approval")
	})
	time.Sleep(200 * time.Millisecond)
	return id
}

// ---- identity ----

func TestAgentIdentityCardRevokeAndRotate(t *testing.T) {
	w := newObsWorld(t)
	e := w.e
	card := e.json("GET", api1+"/agents/sales/identity", w.owner, nil, 200)
	c := card["card"].(map[string]any)
	if c["subject"] != "agent:sales" || c["office_id"] != w.ventas || c["state"] != "active" || card["can_revoke"] != true || c["jwks_path"] != "/.well-known/agent-jwks/"+w.org {
		t.Fatalf("card = %v", card)
	}
	// who sees the card, who may revoke
	if got := e.json("GET", api1+"/agents/sales/identity", w.luis, nil, 200); got["can_revoke"] != false || len(got["recent"].([]any)) != 0 {
		t.Fatalf("an employee only sees the card: %v", got)
	}
	e.json("POST", api1+"/agents/sales/identity/revoke", w.luis, map[string]any{"reason": "x"}, 403)
	e.json("POST", api1+"/agents/sales/identity/revoke", w.marta, map[string]any{"reason": "x"}, 403) // leads another department
	e.json("POST", api1+"/agents/nope/identity/revoke", w.owner, map[string]any{}, 404)
	if got := e.json("POST", api1+"/agents/sales/identity/revoke", w.ana, map[string]any{"reason": "llave filtrada"}, 200); got["card"].(map[string]any)["epoch"].(float64) != 1 {
		t.Fatalf("the leader revokes: %v", got)
	}
	e.json("POST", api1+"/agents/sales/identity/revoke", w.ti, map[string]any{}, 200) // TI may too
	// rotation: TI (and the owner) only
	for _, tok := range []string{w.ana, w.luis, w.comp} {
		e.json("POST", api1+"/agent-identity/keys/rotate", tok, map[string]any{}, 403)
	}
	k := e.json("POST", api1+"/agent-identity/keys/rotate", w.ti, map[string]any{}, 200)
	if k["status"] != "active" || k["kid"] == "" {
		t.Fatalf("rotate = %v", k)
	}
}

func TestPublicJWKSAndIntrospection(t *testing.T) {
	w := newObsWorld(t)
	e := w.e
	ctx := context.Background()
	cr, err := w.ids.Issue(ctx, w.org, agentid.IssueRequest{Kind: agentid.KindInternal, Agent: "sales", Audience: "conn-erp", OnBehalfOf: "u-9"})
	if err != nil {
		t.Fatal(err)
	}
	// the public keys: no token, only public material, only this organization's
	resp, raw := e.do("GET", "/.well-known/agent-jwks/"+w.org, "", nil, nil)
	set := jsonOf(t, string(raw))
	keys, _ := set["keys"].([]any)
	if resp.StatusCode != 200 || len(keys) != 1 || strings.Contains(string(raw), `"d"`) || set["issuer"] != "wfai:"+w.org {
		t.Fatalf("jwks = %d %s", resp.StatusCode, raw)
	}
	if _, raw2 := e.do("GET", "/.well-known/agent-jwks/"+w.org2.OrgID, "", nil, nil); strings.Contains(string(raw2), keys[0].(map[string]any)["x"].(string)) {
		t.Fatal("the keys of one organization appear in the document of another")
	}
	if _, raw3 := e.do("GET", "/.well-known/agent-jwks/no-such-org", "", nil, nil); !strings.Contains(string(raw3), `"keys":[]`) {
		t.Fatalf("an unknown organization has no keys, and asking creates none: %s", raw3)
	}

	tok := w.apiToken(t, w.org, e.userID(w.ti), governance.ScopeAgentsRead)
	body := func(token, aud string, consume bool) map[string]any {
		return map[string]any{"token": token, "audience": aud, "consume": consume}
	}
	post := func(apiTok string, b map[string]any, want int) map[string]any {
		t.Helper()
		code, raw := w.pub("POST", "/agent-identity/introspect", apiTok, b)
		if code != want {
			t.Fatalf("introspect = %d, want %d: %s", code, want, raw)
		}
		return jsonOf(t, raw)
	}
	got := post(tok, body(cr.Token, "conn-erp", false), 200)
	if got["active"] != true || got["sub"] != "agent:sales" || got["on_behalf_of"] != "u-9" || got["department"] != w.ventas || got["org"] != w.org {
		t.Fatalf("introspect = %v", got)
	}
	if got := post(tok, body(cr.Token, "other", false), 200); got["active"] != false || got["reason"] != "audience" {
		t.Fatalf("audience = %v", got)
	}
	if got := post(tok, body(cr.Token, "conn-erp", true), 200); got["active"] != true {
		t.Fatalf("consume = %v", got)
	}
	if got := post(tok, body(cr.Token, "conn-erp", true), 200); got["active"] != false || got["reason"] != "replay" {
		t.Fatalf("replay = %v", got)
	}
	// forged, garbage, empty
	for _, bad := range []string{"", "x.y.z", cr.Token + "A", strings.Replace(cr.Token, ".", "x.", 1)} {
		if got := post(tok, body(bad, "", false), 200); got["active"] != false || got["reason"] != "invalid" {
			t.Fatalf("a forged credential %q = %v", bad, got)
		}
	}
	// a paused agent: its credential stops at once
	cr2, _ := w.ids.Issue(ctx, w.org, agentid.IssueRequest{Kind: agentid.KindInternal, Agent: "sales", Audience: "conn-erp"})
	w.dir.pause("sales", true)
	if got := post(tok, body(cr2.Token, "conn-erp", false), 200); got["active"] != false || got["reason"] != "inactive" {
		t.Fatalf("paused = %v", got)
	}
	if _, err := w.ids.Issue(ctx, w.org, agentid.IssueRequest{Kind: agentid.KindInternal, Agent: "sales", Audience: "x"}); err == nil {
		t.Fatal("a paused agent got a credential")
	}
	w.dir.pause("sales", false)
	// revoked by its leader: even after it works again, what was issued before is dead
	cr3, _ := w.ids.Issue(ctx, w.org, agentid.IssueRequest{Kind: agentid.KindInternal, Agent: "sales", Audience: "conn-erp"})
	e.json("POST", api1+"/agents/sales/identity/revoke", w.ana, map[string]any{}, 200)
	if got := post(tok, body(cr3.Token, "conn-erp", false), 200); got["active"] != false || got["reason"] != "revoked" {
		t.Fatalf("revoked = %v", got)
	}
	// ANOTHER organization's API token learns nothing: not even that the credential is real
	cr4, _ := w.ids.Issue(ctx, w.org, agentid.IssueRequest{Kind: agentid.KindInternal, Agent: "sales", Audience: "conn-erp"})
	tok2 := w.apiToken(t, w.org2.OrgID, w.org2.User.ID, governance.ScopeAgentsRead)
	if got := post(tok2, body(cr4.Token, "conn-erp", false), 200); got["active"] != false || got["reason"] != "invalid" || len(got) != 2 {
		t.Fatalf("org2 verifies a credential of org1: %v", got)
	}
	// the API token: required, with the scope
	post("", body(cr4.Token, "", false), 401)
	post("aiw_garbage-garbage-garbage-garbage", body(cr4.Token, "", false), 401)
	post(w.apiToken(t, w.org, e.userID(w.ti), governance.ScopeRequestsRead), body(cr4.Token, "", false), 403)
}

// ---- session trace ----

func TestSessionTraceAccess(t *testing.T) {
	w := newObsWorld(t)
	e := w.e
	r1 := w.ask(t, w.marta, "Redacta el informe de soporte. CURP BADD110313HCMLNS09 y correo secreto@acme.com", w.soporte) // by the leader of Soporte
	r3 := w.ask(t, w.luis, "Pedido general de luis", "")                                                                   // General
	r4 := w.ask(t, w.luis, "Pedido de ventas de luis", w.ventas)                                                           // from Ventas

	trace := func(id, token string, want int) map[string]any {
		t.Helper()
		return e.json("GET", api1+"/requests/"+id+"/trace", token, nil, want)
	}
	// own: always
	if got := trace(r1, w.marta, 200); got["access"] != "own" {
		t.Fatalf("own = %v", got)
	}
	trace(r3, w.luis, 200)
	// another person, another department, and the platform administrator (who reads no department's content): nothing
	for _, tok := range []string{w.ana, w.luis, w.ti} {
		trace(r1, tok, 404)
	}
	for _, tok := range []string{w.marta, w.ana, w.ti} {
		trace(r3, tok, 404)
	}
	// the leader of the department sees what their department asked, whoever asked it
	if got := trace(r4, w.ana, 200); got["access"] != "leader" {
		t.Fatalf("leader = %v", got)
	}
	trace(r4, w.marta, 404) // the leader of ANOTHER department does not
	// compliance and the direction: every open department
	for _, tok := range []string{w.owner, w.comp} {
		trace(r1, tok, 200)
		trace(r3, tok, 200)
		trace(r4, tok, 200)
	}
	trace("no-such-request", w.owner, 404)

	// the department becomes private: only its members (and who asked)
	e.json("PUT", api1+"/offices/"+w.soporte, w.owner, map[string]any{"visibility": "private"}, 200)
	trace(r1, w.marta, 200)
	for _, tok := range []string{w.owner, w.comp, w.ti, w.ana} {
		trace(r1, tok, 404)
	}
	// the list shows only what each person may open
	list := func(token, scope string) []any {
		t.Helper()
		return e.json("GET", api1+"/session-traces?scope="+scope, token, nil, 200)["sessions"].([]any)
	}
	has := func(rows []any, id string) bool {
		for _, r := range rows {
			if r.(map[string]any)["request_id"] == id {
				return true
			}
		}
		return false
	}
	if mine := list(w.luis, "mine"); !has(mine, r3) || !has(mine, r4) || has(mine, r1) {
		t.Fatalf("mine of luis = %v", mine)
	}
	if br := list(w.ana, "branch"); !has(br, r4) || has(br, r1) || has(br, r3) {
		t.Fatalf("branch of ana = %v", br)
	}
	if all := list(w.comp, "all"); !has(all, r3) || !has(all, r4) || has(all, r1) {
		t.Fatalf("all of compliance (private excluded) = %v", all)
	}
	if got := list(w.ti, "all"); len(got) != 0 {
		t.Fatalf("TI sees %v", got)
	}
	e.json("GET", api1+"/session-traces?scope=everything", w.owner, nil, 400)
}

func TestSessionTraceHidesPersonalDataAndExportIsAudited(t *testing.T) {
	w := newObsWorld(t)
	e := w.e
	id := w.ask(t, w.luis, "Revisa el contrato. CURP BADD110313HCMLNS09, correo secreto@acme.com, IBAN ES9121000418450200051332", "")
	for _, tok := range []string{w.luis, w.owner} {
		_, raw := e.do("GET", api1+"/requests/"+id+"/trace", tok, nil, nil)
		for _, leak := range []string{"BADD110313HCMLNS09", "secreto@acme.com", "ES9121000418450200051332"} {
			if strings.Contains(string(raw), leak) {
				t.Fatalf("the trace leaks %q: %s", leak, raw)
			}
		}
		if !strings.Contains(string(raw), "Revisa el contrato") {
			t.Fatalf("the trace lost the request: %s", raw)
		}
	}
	resp, raw := e.do("GET", api1+"/requests/"+id+"/trace/export?format=csv", w.comp, nil, nil)
	if resp.StatusCode != 200 || !strings.HasPrefix(resp.Header.Get("Content-Type"), "text/csv") || !strings.Contains(resp.Header.Get("Content-Disposition"), "trace-"+id+".csv") ||
		strings.Contains(string(raw), "secreto@acme.com") || !strings.HasPrefix(string(raw), "at,kind,") {
		t.Fatalf("csv = %d %v %s", resp.StatusCode, resp.Header, raw)
	}
	if resp, raw := e.do("GET", api1+"/requests/"+id+"/trace/export", w.luis, nil, nil); resp.StatusCode != 200 || strings.Contains(string(raw), "BADD110313HCMLNS09") {
		t.Fatalf("json export = %d %s", resp.StatusCode, raw)
	}
	e.json("GET", api1+"/requests/"+id+"/trace/export?format=xml", w.luis, nil, 400)
	if c := e.status("GET", api1+"/requests/"+id+"/trace/export", w.ana, nil); c != 404 {
		t.Fatalf("export for someone without access = %d", c)
	}
	// the export, and the reading by somebody else, are in the audit trail (metadata only)
	_, au := e.do("GET", api1+"/audit?limit=500", w.owner, nil, nil)
	if !strings.Contains(string(au), "session_trace.exported") || !strings.Contains(string(au), "session_trace.viewed") {
		t.Fatalf("the audit trail does not say who read the trace: %.400s", au)
	}
	if strings.Contains(string(au), "BADD110313HCMLNS09") {
		t.Fatal("personal data in the audit trail")
	}
}

// ---- SLOs and metrics ----

func TestSLOPanelTargetsAndMetrics(t *testing.T) {
	w := newObsWorld(t)
	e := w.e
	w.src.samples[w.org] = append(runs("sales", w.ventas, 90, 10), runs("legal", w.soporte, 100, 0)...)
	w.src.samples[w.org2.OrgID] = runs("zed", "dep-org2", 5, 20)

	// the panel: TI and the direction of the business; not a leader, not an employee, not compliance alone
	for _, tok := range []string{w.ana, w.luis, w.comp} {
		e.json("GET", api1+"/observability/slo", tok, nil, 403)
	}
	e.json("GET", api1+"/observability/slo", w.ti, nil, 200)
	// objectives: TI sets them
	tg := map[string]any{"scope": "agent", "scope_id": "sales", "success_pct": 99, "p95_ms": 1000, "window_days": 28}
	e.json("PUT", api1+"/observability/slo/targets", w.ana, tg, 403)
	e.json("PUT", api1+"/observability/slo/targets", w.comp, tg, 403)
	e.json("PUT", api1+"/observability/slo/targets", w.ti, map[string]any{"scope": "org", "success_pct": 120}, 400)
	e.json("PUT", api1+"/observability/slo/targets", w.ti, map[string]any{"scope": "agent", "scope_id": "zed", "success_pct": 99}, 404) // an agent of another organization
	e.json("PUT", api1+"/observability/slo/targets", w.ti, tg, 200)
	e.json("PUT", api1+"/observability/slo/targets", w.ti, map[string]any{"scope": "department", "scope_id": w.soporte, "success_pct": 95}, 200)
	if c := e.status("DELETE", api1+"/observability/slo/targets?scope=bad&id=x", w.ti, nil); c != 400 {
		t.Fatalf("delete invalid = %d", c)
	}
	e.json("POST", api1+"/observability/slo/evaluate", w.ana, nil, 403)
	if got := e.json("POST", api1+"/observability/slo/evaluate", w.ti, nil, 200); got["opened"].(float64) != 2 { // the budget and the latency of sales
		t.Fatalf("evaluate = %v", got)
	}
	panel := e.json("GET", api1+"/observability/slo", w.ti, nil, 200)
	rep := panel["report"].(map[string]any)
	var salesRow map[string]any
	for _, a := range rep["agents"].([]any) {
		if a.(map[string]any)["id"] == "sales" {
			salesRow = a.(map[string]any)
		}
	}
	if salesRow == nil || salesRow["status"] != "burned" || salesRow["failed"].(float64) != 10 || len(rep["alerts"].([]any)) != 2 || panel["can_edit"] != true {
		t.Fatalf("panel = %v", panel)
	}
	if strings.Contains(asJSON(panel), "Agente Dos") || strings.Contains(asJSON(panel), "Secreto Dos") {
		t.Fatal("the panel shows the other organization")
	}

	// the metrics: a token with the scope, of this organization
	usage := w.apiToken(t, w.org, e.userID(w.ti), governance.ScopeUsageRead)
	if code, _ := w.pub("GET", "/metrics", "", nil); code != 401 {
		t.Fatalf("metrics without a token = %d", code)
	}
	if code, _ := w.pub("GET", "/metrics", w.apiToken(t, w.org, e.userID(w.ti), governance.ScopeAgentsRead), nil); code != 403 {
		t.Fatalf("metrics without the scope = %d", code)
	}
	code, text := w.pub("GET", "/metrics", usage, nil)
	if code != 200 || !strings.Contains(text, "# TYPE wfai_task_success_ratio gauge") || !strings.Contains(text, `name="Ventas Bot"`) ||
		!strings.Contains(text, `wfai_slo_error_budget_consumed_ratio{scope="agent",id="sales"`) {
		t.Fatalf("metrics = %d %s", code, text)
	}
	for _, leak := range []string{"Agente Dos", "Secreto Dos", "zed"} {
		if strings.Contains(text, leak) {
			t.Fatalf("the metrics of org1 leak %q of org2", leak)
		}
	}
	// the other organization's token gets ITS figures and none of ours
	_, text2 := w.pub("GET", "/metrics", w.apiToken(t, w.org2.OrgID, w.org2.User.ID, governance.ScopeUsageRead), nil)
	if strings.Contains(text2, "Ventas Bot") || strings.Contains(text2, "Legal Bot") || strings.Contains(text2, w.ventas) {
		t.Fatalf("org2 reads the figures of org1: %s", text2)
	}
	// a query string cannot choose another organization
	if _, text3 := w.pub("GET", "/metrics?org="+w.org2.OrgID+"&org_id="+w.org2.OrgID, usage, nil); strings.Contains(text3, "Agente Dos") || !strings.Contains(text3, "Ventas Bot") {
		t.Fatalf("the organization of a token cannot be chosen: %s", text3)
	}

	// a private department leaves its agents out of the panel and of the metrics (the totals keep counting them)
	e.json("PUT", api1+"/offices/"+w.soporte, w.owner, map[string]any{"visibility": "private"}, 200)
	_, text4 := w.pub("GET", "/metrics", usage, nil)
	if strings.Contains(text4, "Legal Bot") || strings.Contains(text4, `id="`+w.soporte+`"`) || !strings.Contains(text4, `wfai_tasks{scope="org",id="",name=""} 200`) {
		t.Fatalf("private department in the metrics: %s", text4)
	}
	if p := asJSON(e.json("GET", api1+"/observability/slo", w.ti, nil, 200)); strings.Contains(p, "Legal Bot") {
		t.Fatal("private department in the panel")
	}
}

func asJSON(v any) string {
	b, _ := json.Marshal(v)
	return string(b)
}
