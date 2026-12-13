package api_test

import (
	"context"
	"encoding/json"
	"strings"
	"sync"
	"testing"

	"aiworkforce/backend/internal/api"
	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/byok"
	"aiworkforce/backend/internal/channels"
	"aiworkforce/backend/internal/dataguard"
	"aiworkforce/backend/internal/holding"
)

// ---- the three pieces share one environment: data guard + BYOK, holding, entry channels ----

type dpUsers struct {
	mu sync.Mutex
	m  map[string]string
}

func (u *dpUsers) UserIDByEmail(_ context.Context, e string) (string, bool, error) {
	u.mu.Lock()
	defer u.mu.Unlock()
	id, ok := u.m[e]
	return id, ok, nil
}

type dpFigures struct{}

func (dpFigures) Company(_ context.Context, org string) (holding.CompanyFigures, error) {
	return holding.CompanyFigures{OrgID: org, Name: org, Agents: 7, MonthSpendUSD: 12.5}, nil
}

type dpEnv struct {
	*env
	kms   *byok.LocalKMS
	users *dpUsers
	mail  *dpMail
}

type dpMail struct {
	mu   sync.Mutex
	sent []string
}

func newDP(t *testing.T) *dpEnv {
	t.Helper()
	d := &dpEnv{kms: byok.NewLocalKMS(), users: &dpUsers{m: map[string]string{}}, mail: &dpMail{}}
	d.env = newEnv(t, opts{auth: true, orgchart: true, deps: func(dep *api.Deps) {
		withOffices(dep)
		dep.DataGuard = &dataguard.Service{Store: dataguard.NewMemStore(), Offices: dep.Offices}
		dep.BYOK = &byok.Manager{Store: byok.NewMemStore(), KMS: map[string]byok.KMS{"local": d.kms}}
		dep.Holding = &holding.Service{Store: holding.NewMemStore(), Users: d.users, Figures: dpFigures{}}
		dep.DataGuard.Floor = func(ctx context.Context, org string) (bool, []string, error) {
			p, err := dep.Holding.FloorFor(ctx, org)
			return p.ZeroRetention, p.DataRegions, err
		}
		dep.Channels = &channels.Service{Store: channels.NewMemStore(), InboundDomain: "in.example.com", SigningKey: []byte(strings.Repeat("s", 32))}
	}})
	return d
}

// ---------------------------------------------------------------- data guard and BYOK

func TestDataGuardAndBYOKOverHTTP(t *testing.T) {
	d := newDP(t)
	owner := d.register("owner-dg@example.com", "DG")
	member := d.member(owner, "member-dg@example.com", auth.RoleMember)
	tok := owner.AccessToken

	// only platform administration / compliance change or read it
	if c := d.status("GET", api1+"/settings/data-guard", member, nil); c != 403 {
		t.Fatalf("member reads data guard = %d", c)
	}
	if c := d.status("PUT", api1+"/settings/data-guard", member, map[string]any{"zero_retention_required": true}); c != 403 {
		t.Fatalf("member changes data guard = %d", c)
	}
	// a region outside the catalogue and an attestation of an unknown provider are refused
	d.json("PUT", api1+"/settings/data-guard", tok, map[string]any{"home_region": "narnia"}, 400)
	d.json("PUT", api1+"/settings/data-guard", tok, map[string]any{"zdr_attested": []string{"skynet"}}, 400)

	got := d.json("PUT", api1+"/settings/data-guard", tok, map[string]any{"zero_retention_required": true, "zdr_attested": []string{"anthropic"},
		"home_region": "mx", "allowed_regions": []string{"mx", "us"}, "provider_regions": map[string]string{"anthropic": "us"}}, 200)
	eff := got["effective"].(map[string]any)
	if eff["zero_retention_required"] != true {
		t.Fatalf("effective = %v", eff)
	}
	if s := got["settings"].(map[string]any); s["zdr_attested_by"] == "" || s["zdr_attested_by"] == nil {
		t.Fatalf("the attestation must record who made it: %v", s)
	}

	// BYOK: enable, revoke (reads fail closed), restore; a member cannot
	ref := d.kms.CreateKey("customer-key-1")
	d.json("POST", api1+"/settings/byok/enable", member, map[string]any{"kind": "local", "key_ref": ref}, 403)
	d.json("POST", api1+"/settings/byok/enable", tok, map[string]any{"kind": "aws-kms", "key_ref": ref}, 400)
	v := d.json("POST", api1+"/settings/byok/enable", tok, map[string]any{"kind": "local", "key_ref": ref}, 200)
	if v["enabled"] != true {
		t.Fatalf("byok = %v", v)
	}
	d.json("POST", api1+"/settings/byok/enable", tok, map[string]any{"kind": "local", "key_ref": ref}, 409) // a second key would orphan the data
	v = d.json("POST", api1+"/settings/byok/revoke", tok, map[string]any{"note": "incident"}, 200)
	if v["enabled"] != false || v["config"].(map[string]any)["status"] != "revoked" {
		t.Fatalf("revoked = %v", v)
	}
	// the wrapped key never leaves the server
	_, raw := d.do("GET", api1+"/settings/byok", tok, nil, nil)
	if strings.Contains(string(raw), "wrapped") {
		t.Fatalf("the wrapped key leaks: %s", raw)
	}
	v = d.json("POST", api1+"/settings/byok/restore", tok, nil, 200)
	if v["enabled"] != true {
		t.Fatalf("restored = %v", v)
	}
}

