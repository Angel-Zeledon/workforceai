package api_test

import (
	"context"
	"strings"
	"sync"
	"testing"
	"time"

	"aiworkforce/backend/internal/api"
	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/compliance"
	"aiworkforce/backend/internal/exceptional"
)

// recSource answers every search with one conversation row and remembers the filter it was asked with, so a test can
// check what the guard of the search took out of the query.
type recSource struct {
	mu   sync.Mutex
	last compliance.Filter
}

func (s *recSource) Count(_ context.Context, _ string, f compliance.Filter) (map[string]int, error) {
	s.mu.Lock()
	s.last = f
	s.mu.Unlock()
	return map[string]int{compliance.KindConversations: 1}, nil
}
func (s *recSource) Rows(_ context.Context, _ string, f compliance.Filter, kind string, _ int) (compliance.Table, error) {
	if kind != compliance.KindConversations {
		return compliance.Table{}, nil
	}
	return compliance.Table{Columns: []string{"texto"}, Rows: [][]string{{"SECRETO-de-soporte"}}}, nil
}
func (s *recSource) filter() compliance.Filter {
	s.mu.Lock()
	defer s.mu.Unlock()
	return s.last
}

// xaWorld is the sealed offices world with the exceptional access wired and a few people of direction.
type xaWorld struct {
	e                                        *env
	owner, ana, marta                        string
	ventas, soporte, org                     string
	cumpl, cumpl2, cumpl3, ti, biz           string
	cumplID, cumpl2ID, cumpl3ID, tiID, bizID string
	src                                      *recSource
	clock                                    *time.Time
}

func newXAWorld(t *testing.T) *xaWorld {
	t.Helper()
	w := &xaWorld{src: &recSource{}}
	now := time.Now().UTC()
	w.clock = &now
	e, owner, ana, marta, _, ventas, soporte, org := officesWorldSealedOpts(t, func(o *opts) {
		base := o.deps
		o.deps = func(x *api.Deps) {
			base(x)
			x.Exceptional = &exceptional.Service{Store: &exceptional.MemStore{}, Now: func() time.Time { return *w.clock }}
			x.Governance = &api.GovernanceDeps{Compliance: &compliance.Service{Source: w.src}}
		}
	})
	w.e, w.owner, w.ana, w.marta, w.ventas, w.soporte, w.org = e, owner, ana, marta, ventas, soporte, org
	e.json("PUT", api1+"/offices/"+soporte, owner, map[string]any{"visibility": "private"}, 200)
	ownerP := auth.Principal{UserID: e.userID(owner), OrgID: org, Role: auth.RoleOwner}
	add := func(email string, fns ...string) (token, id string) {
		e.register(email, "X"+email)
		if _, err := e.svc.AddMember(context.Background(), ownerP, email, auth.RoleAdmin); err != nil {
			t.Fatal(err)
		}
		s, err := e.svc.Login(context.Background(), auth.LoginInput{Email: email, Password: goodPW, OrgID: org}, auth.ClientMeta{})
		if err != nil {
			t.Fatal(err)
		}
		id = e.userID(s.AccessToken)
		e.json("PUT", api1+"/members/"+id+"/functions", owner, map[string]any{"functions": fns}, 200)
		return s.AccessToken, id
	}
	w.cumpl, w.cumplID = add("cumpl-xa@example.com", "compliance")
	w.cumpl2, w.cumpl2ID = add("cumpl2-xa@example.com", "compliance")
	w.cumpl3, w.cumpl3ID = add("cumpl3-xa@example.com", "compliance")
	w.ti, w.tiID = add("ti-xa@example.com", "platform")
	w.biz, w.bizID = add("biz-xa@example.com", "business")
	return w
}

const xaURL = api1 + "/compliance/exceptional-access"

func (w *xaWorld) ask(tok string, extra map[string]any, want int) map[string]any {
	body := map[string]any{"office_id": w.soporte, "reason": "revisión del caso 12 de soporte"}
	for k, v := range extra {
		body[k] = v
	}
	return w.e.json("POST", xaURL, tok, body, want)
}

