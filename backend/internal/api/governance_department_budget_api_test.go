package api_test

import (
	"context"
	"encoding/json"
	"strings"
	"sync"
	"testing"
	"time"

	"aiworkforce/backend/internal/api"
	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/governance"
)

// memAdmin is an in-memory governance.AdminStore: the agents spend what the test says, limits are kept by office id.
type memAdmin struct {
	mu     sync.Mutex
	agents []governance.AgentSpend
	limits map[string]float64
}

func (m *memAdmin) AgentSpend(context.Context, string, time.Time) ([]governance.AgentSpend, error) {
	return m.agents, nil
}
func (m *memAdmin) DepartmentLimits(context.Context, string) (map[string]float64, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	out := map[string]float64{}
	for k, v := range m.limits {
		out[k] = v
	}
	return out, nil
}
func (m *memAdmin) SetDepartmentLimit(_ context.Context, _, dept string, usd float64, _ string) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	if usd <= 0 {
		delete(m.limits, dept)
		return nil
	}
	m.limits[dept] = usd
	return nil
}

type memLedger struct{ rows []governance.UsageRow }

func (l memLedger) Usage(_ context.Context, _, by string, _, _ time.Time) ([]governance.UsageRow, error) {
	return l.rows, nil
}

// The department spend and budget follow the real office of each agent; owner/admin edit the budget, a leader only
// sees their office, a plain member sees nothing.
func TestDepartmentBudgetFollowsTheRealOffice(t *testing.T) {
	adm := &memAdmin{limits: map[string]float64{}, agents: []governance.AgentSpend{
		// the old free-text tag says "Ventas" for legal: the real office (Legal) wins; sales has a stale tag
		{ID: "legal", Name: "Legal", Department: "Ventas", MonthSpendUSD: 8},
		{ID: "sales", Name: "Ventas", Department: "algo suelto", MonthSpendUSD: 3},
	}}
	ledger := memLedger{rows: []governance.UsageRow{
		{Key: "legal", Label: "Legal", Department: "Ventas", Calls: 2, CostUSD: 8},
		{Key: "sales", Label: "Ventas", Department: "algo suelto", Calls: 1, CostUSD: 3},
		{Key: "gone", Label: "gone", Calls: 1, CostUSD: 1},
	}}
	var owner auth.Principal
	p := newPrivateWork(t, func(o *opts) {
		prev := o.deps
		o.deps = func(d *api.Deps) {
			prev(d)
			withOfficesAs(d, func() auth.Principal { return owner })
			d.Governance = &api.GovernanceDeps{Admin: adm, Reports: ledger, Directory: governance.OfficeDirectory{Svc: d.Offices}}
		}
	})
	owner = auth.Principal{UserID: p.owner.User.ID, OrgID: p.owner.OrgID, Role: auth.RoleOwner}
	tok := p.owner.AccessToken
	e := p.e

	byName := func(m map[string]any) map[string]map[string]any {
		out := map[string]map[string]any{}
		for _, x := range m["departments"].([]any) {
			d := x.(map[string]any)
			out[d["name"].(string)] = d
		}
		return out
	}
	got := byName(e.json("GET", api1+"/governance/departments/mine", tok, nil, 200))
	if len(got) != 2 || got["Legal"] == nil || got["General"] == nil {
		t.Fatalf("one row per real office: %v", got)
	}
	if got["Legal"]["agents"].(float64) != 1 || got["Legal"]["month_spend_usd"].(float64) != 8 || got["General"]["month_spend_usd"].(float64) != 3 {
		t.Fatalf("spend per real office: %v", got)
	}
	if got["Legal"]["status"] != "no_limit" {
		t.Fatalf("no budget yet: %v", got["Legal"])
	}

	// the direction sets the budget of the office, by id; an unknown office is refused
	e.json("PUT", api1+"/governance/departments/limit", tok, map[string]any{"department": p.dep, "monthly_usd": 10}, 200)
	e.json("PUT", api1+"/governance/departments/limit", tok, map[string]any{"department": "inventada", "monthly_usd": 10}, 404)
	m := e.json("GET", api1+"/governance/departments/mine", tok, nil, 200)
	legal := byName(m)["Legal"]
	if legal["limit_usd"].(float64) != 10 || legal["used_pct"].(float64) != 80 || legal["status"] != "warning" || m["can_edit"] != true {
		t.Fatalf("80%% of the budget warns: %v", legal)
	}
	members := legal["members"].([]any)
	if len(members) != 1 || members[0].(map[string]any)["id"] != "legal" {
		t.Fatalf("breakdown by agent: %v", members)
	}
	adm.agents[0].MonthSpendUSD = 10
	if st := byName(e.json("GET", api1+"/governance/departments/mine", tok, nil, 200))["Legal"]["status"]; st != "over" {
		t.Fatalf("reached: %v", st)
	}

	// the by-department report uses the same real offices (an agent that no longer exists is unassigned)
	_, raw := e.do("GET", api1+"/governance/reports/usage?by=department", tok, nil, nil)
	var rep governance.UsageReport
	if err := json.Unmarshal(raw, &rep); err != nil {
		t.Fatalf("%v: %s", err, raw)
	}
	cost := map[string]float64{}
	for _, r := range rep.Rows {
		cost[r.Label] = r.CostUSD
	}
	if cost["Legal"] != 8 || cost["General"] != 3 || cost[""] != 1 || strings.Contains(string(raw), "Ventas") {
		t.Fatalf("report by real department: %s", raw)
	}

	// a plain member neither sees nor edits; a member who leads Legal sees only Legal and still cannot edit
	plain := e.member(p.owner, "plain-budget@example.com", auth.RoleMember)
	e.json("GET", api1+"/governance/departments/mine", plain, nil, 403)
	e.json("PUT", api1+"/governance/departments/limit", plain, map[string]any{"department": p.dep, "monthly_usd": 99}, 403)
	lead := e.member(p.owner, "lead-budget@example.com", auth.RoleMember)
	e.json("PUT", api1+"/offices/"+p.dep+"/members/"+e.userID(lead), tok, map[string]any{"role": "lead"}, 200)
	lm := e.json("GET", api1+"/governance/departments/mine", lead, nil, 200)
	if gl := byName(lm); len(gl) != 1 || gl["Legal"] == nil || lm["can_edit"] != false {
		t.Fatalf("a leader sees only their office: %v", lm)
	}
	e.json("PUT", api1+"/governance/departments/limit", lead, map[string]any{"department": p.dep, "monthly_usd": 99}, 403)
	if adm.limits[p.dep] != 10 {
		t.Fatalf("the leader changed the budget: %v", adm.limits)
	}
}