// ---------------------------------------------------------------- holding

func TestHoldingOverHTTP(t *testing.T) {
	d := newDP(t)
	o1 := d.register("owner-h1@example.com", "H1")
	o2 := d.register("owner-h2@example.com", "H2")
	o3 := d.register("owner-h3@example.com", "H3")
	m1 := d.member(o1, "member-h1@example.com", auth.RoleMember)

	// only an owner makes a holding
	d.json("POST", api1+"/holding", m1, map[string]any{"name": "Grupo"}, 403)
	h := d.json("POST", api1+"/holding", o1.AccessToken, map[string]any{"name": "Grupo Norte"}, 201)
	id := h["id"].(string)

	// join: needs a director's code, the owner of the company, and the code works once
	d.json("POST", api1+"/holding/"+id+"/codes", o2.AccessToken, nil, 403) // not a director
	code := d.json("POST", api1+"/holding/"+id+"/codes", o1.AccessToken, nil, 201)["code"].(string)
	d.json("POST", api1+"/holding/join", d.member(o2, "member-h2@example.com", auth.RoleAdmin), map[string]any{"code": code}, 403) // not the owner
	d.json("POST", api1+"/holding/join", o2.AccessToken, map[string]any{"code": "hld_wrong"}, 404)
	d.json("POST", api1+"/holding/join", o2.AccessToken, map[string]any{"code": code}, 200)
	d.json("POST", api1+"/holding/join", o3.AccessToken, map[string]any{"code": code}, 404) // used
	code2 := d.json("POST", api1+"/holding/"+id+"/codes", o1.AccessToken, nil, 201)["code"].(string)
	d.json("POST", api1+"/holding/join", o2.AccessToken, map[string]any{"code": code2}, 409) // already in a holding
	d.json("POST", api1+"/holding/join", o3.AccessToken, map[string]any{"code": code2}, 200)

	// figures: the direction only
	f := d.json("GET", api1+"/holding/"+id+"/figures", o1.AccessToken, nil, 200)
	if f["totals"].(map[string]any)["companies"].(float64) != 2 {
		t.Fatalf("figures = %v", f)
	}
	d.json("GET", api1+"/holding/"+id+"/figures", o2.AccessToken, nil, 403) // owner of a member company
	d.json("GET", api1+"/holding/"+id+"/figures", m1, nil, 403)
	if c := d.status("GET", api1+"/holding/"+id+"/figures", "", nil); c != 401 {
		t.Fatalf("anonymous figures = %d", c)
	}
	// a company owner cannot set the group's floor; the direction can, and it binds the companies' effective rules
	d.json("PUT", api1+"/holding/"+id+"/policy", o2.AccessToken, map[string]any{"zero_retention_required": true}, 403)
	d.json("PUT", api1+"/holding/"+id+"/policy", o1.AccessToken, map[string]any{"data_regions": []string{"narnia"}}, 400)
	d.json("PUT", api1+"/holding/"+id+"/policy", o1.AccessToken, map[string]any{"zero_retention_required": true, "data_regions": []string{"mx"}}, 200)
	dg := d.json("GET", api1+"/settings/data-guard", o2.AccessToken, nil, 200)
	if e := dg["effective"].(map[string]any); e["zero_retention_required"] != true {
		t.Fatalf("the floor does not reach the company: %v", e)
	}
	dg = d.json("PUT", api1+"/settings/data-guard", o2.AccessToken, map[string]any{"zero_retention_required": false}, 200)
	if e := dg["effective"].(map[string]any); e["zero_retention_required"] != true {
		t.Fatalf("a company relaxed the group's floor: %v", e)
	}

	// BREAK IT: a director never reads a company's data. The organization comes only from the session: no header, query or body
	// can point a director's token at another company.
	// (the in-memory test store ignores the organization, so the proof is which organization reaches the store)
	d.json("GET", api1+"/agents", o2.AccessToken, nil, 200)
	before := d.spy.seen()[o2.OrgID]
	for _, path := range []string{"/agents", "/agents?org=" + o2.OrgID, "/agents?org_id=" + o2.OrgID, "/requests?org=" + o2.OrgID} {
		d.do("GET", api1+path, o1.AccessToken, nil, map[string]string{"X-Org-ID": o2.OrgID, "X-Org": o2.OrgID, "X-Tenant-ID": o2.OrgID})
		d.do("POST", api1+"/requests", o1.AccessToken, map[string]any{"text": "x", "org_id": o2.OrgID, "org": o2.OrgID}, map[string]string{"X-Org-ID": o2.OrgID})
	}
	if after := d.spy.seen()[o2.OrgID]; after != before {
		t.Fatalf("a director's session reached another company's data: %d store calls for it", after-before)
	}
	if d.spy.seen()[o1.OrgID] == 0 {
		t.Fatal("the director's own company was not touched: the check proves nothing")
	}
	// and a director cannot switch into a company they do not belong to
	d.json("POST", api1+"/auth/switch-org", o1.AccessToken, map[string]any{"org_id": o2.OrgID}, 403)
	d.json("POST", api1+"/auth/switch-org", o1.AccessToken, map[string]any{"org_id": "org-that-does-not-exist"}, 403)

	// the person who belongs to two companies of the holding sees both in the switcher, and nothing else
	both := d.member(o2, "both@example.com", auth.RoleMember) // belongs to o2 and to its own company
	_ = both
	sw := d.json("GET", api1+"/holding/switcher", both, nil, 200)
	groups := sw["groups"].([]any)
	if len(groups) != 1 {
		t.Fatalf("switcher = %v", sw)
	}
	cs := groups[0].(map[string]any)["companies"].([]any)
	if len(cs) != 1 || cs[0].(map[string]any)["org_id"] != o2.OrgID { // her own company is outside the holding; o3 is not hers
		t.Fatalf("the switcher lists companies the person does not belong to: %v", cs)
	}

	// leave: the owner of the company only; the floor goes with it
	d.json("POST", api1+"/holding/leave", m1, nil, 403)
	d.json("POST", api1+"/holding/leave", o2.AccessToken, nil, 200)
	dg = d.json("GET", api1+"/settings/data-guard", o2.AccessToken, nil, 200)
	if e := dg["effective"].(map[string]any); e["zero_retention_required"] == true {
		t.Fatalf("the floor stays after leaving: %v", e)
	}
	d.json("GET", api1+"/holding/"+id+"/figures", o2.AccessToken, nil, 403)
}