// The whole standard flow over HTTP: direction, compliance and IT may ask; the LEADER of the department decides; only who
// asked reads, read-only and audited; the leader is told; it expires by itself and can be revoked.
func TestExceptionalAccessFlowAPI(t *testing.T) {
	w := newXAWorld(t)
	e := w.e

	// who may ask: compliance, business direction and IT; a plain member or the leader of another department, no
	if c := e.status("POST", xaURL, w.ana, map[string]any{"office_id": w.soporte, "reason": "revisión del caso 12 de soporte"}); c != 403 {
		t.Fatalf("a member asks = %d, want 403", c)
	}
	if c := e.status("POST", xaURL, w.cumpl, map[string]any{"office_id": w.ventas, "reason": "revisión del caso 12 de soporte"}); c != 404 {
		t.Fatalf("an open department needs no exceptional access = %d, want 404", c)
	}
	if c := e.status("POST", xaURL, w.cumpl, map[string]any{"office_id": w.soporte, "reason": "corto"}); c != 400 {
		t.Fatalf("a request without a real reason = %d, want 400", c)
	}
	// IT and business may ask, but an investigation is Cumplimiento's alone
	if c := e.status("POST", xaURL, w.ti, map[string]any{"office_id": w.soporte, "reason": "revisión del caso 12 de soporte", "kind": "investigation"}); c != 403 {
		t.Fatalf("IT opens an investigation = %d, want 403", c)
	}
	created := w.ask(w.cumpl, nil, 201)
	id := created["id"].(string)
	if int(created["hours"].(float64)) != 72 || created["kind"] != "standard" || created["mode"] != "read" {
		t.Fatalf("defaults: %v", created)
	}

	// nothing opens before the LEADER decides
	if c := e.status("POST", xaURL+"/"+id+"/search", w.cumpl, map[string]any{}); c != 403 {
		t.Fatalf("read while pending = %d, want 403", c)
	}
	for name, tok := range map[string]string{"the requester": w.cumpl, "another of compliance": w.cumpl2, "business": w.biz, "IT": w.ti, "the leader of another department": w.ana} {
		if c := e.status("POST", xaURL+"/"+id+"/decision", tok, map[string]any{"approve": true}); c != 404 {
			t.Fatalf("%s decides a standard request = %d, want 404 (it is the leader's)", name, c)
		}
	}
	// «Te necesitan»: the leader sees it, the requester and compliance do not
	if _, raw := e.do("GET", api1+"/needs-you", w.marta, nil, nil); !strings.Contains(string(raw), `"kind":"exceptional"`) || !strings.Contains(string(raw), id) {
		t.Fatalf("the leader does not see the request: %.400s", raw)
	}
	for name, tok := range map[string]string{"the requester": w.cumpl, "compliance": w.cumpl2} {
		if _, raw := e.do("GET", api1+"/needs-you", tok, nil, nil); strings.Contains(string(raw), id) {
			t.Fatalf("%s sees a request that is not theirs to decide: %.400s", name, raw)
		}
	}

	// the generic search of a private department needs an active access
	gen := map[string]any{"department": w.soporte}
	if c := e.status("POST", api1+"/governance/compliance/search", w.cumpl, gen); c != 403 {
		t.Fatalf("generic search of a private department without access = %d, want 403", c)
	}
	dec := e.json("POST", xaURL+"/"+id+"/decision", w.marta, map[string]any{"approve": true, "note": "adelante"}, 200)
	if dec["state"] != "active" || dec["expires_at"] == nil {
		t.Fatalf("approval: %v", dec)
	}

	// who asked reads, nobody else does, and every read is audited
	if _, raw := e.do("POST", xaURL+"/"+id+"/search", w.cumpl, map[string]any{}, nil); !strings.Contains(string(raw), "SECRETO-de-soporte") {
		t.Fatalf("the requester cannot read: %.300s", raw)
	}
	for name, tok := range map[string]string{"the approver": w.marta, "another of compliance": w.cumpl2, "IT": w.ti} {
		if c := e.status("POST", xaURL+"/"+id+"/search", tok, map[string]any{}); c != 403 {
			t.Fatalf("%s reads with somebody else's access = %d, want 403", name, c)
		}
	}
	if c := e.status("POST", api1+"/governance/compliance/search", w.cumpl, gen); c != 200 {
		t.Fatalf("generic search with an active access = %d, want 200", c)
	}
	// while the access is open the department is in the query; the other people's access does not open it
	if c := e.status("POST", api1+"/governance/compliance/search", w.cumpl2, gen); c != 403 {
		t.Fatalf("another of compliance reads with the access of somebody else = %d, want 403", c)
	}

	// the leader sees the case; the leader of another department and a member do not
	hist := e.json("GET", api1+"/offices/"+w.soporte+"/exceptional-access", w.marta, nil, 200)
	cases, _ := hist["cases"].([]any)
	if len(cases) != 1 || cases[0].(map[string]any)["requested_by"] != w.cumplID || cases[0].(map[string]any)["state"] != "active" {
		t.Fatalf("the leader's history: %v", hist)
	}
	if c := e.status("GET", api1+"/offices/"+w.soporte+"/exceptional-access", w.ana, nil); c != 404 {
		t.Fatalf("the leader of another department reads the history = %d, want 404", c)
	}
	if _, raw := e.do("GET", api1+"/needs-you", w.marta, nil, nil); !strings.Contains(string(raw), `"state":"notice"`) {
		t.Fatalf("the leader is not told that somebody holds access: %.400s", raw)
	}

	// it expires by itself: one second past the end nothing opens, even the same token
	*w.clock = w.clock.Add(72*time.Hour + time.Second)
	if c := e.status("POST", xaURL+"/"+id+"/search", w.cumpl, map[string]any{}); c != 403 {
		t.Fatalf("read after expiry = %d, want 403", c)
	}
	if c := e.status("POST", api1+"/governance/compliance/search", w.cumpl, gen); c != 403 {
		t.Fatalf("generic search after expiry = %d, want 403", c)
	}
	*w.clock = time.Now().UTC()

	// a second request, revoked by the leader: closes at once
	c2 := w.ask(w.ti, nil, 201)
	e.json("POST", xaURL+"/"+c2["id"].(string)+"/decision", w.marta, map[string]any{"approve": true}, 200)
	if c := e.status("POST", xaURL+"/"+c2["id"].(string)+"/search", w.ti, map[string]any{}); c != 200 {
		t.Fatalf("IT reads with an approved access = %d", c)
	}
	if c := e.status("POST", xaURL+"/"+c2["id"].(string)+"/revoke", w.ana, map[string]any{}); c != 404 {
		t.Fatalf("another leader revokes = %d, want 404", c)
	}
	if c := e.status("POST", xaURL+"/"+c2["id"].(string)+"/revoke", w.marta, map[string]any{}); c != 200 {
		t.Fatalf("the leader revokes = %d", c)
	}
	if c := e.status("POST", xaURL+"/"+c2["id"].(string)+"/search", w.ti, map[string]any{}); c != 403 {
		t.Fatalf("read after revoke = %d, want 403", c)
	}
	// IT sees only its own cases in the list, compliance sees all
	if cs := e.json("GET", xaURL, w.ti, nil, 200)["cases"].([]any); len(cs) != 1 {
		t.Fatalf("IT sees %d cases, want its own 1", len(cs))
	}
	if cs := e.json("GET", xaURL, w.cumpl2, nil, 200)["cases"].([]any); len(cs) != 2 {
		t.Fatalf("compliance sees %d cases, want 2", len(cs))
	}

	// the audit trail has every step, and the change of functions
	_, raw := e.do("GET", api1+"/audit?limit=200", w.owner, nil, nil)
	for _, a := range []string{"exceptional_access.requested", "exceptional_access.approved", "exceptional_access.read", "exceptional_access.revoked", "member.functions_set"} {
		if !strings.Contains(string(raw), a) {
			t.Errorf("the audit trail lacks %s", a)
		}
	}
}

