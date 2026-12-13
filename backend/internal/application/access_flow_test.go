package application_test

import (
	"context"
	"errors"
	"testing"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/catalog"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/policy"
)

func accessSvc(t *testing.T, g policy.Governance, kinds map[string]string) *application.PolicyService {
	t.Helper()
	h := newHarness(t, toolRuntime(), nil)
	h.setRules(catalog.PackRules{AlwaysApprove: []string{}, Governance: &g})
	svc := &application.PolicyService{Store: h.store, Cfg: application.DefaultConfig()}
	svc.SetRequesterResolver(func(_ context.Context, _, user string, _ domain.Agent) (policy.Requester, error) {
		if user == "boom" {
			return policy.Requester{}, errors.New("directory down")
		}
		return policy.Requester{ID: user, Roles: []string{"member"}, Kind: kinds[user], DeptPath: []string{"root", "fin"}}, nil
	})
	return svc
}

func TestAccessRulesGateActionsAndReads(t *testing.T) {
	g := policy.Governance{
		KnownDomains: []string{"acme.com"}, // an older broad rule: acme.com is a known recipient
		AccessRules: []policy.AccessRule{
			{ID: "no-contractor-write", Effect: policy.EffectDeny, When: policy.AccessWhen{Kinds: []string{"contractor"}, Classes: []policy.CapClass{policy.ClassWrite, policy.ClassDestructive}}},
			{ID: "no-contractor-hr-read", Effect: policy.EffectDeny, Tool: "hris", When: policy.AccessWhen{Kinds: []string{"contractor"}, Classes: []policy.CapClass{policy.ClassRead}}},
		}}
	svc := accessSvc(t, g, map[string]string{"carla": "contractor", "emma": "employee"})
	ag := domain.Agent{ID: "ops", Autonomy: "autonomous"}
	in := func(user, tool, action string) application.PolicyInput {
		return application.PolicyInput{Agent: ag, Tool: tool, Action: action, RequestedBy: user, Args: map[string]any{"to": "bob@acme.com"}}
	}
	ctx := context.Background()
	if v := svc.Decide(ctx, in("carla", "email", "send")); !v.Denied() || v.RuleID != "access:no-contractor-write" {
		t.Fatalf("contractor write: %+v", v)
	}
	if v := svc.Decide(ctx, in("emma", "email", "send")); v.Denied() {
		t.Fatalf("employee write: %+v", v)
	}
	// reads
	if v := svc.DecideRead(ctx, in("carla", "hris", "read_salaries")); !v.Denied() {
		t.Fatalf("contractor read of hris: %+v", v)
	}
	if v := svc.DecideRead(ctx, in("carla", "docs", "read_file")); v.Denied() {
		t.Fatalf("contractor read of docs: %+v", v)
	}
	if v := svc.DecideRead(ctx, in("emma", "hris", "read_salaries")); v.Denied() {
		t.Fatalf("employee read of hris: %+v", v)
	}
	// nobody behind the call (a schedule): person conditions do not apply
	if v := svc.Decide(ctx, in("", "email", "send")); v.Denied() {
		t.Fatalf("anonymous: %+v", v)
	}
	// the directory is down: fail towards supervision
	if v := svc.Decide(ctx, in("boom", "email", "send")); !v.Denied() {
		t.Fatalf("unreadable person: %+v", v)
	}
	// explain
	ex := svc.Explain(ctx, in("carla", "email", "send"), false)
	if !ex.Verdict.Denied() || len(ex.Access.Evals) != 2 || ex.Requester.Kind != "contractor" || ex.Class != policy.ClassWrite {
		t.Fatalf("%+v", ex)
	}
}

func TestReadFastPathWithoutAccessRules(t *testing.T) {
	svc := accessSvc(t, policy.Governance{DenyActions: []string{"hire"}}, nil)
	for i := 0; i < 5; i++ {
		if v := svc.DecideRead(context.Background(), application.PolicyInput{Agent: domain.Agent{ID: "a"}, Tool: "docs", Action: "read", RequestedBy: "emma"}); v.Effect != "allow" || v.Source != "baseline" {
			t.Fatalf("%+v", v)
		}
	}
}

// An approved request is re-checked at execution time: a deny rule added while it waited still stops it.
func TestRecheckHonoursNewDenyRule(t *testing.T) {
	g := policy.Governance{AccessRules: []policy.AccessRule{{ID: "late", Effect: policy.EffectDeny, When: policy.AccessWhen{Kinds: []string{"contractor"}}, Tool: "email"}}}
	svc := accessSvc(t, g, map[string]string{"carla": "contractor"})
	v := svc.Recheck(context.Background(), application.PolicyInput{Agent: domain.Agent{ID: "ops", Autonomy: "autonomous"}, Tool: "email", Action: "send", RequestedBy: "carla"}, "ap1", []string{"boss"})
	if !v.Denied() || v.RuleID != "access:late" {
		t.Fatalf("%+v", v)
	}
}
