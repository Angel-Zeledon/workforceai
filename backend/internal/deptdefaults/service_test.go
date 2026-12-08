package deptdefaults

import (
	"context"
	"errors"
	"testing"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/offices"
	"aiworkforce/backend/internal/overrides"
)

const org = "org-a"

type fakeAgents struct{ agents map[string]domain.Agent }

func (f *fakeAgents) GetAgent(_ context.Context, _, id string) (domain.Agent, error) {
	a, ok := f.agents[id]
	if !ok {
		return domain.Agent{}, domain.ErrNotFound
	}
	return a, nil
}

func (f *fakeAgents) SetLevel(_ context.Context, _, id, level, _ string) error {
	a := f.agents[id]
	a.Autonomy = level
	f.agents[id] = a
	return nil
}

type env struct {
	svc    *Service
	ctx    context.Context
	agents *fakeAgents
	ovr    *overrides.MemStore
	audit  []string
}

var (
	direction = Actor{ID: "u-owner", Admin: true}
	leader    = Actor{ID: "u-marta"}
	outsider  = Actor{ID: "u-luis"}
)

func newEnv(t *testing.T) *env {
	t.Helper()
	depts := []offices.Dept{{ID: "d-legal", Name: "Legal", HeadUser: "u-marta"}, {ID: "d-ventas", Name: "Ventas", HeadUser: "u-ana"}}
	place := map[string]string{"u-marta": "d-legal", "u-ana": "d-ventas", "u-luis": "d-ventas"}
	agentDept := map[string]string{"elena": "d-legal", "hugo": "d-legal", "rita": "d-legal", "vera": "d-ventas"}
	people := []offices.Person{{UserID: "u-owner", Name: "Dueña", Admin: true}, {UserID: "u-marta", Name: "Marta"}, {UserID: "u-ana", Name: "Ana"}, {UserID: "u-luis", Name: "Luis"}}
	refs := []offices.AgentRef{{ID: "elena", Name: "Elena"}, {ID: "hugo", Name: "Hugo"}, {ID: "rita", Name: "Rita"}, {ID: "vera", Name: "Vera"}}
	off := offices.New(offices.Config{Store: offices.NewMemStore(), TTL: 1,
		Departments: func(context.Context, string) ([]offices.Dept, error) { return depts, nil },
		Placements:  func(context.Context, string) (map[string]string, error) { return place, nil },
		AgentDepts:  func(context.Context, string) (map[string]string, error) { return agentDept, nil },
		People:      func(context.Context, string) ([]offices.Person, error) { return people, nil },
		Agents:      func(context.Context, string) ([]offices.AgentRef, error) { return refs, nil }})
	ctx := application.WithOrg(context.Background(), org)
	for _, d := range []string{"d-legal", "d-ventas"} {
		if _, err := off.Enable(ctx, org, offices.Viewer{UserID: "u-owner", Admin: true}, d, offices.Open); err != nil {
			t.Fatal(err)
		}
	}
	e := &env{ctx: ctx, ovr: overrides.NewMemStore(), agents: &fakeAgents{agents: map[string]domain.Agent{
		"elena": {ID: "elena", Name: "Elena", Role: "analyst", Autonomy: "rules"},
		"hugo":  {ID: "hugo", Name: "Hugo", Role: "analyst", Autonomy: "rules"},
		"rita":  {ID: "rita", Name: "Rita", Role: "analyst", Autonomy: "autonomous"}, // set by hand before values were tracked
		"vera":  {ID: "vera", Name: "Vera", Role: "analyst", Autonomy: "rules"},
	}}}
	e.svc = New(Config{Store: NewMemStore(), Model: off.Model, Overrides: e.ovr, OrgID: org,
		AgentCap: func(context.Context, string, string) float64 { return 0 },
		Audit:    func(_ context.Context, _, _, action, _ string, _ map[string]any) { e.audit = append(e.audit, action) }})
	e.svc.SetAgents(e.agents)
	return e
}

func ptr[T any](v T) *T { return &v }

func TestOnlyDirectionLoosensAndALeaderOnlyTightens(t *testing.T) {
	e := newEnv(t)
	if _, _, err := e.svc.Put(e.ctx, direction, "d-legal", Input{DefaultLevel: ptr("rules"), SpendCapUSD: ptr(50.0)}, false); err != nil {
		t.Fatal(err)
	}
	// the leader tightens: lower level, lower cap, switch on
	if _, _, err := e.svc.Put(e.ctx, leader, "d-legal", Input{DefaultLevel: ptr("approve_each"), SpendCapUSD: ptr(20.0), NothingLeaves: ptr(true)}, false); err != nil {
		t.Fatalf("tightening: %v", err)
	}
	// but never loosens: higher level, higher or no cap, switch off
	for name, in := range map[string]Input{
		"higher level": {DefaultLevel: ptr("rules")},
		"clear level":  {DefaultLevel: ptr("")},
		"higher cap":   {SpendCapUSD: ptr(30.0)},
		"no cap":       {SpendCapUSD: ptr(0.0)},
		"switch off":   {NothingLeaves: ptr(false)},
	} {
		_, _, err := e.svc.Put(e.ctx, leader, "d-legal", in, false)
		if CodeOf(err) != "limits_only_down" || !errors.Is(err, domain.ErrForbidden) {
			t.Errorf("%s: %v", name, err)
		}
	}
	// the direction can loosen
	d, _, err := e.svc.Put(e.ctx, direction, "d-legal", Input{DefaultLevel: ptr("autonomous"), NothingLeaves: ptr(false)}, false)
	if err != nil || d.DefaultLevel != "autonomous" || d.NothingLeaves {
		t.Fatalf("direction: %+v %v", d, err)
	}
	// a leader of another department, or somebody else, does not even see the rules
	if _, _, err := e.svc.Put(e.ctx, leader, "d-ventas", Input{NothingLeaves: ptr(true)}, false); CodeOf(err) != "forbidden" {
		t.Errorf("another department's leader: %v", err)
	}
	if _, err := e.svc.Get(e.ctx, outsider, "d-legal"); CodeOf(err) != "forbidden" {
		t.Errorf("a member: %v", err)
	}
	if !contains(e.audit, "office.defaults_updated") {
		t.Error("changes are audited")
	}
}