// An investigation: two different people of compliance, never the one who asked, never the leader alone; the leader of
// the department is told only after it is closed when it is confidential.
func TestExceptionalInvestigationAPI(t *testing.T) {
	w := newXAWorld(t)
	e := w.e
	if c := e.status("POST", xaURL, w.cumpl, map[string]any{"office_id": w.soporte, "reason": "posible fraude de nómina", "kind": "investigation", "confidential": true}); c != 400 {
		t.Fatalf("confidential without a legal basis = %d, want 400", c)
	}
	inv := w.ask(w.cumpl, map[string]any{"kind": "investigation", "confidential": true, "legal_basis": "requerimiento judicial 55/2026", "reason": "posible fraude de nómina en soporte"}, 201)
	id := inv["id"].(string)

	// while it is asked the leader neither sees nor decides it
	if _, raw := e.do("GET", api1+"/needs-you", w.marta, nil, nil); strings.Contains(string(raw), id) {
		t.Fatalf("the leader sees a confidential investigation: %.300s", raw)
	}
	if c := e.status("POST", xaURL+"/"+id+"/decision", w.marta, map[string]any{"approve": true}); c != 404 {
		t.Fatalf("the leader decides an investigation = %d, want 404", c)
	}
	if c := e.status("POST", xaURL+"/"+id+"/decision", w.cumpl, map[string]any{"approve": true}); c != 403 {
		t.Fatalf("the requester approves their own investigation = %d, want 403", c)
	}
	for name, tok := range map[string]string{"IT": w.ti, "business": w.biz} {
		if c := e.status("POST", xaURL+"/"+id+"/decision", tok, map[string]any{"approve": true}); c != 404 {
			t.Fatalf("%s approves an investigation = %d, want 404", name, c)
		}
	}
	first := e.json("POST", xaURL+"/"+id+"/decision", w.cumpl2, map[string]any{"approve": true}, 200)
	if first["state"] != "pending" {
		t.Fatalf("one approval opened it: %v", first)
	}
	if c := e.status("POST", xaURL+"/"+id+"/search", w.cumpl, map[string]any{}); c != 403 {
		t.Fatalf("read with one approval of two = %d, want 403", c)
	}
	if c := e.status("POST", xaURL+"/"+id+"/decision", w.cumpl2, map[string]any{"approve": true}); c != 403 {
		t.Fatalf("the same person approves twice = %d, want 403", c)
	}
	second := e.json("POST", xaURL+"/"+id+"/decision", w.cumpl3, map[string]any{"approve": true}, 200)
	if second["state"] != "active" {
		t.Fatalf("two approvals must open it: %v", second)
	}
	if c := e.status("POST", xaURL+"/"+id+"/search", w.cumpl, map[string]any{}); c != 200 {
		t.Fatalf("the requester cannot read = %d", c)
	}
	// confidential: not in the leader's history nor notices while it is open, and she cannot revoke what she cannot see
	hist := e.json("GET", api1+"/offices/"+w.soporte+"/exceptional-access", w.marta, nil, 200)
	if cs, _ := hist["cases"].([]any); len(cs) != 0 {
		t.Fatalf("the leader sees a confidential investigation that is open: %v", hist)
	}
	if _, raw := e.do("GET", api1+"/needs-you", w.marta, nil, nil); strings.Contains(string(raw), id) {
		t.Fatalf("the leader is told about an open confidential investigation: %.300s", raw)
	}
	if c := e.status("POST", xaURL+"/"+id+"/revoke", w.marta, map[string]any{}); c != 404 {
		t.Fatalf("the leader revokes a confidential investigation = %d, want 404", c)
	}
	// closed: now the leader is told, in the history and in «Te necesitan»
	e.json("POST", xaURL+"/"+id+"/revoke", w.cumpl2, map[string]any{}, 200)
	hist = e.json("GET", api1+"/offices/"+w.soporte+"/exceptional-access", w.marta, nil, 200)
	if cs, _ := hist["cases"].([]any); len(cs) != 1 {
		t.Fatalf("after closing the leader must see it: %v", hist)
	}
	if _, raw := e.do("GET", api1+"/needs-you", w.marta, nil, nil); !strings.Contains(string(raw), `"state":"closed"`) {
		t.Fatalf("the leader is not told after the closure: %.300s", raw)
	}
}

