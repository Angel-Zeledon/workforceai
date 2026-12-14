package policy

import (
	"strings"
	"testing"
)

func authLookup() AuthorityLookup {
	depts := map[string]string{"finanzas": "d-fin", "finanzas > cuentas por pagar": "d-ap", "cuentas por pagar": "d-ap", "ventas": "d-sales"}
	return AuthorityLookup{
		Dept: func(t string) (string, bool) { id, ok := depts[strings.ToLower(strings.TrimSpace(t))]; return id, ok },
		Person: func(t string) (Approver, bool) {
			switch strings.ToLower(strings.TrimSpace(t)) {
			case "ana@acme.com":
				return Approver{Kind: ApproverPerson, Ref: "u-ana"}, true
			case "gerente de compras":
				return Approver{Kind: ApproverPosition, Ref: "pos-buyer-mgr"}, true
			}
			return Approver{}, false
		},
	}
}

var goodSheet = [][]string{
	{"Matriz de autoridad 2026"},
	{"Tipo de compromiso", "Departamento", "Desde", "Hasta", "Moneda", "Aprobador"},
	{"Compra", "", "0", "10,000.00", "MXN", "Líder del departamento"},
	{"Compra", "", "10,000.01", "100,000", "MXN", "Responsable del presupuesto"},
	{"Compra", "", "100,000.01", "", "MXN", "Dirección"},
	{"Compra", "Finanzas > Cuentas por pagar", "0", "5,000", "MXN", "ana@acme.com"},
	{"Compra", "", "0", "10,000", "USD", "Gerente de compras"},
	{"Compra", "", "10,000.01", "Sin límite", "USD", "CFO"},
}

func parse(t *testing.T, sheet [][]string) (AuthorityMatrix, []AuthorityIssue) {
	t.Helper()
	return ParseAuthorityTable(sheet, "MXN", authLookup())
}

func codes(is []AuthorityIssue) string {
	var c []string
	for _, i := range is {
		c = append(c, string(i.Severity)+":"+i.Code)
	}
	return strings.Join(c, ",")
}

func TestAuthorityImportReadsTheSheetTheWayCompaniesKeepIt(t *testing.T) {
	m, is := parse(t, goodSheet)
	if HasErrors(is) {
		t.Fatalf("a sound sheet: %v", is)
	}
	if len(m.Rows) != 6 || m.Rows[0].Commitment != AuthPurchase || m.Rows[0].Approver.Kind != ApproverDeptLead || !m.Rows[2].Unlimited ||
		m.Rows[3].Dept != "d-ap" || m.Rows[3].Approver.Ref != "u-ana" || m.Rows[4].Approver.Kind != ApproverPosition || m.Rows[5].Approver.Kind != ApproverDirection {
		t.Fatalf("%+v", m.Rows)
	}
	if err := (&m).Validate(); err != nil {
		t.Fatal(err)
	}
}

func TestAuthorityImportFindsGapsOverlapsAndUnknowns(t *testing.T) {
	sheet := [][]string{
		{"Tipo", "Departamento", "Desde", "Hasta", "Moneda", "Aprobador"},
		{"Compra", "", "0", "10000", "MXN", "Jefe"},
		{"Compra", "", "20000", "50000", "MXN", "Director"},  // gap 10000..20000
		{"Compra", "", "40000", "90000", "MXN", "Dirección"}, // overlaps the row above
		{"Pago", "Marte", "0", "10", "MXN", "Dirección"},     // unknown department
		{"Contrato", "", "0", "10", "MXN", "El mago"},        // unknown approver
		{"Gasto", "", "100", "10", "MXN", "Dirección"},       // min > max
		{"Viaje en cohete", "", "0", "10", "MXN", "Dirección"},
		{"Gasto", "", "0", "10", "PESOS", "Dirección"},
	}
	_, is := parse(t, sheet)
	got := codes(is)
	for _, want := range []string{"error:gap", "error:overlap", "error:unknown_dept", "error:unknown_approver", "error:min_gt_max", "error:unknown_commitment", "error:bad_currency"} {
		if !strings.Contains(got, want) {
			t.Errorf("missing %s in %s", want, got)
		}
	}
	if !HasErrors(is) {
		t.Fatal("must block the import")
	}
	// an unlimited band followed by another one
	_, is = parse(t, [][]string{{"Tipo", "Desde", "Hasta", "Aprobador"}, {"Compra", "0", "", "Jefe"}, {"Compra", "500", "900", "Director"}})
	if !strings.Contains(codes(is), "error:overlap") {
		t.Fatalf("unlimited band then another: %s", codes(is))
	}
	// no recognisable header
	if _, is = parse(t, [][]string{{"a", "b"}, {"1", "2"}}); !strings.Contains(codes(is), "no_header") {
		t.Fatal("no header")
	}
}

