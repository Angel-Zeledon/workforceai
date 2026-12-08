package trust_test

import (
	"context"
	"errors"
	"fmt"
	"testing"
	"time"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/trust"
)

// promoted brings data_analyst to a pending promotion and returns its proposal id.
func (f *fixture) pendingPromotion() string {
	f.t.Helper()
	const a = "data_analyst"
	f.eval(a)
	f.clk.add(15 * day)
	f.decide(a, domain.ApprovalApproved, "low", 20)
	f.strong()
	v := f.eval(a)
	if v.Pending == nil || v.Pending.Kind != trust.KindPromotion {
		f.t.Fatalf("setup: no promotion pending: %+v", v.Assessment)
	}
	return v.Pending.ID
}

// Rule 3: the promotion is accepted by someone who is neither the agent's responsible nor a person who wrote the cases.
func TestPromotionNeedsAnIndependentReviewer(t *testing.T) {
	f := newFixture(t)
	id := f.pendingPromotion()
	for who, name := range map[string]string{"lead-1": "the responsible", "writer": "the person who wrote the cases"} {
		_, err := f.svc.Accept(application.WithActor(f.ctx, who), id, "")
		if !errors.Is(err, trust.ErrNotIndependent) || !errors.Is(err, domain.ErrForbidden) {
			t.Fatalf("%s must not accept: %v", name, err)
		}
	}
	if f.level("data_analyst") != trust.LevelApproveEach || f.audits("trust.decision_refused") != 2 {
		t.Fatal("refusals change nothing and are audited")
	}
	// the responsible at the time of the proposal stays excluded even if the responsible changed since
	f.resp = "lead-2"
	if _, err := f.svc.Accept(application.WithActor(f.ctx, "lead-1"), id, ""); !errors.Is(err, trust.ErrNotIndependent) {
		t.Fatalf("the former responsible: %v", err)
	}
	// somebody of the direction who is neither accepts
	if p, err := f.svc.Accept(application.WithActor(f.ctx, "direction-1"), id, ""); err != nil || p.Status != trust.StatusAccepted {
		t.Fatalf("independent reviewer: %+v %v", p, err)
	}
	if f.level("data_analyst") != trust.LevelRules {
		t.Fatal("accepted")
	}
}

// Rule 5: after a promotion a rejected action suggests lowering the level, and the suggestion goes to the responsible,
// who may accept it even without an administrator role (lowering only adds review).
func TestRejectionAfterPromotionSuggestsDemotionToTheResponsible(t *testing.T) {
	f := newFixture(t)
	id := f.pendingPromotion()
	if _, err := f.svc.Accept(application.WithActor(f.ctx, "direction-1"), id, ""); err != nil {
		t.Fatal(err)
	}
	const a = "data_analyst"
	if v := f.eval(a); v.Recommendation == trust.RecDemote {
		t.Fatalf("nothing happened yet: %s", v.Recommendation)
	}
	f.decide(a, domain.ApprovalRejected, "low", 1)
	v := f.eval(a)
	if v.Recommendation != trust.RecDemote || v.Pending == nil || v.Pending.Kind != trust.KindDemotion || v.Pending.Auto {
		t.Fatalf("suggested demotion: %+v", v.Pending)
	}
	if v.Pending.Evidence.Responsible != "lead-1" || v.Pending.Reasons[0] != trust.TrigRejectedAfterPromotion {
		t.Fatalf("addressed to the responsible: %+v", v.Pending)
	}
	if f.level(a) != trust.LevelRules {
		t.Fatal("a suggestion never changes the level")
	}
	member := application.WithActorRole(application.WithActor(f.ctx, "lead-1"), "member")
	if !f.svc.MayDecideProposal(member, *v.Pending) || f.svc.MayDecideProposal(application.WithActorRole(application.WithActor(f.ctx, "someone"), "member"), *v.Pending) {
		t.Fatal("only the responsible of the agent may decide it without the admin role")
	}
	if _, err := f.svc.Accept(member, v.Pending.ID, ""); err != nil {
		t.Fatalf("the responsible accepts the demotion: %v", err)
	}
	if f.level(a) != trust.LevelApproveEach {
		t.Fatal("lowered")
	}
}

