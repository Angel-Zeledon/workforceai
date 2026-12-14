package policy

import "testing"

func deptRow(level int, min float64, kind ApproverKind) AuthorityRow {
	return AuthorityRow{Commitment: AuthPayment, Currency: "USD", Min: min, Unlimited: true, Level: level, Approver: Approver{Kind: kind}}
}

func TestDepartmentRowsApplyToItsBranchAndOnlyAddSupervision(t *testing.T) {
	// the company: payments up to 1,000 the leader, above it the direction
	g := &Governance{Authority: &AuthorityMatrix{Rows: []AuthorityRow{
		{Commitment: AuthPayment, Currency: "USD", Min: 0, Max: 1000, Level: 1, Approver: Approver{Kind: ApproverDeptLead}, Source: 2},
		{Commitment: AuthPayment, Currency: "USD", Min: 1000, Unlimited: true, Level: 1, Approver: Approver{Kind: ApproverDirection}, Source: 3},
	}}}
	// Compras asks for the budget owner too (level 2) above 500
	rows, err := CleanDeptRows("compras", "Compras", []AuthorityRow{deptRow(2, 500, ApproverBudgetOwner)}, "USD")
	if err != nil {
		t.Fatal(err)
	}
	g.DeptAuthority = map[string][]AuthorityRow{"compras": rows}
	if err := g.Validate(); err != nil {
		t.Fatal(err)
	}
	eff := g.EffectiveAuthority()
	if len(g.Authority.Rows) != 2 || len(eff.Rows) != 3 {
		t.Fatalf("the company's matrix must stay as it was: %d rows, effective %d", len(g.Authority.Rows), len(eff.Rows))
	}
	q := func(path ...string) AuthorityChain {
		return eff.Resolve(AuthorityQuery{Commitment: AuthPayment, Amount: 700, Currency: "USD", DeptPath: path}, "USD")
	}
	if c := q("general", "compras"); len(c.Steps) != 2 || c.Steps[0].Approver.Kind != ApproverDeptLead || c.Steps[1].Approver.Kind != ApproverBudgetOwner {
		t.Errorf("Compras: %+v", c.Steps)
	}
	// a department below Compras inherits it; another department does not
	if c := q("general", "compras", "nacionales"); len(c.Steps) != 2 {
		t.Errorf("a department below inherits: %+v", c.Steps)
	}
	if c := q("general", "ventas"); len(c.Steps) != 1 {
		t.Errorf("another department is untouched: %+v", c.Steps)
	}
	// a row cannot lower the company's approver of the same level: the strictest wins
	low, _ := CleanDeptRows("compras", "Compras", []AuthorityRow{deptRow(1, 0, ApproverDeptLead)}, "USD")
	g.DeptAuthority["compras"] = low
	big := g.EffectiveAuthority().Resolve(AuthorityQuery{Commitment: AuthPayment, Amount: 5000, Currency: "USD", DeptPath: []string{"compras"}}, "USD")
	if len(big.Steps) != 1 || big.Steps[0].Approver.Kind != ApproverDirection {
		t.Errorf("a department lowered the company's approver: %+v", big.Steps)
	}
}

func TestLeaderCanOnlyTighten(t *testing.T) {
	org := &AuthorityMatrix{Rows: []AuthorityRow{
		{Commitment: AuthPayment, Currency: "USD", Min: 0, Max: 1000, Level: 1, Approver: Approver{Kind: ApproverDeptLead}, Source: 2},
		{Commitment: AuthPayment, Currency: "USD", Min: 1000, Unlimited: true, Level: 1, Approver: Approver{Kind: ApproverDirection}, Source: 3},
	}}
	path := []string{"compras"}
	ok := func(rows ...AuthorityRow) error { return TightenOnly(org, path, rows, "USD") }
	if err := ok(deptRow(2, 500, ApproverBudgetOwner)); err != nil {
		t.Errorf("an additional approval is stricter: %v", err)
	}
	if err := ok(deptRow(1, 1000, ApproverDeptLead)); err == nil {
		t.Error("the direction decides above 1,000: the leader cannot hand it to the department lead")
	}
	if err := ok(deptRow(1, 0, ApproverBudgetOwner)); err != nil {
		t.Errorf("the budget owner ranks above the department lead: stricter: %v", err)
	}
	if err := ok(deptRow(1, 0, ApproverDirection)); err != nil {
		t.Errorf("a more senior approver is stricter: %v", err)
	}
	// a company with no matrix has nothing above to lower
	if err := TightenOnly(nil, path, []AuthorityRow{deptRow(1, 0, ApproverDeptLead)}, "USD"); err != nil {
		t.Errorf("no matrix: %v", err)
	}
}

func TestCleanDeptRowsRefusesWhatIsNotARow(t *testing.T) {
	bad := [][]AuthorityRow{
		{{Commitment: "nope", Currency: "USD", Unlimited: true, Level: 1, Approver: Approver{Kind: ApproverDeptLead}}},
		{{Commitment: AuthAny, Currency: "USD", Unlimited: true, Level: 0, Approver: Approver{Kind: ApproverDeptLead}}},
		{{Commitment: AuthAny, Currency: "USD", Unlimited: true, Level: 1}},
		{{Commitment: AuthAny, Currency: "USD", Min: -1, Unlimited: true, Level: 1, Approver: Approver{Kind: ApproverDeptLead}}},
		{deptRow(1, 0, ApproverDeptLead), deptRow(1, 100, ApproverDirection)}, // the first has no upper limit: overlap
	}
	for i, rows := range bad {
		if _, err := CleanDeptRows("d", "D", rows, "USD"); err == nil {
			t.Errorf("case %d should be refused", i)
		}
	}
}