// Try to break it: a leader of the branch above does not decide for the private department below; reaching a private
// department through the person, the text or no filter at all is taken out of the query; the access of one department
// does not open its private sub-department.
func TestExceptionalAccessBreakAttempts(t *testing.T) {
	w := newXAWorld(t)
	e := w.e
	// a private sub-department of Soporte with its own leader (Luis); Marta leads the branch above it
	sub := e.json("POST", api1+"/offices/"+w.soporte+"/children", w.owner, map[string]any{"name": "Soporte N2"}, 201)["id"].(string)
	e.json("PUT", api1+"/offices/"+sub, w.owner, map[string]any{"visibility": "private"}, 200)
	luis := e.member(&auth.Session{User: auth.UserView{ID: e.userID(w.owner)}, OrgID: w.org}, "luis-xb@example.com", auth.RoleMember)
	e.json("PUT", api1+"/offices/"+sub+"/members/"+e.userID(luis), w.owner, map[string]any{"role": "lead"}, 200)

	req := w.ask(w.cumpl, map[string]any{"office_id": sub}, 201)
	id := req["id"].(string)
	// the leader of the branch above (Marta) is not who answers for the sub-department
	if c := e.status("POST", xaURL+"/"+id+"/decision", w.marta, map[string]any{"approve": true}); c != 404 {
		t.Fatalf("the leader of the branch above decides for the sub-department = %d, want 404", c)
	}
	// nor does an administrator or the owner
	if c := e.status("POST", xaURL+"/"+id+"/decision", w.owner, map[string]any{"approve": true}); c != 404 {
		t.Fatalf("the owner decides for a department that is not theirs = %d, want 404", c)
	}
	e.json("POST", xaURL+"/"+id+"/decision", luis, map[string]any{"approve": true}, 200)

	// the access of the sub-department does not open the department above: Soporte stays out of the query
	if c := e.status("POST", api1+"/governance/compliance/search", w.cumpl, map[string]any{"department": w.soporte}); c != 403 {
		t.Fatalf("the access to the sub-department opens the department above = %d, want 403", c)
	}
	// a search that names no department (nor a person, nor a text) leaves out every private department without access
	if c := e.status("POST", api1+"/governance/compliance/search", w.cumpl, map[string]any{"text": "contrato"}); c != 200 {
		t.Fatalf("the open search = %d", c)
	}
	f := w.src.filter()
	has := func(id string) bool {
		for _, x := range f.ExcludeIDs {
			if x == id {
				return true
			}
		}
		return false
	}
	if !has(w.soporte) || has(sub) {
		t.Fatalf("the query must exclude Soporte (no access) and keep the sub-department (active access): %v", f.ExcludeIDs)
	}
	// somebody else of compliance has no access to either: both are out
	if c := e.status("POST", api1+"/governance/compliance/search", w.cumpl2, map[string]any{"person": "someone", "text": "x"}); c != 200 {
		t.Fatalf("search by person = %d", c)
	}
	if f = w.src.filter(); !has(w.soporte) || !has(sub) {
		t.Fatalf("without access both private departments are out of every query: %v", f.ExcludeIDs)
	}
	// the export is guarded the same way
	if c := e.status("POST", api1+"/governance/compliance/export", w.cumpl2, map[string]any{"department": sub}); c != 403 {
		t.Fatalf("export of a private department without access = %d, want 403", c)
	}
	// a request for a department the leader of which is the requester makes no sense
	if c := e.status("POST", xaURL, w.cumpl, map[string]any{"office_id": w.ventas, "reason": "revisión del caso 12 de soporte"}); c != 404 {
		t.Fatalf("open department = %d, want 404", c)
	}
}

// fakeComplianceSource answers every search with one conversation row of the department asked for.
type fakeComplianceSource struct{}

func (fakeComplianceSource) Count(_ context.Context, _ string, _ compliance.Filter) (map[string]int, error) {
	return map[string]int{compliance.KindConversations: 1}, nil
}
func (fakeComplianceSource) Rows(_ context.Context, _ string, _ compliance.Filter, kind string, _ int) (compliance.Table, error) {
	if kind != compliance.KindConversations {
		return compliance.Table{}, nil
	}
	return compliance.Table{Columns: []string{"texto"}, Rows: [][]string{{"SECRETO-de-soporte"}}}, nil
}
