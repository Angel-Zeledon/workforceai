package application_test

import (
	"context"
	"testing"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/policy"
)

func decideTask(p *application.PolicyService, task string, req application.ToolRequest) application.PolicyVerdict {
	return p.Decide(application.WithActor(context.Background(), "marta"), application.PolicyInput{
		Agent: domain.Agent{ID: "sales", Autonomy: "rules"}, Tool: req.Tool, Action: req.Action, Args: req.Args, Risk: "low", RequestedBy: "marta", TaskID: task})
}

// A rejected purchase never happened: it must not push the next one into a higher band.
func TestRejectedCommitmentsLeaveTheSplitWindow(t *testing.T) {
	p := newAuthorityPolicy(t)
	if v := decideTask(p, "t-a", buy(6000, "Acme")); v.ApproverKind != string(policy.ApproverDeptLead) {
		t.Fatalf("%+v", v)
	}
	// 6000 pending + 6000 = 12000: the budget owner's band
	if v := decideTask(p, "t-b", buy(6000, "Acme")); v.ApproverKind != string(policy.ApproverBudgetOwner) {
		t.Fatalf("pending counts: %+v", v)
	}
	// t-a is rejected: only t-b remains (6000), so the next 6000 is 12000 again; without t-b's rejection
	p.ForgetCommitments(context.Background(), application.DefaultConfig().OrgID, "t-a")
	p.ForgetCommitments(context.Background(), application.DefaultConfig().OrgID, "t-b")
	if v := decideTask(p, "t-c", buy(6000, "Acme")); v.ApproverKind != string(policy.ApproverDeptLead) {
		t.Fatalf("rejected commitments do not count: %+v", v)
	}
}

// Three levels in the matrix are three distinct approvals, not two.
func TestApprovalLevelsAboveTwo(t *testing.T) {
	m, is := policy.ParseAuthorityTable([][]string{
		{"Tipo", "Desde", "Hasta", "Moneda", "Aprobador", "Nivel"},
		{"Pago", "0", "", "MXN", "Líder del departamento", "1"},
		{"Pago", "0", "", "MXN", "Responsable del presupuesto", "2"},
		{"Pago", "0", "", "MXN", "Dirección", "3"},
	}, "MXN", policy.AuthorityLookup{})
	if policy.HasErrors(is) {
		t.Fatal(is)
	}
	h := newHarness(t, toolRuntime(), nil)
	h.setRules(gov(policy.Governance{Currency: "MXN", Authority: &m}))
	p := &application.PolicyService{Store: h.store, Cfg: application.DefaultConfig()}
	v := decideTask(p, "t-1", application.ToolRequest{Tool: "bank", Action: "make_payment", Args: map[string]any{"amount": 1000, "currency": "MXN", "supplier": "X"}})
	if v.RequiredApprovals != 3 {
		t.Fatalf("three levels, three approvals: %+v", v)
	}
	if len(v.Chain) != 3 || v.Chain[0].Kind != "dept_lead" || v.Chain[1].Kind != "budget_owner" || v.Chain[2].Kind != "direction" {
		t.Fatalf("each level names its own approver, in order: %+v", v.Chain)
	}
}
