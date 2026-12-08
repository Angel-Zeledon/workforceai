package offices

import (
	"context"
	"slices"
	"testing"
	"time"

	"aiworkforce/backend/internal/domain"
)

// doaFix is a corporate with a department tree: Finanzas (leader Fina) > Cuentas por pagar (nobody leads) >
// Proveedores nacionales (nobody leads). Luis works in Proveedores nacionales; Bruno is its budget owner; the owner of the
// organization is the direction.
func doaFix(t *testing.T) (*fixture, ApprovalPolicy, *time.Time) {
	t.Helper()
	f := newFix(t)
	f.depts = []Dept{{ID: "d-fin", Name: "Finanzas", HeadUser: "u-fina"}, {ID: "d-ap", Name: "Cuentas por pagar", ParentID: "d-fin"},
		{ID: "d-prov", Name: "Proveedores nacionales", ParentID: "d-ap"}}
	f.place = map[string]string{"u-fina": "d-fin", "u-luis": "d-prov", "u-bruno": "d-prov"}
	f.agentDept = map[string]string{"a-prov": "d-prov", "a-ap": "d-ap", "a-fin": "d-fin"}
	f.people = []Person{{UserID: "u-owner", Name: "Dueña", Admin: true}, {UserID: "u-fina", Name: "Fina"}, {UserID: "u-luis", Name: "Luis"},
		{UserID: "u-bruno", Name: "Bruno"}, {UserID: "u-pos", Name: "Paz"}}
	f.agents = []AgentRef{{ID: "a-prov", Name: "Prov"}, {ID: "a-ap", Name: "AP"}, {ID: "a-fin", Name: "Fin"}}
	f.enable(t, "d-fin", Open)
	f.enable(t, "d-ap", Open)
	f.enable(t, "d-prov", Open)
	clock := time.Date(2026, 12, 7, 10, 0, 0, 0, time.UTC) // a Monday
	p := ApprovalPolicy{Svc: f.svc, Now: func() time.Time { return clock },
		BudgetOwners:    func(context.Context, string) (map[string]string, error) { return map[string]string{"d-prov": "u-bruno"}, nil },
		PositionHolders: func(_ context.Context, _, id string) ([]string, error) { return map[string][]string{"pos-1": {"u-pos"}}[id], nil }}
	return f, p, &clock
}

func pending(kind, ref string) domain.Approval {
	return domain.Approval{ID: "ap-1", AgentID: "a-prov", Status: domain.ApprovalPending, RequestedBy: "u-luis", NoSelfApproval: true,
		CreatedAt: time.Date(2026, 12, 7, 10, 0, 0, 0, time.UTC), ApproverKind: kind, ApproverRef: ref, DeadlineHours: 24, Levels: 2}
}

func ids(t *testing.T, p ApprovalPolicy, a domain.Approval) []string {
	t.Helper()
	got := slices.Clone(p.Approvers(context.Background(), org, a))
	slices.Sort(got)
	return got
}

// A department without a leader goes UP the tree to the leader of the department above, not to the platform admins.
func TestApproversGoUpTheDepartmentTree(t *testing.T) {
	ctx := context.Background()
	_, p, _ := doaFix(t)
	a := pending("", "")
	if got := ids(t, p, a); !slices.Equal(got, []string{"u-fina"}) {
		t.Fatalf("Proveedores nacionales has no leader: its approvals go to the leader of Finanzas, got %v", got)
	}
	if ok, _ := p.CanDecide(ctx, org, "u-owner", a); ok {
		t.Fatal("an administrator must not decide a business approval only because they are an administrator")
	}
	if ok, _ := p.CanDecide(ctx, org, "u-fina", a); !ok {
		t.Fatal("the leader above decides")
	}
	if !p.Sees(ctx, org, "u-fina", a) {
		t.Fatal("whoever the chain names sees what they decide")
	}
}

// Budget owner first, then the leaders up the tree, the direction last.
func TestApproverBudgetOwnerThenTree(t *testing.T) {
	_, p, now := doaFix(t)
	a := pending("budget_owner", "")
	a.Levels = 3
	if got := ids(t, p, a); !slices.Equal(got, []string{"u-bruno"}) {
		t.Fatalf("level 0 = the budget owner, got %v", got)
	}
	*now = now.Add(25 * time.Hour) // Tuesday 11:00: one deadline passed
	if got := ids(t, p, a); !slices.Equal(got, []string{"u-bruno", "u-fina"}) {
		t.Fatalf("level 1 adds the leader above, got %v", got)
	}
	*now = now.Add(24 * time.Hour)
	if got := ids(t, p, a); !slices.Equal(got, []string{"u-bruno", "u-fina", "u-owner"}) {
		t.Fatalf("level 2 adds the direction, got %v", got)
	}
}