// ---------------------------------------------------------------- entry channels

func TestAPIChannelOverHTTP(t *testing.T) {
	d := newDP(t)
	owner := d.register("owner-ch@example.com", "CH")
	member := d.member(owner, "member-ch@example.com", auth.RoleMember)
	other := d.register("owner-ch2@example.com", "CH2")

	d.json("POST", api1+"/channels", member, map[string]any{"kind": "api", "name": "ERP"}, 403)
	c := d.json("POST", api1+"/channels", owner.AccessToken, map[string]any{"kind": "api", "name": "ERP", "daily_limit": 3}, 201)
	token := c["secrets"].(map[string]any)["token"].(string)
	chID := c["channel"].(map[string]any)["id"].(string)
	if !strings.HasPrefix(token, "epk_") {
		t.Fatalf("token = %q", token)
	}
	// the list never carries the secret
	_, raw := d.do("GET", api1+"/channels", owner.AccessToken, nil, nil)
	if strings.Contains(string(raw), token) {
		t.Fatalf("the list leaks the token: %s", raw)
	}
	// another company's admin neither sees nor revokes it
	d.json("DELETE", api1+"/channels/"+chID, other.AccessToken, nil, 404)

	ask := func(tok string, body any) (int, map[string]any) {
		resp, raw := d.do("POST", api1+"/channel/ask", tok, body, nil)
		var out map[string]any
		_ = json.Unmarshal(raw, &out)
		return resp.StatusCode, out
	}
	if st, _ := ask("", map[string]any{"text": "hola"}); st != 401 {
		t.Fatalf("no token = %d", st)
	}
	if st, _ := ask("epk_wrong", map[string]any{"text": "hola"}); st != 401 {
		t.Fatalf("wrong token = %d", st)
	}
	// a normal user's session is not a channel credential, and a channel token is not a session
	if st, _ := ask(owner.AccessToken, map[string]any{"text": "hola"}); st != 401 {
		t.Fatalf("a session token worked as a channel token = %d", st)
	}
	if st := d.status("GET", api1+"/agents", token, nil); st != 401 {
		t.Fatalf("a channel token worked as a session = %d", st)
	}
	st, out := ask(token, map[string]any{"text": "Necesito revisar la factura del trimestre"})
	if st != 202 || (out["status"] != "accepted" && out["status"] != "no_agent") {
		t.Fatalf("ask = %d %v", st, out)
	}
	if out["status"] == "accepted" {
		if out["agent"] == "" || out["turn_id"] == "" {
			t.Fatalf("answer = %v", out)
		}
		// another session cannot read this session's turn
		resp, _ := d.do("GET", api1+"/channel/turns/"+out["turn_id"].(string)+"?agent="+out["agent"].(string)+"&session=another", token, nil, nil)
		if resp.StatusCode == 200 && strings.Contains(string(mustRaw(d, "/channel/turns/"+out["turn_id"].(string)+"?agent="+out["agent"].(string)+"&session=another", token)), `"answered"`) {
			t.Fatal("another session read the answer")
		}
	}
	if st, _ := ask(token, map[string]any{"text": "x", "session": "bad session!"}); st != 400 {
		t.Fatalf("bad session id = %d", st)
	}
	// the daily limit
	ask(token, map[string]any{"text": "uno"})
	ask(token, map[string]any{"text": "dos"})
	if st, out := ask(token, map[string]any{"text": "tres"}); st != 429 {
		t.Fatalf("the daily limit did not stop the channel: %d %v", st, out)
	}
	// revoke
	d.json("DELETE", api1+"/channels/"+chID, owner.AccessToken, nil, 200)
	if st, _ := ask(token, map[string]any{"text": "hola"}); st != 401 {
		t.Fatalf("revoked token = %d", st)
	}
}

