package application_test

import (
	"context"
	"strings"
	"testing"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/policy"
)

func authorityRules() policy.Governance {
	m, is := policy.ParseAuthorityTable([][]string{
		{"Tipo", "Desde", "Hasta", "Moneda", "Aprobador", "Nivel"},
		{"Compra", "0", "10000", "MXN", "Líder del departamento", "1"},
		{"Compra", "10000.01", "100000", "MXN", "Responsable del presupuesto", "1"},
		{"Compra", "100000.01", "", "MXN", "Dirección", "1"},
		{"Pago", "0", "50000", "MXN", "Líder del departamento", "1"},
		{"Pago", "50000.01", "", "MXN", "Responsable del presupuesto", "1"},
		{"Pago", "50000.01", "", "MXN", "Dirección", "2"},
	}, "MXN", policy.AuthorityLookup{})
	if policy.HasErrors(is) {
		panic(is)
	}
	return policy.Governance{Currency: "MXN", Authority: &m}
}

func decide(t *testing.T, p *application.PolicyService, who string, req application.ToolRequest) application.PolicyVerdict {
	t.Helper()
	return p.Decide(application.WithActor(context.Background(), who), application.PolicyInput{
		Agent: domain.Agent{ID: "sales", Autonomy: "rules"}, Tool: req.Tool, Action: req.Action, Args: req.Args, Risk: "low", RequestedBy: who, TaskID: "t-1"})
}

func newAuthorityPolicy(t *testing.T) *application.PolicyService {
	t.Helper()
	h := newHarness(t, toolRuntime(), nil)
	h.setRules(gov(authorityRules()))
	return &application.PolicyService{Store: h.store, Cfg: application.DefaultConfig()}
}

func buy(amount float64, supplier string) application.ToolRequest {
	return application.ToolRequest{Tool: "erp", Action: "create_purchase_order", Args: map[string]any{"amount": amount, "currency": "MXN", "supplier": supplier}}
}

func TestAuthorityMatrixNamesTheApproverOfTheBand(t *testing.T) {
	p := newAuthorityPolicy(t)
	v := decide(t, p, "marta", buy(5000, "Acme"))
	if !v.NeedsApproval() || v.ApproverKind != string(policy.ApproverDeptLead) || v.RuleID != "org.authority_matrix" {
		t.Fatalf("a small purchase is the leader's: %+v", v)
	}
	if !strings.Contains(v.Reason, "fila 2") {
		t.Fatalf("explains which row of the sheet: %q", v.Reason)
	}
	v = decide(t, p, "marta", buy(500000, "Otro"))
	if v.ApproverKind != string(policy.ApproverDirection) {
		t.Fatalf("a big purchase is the direction's: %+v", v)
	}
	// a payment above 50,000 takes two approvals
	v = decide(t, p, "marta", application.ToolRequest{Tool: "bank", Action: "make_payment", Args: map[string]any{"amount": 80000, "currency": "MXN", "supplier": "Acme"}})
	if v.RequiredApprovals != 2 {
		t.Fatalf("the matrix names two levels: %+v", v)
	}
}

// Try to break it: one purchase cut into pieces under the first threshold, each one alone for the department leader.
func TestAuthorityMatrixAddsUpSplitPurchases(t *testing.T) {
	p := newAuthorityPolicy(t)
	var last application.PolicyVerdict
	for i, want := range []string{"dept_lead", "dept_lead", "budget_owner"} {
		last = decide(t, p, "marta", buy(4000, "ACME, S.A. de C.V."))
		if last.ApproverKind != want {
			t.Fatalf("piece %d: approver %q, want %q (%s)", i+1, last.ApproverKind, want, last.Reason)
		}
	}
	if !strings.Contains(last.Reason, "cortar") {
		t.Fatalf("says why: %q", last.Reason)
	}
	// another spelling of the supplier is the same supplier
	v := decide(t, p, "marta", buy(4000, "acme"))
	if v.ApproverKind != "budget_owner" {
		t.Fatalf("a spelling does not reset the sum: %+v", v)
	}
	// a different supplier does not inherit it
	if v = decide(t, p, "marta", buy(4000, "Beta")); v.ApproverKind != "dept_lead" {
		t.Fatalf("another supplier: %+v", v)
	}
}

func TestAuthorityMatrixCurrencyEdge(t *testing.T) {
	p := newAuthorityPolicy(t)
	// USD with no rate and no USD rows: not guessed, the direction decides
	req := buy(100, "Acme")
	req.Args["currency"] = "USD"
	if v := decide(t, p, "marta", req); v.ApproverKind != string(policy.ApproverDirection) {
		t.Fatalf("no rate: %+v", v)
	}
}

func TestWhoApprovesExplains(t *testing.T) {
	p := newAuthorityPolicy(t)
	ch, err := p.WhoApproves(context.Background(), domain.DemoOrgID, "compra", 50000, "MXN", "", nil)
	if err != nil || len(ch.Steps) != 1 || ch.Steps[0].Approver.Kind != policy.ApproverBudgetOwner || len(ch.Explanation) < 2 {
		t.Fatalf("%+v %v", ch, err)
	}
	if _, err := p.WhoApproves(context.Background(), domain.DemoOrgID, "viaje a marte", 1, "MXN", "", nil); err == nil {
		t.Fatal("unknown type is an error in words")
	}
}
