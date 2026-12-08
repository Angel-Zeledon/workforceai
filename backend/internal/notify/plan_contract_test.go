package notify

import (
	"context"
	"testing"

	"aiworkforce/backend/internal/policy"
)

func TestPlansLimitsComeFromTheOrganizationsContract(t *testing.T) {
	ctx := context.Background()
	own := map[string]policy.OrgLimits{"corp": {Agents: 300, Seats: 900}}
	p := &Plans{Store: NewMemPlans(), OwnLimits: func(_ context.Context, org string) (policy.OrgLimits, bool, error) {
		l, ok := own[org]
		return l, ok, nil
	}}
	if _, err := p.Change(ctx, "corp", policy.PlanCorporate, "ctl"); err != nil {
		t.Fatal(err)
	}
	if _, err := p.Change(ctx, "small", policy.PlanPro, "t"); err != nil {
		t.Fatal(err)
	}
	if l := p.Limits(ctx, "corp"); l.ID != policy.PlanCorporate || l.MaxAgents != 300 || l.MaxSeats != 900 {
		t.Fatalf("corp: %+v", l)
	}
	pro, _ := policy.TierOf(policy.PlanPro)
	if l := p.Limits(ctx, "small"); l != pro {
		t.Fatalf("an organization without its own limits keeps the plan's: %+v", l)
	}
	if p.Resolve(ctx, "corp").Hard() || p.OrgCap(ctx, "corp") != 0 {
		t.Fatal("Corporativo has no hard AI cap")
	}
}
