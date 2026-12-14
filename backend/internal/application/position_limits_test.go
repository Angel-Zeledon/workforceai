package application_test

import (
	"context"
	"errors"
	"testing"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/domain"
)

// The limits of a position join the agent's own: the strictest always wins (position_limits.go).

func limitsFor(l application.PositionLimits, err error) application.PositionLimitsFunc {
	return func(context.Context, string, string) (application.PositionLimits, error) { return l, err }
}

func TestStrictestCeilingAndCap(t *testing.T) {
	for _, c := range []struct{ a, b, want string }{
		{"rules", "approve_each", "approve_each"}, {"approve_each", "rules", "approve_each"}, {"", "rules", "rules"}, {"rules", "", "rules"},
		{"autonomous", "suggest", "suggest"}, {"rules", "rules", "rules"},
	} {
		if got := application.StrictestCeiling(c.a, c.b); got != c.want {
			t.Errorf("StrictestCeiling(%q,%q) = %q, want %q", c.a, c.b, got, c.want)
		}
	}
	for _, c := range []struct{ a, b, want float64 }{{0, 5, 5}, {5, 0, 5}, {5, 3, 3}, {3, 5, 3}, {0, 0, 0}} {
		if got := application.StrictestCap(c.a, c.b); got != c.want {
			t.Errorf("StrictestCap(%v,%v) = %v, want %v", c.a, c.b, got, c.want)
		}
	}
}

func TestEffectiveCeilingIsTheStrictestOfSpecialtyAndPosition(t *testing.T) {
	ctx := context.Background()
	sales := domain.Agent{ID: "sales", Role: "sales"}         // specialty ceiling: rules
	analyst := domain.Agent{ID: "analyst", Role: "analyst"}   // specialty ceiling: autonomous
	var none application.PositionLimitsFunc                   // no positions at all
	if c, err := none.EffectiveCeiling(ctx, "o", sales); err != nil || c != "rules" {
		t.Fatalf("no position: %q %v", c, err)
	}
	if c, _ := limitsFor(application.PositionLimits{AutonomyCeiling: "approve_each"}, nil).EffectiveCeiling(ctx, "o", sales); c != "approve_each" {
		t.Fatalf("the position is stricter: %q", c)
	}
	if c, _ := limitsFor(application.PositionLimits{AutonomyCeiling: "autonomous"}, nil).EffectiveCeiling(ctx, "o", sales); c != "rules" {
		t.Fatalf("the specialty is stricter: %q", c)
	}
	if c, _ := limitsFor(application.PositionLimits{AutonomyCeiling: "rules"}, nil).EffectiveCeiling(ctx, "o", analyst); c != "rules" {
		t.Fatalf("a position lowers a free specialty: %q", c)
	}
	if c, err := limitsFor(application.PositionLimits{}, errors.New("down")).EffectiveCeiling(ctx, "o", analyst); err == nil || c != "suggest" {
		t.Fatalf("an unreadable position fails closed: %q %v", c, err)
	}
}

