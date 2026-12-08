package api_test

import (
	"context"
	"encoding/json"
	"testing"
	"time"

	"aiworkforce/backend/internal/agentcatalog"
	"aiworkforce/backend/internal/api"
	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/employeetest"
)

// Company catalog of agents (internal/agentcatalog). Fixture: officeApprovals (Legal led by ana with the agent legal,
// Finanzas with accounting, Privada led by carla with hr, sales in General; beto and carla are admins; the owner too).
type catalogEnv struct {
	*officeApprovals
	tests  *employeetest.MemStore
	viewer string
	clock  time.Time
}

func newCatalogEnv(t *testing.T) *catalogEnv {
	t.Helper()
	st := employeetest.NewMemStore()
	c := &catalogEnv{tests: st, clock: time.Now().UTC().Add(-time.Hour)}
	c.officeApprovals = newOfficeApprovals(t, func(o *opts) {
		o.rehearsal = true
		o.deps = func(d *api.Deps) {
			ets := employeetest.New(employeetest.Config{Store: st, Orch: d.Orch, Rehearsal: d.Rehearsal, Runtime: fakeRuntime{}, Budget: d.Orch,
				OrgID: d.Cfg.OrgID, Agent: d.Store.GetAgent})
			withTenure(d, func() time.Time { return time.Now().UTC() }) // copies remember where they came from
			d.EmployeeTests = ets
			rec := &application.Recorder{OrgID: d.Cfg.OrgID, Store: d.Store, Log: d.Log}
			d.AgentCatalog = agentcatalog.New(agentcatalog.Config{Store: agentcatalog.NewMemStore(), OrgID: d.Cfg.OrgID, Agent: d.Store.GetAgent, Runs: ets.Runs,
				Audit: func(ctx context.Context, org, actor, action, id string, det map[string]any) {
					rec.Audit(application.WithOrg(ctx, org), domain.AuditLog{Actor: actor, Action: action, Entity: "agent_catalog", EntityID: id, Details: det})
				}})
		}
	})
	c.viewer = c.e.member(c.owner, "vera-cat@example.com", auth.RoleViewer)
	return c
}

// run records a finished test of the agent, newer than the previous ones.
func (c *catalogEnv) run(agent string, passed, failed, unfinished int) {
	c.e.t.Helper()
	c.clock = c.clock.Add(time.Minute)
	status := employeetest.RunDone
	if unfinished > 0 {
		status = employeetest.RunIncomplete
	}
	r := employeetest.Run{ID: "etr_" + agent + c.clock.Format("150405.000"), AgentID: agent, Status: status, Total: passed + failed + unfinished, Passed: passed,
		Failed: failed, Unfinished: unfinished, Score: 100 * passed / max(1, passed+failed), CreatedAt: c.clock, FinishedAt: c.clock}
	if err := c.tests.AddRun(context.Background(), c.org, r); err != nil {
		c.e.t.Fatal(err)
	}
}

func (c *catalogEnv) propose(agent, token string, want int) map[string]any {
	c.e.t.Helper()
	return c.e.json("POST", api1+"/agents/"+agent+"/catalog-proposal", token, map[string]any{"summary": "Redacta y revisa contratos tipo."}, want)
}

func (c *catalogEnv) items(token string) []map[string]any {
	c.e.t.Helper()
	resp, raw := c.e.do("GET", api1+"/agent-catalog", token, nil, nil)
	var out struct {
		Items []map[string]any `json:"items"`
	}
	if resp.StatusCode != 200 || json.Unmarshal(raw, &out) != nil {
		c.e.t.Fatalf("GET /agent-catalog = %d %s", resp.StatusCode, raw)
	}
	return out.Items
}

func (c *catalogEnv) find(token, agent string) map[string]any {
	c.e.t.Helper()
	for _, it := range c.items(token) {
		if it["source_agent_id"] == agent {
			return it
		}
	}
	return nil
}

func (c *catalogEnv) code(method, path, token string, body any, want int) string {
	c.e.t.Helper()
	return c.e.json(method, path, token, body, want)["code"].(string)
}