func TestAuthorityEdgesAndWarnings(t *testing.T) {
	_, is := parse(t, [][]string{{"Tipo", "Desde", "Hasta", "Aprobador"}, {"Compra", "0", "100", "Jefe"}, {"Compra", "100", "", "Dirección"}})
	if HasErrors(is) || !strings.Contains(codes(is), "warning:shared_edge") {
		t.Fatalf("a shared edge is allowed with a warning: %s", codes(is))
	}
	// it goes to the higher band
	m, _ := parse(t, [][]string{{"Tipo", "Desde", "Hasta", "Aprobador"}, {"Compra", "0", "100", "Jefe"}, {"Compra", "100", "", "Dirección"}})
	c := m.Resolve(AuthorityQuery{Commitment: AuthPurchase, Amount: 100}, "MXN")
	if c.Steps[0].Approver.Kind != ApproverDirection {
		t.Fatalf("the edge goes up: %+v", c)
	}
	if c = m.Resolve(AuthorityQuery{Commitment: AuthPurchase, Amount: 99.99}, "MXN"); c.Steps[0].Approver.Kind != ApproverDeptLead {
		t.Fatalf("just under: %+v", c)
	}
	// a sheet that starts above 0 warns, and the top that is not open warns
	_, is = parse(t, [][]string{{"Tipo", "Desde", "Hasta", "Aprobador"}, {"Compra", "500", "900", "Jefe"}})
	if g := codes(is); !strings.Contains(g, "gap_from_zero") || !strings.Contains(g, "no_top") || HasErrors(is) {
		t.Fatalf("%s", g)
	}
}

func TestAuthorityResolveExplainsTheChain(t *testing.T) {
	m, _ := parse(t, goodSheet)
	// a purchase of 50,000 in Ventas: the budget owner, with the band explained
	c := m.Resolve(AuthorityQuery{Commitment: AuthPurchase, Amount: 50000, DeptPath: []string{"d-sales"}}, "MXN")
	if c.Fallback || len(c.Steps) != 1 || c.Steps[0].Approver.Kind != ApproverBudgetOwner || c.Steps[0].Row != 4 {
		t.Fatalf("%+v", c)
	}
	if j := strings.Join(c.Explanation, " "); !strings.Contains(j, "fila 4") || !strings.Contains(j, "50,000") {
		t.Fatalf("explained in words: %v", c.Explanation)
	}
	// 5,000 in a sub-department: the row of the department says Ana, the general row says the leader; the strictest
	// of the level wins (the leader ranks 1, a person 3)
	c = m.Resolve(AuthorityQuery{Commitment: AuthPurchase, Amount: 4000, DeptPath: []string{"d-fin", "d-ap"}}, "MXN")
	if c.Steps[0].Approver.Kind != ApproverPerson {
		t.Fatalf("strictest wins: %+v", c)
	}
	// huge amount: the direction
	c = m.Resolve(AuthorityQuery{Commitment: AuthPurchase, Amount: 5e6}, "MXN")
	if c.Steps[0].Approver.Kind != ApproverDirection {
		t.Fatalf("%+v", c)
	}
	// a type the sheet does not cover goes to the direction and says so
	c = m.Resolve(AuthorityQuery{Commitment: AuthContract, Amount: 10}, "MXN")
	if !c.Fallback || c.Steps[0].Approver.Kind != ApproverDirection {
		t.Fatalf("%+v", c)
	}
	// no matrix at all
	var none *AuthorityMatrix
	if c = none.Resolve(AuthorityQuery{Amount: 1}, "MXN"); !c.Fallback {
		t.Fatal("no matrix")
	}
}

