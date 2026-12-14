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

// «Nada sale sin aprobación» (P5): in a strict department every action that is not internal work needs a person, even
// for an agent at the highest level, with or without approval permissions; internal work and reading are not touched;
// another department keeps its level; and an unreadable switch goes towards a human.
func TestStrictDepartmentForcesApprovalAtAnyLevel(t *testing.T) {
	strict := map[string]bool{"legal-bot": true}
	for name, rules := range map[string]catalog.PackRules{
		"no rules":               {},
		"with the agent's perms": permsFor("legal-bot", policy.AgentPermissions{}),
	} {
		h := newHarness(t, toolRuntime(), nil)
		h.setRules(rules)
		svc := &application.PolicyService{Store: h.store, Cfg: application.DefaultConfig(),
			NothingLeaves: func(_ context.Context, _, agentID string) (bool, error) { return strict[agentID], nil }}
		legal := domain.Agent{ID: "legal-bot", Autonomy: "autonomous"}
		sales := domain.Agent{ID: "sales-bot", Autonomy: "autonomous"}
		for _, c := range []struct{ tool, action string }{{"email", "send"}, {"slack", "post_message"}, {"calendar", "schedule"}} {
			v := svc.Decide(context.Background(), application.PolicyInput{Agent: legal, Tool: c.tool, Action: c.action, Risk: "low"})
			if !v.NeedsApproval() {
				t.Errorf("%s: strict %s.%s must ask: %+v", name, c.tool, c.action, v)
			}
			if name == "no rules" && v.RuleID != application.RuleDeptNothingLeaves {
				t.Errorf("%s: rule = %s", name, v.RuleID)
			}
		}
		for _, c := range []struct{ tool, action string }{{"documents", "read"}, {"documents", "create"}} {
			if v := svc.Decide(context.Background(), application.PolicyInput{Agent: legal, Tool: c.tool, Action: c.action, Risk: "low"}); !v.Allowed() {
				t.Errorf("%s: internal work %s.%s is not touched: %+v", name, c.tool, c.action, v)
			}
		}
		if v := svc.Decide(context.Background(), application.PolicyInput{Agent: sales, Tool: "email", Action: "send", Risk: "low"}); v.RuleID == application.RuleDeptNothingLeaves {
			t.Errorf("%s: another department is not strict: %+v", name, v)
		}
	}
	h := newHarness(t, toolRuntime(), nil)
	svc := &application.PolicyService{Store: h.store, Cfg: application.DefaultConfig(),
		NothingLeaves: func(context.Context, string, string) (bool, error) { return false, errors.New("unreadable") }}
	if v := svc.Decide(context.Background(), application.PolicyInput{Agent: domain.Agent{ID: "x", Autonomy: "autonomous"}, Tool: "email", Action: "send", Risk: "low"}); !v.NeedsApproval() {
		t.Errorf("unknown rules go to a human: %+v", v)
	}
}