func mustRaw(d *dpEnv, path, token string) []byte {
	_, raw := d.do("GET", api1+path, token, nil, nil)
	return raw
}

func TestChannelStopsWhenTheSponsorLeaves(t *testing.T) {
	d := newDP(t)
	owner := d.register("owner-sp@example.com", "SP")
	member := d.member(owner, "sponsor@example.com", auth.RoleAdmin)
	sponsor := d.userID(member)
	c := d.json("POST", api1+"/channels", owner.AccessToken, map[string]any{"kind": "api", "name": "ERP", "sponsor_id": sponsor}, 201)
	token := c["secrets"].(map[string]any)["token"].(string)
	if st := d.status("POST", api1+"/channel/ask", token, map[string]any{"text": "Necesito revisar la factura"}); st != 202 {
		t.Fatalf("ask = %d", st)
	}
	if err := d.svc.RemoveMember(context.Background(), auth.Principal{UserID: owner.User.ID, OrgID: owner.OrgID, Role: auth.RoleOwner}, sponsor); err != nil {
		t.Fatal(err)
	}
	if st := d.status("POST", api1+"/channel/ask", token, map[string]any{"text": "Necesito revisar la factura"}); st != 403 {
		t.Fatalf("a channel of a sponsor who left still works = %d", st)
	}
	// a sponsor who is not a person of the company is refused at creation
	d.json("POST", api1+"/channels", owner.AccessToken, map[string]any{"kind": "api", "name": "x", "sponsor_id": "nobody"}, 400)
}

