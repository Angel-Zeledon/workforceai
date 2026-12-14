package finrules

import "testing"

func TestExpensesLimitsReceiptsAndAdvisor(t *testing.T) {
	p := DefaultExpensePolicy("MX")
	rows := [][]string{
		{"Empleado", "Fecha", "Categoría", "Importe", "Moneda", "Comprobante", "CFDI"},
		{"Ana", "05/12/2026", "Comida", "400", "MXN", "t1", "UUID-1"},
		{"Ana", "05/12/2026", "Alimentos", "400", "MXN", "t2", "UUID-2"}, // same day: 800 > 750
		{"Luis", "2026-12-05", "Hotel", "2000", "MXN", "", ""},           // no receipt, no cfdi
		{"Luis", "2026-12-06", "Vuelo", "300", "USD", "x", "y"},          // no rate
		{"Luis", "2026-12-06", "Karaoke", "10", "MXN", "x", "y"},         // unknown category
	}
	lines, err := ExpenseLinesFromTable(rows)
	if err != nil || len(lines) != 5 || lines[0].Date != "2026-12-05" {
		t.Fatalf("%v %+v", err, lines)
	}
	r := ReviewExpenses(p, lines, nil)
	kinds := map[string]int{}
	advisor := false
	for _, f := range r.Findings {
		kinds[f.Kind]++
		if f.Kind == "no_fiscal" {
			advisor = f.Advisor
		}
	}
	for _, k := range []string{"over_day", "no_receipt", "no_fiscal", "currency", "unknown_category"} {
		if kinds[k] == 0 {
			t.Fatalf("missing %s: %+v", k, r.Findings)
		}
	}
	if !advisor {
		t.Fatal("fiscal rules say revisa con tu asesor")
	}
	r = ReviewExpenses(p, lines, map[string]float64{"USD": 18.123})
	for _, f := range r.Findings {
		if f.Kind == "currency" {
			t.Fatal("converted")
		}
	}
	dup := []ExpenseLine{{Row: 2, Person: "Ana", Date: "2026-12-05", Category: "comida", Amount: 100, Receipt: true, Fiscal: true}, {Row: 3, Person: "ana", Date: "2026-12-05", Category: "comida", Amount: 100, Receipt: true, Fiscal: true}}
	if r := ReviewExpenses(p, dup, nil); len(r.Findings) != 1 || r.Findings[0].Kind != "duplicate" {
		t.Fatalf("%+v", r.Findings)
	}
	if _, err := ExpenseLinesFromTable([][]string{{"a", "b"}, {"1", "2"}}); err == nil {
		t.Fatal("missing columns")
	}
	if (ExpensePolicy{Currency: "MXN", Rules: []ExpenseRule{{Category: "a"}, {Category: "A"}}}).Validate() == nil {
		t.Fatal("repeated category")
	}
}