// Escalation counts business hours: the weekend does not run the clock.
func TestEscalationCountsBusinessHours(t *testing.T) {
	_, p, now := doaFix(t)
	a := pending("", "")
	a.CreatedAt = time.Date(2026, 12, 4, 12, 0, 0, 0, time.UTC) // Friday noon
	*now = time.Date(2026, 12, 7, 11, 0, 0, 0, time.UTC)        // Monday 11:00 = 12 h + 11 h = 23 business hours
	if got := ids(t, p, a); !slices.Equal(got, []string{"u-fina"}) {
		t.Fatalf("23 business hours: not escalated yet, got %v", got)
	}
	*now = time.Date(2026, 12, 7, 13, 0, 0, 0, time.UTC) // 25 business hours
	if got := ids(t, p, a); !slices.Equal(got, []string{"u-fina", "u-owner"}) {
		t.Fatalf("25 business hours: the direction joins, got %v", got)
	}
	// a rule's own deadline
	a.DeadlineHours = 48
	if got := ids(t, p, a); !slices.Equal(got, []string{"u-fina"}) {
		t.Fatalf("48 h deadline: still the leader, got %v", got)
	}
}

// The stored level never goes back, and it never passes the last group.
func TestEscalationLevelStored(t *testing.T) {
	_, p, _ := doaFix(t)
	a := pending("", "")
	a.EscalationLevel = 1
	if got := ids(t, p, a); !slices.Equal(got, []string{"u-fina", "u-owner"}) {
		t.Fatalf("stored level 1, got %v", got)
	}
	a.EscalationLevel = 9
	if got := ids(t, p, a); !slices.Equal(got, []string{"u-fina", "u-owner"}) {
		t.Fatalf("level capped to the last group, got %v", got)
	}
	if n := p.Levels(context.Background(), org, a); n != 2 {
		t.Fatalf("levels = %d, want 2 (leader above, direction)", n)
	}
}

// The one who asks does not approve: the leader who is the requester is skipped, the request goes one level up.
func TestSegregationOfDutiesSkipsTheRequester(t *testing.T) {
	ctx := context.Background()
	_, p, _ := doaFix(t)
	a := pending("", "")
	a.RequestedBy = "u-fina"
	if got := ids(t, p, a); !slices.Equal(got, []string{"u-owner"}) {
		t.Fatalf("the leader asked: the direction decides, got %v", got)
	}
	if ok, _ := p.CanDecide(ctx, org, "u-fina", a); ok {
		t.Fatal("the requester cannot decide")
	}
	a.NoSelfApproval = false // turned off by the direction
	if got := ids(t, p, a); !slices.Equal(got, []string{"u-fina"}) {
		t.Fatalf("with maker-checker off the leader decides, got %v", got)
	}
}

// A person or a position as approver; the chain above still catches it.
func TestApproverPersonAndPosition(t *testing.T) {
	_, p, _ := doaFix(t)
	if got := ids(t, p, pending("person", "u-bruno")); !slices.Equal(got, []string{"u-bruno"}) {
		t.Fatalf("person = %v", got)
	}
	if got := ids(t, p, pending("position", "pos-1")); !slices.Equal(got, []string{"u-pos"}) {
		t.Fatalf("position = %v", got)
	}
	// the position nobody holds: the approval goes on to the leader above
	if got := ids(t, p, pending("position", "pos-none")); !slices.Equal(got, []string{"u-fina"}) {
		t.Fatalf("empty position = %v", got)
	}
	// the parent leader skips the department itself
	if got := ids(t, p, pending("parent_lead", "")); !slices.Equal(got, []string{"u-fina"}) {
		t.Fatalf("parent lead = %v", got)
	}
	if got := ids(t, p, pending("direction", "")); !slices.Equal(got, []string{"u-owner"}) {
		t.Fatalf("direction = %v", got)
	}
}

// The decision records what let the person decide.
func TestAuthorityOfADecision(t *testing.T) {
	_, p, _ := doaFix(t)
	a := pending("budget_owner", "")
	a.Levels = 3
	if got := p.Authority(context.Background(), org, "u-bruno", a); got != "budget_owner@0" {
		t.Fatalf("authority = %q", got)
	}
	if got := p.Authority(context.Background(), org, "u-owner", a); got != "direction@2" {
		t.Fatalf("authority = %q", got)
	}
	if got := p.Authority(context.Background(), org, "u-luis", a); got != "" {
		t.Fatalf("a stranger has no authority: %q", got)
	}
}