// Rule 5, regression: a failed case of a test run after the promotion suggests the demotion.
func TestFailedRegressionCaseAfterPromotionSuggestsDemotion(t *testing.T) {
	f := newFixture(t)
	id := f.pendingPromotion()
	if _, err := f.svc.Accept(application.WithActor(f.ctx, "direction-1"), id, ""); err != nil {
		t.Fatal(err)
	}
	f.clk.add(time.Hour)
	f.test = &trust.EmployeeTest{RunID: "etr_reg", Score: 95, Passed: 19, Failed: 1, Total: 20, Real: 6, At: f.clk.now()}
	v := f.eval("data_analyst")
	if v.Recommendation != trust.RecDemote || v.Pending == nil || v.Pending.Reasons[0] != trust.TrigRegression {
		t.Fatalf("regression: %s %+v", v.Recommendation, v.Pending)
	}
}

// Rule 4: approvals decided in seconds are flagged and left out of the evidence.
func TestHastyApprovalsDoNotCountAsEvidence(t *testing.T) {
	f := newFixture(t)
	const a = "data_analyst"
	f.eval(a)
	f.clk.add(time.Second)
	for i := 0; i < 12; i++ {
		at := f.clk.now()
		hasty := i < 8 // 8 decided 2 s after they were asked, 4 after half a minute
		asked := at.Add(-30 * time.Second)
		if hasty {
			asked = at.Add(-2 * time.Second)
		}
		_ = f.mem.CreateApproval(context.Background(), f.org, domain.Approval{ID: fmt.Sprintf("h-%d", i), AgentID: a, Action: "send", Risk: "low",
			Status: domain.ApprovalApproved, CreatedAt: asked, ResolvedAt: &at})
	}
	v := f.eval(a)
	if v.Counts.Approved != 4 || v.Counts.Hasty != 8 {
		t.Fatalf("counts: %+v", v.Counts)
	}
	// the organization may raise the threshold
	if _, err := f.svc.SetSettings(f.ctx, trust.Settings{MinCases: 20, ShadowTasks: 20, HastySeconds: 60}); err != nil {
		t.Fatal(err)
	}
	if v = f.eval(a); v.Counts.Approved != 0 || v.Counts.Hasty != 12 {
		t.Fatalf("counts with 60 s: %+v", v.Counts)
	}
}

// Rule 1: the organization may ask for more cases, never fewer than 20.
func TestSettingsCannotLowerTheFloors(t *testing.T) {
	f := newFixture(t)
	for _, bad := range []trust.Settings{{MinCases: 19, ShadowTasks: 20, HastySeconds: 5}, {MinCases: 20, ShadowTasks: 5, HastySeconds: 5}, {MinCases: 20, ShadowTasks: 20, HastySeconds: 600}} {
		if _, err := f.svc.SetSettings(f.ctx, bad); !errors.Is(err, domain.ErrInvalid) {
			t.Fatalf("%+v: %v", bad, err)
		}
	}
	if s, err := f.svc.SetSettings(f.ctx, trust.Settings{MinCases: 40, ShadowTasks: 30, HastySeconds: 8}); err != nil || s.MinCases != 40 {
		t.Fatalf("raise: %+v %v", s, err)
	}
	if m := f.svc.Methodology(f.ctx); m.MinCases != 40 || m.ShadowTasks != 30 || m.HastySeconds != 8 {
		t.Fatalf("methodology: %+v", m)
	}
	// with 40 required, the 20-case test no longer promotes
	f.eval("data_analyst")
	f.clk.add(15 * day)
	f.decide("data_analyst", domain.ApprovalApproved, "low", 20)
	f.strong()
	if v := f.eval("data_analyst"); v.Recommendation == trust.RecPromote {
		t.Fatalf("20 cases under a 40-case rule: %s", v.Recommendation)
	}
}