func TestWidgetChannelOverHTTP(t *testing.T) {
	d := newDP(t)
	owner := d.register("owner-wg@example.com", "WG")
	other := d.register("owner-wg2@example.com", "WG2")
	mk := func(o *auth.Session, origins ...string) string {
		c := d.json("POST", api1+"/channels", o.AccessToken, map[string]any{"kind": "widget", "name": "Intranet", "allowed_origins": origins}, 201)
		return c["secrets"].(map[string]any)["token"].(string)
	}
	d.json("POST", api1+"/channels", owner.AccessToken, map[string]any{"kind": "widget", "name": "x", "allowed_origins": []string{"https://*.corp.com"}}, 400)
	d.json("POST", api1+"/channels", owner.AccessToken, map[string]any{"kind": "widget", "name": "x"}, 400)
	key := mk(owner, "https://intranet.corp.com")
	keyOther := mk(other, "https://intranet.other.com")

	open := func(k, origin string) (int, map[string]any, map[string]string) {
		resp, raw := d.do("POST", api1+"/channel/widget/session", "", map[string]any{"key": k}, map[string]string{"Origin": origin})
		var out map[string]any
		_ = json.Unmarshal(raw, &out)
		return resp.StatusCode, out, map[string]string{"acao": resp.Header.Get("Access-Control-Allow-Origin")}
	}
	if st, _, h := open(key, "https://evil.example.com"); st != 403 || h["acao"] != "" {
		t.Fatalf("foreign origin = %d %v", st, h)
	}
	if st, _, _ := open(key, ""); st != 403 {
		t.Fatalf("no origin = %d", st)
	}
	if st, _, _ := open("wgt_nope", "https://intranet.corp.com"); st != 401 {
		t.Fatalf("unknown key = %d", st)
	}
	// the key of company B used from company A's page
	if st, _, _ := open(keyOther, "https://intranet.corp.com"); st != 403 {
		t.Fatalf("key of another company from this page = %d", st)
	}
	st, out, h := open(key, "https://intranet.corp.com")
	if st != 200 || h["acao"] != "https://intranet.corp.com" {
		t.Fatalf("session = %d %v %v", st, out, h)
	}
	sess := out["session"].(string)
	askAs := func(tok, origin string) int {
		return d.status2("POST", api1+"/channel/widget/ask", tok, map[string]any{"text": "Necesito revisar la factura"}, map[string]string{"Origin": origin})
	}
	if c := askAs(sess, "https://intranet.corp.com"); c != 202 {
		t.Fatalf("widget ask = %d", c)
	}
	// the session token reused from another origin, without origin, or as an API token
	if c := askAs(sess, "https://evil.example.com"); c != 403 {
		t.Fatalf("session reused from another origin = %d", c)
	}
	if c := askAs(sess, ""); c == 202 {
		t.Fatal("session accepted without an origin")
	}
	if c := askAs(key, "https://intranet.corp.com"); c == 202 {
		t.Fatal("the public key worked as a session")
	}
	if st := d.status("POST", api1+"/channel/ask", sess, map[string]any{"text": "hola"}); st != 401 {
		t.Fatalf("session as API token = %d", st)
	}
	// the preflight grants only what the real call then checks
	resp, _ := d.do("OPTIONS", api1+"/channel/widget/ask", "", nil, map[string]string{"Origin": "https://intranet.corp.com", "Access-Control-Request-Method": "POST"})
	if resp.StatusCode != 204 {
		t.Fatalf("preflight = %d", resp.StatusCode)
	}
	// the script is public and carries no secret
	resp, raw := d.do("GET", api1+"/channel/widget.js", "", nil, nil)
	if resp.StatusCode != 200 || !strings.Contains(resp.Header.Get("Content-Type"), "javascript") || strings.Contains(string(raw), "wgt_") {
		t.Fatalf("widget.js = %d %s", resp.StatusCode, resp.Header.Get("Content-Type"))
	}
}

func (e *env) status2(method, path, token string, body any, hdr map[string]string) int {
	e.t.Helper()
	resp, _ := e.do(method, path, token, body, hdr)
	return resp.StatusCode
}

