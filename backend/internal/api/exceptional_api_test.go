package api_test

import (
	"context"
	"strings"
	"testing"

	"aiworkforce/backend/internal/api"
	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/compliance"
	"aiworkforce/backend/internal/exceptional"
)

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

// The whole exceptional access to a private department over HTTP: Cumplimiento asks, a second person approves from
// «Te necesitan», only who asked reads (and every read is audited), the leader sees the case afterwards, it can be
// revoked, and the audit trail keeps every step. Changing functions is audited too.
func TestExceptionalAccessFlowAPI(t *testing.T) {
	e, owner, ana, marta, _, ventas, soporte, org := officesWorldSealedOpts(t, func(o *opts) {
		base := o.deps
		o.deps = func(x *api.Deps) {
			base(x)
			x.Exceptional = &exceptional.Service{Store: &exceptional.MemStore{}}
			x.Governance = &api.GovernanceDeps{Compliance: &compliance.Service{Source: fakeComplianceSource{}}}
		}
	})
	e.json("PUT", api1+"/offices/"+soporte, owner, map[string]any{"visibility": "private"}, 200)
	ownerID := e.userID(owner)
	ownerP := auth.Principal{UserID: ownerID, OrgID: org, Role: auth.RoleOwner}
	addAdmin := func(email string, fns ...string) (token, id string) {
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
	cumpl, cumplID := addAdmin("cumpl-xa@example.com", "compliance")
	cumpl2, _ := addAdmin("cumpl2-xa@example.com", "compliance")
	ti, _ := addAdmin("ti-xa@example.com", "platform")

	req := map[string]any{"office_id": soporte, "reason": "investigación interna del caso 12", "hours": 0}
	for name, tok := range map[string]string{"TI": ti, "a member": ana} {
		if c := e.status("POST", api1+"/compliance/exceptional-access", tok, req); c != 403 {
			t.Fatalf("%s asks for exceptional access = %d, want 403", name, c)
		}
	}
	if c := e.status("POST", api1+"/compliance/exceptional-access", cumpl, map[string]any{"office_id": ventas, "reason": "investigación interna del caso 12"}); c != 404 {
		t.Fatalf("an open department needs no exceptional access = %d, want 404", c)
	}
	if c := e.status("POST", api1+"/compliance/exceptional-access", cumpl, map[string]any{"office_id": soporte, "reason": "corto"}); c != 400 {
		t.Fatalf("a request without a real reason = %d, want 400", c)
	}
	created := e.json("POST", api1+"/compliance/exceptional-access", cumpl, req, 201)
	id := created["id"].(string)
	if int(created["hours"].(float64)) != 72 {
		t.Fatalf("default duration: %v", created["hours"])
	}

	// nothing opens before a second person decides, and the one who asked cannot decide
	if c := e.status("POST", api1+"/compliance/exceptional-access/"+id+"/search", cumpl, map[string]any{}); c != 403 {
		t.Fatalf("read while pending = %d, want 403", c)
	}
	if c := e.status("POST", api1+"/compliance/exceptional-access/"+id+"/decision", cumpl, map[string]any{"approve": true}); c != 403 {
		t.Fatalf("self approval = %d, want 403", c)
	}
	if c := e.status("POST", api1+"/compliance/exceptional-access/"+id+"/decision", ti, map[string]any{"approve": true}); c != 403 {
		t.Fatalf("TI approves = %d, want 403", c)
	}

	// «Te necesitan»: the second person sees it, the requester does not
	if _, raw := e.do("GET", api1+"/needs-you", cumpl2, nil, nil); !strings.Contains(string(raw), `"kind":"exceptional"`) || !strings.Contains(string(raw), id) {
		t.Fatalf("the second person does not see the request: %.400s", raw)
	}
	if _, raw := e.do("GET", api1+"/needs-you", cumpl, nil, nil); strings.Contains(string(raw), id) {
		t.Fatalf("the requester sees their own request to decide: %.400s", raw)
	}

	// the generic compliance search of a private department needs an active access
	gen := map[string]any{"department": soporte}
	if c := e.status("POST", api1+"/governance/compliance/search", cumpl, gen); c != 403 {
		t.Fatalf("generic search of a private department without access = %d, want 403", c)
	}
	dec := e.json("POST", api1+"/compliance/exceptional-access/"+id+"/decision", cumpl2, map[string]any{"approve": true, "note": "caso confirmado"}, 200)
	if dec["state"] != "active" || dec["expires_at"] == nil {
		t.Fatalf("approval: %v", dec)
	}

	// who asked reads, nobody else does, and every read is audited
	if _, raw := e.do("POST", api1+"/compliance/exceptional-access/"+id+"/search", cumpl, map[string]any{}, nil); !strings.Contains(string(raw), "SECRETO-de-soporte") {
		t.Fatalf("the requester cannot read: %.300s", raw)
	}
	if c := e.status("POST", api1+"/compliance/exceptional-access/"+id+"/search", cumpl2, map[string]any{}); c != 403 {
		t.Fatalf("the approver reads = %d, want 403", c)
	}
	if c := e.status("POST", api1+"/governance/compliance/search", cumpl, gen); c != 200 {
		t.Fatalf("generic search with an active access = %d, want 200", c)
	}

	// the leader of the department sees the case afterwards; a member of another office does not
	hist := e.json("GET", api1+"/offices/"+soporte+"/exceptional-access", marta, nil, 200)
	cases, _ := hist["cases"].([]any)
	if len(cases) != 1 || cases[0].(map[string]any)["requested_by"] != cumplID || cases[0].(map[string]any)["state"] != "active" {
		t.Fatalf("the leader's history: %v", hist)
	}
	if c := e.status("GET", api1+"/offices/"+soporte+"/exceptional-access", ana, nil); c != 404 {
		t.Fatalf("a member of another office reads the history = %d, want 404", c)
	}

	// revoke: the access closes at once
	if c := e.status("POST", api1+"/compliance/exceptional-access/"+id+"/revoke", cumpl, map[string]any{}); c != 200 {
		t.Fatalf("revoke = %d", c)
	}
	if c := e.status("POST", api1+"/compliance/exceptional-access/"+id+"/search", cumpl, map[string]any{}); c != 403 {
		t.Fatalf("read after revoke = %d, want 403", c)
	}

	// the audit trail has every step, and the change of functions
	_, raw := e.do("GET", api1+"/audit?limit=200", owner, nil, nil)
	for _, a := range []string{"exceptional_access.requested", "exceptional_access.approved", "exceptional_access.read", "exceptional_access.revoked", "member.functions_set"} {
		if !strings.Contains(string(raw), a) {
			t.Errorf("the audit trail lacks %s", a)
		}
	}
	if !strings.Contains(string(raw), "compliance") || !strings.Contains(string(raw), "ti-xa@example.com") {
		t.Errorf("the functions change must record who and what: %.600s", raw)
	}
}