func TestPermissionsUseTheStrictestCeiling(t *testing.T) {
	svc, _ := permService(t)
	svc.PositionLimits = limitsFor(application.PositionLimits{AutonomyCeiling: "approve_each"}, nil)
	v, err := svc.View(as("owner-1", "owner"), "sales") // the specialty allows rules; its position does not
	if err != nil {
		t.Fatal(err)
	}
	if v.Ceiling != "approve_each" {
		t.Fatalf("ceiling shown = %s", v.Ceiling)
	}
	reasons := map[string]string{}
	for _, o := range v.Options {
		if !o.Allowed {
			reasons[o.Level] = o.Reason
		}
	}
	if reasons[application.LevelImportant] != "position_ceiling" || reasons[application.LevelAlone] != "role_ceiling" {
		t.Fatalf("reasons = %v", reasons)
	}
	if _, err := svc.ChooseLevel(as("owner-1", "owner"), "sales", application.LevelImportant); !errors.Is(err, domain.ErrForbidden) {
		t.Fatalf("the server refuses a level above the position's ceiling: %v", err)
	}
	if _, err := svc.ChooseLevel(as("owner-1", "owner"), "sales", application.LevelAskAll); err != nil {
		t.Fatalf("a level within both is fine: %v", err)
	}
	// the organization's default level is held at the ceiling of the position too
	svc.PositionLimits = limitsFor(application.PositionLimits{AutonomyCeiling: "suggest"}, nil)
	if _, err := svc.SetDefault(as("admin-1", "admin"), application.LevelImportant); err != nil {
		t.Fatal(err)
	}
	if err := svc.AdoptNew(context.Background(), "legal"); err != nil {
		t.Fatal(err)
	}
	// a position that starts its holders with its own level keeps the organization's default away
	svc2, h2 := permService(t)
	if _, err := svc2.SetDefault(as("admin-1", "admin"), application.LevelImportant); err != nil {
		t.Fatal(err)
	}
	svc2.PositionLimits = limitsFor(application.PositionLimits{DefaultLevel: "approve_each"}, nil)
	before, _ := h2.store.GetAgent(context.Background(), domain.DemoOrgID, "legal")
	if err := svc2.AdoptNew(context.Background(), "legal"); err != nil {
		t.Fatal(err)
	}
	if after, _ := h2.store.GetAgent(context.Background(), domain.DemoOrgID, "legal"); after.Autonomy != before.Autonomy {
		t.Fatalf("the organization's default must not override the position's: %s -> %s", before.Autonomy, after.Autonomy)
	}
}

func TestBudgetCapIsTheStrictestOfTheAgentAndItsPosition(t *testing.T) {
	h := newHarness(t, &fakeRuntime{plan: proposalPlan()}, nil)
	ctx := context.Background()
	b := h.orch.Budget()
	// the position alone caps the agent
	b.PositionLimits = limitsFor(application.PositionLimits{SpendCapUSD: 0.05}, nil)
	if _, ex, err := b.Reserve(ctx, "req-x", "sales", 0.06); err != nil || ex == nil || ex.Scope != domain.ScopeAgent || !near(ex.CapUSD, 0.05) {
		t.Fatalf("the position cap blocks: ex=%+v err=%v", ex, err)
	}
	if r, ex, _ := b.Reserve(ctx, "req-x", "sales", 0.04); ex != nil {
		t.Fatalf("within the cap: %v", ex)
	} else {
		r.Release()
	}
	// the agent's own cap is stricter than the position's
	if err := h.store.SetBudgetCap(ctx, domain.DemoOrgID, domain.ScopeAgent, "sales", 0.03); err != nil {
		t.Fatal(err)
	}
	if _, ex, _ := b.Reserve(ctx, "req-x", "sales", 0.04); ex == nil || !near(ex.CapUSD, 0.03) {
		t.Fatalf("the agent's cap is stricter: %+v", ex)
	}
	// and the position's is stricter than the agent's
	if err := h.store.SetBudgetCap(ctx, domain.DemoOrgID, domain.ScopeAgent, "sales", 1); err != nil {
		t.Fatal(err)
	}
	if _, ex, _ := b.Reserve(ctx, "req-x", "sales", 0.06); ex == nil || !near(ex.CapUSD, 0.05) {
		t.Fatalf("the position's cap is stricter: %+v", ex)
	}
	// another agent without position limits is untouched; an unknown position never blocks the call by itself
	b.PositionLimits = limitsFor(application.PositionLimits{}, errors.New("down"))
	if r, ex, _ := b.Reserve(ctx, "req-x", "sales", 0.5); ex != nil {
		t.Fatalf("unreadable position: only the agent's cap applies (1): %v", ex)
	} else {
		r.Release()
	}
	// the ceiling an agent cap cannot usefully pass includes the position's
	b.PositionLimits = limitsFor(application.PositionLimits{SpendCapUSD: 0.05}, nil)
	if c := b.AgentCeiling(ctx, "sales"); !near(c, 0.05) {
		t.Fatalf("agent ceiling = %v", c)
	}
	// the budget status shows the cap in force
	st, err := b.Status(ctx)
	if err != nil {
		t.Fatal(err)
	}
	for _, a := range st.Agents {
		if a.AgentID == "sales" && !near(a.CapUSD, 0.05) {
			t.Fatalf("status cap = %v", a.CapUSD)
		}
	}
}