// Try to break it: split one purchase into pieces under the first threshold.
func TestAuthoritySplittingLandsInTheBandOfTheWhole(t *testing.T) {
	m, _ := parse(t, goodSheet)
	piece := m.Resolve(AuthorityQuery{Commitment: AuthPurchase, Amount: 9000}, "MXN")
	if piece.Steps[0].Approver.Kind != ApproverDeptLead {
		t.Fatalf("one piece alone: %+v", piece)
	}
	// the third piece of 9,000 with 18,000 already committed to the same supplier lands in the budget owner's band
	whole := m.Resolve(AuthorityQuery{Commitment: AuthPurchase, Amount: 9000, Prior: 18000}, "MXN")
	if whole.Steps[0].Approver.Kind != ApproverBudgetOwner || whole.Compared != 27000 {
		t.Fatalf("the sum decides: %+v", whole)
	}
	if !strings.Contains(strings.Join(whole.Explanation, " "), "cortar") {
		t.Fatalf("explains the sum: %v", whole.Explanation)
	}
}

func TestAuthorityCurrencyEdges(t *testing.T) {
	m, _ := parse(t, goodSheet)
	// 600 USD has its own band (the manager of purchases); no conversion is needed
	c := m.Resolve(AuthorityQuery{Commitment: AuthPurchase, Amount: 600, Currency: "USD"}, "MXN")
	if c.Steps[0].Approver.Kind != ApproverPosition {
		t.Fatalf("%+v", c)
	}
	// EUR has no rows and no rate: not guessed, the direction decides
	c = m.Resolve(AuthorityQuery{Commitment: AuthPurchase, Amount: 1, Currency: "EUR"}, "MXN")
	if !c.Fallback {
		t.Fatalf("no rate must not be guessed: %+v", c)
	}
	// with a rate, 1 EUR = 20 MXN: 20 MXN is in the first band
	m.Rates = map[string]float64{"EUR": 20}
	c = m.Resolve(AuthorityQuery{Commitment: AuthPurchase, Amount: 400, Currency: "EUR"}, "MXN")
	if c.Fallback || c.Steps[0].Approver.Kind != ApproverDeptLead {
		t.Fatalf("8,000 MXN: %+v", c)
	}
	// the conversion rounds UP: 500.01 EUR x 20 = 10,000.20 MXN is in the second band, never the first
	c = m.Resolve(AuthorityQuery{Commitment: AuthPurchase, Amount: 500.01, Currency: "EUR"}, "MXN")
	if c.Steps[0].Approver.Kind != ApproverBudgetOwner {
		t.Fatalf("rounding must not lower the band: %+v", c)
	}
	// a rate that is nonsense is refused when it is stored
	bad := AuthorityMatrix{Rows: m.Rows, Rates: map[string]float64{"EUR": -3}}
	if bad.Validate() == nil {
		t.Fatal("negative rate")
	}
}

func TestAuthorityLevelsAreAChain(t *testing.T) {
	m, is := parse(t, [][]string{
		{"Tipo", "Desde", "Hasta", "Aprobador", "Nivel"},
		{"Pago", "0", "50000", "Líder del departamento", "1"},
		{"Pago", "50000.01", "", "Responsable del presupuesto", "1"},
		{"Pago", "50000.01", "", "Dirección", "2"},
	})
	if HasErrors(is) {
		t.Fatal(is)
	}
	c := m.Resolve(AuthorityQuery{Commitment: AuthPayment, Amount: 80000}, "MXN")
	if len(c.Steps) != 2 || c.Steps[0].Level != 1 || c.Steps[1].Approver.Kind != ApproverDirection {
		t.Fatalf("two approvals in order: %+v", c)
	}
	if c = m.Resolve(AuthorityQuery{Commitment: AuthPayment, Amount: 10}, "MXN"); len(c.Steps) != 1 {
		t.Fatalf("%+v", c)
	}
}

func TestCommitmentOfCallAndKinds(t *testing.T) {
	cases := map[string]string{"Compra": AuthPurchase, "órdenes de compra": "", "Orden de compra": AuthPurchase, "Pagos": AuthPayment, "Viáticos": AuthExpense, "todos": AuthAny, "": AuthAny}
	for in, want := range cases {
		if got := CommitmentKind(in); got != want {
			t.Errorf("CommitmentKind(%q) = %q, want %q", in, got, want)
		}
	}
	if k := CommitmentOfCall("erp", "make_payment", map[string]any{"amount": 5}); k != AuthPayment {
		t.Fatal(k)
	}
	if k := CommitmentOfCall("erp", "create_purchase_order", map[string]any{"po_number": "1"}); k != AuthPurchase {
		t.Fatal(k)
	}
}