func TestCatalogQualityGateReviewAndUse(t *testing.T) {
	c := newCatalogEnv(t)
	own, ana, beto := c.owner.AccessToken, c.ana, c.beto

	// Quality gate: no test, a failed test, an unfinished test and a too-short test all refuse.
	if got := c.code("POST", api1+"/agents/sales/catalog-proposal", own, map[string]any{}, 409); got != "test_missing" {
		t.Fatalf("no test: %s", got)
	}
	c.run("legal", 2, 1, 0)
	if got := c.code("POST", api1+"/agents/legal/catalog-proposal", ana, map[string]any{}, 409); got != "test_failed" {
		t.Fatalf("failed test: %s", got)
	}
	c.run("legal", 2, 0, 1)
	if got := c.code("POST", api1+"/agents/legal/catalog-proposal", ana, map[string]any{}, 409); got != "test_incomplete" {
		t.Fatalf("unfinished test: %s", got)
	}
	c.run("legal", 2, 0, 0)
	if got := c.code("POST", api1+"/agents/legal/catalog-proposal", ana, map[string]any{}, 409); got != "test_too_few" {
		t.Fatalf("too few cases: %s", got)
	}
	c.run("legal", 3, 0, 0)

	// Who may propose: the leader of the agent's department, not the leader of another one.
	if s := c.e.status("POST", api1+"/agents/accounting/catalog-proposal", ana, map[string]any{}); s != 403 {
		t.Fatalf("ana proposing an agent of another department = %d", s)
	}
	if s := c.e.status("POST", api1+"/agents/hr/catalog-proposal", ana, map[string]any{}); s != 404 {
		t.Fatalf("ana proposing an agent of a private department she is not in = %d", s)
	}
	p := c.propose("legal", ana, 201)
	if p["status"] != "pending" || p["office_name"] != "Legal" || p["test_passed"].(float64) != 3 {
		t.Fatalf("proposal: %+v", p)
	}
	c.code("POST", api1+"/agents/legal/catalog-proposal", ana, map[string]any{}, 409) // already listed

	// Pending proposals are seen by the direction and the proposer only; the leader cannot approve.
	if c.find(c.viewer, "legal") != nil {
		t.Fatal("a viewer sees a proposal that was not approved")
	}
	if c.find(ana, "legal") == nil || c.find(beto, "legal") == nil {
		t.Fatal("the proposer and the direction must see the pending proposal")
	}
	id := p["id"].(string)
	if s := c.e.status("POST", api1+"/agent-catalog/"+id+"/approve", ana, map[string]any{}); s != 403 {
		t.Fatalf("a leader approving = %d", s)
	}
	if c.find(c.viewer, "legal") != nil {
		t.Fatal("still pending for a viewer")
	}

	// Nobody approves their own proposal, not even the owner.
	c.run("sales", 4, 0, 0)
	sp := c.propose("sales", own, 201)
	sid := sp["id"].(string)
	if got := c.code("POST", api1+"/agent-catalog/"+sid+"/approve", own, map[string]any{}, 403); got != "self_approval" {
		t.Fatalf("self approval: %s", got)
	}
	if st := c.e.json("POST", api1+"/agent-catalog/"+sid+"/approve", beto, map[string]any{"note": "ok"}, 200)["status"]; st != "published" {
		t.Fatalf("beto approving: %v", st)
	}
	c.e.json("POST", api1+"/agent-catalog/"+id+"/approve", own, map[string]any{}, 200)

	// Everybody (a viewer too) sees the published ones with what the card needs.
	card := c.find(c.viewer, "legal")
	if card == nil || card["status"] != "published" || card["office_name"] != "Legal" || card["proposed_by_name"] == "" || card["can_use"] != false {
		t.Fatalf("card: %+v", card)
	}
	if owners, _ := card["owners"].([]any); len(owners) != 1 {
		t.Fatalf("owners: %+v", card["owners"])
	}

	// Use: a new agent of the role in another department; nothing else travels. A viewer cannot.
	fin := ""
	for _, o := range c.e.json("GET", api1+"/offices", own, nil, 200)["offices"].([]any) {
		if m := o.(map[string]any); m["name"] == "Finanzas" {
			fin = m["id"].(string)
		}
	}
	if s := c.e.status("POST", api1+"/agent-catalog/"+id+"/use", c.viewer, map[string]any{"office_id": fin}); s != 403 {
		t.Fatalf("a viewer using it = %d", s)
	}
	// A leader uses it for her own department only once the direction delegated hiring; never for another one.
	legal := ""
	for _, o := range c.e.json("GET", api1+"/offices", own, nil, 200)["offices"].([]any) {
		if m := o.(map[string]any); m["name"] == "Legal" {
			legal = m["id"].(string)
		}
	}
	if s := c.e.status("POST", api1+"/agent-catalog/"+sid+"/use", ana, map[string]any{"office_id": legal}); s != 403 {
		t.Fatalf("a leader using it before the delegation = %d", s)
	}
	if card := c.find(ana, "legal"); card["can_use"] != false {
		t.Fatalf("can_use before the delegation: %+v", card)
	}
	c.e.json("PUT", api1+"/org/delegation", own, map[string]any{"leads_invite": false, "leads_hire": true}, 200)
	if card := c.find(ana, "legal"); card["can_use"] != true {
		t.Fatalf("can_use after the delegation: %+v", card)
	}
	if s := c.e.status("POST", api1+"/agent-catalog/"+id+"/use", ana, map[string]any{"office_id": fin}); s != 403 {
		t.Fatalf("a leader using it for another department = %d", s)
	}
	c.e.json("POST", api1+"/agent-catalog/"+id+"/use", ana, map[string]any{"office_id": legal}, 201)
	used := c.e.json("POST", api1+"/agent-catalog/"+id+"/use", beto, map[string]any{"office_id": fin}, 201)
	newID := used["agent"].(map[string]any)["id"].(string)
	if newID == "legal" {
		t.Fatal("the source agent must not be moved")
	}
	card = c.find(own, "legal")
	if ub, _ := card["used_by"].([]any); len(ub) != 2 || ub[1].(map[string]any)["office_name"] != "Finanzas" {
		t.Fatalf("who uses it: %+v", card["used_by"])
	}
	c.e.json("POST", api1+"/agent-catalog/"+id+"/use", beto, map[string]any{}, 400) // an office is needed

	// A test that fails afterwards puts it in review: it cannot be used until it passes and the direction approves again.
	c.run("legal", 2, 1, 0)
	card = c.find(c.viewer, "legal")
	if card["status"] != "in_review" {
		t.Fatalf("after a failed test: %+v", card)
	}
	if rs, _ := card["review_reasons"].([]any); len(rs) != 1 || rs[0] != "test_failed" {
		t.Fatalf("reasons: %+v", card["review_reasons"])
	}
	if got := c.code("POST", api1+"/agent-catalog/"+id+"/use", beto, map[string]any{"office_id": fin}, 409); got != "not_usable" {
		t.Fatalf("use in review: %s", got)
	}
	if got := c.code("POST", api1+"/agent-catalog/"+id+"/resubmit", ana, map[string]any{}, 409); got != "test_failed" {
		t.Fatalf("resubmit with a failing test: %s", got)
	}
	c.run("legal", 3, 0, 0) // fixed: published again as it was (nothing in the configuration changed)
	if c.find(c.viewer, "legal")["status"] != "published" {
		t.Fatal("a passing test must bring it back")
	}

	// Withdraw: the direction (or the proposer) takes it out; used copies stay.
	if s := c.e.status("POST", api1+"/agent-catalog/"+sid+"/withdraw", c.viewer, map[string]any{}); s != 403 {
		t.Fatalf("a viewer withdrawing = %d", s)
	}
	c.e.json("POST", api1+"/agent-catalog/"+sid+"/withdraw", beto, map[string]any{"note": "ya no"}, 200)
	if c.find(c.viewer, "sales") != nil {
		t.Fatal("a withdrawn entry must leave the catalog for everybody but the direction")
	}
	if w := c.find(own, "sales"); w == nil || w["status"] != "withdrawn" {
		t.Fatalf("withdrawn: %+v", w)
	}
	if got := c.code("POST", api1+"/agent-catalog/"+sid+"/withdraw", beto, map[string]any{}, 409); got != "not_pending" {
		t.Fatalf("second withdraw: %s", got)
	}
	if got := c.code("POST", api1+"/agent-catalog/"+sid+"/use", beto, map[string]any{"office_id": fin}, 409); got != "not_usable" {
		t.Fatalf("use a withdrawn: %s", got)
	}
	// Rejecting works on pending ones, and a rejected one can be sent again.
	c.run("accounting", 3, 0, 0)
	ap := c.propose("accounting", own, 201)
	c.e.json("POST", api1+"/agent-catalog/"+ap["id"].(string)+"/reject", beto, map[string]any{"note": "falta detalle"}, 200)
	if r := c.find(own, "accounting"); r["status"] != "rejected" || r["note"] != "falta detalle" {
		t.Fatalf("rejected: %+v", r)
	}
	if st := c.e.json("POST", api1+"/agent-catalog/"+ap["id"].(string)+"/resubmit", own, map[string]any{}, 200)["status"]; st != "pending" {
		t.Fatalf("resubmit: %v", st)
	}

	// Everything is audited.
	for _, act := range []string{"agent_catalog.proposed", "agent_catalog.approved", "agent_catalog.rejected", "agent_catalog.withdrawn", "agent_catalog.used", "agent_catalog.resubmitted"} {
		_, raw := c.e.do("GET", api1+"/audit?type="+act, own, nil, nil)
		if !contains(string(raw), act) {
			t.Fatalf("the audit trail has no %s: %s", act, raw)
		}
	}
}

func contains(s, sub string) bool {
	for i := 0; i+len(sub) <= len(s); i++ {
		if s[i:i+len(sub)] == sub {
			return true
		}
	}
	return false
}