func contains(l []string, s string) bool {
	for _, x := range l {
		if x == s {
			return true
		}
	}
	return false
}

func TestImpactCountsWhoFollowsAndWhoKeepsTheirOwn(t *testing.T) {
	e := newEnv(t)
	// hugo has an own level (marked); rita has one set by hand before tracking (autonomous != what it inherits);
	// elena follows the specialty/company
	_ = e.ovr.Set(e.ctx, org, "hugo", overrides.SettingLevel, "u-marta")
	e.agents.agents["hugo"] = withLevel(e.agents.agents["hugo"], "suggest")
	e.agents.agents["elena"] = withLevel(e.agents.agents["elena"], "rules")
	e.svc.cfg.CompanyLevel = func(context.Context, string) string { return "rules" }

	_, imp, err := e.svc.Put(e.ctx, direction, "d-legal", Input{DefaultLevel: ptr("approve_each")}, true)
	if err != nil {
		t.Fatal(err)
	}
	s := imp.Summarize()
	if s.AgentsChanging != 1 || s.AgentsKept != 2 {
		t.Fatalf("1 follows, 2 keep their own: %+v", s)
	}
	if s.Changing[0].AgentID != "elena" || s.Changing[0].To != "approve_each" {
		t.Fatalf("changing = %+v", s.Changing)
	}
	if e.agents.agents["elena"].Autonomy != "rules" {
		t.Fatal("a dry run changes nothing")
	}
	// saving applies it to the follower only
	if _, _, err := e.svc.Put(e.ctx, direction, "d-legal", Input{DefaultLevel: ptr("approve_each")}, false); err != nil {
		t.Fatal(err)
	}
	if e.agents.agents["elena"].Autonomy != "approve_each" || e.agents.agents["hugo"].Autonomy != "suggest" || e.agents.agents["rita"].Autonomy != "autonomous" {
		t.Fatalf("levels: %+v", e.agents.agents)
	}
	if e.agents.agents["vera"].Autonomy != "rules" {
		t.Fatal("another department is untouched")
	}
	// a position with its own starting level is more specific than the department
	e.svc.cfg.Position = func(_ context.Context, _, id string) (application.PositionLimits, error) {
		if id == "elena" {
			return application.PositionLimits{DefaultLevel: "rules"}, nil
		}
		return application.PositionLimits{}, nil
	}
	_, imp, _ = e.svc.Put(e.ctx, direction, "d-legal", Input{DefaultLevel: ptr("suggest")}, true)
	var byPosition int
	for _, k := range imp.Kept {
		if k.AgentID == "elena" && k.Reason == overrides.ReasonPosition {
			byPosition++
		}
	}
	if byPosition != 1 {
		t.Fatalf("the position wins: %+v", imp.Kept)
	}
}

func TestStrictSwitchAndCapReachEveryAgentOfTheDepartment(t *testing.T) {
	e := newEnv(t)
	if _, imp, err := e.svc.Put(e.ctx, direction, "d-legal", Input{NothingLeaves: ptr(true), SpendCapUSD: ptr(25.0)}, true); err != nil || imp.AgentsChanging() != 3 {
		t.Fatalf("dry run: %+v %v", imp, err)
	}
	if on, _ := e.svc.NothingLeaves(e.ctx, org, "elena"); on {
		t.Fatal("not saved yet")
	}
	if _, _, err := e.svc.Put(e.ctx, direction, "d-legal", Input{NothingLeaves: ptr(true), SpendCapUSD: ptr(25.0)}, false); err != nil {
		t.Fatal(err)
	}
	if on, err := e.svc.NothingLeaves(e.ctx, org, "elena"); err != nil || !on {
		t.Fatalf("legal is strict: %v %v", on, err)
	}
	if c, _ := e.svc.SpendCap(e.ctx, org, "hugo"); c != 25 {
		t.Fatalf("cap = %v", c)
	}
	if on, _ := e.svc.NothingLeaves(e.ctx, org, "vera"); on {
		t.Fatal("ventas is normal")
	}
	if c, _ := e.svc.SpendCap(e.ctx, org, "vera"); c != 0 {
		t.Fatalf("ventas cap = %v", c)
	}
}

func TestValidation(t *testing.T) {
	e := newEnv(t)
	for name, in := range map[string]Input{"level": {DefaultLevel: ptr("todo")}, "negative": {SpendCapUSD: ptr(-1.0)}, "huge": {SpendCapUSD: ptr(1e12)}} {
		if _, _, err := e.svc.Put(e.ctx, direction, "d-legal", in, false); !errors.Is(err, domain.ErrInvalid) {
			t.Errorf("%s: %v", name, err)
		}
	}
	if _, _, err := e.svc.Put(e.ctx, Actor{ID: "agent:x", Admin: true}, "d-legal", Input{}, false); CodeOf(err) != "humans_only" {
		t.Errorf("an agent never sets rules: %v", err)
	}
	if _, _, err := e.svc.Put(e.ctx, direction, "general", Input{}, false); !errors.Is(err, domain.ErrNotFound) {
		t.Errorf("General is not a department: %v", err)
	}
}

func withLevel(a domain.Agent, level string) domain.Agent { a.Autonomy = level; return a }