func TestEmailChannelOverHTTP(t *testing.T) {
	d := newDP(t)
	owner := d.register("owner-em@example.com", "EM")
	mk := func(senders ...string) (token, addr string) {
		c := d.json("POST", api1+"/channels", owner.AccessToken, map[string]any{"kind": "email", "name": "Ventas", "allowed_senders": senders}, 201)
		sec := c["secrets"].(map[string]any)
		return sec["token"].(string), sec["address"].(string)
	}
	tok, addr := mk()
	tok2, addr2 := mk("@corp.com")
	if addr == addr2 || !strings.HasSuffix(addr, "@in.example.com") {
		t.Fatalf("addresses %q %q", addr, addr2)
	}
	mail := func(token, to, from, spf string) (int, map[string]any) {
		hdrs := []map[string]string{{"Name": "Message-ID", "Value": "<" + to + from + spf + ">"}}
		if spf != "" {
			hdrs = append(hdrs, map[string]string{"Name": "Received-SPF", "Value": spf + " (domain)"})
		}
		resp, raw := d.do("POST", api1+"/channel/email/"+token, "", map[string]any{"From": from, "FromFull": map[string]string{"Email": from}, "To": to,
			"Subject": "Factura", "TextBody": "Necesito revisar la factura del trimestre", "MessageID": "pm-1", "Headers": hdrs}, nil)
		var out map[string]any
		_ = json.Unmarshal(raw, &out)
		return resp.StatusCode, out
	}
	// a wrong webhook token
	if st, _ := mail("eml_nope", addr, "ana@corp.com", "pass"); st != 401 {
		t.Fatalf("wrong token = %d", st)
	}
	// the right token but mail not sent to this channel's secret address (a guessed or another department's address)
	if st, out := mail(tok, "ventas@in.example.com", "ana@corp.com", "pass"); st != 200 || out["status"] != "refused" {
		t.Fatalf("a guessed address was served: %d %v", st, out)
	}
	if st, out := mail(tok, addr2, "ana@corp.com", "pass"); st != 200 || out["status"] != "refused" {
		t.Fatalf("another department's address with this channel's token: %d %v", st, out)
	}
	// forged sender: the provider says SPF failed
	if st, out := mail(tok, addr, "ceo@corp.com", "fail"); st != 200 || out["status"] != "refused" || out["reason"] != "authentication_failed" {
		t.Fatalf("a spoofed mail was served: %d %v", st, out)
	}
	// with a sender list, an unverified mail (no verdict) is refused even from a listed domain, and a verified mail from another domain too
	if st, out := mail(tok2, addr2, "ceo@corp.com", ""); st != 200 || out["status"] != "refused" {
		t.Fatalf("unverified mail from a listed domain was served: %d %v", st, out)
	}
	if st, out := mail(tok2, addr2, "x@evil.com", "pass"); st != 200 || out["status"] != "refused" {
		t.Fatalf("a verified mail from an unlisted sender was served: %d %v", st, out)
	}
	// the good ones
	if st, out := mail(tok, addr, "ana@corp.com", "pass"); st != 202 || (out["status"] != "accepted" && out["status"] != "no_agent") {
		t.Fatalf("good mail = %d %v", st, out)
	}
	if st, out := mail(tok2, addr2, "ana@corp.com", "pass"); st != 202 || out["status"] == "refused" {
		t.Fatalf("good mail with a sender list = %d %v", st, out)
	}
	// the webhook token is not an API token
	if st := d.status("POST", api1+"/channel/ask", tok, map[string]any{"text": "hola"}); st != 401 {
		t.Fatalf("e-mail token as API token = %d", st)
	}
}

// A channel of a department answers only with the agents of that department: a request for another department's agent is not
// sent there, and an unknown office is refused at creation.
func TestChannelStaysInsideItsDepartment(t *testing.T) {
	d := newDP(t)
	owner := d.register("owner-dept@example.com", "DEPT")
	tok := owner.AccessToken
	dep := d.json("POST", api1+"/org/departments", tok, map[string]any{"name": "Legal"}, 201)
	depID := dep["id"].(string)
	d.json("PUT", api1+"/agents/legal/job", tok, map[string]any{"department_id": depID}, 200)
	off := d.json("POST", api1+"/offices", tok, map[string]any{"department_id": depID, "visibility": "open"}, 201)
	officeID := off["id"].(string)

	d.json("POST", api1+"/channels", tok, map[string]any{"kind": "api", "name": "x", "office_id": "no-such-office"}, 404)
	c := d.json("POST", api1+"/channels", tok, map[string]any{"kind": "api", "name": "Legal", "office_id": officeID}, 201)
	token := c["secrets"].(map[string]any)["token"].(string)
	for _, text := range []string{"Necesito revisar la factura del trimestre", "Revisa la cláusula de este contrato", "Prepara la nómina de diciembre"} {
		resp, raw := d.do("POST", api1+"/channel/ask", token, map[string]any{"text": text}, nil)
		var out map[string]any
		_ = json.Unmarshal(raw, &out)
		if resp.StatusCode != 202 {
			t.Fatalf("%q = %d %s", text, resp.StatusCode, raw)
		}
		if out["status"] == "accepted" && out["agent"] != "legal" {
			t.Fatalf("%q was answered by %v, outside the department of the channel", text, out["agent"])
		}
	}
}
