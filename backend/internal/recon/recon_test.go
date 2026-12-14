package recon

import (
	"fmt"
	"math/rand"
	"reflect"
	"strings"
	"testing"

	"aiworkforce/backend/internal/officedoc"
)

func it(id, date string, amt int64, ref, text string) Item {
	return Item{ID: id, Source: "f.csv · fila " + id, Date: date, Amount: amt, Ref: ref, Text: text}
}

func ids(ps []Pair) []string {
	var out []string
	for _, p := range ps {
		out = append(out, strings.Join(p.A, ",")+"~"+strings.Join(p.B, ","))
	}
	return out
}

func TestThreeLayers(t *testing.T) {
	bank := []Item{
		it("b1", "2026-11-02", -25050, "FACT-A17", "Pago ACME"),  // exact
		it("b2", "2026-11-03", 150000, "CLI-9001", "Cobro BETA"), // rules: ref in ledger text, 1 day off
		it("b3", "2026-11-05", -9999, "", "Comision"),            // suggested: same amount, 6 days away, no ref
		it("b4", "2026-11-06", 70000, "", "Deposito"),            // grouped: 400+300
		it("b5", "2026-11-07", -123400, "", "Cheque 8"),          // unmatched: nothing
		it("b6", "2026-11-08", 5000, "", "Interes"),              // amount only in ledger with opposite sign
	}
	book := []Item{
		it("l1", "2026-11-02", -25050, "FACT-A17", "Proveedor ACME"),
		it("l2", "2026-11-04", 150000, "", "Cliente BETA CLI-9001"),
		it("l3", "2026-11-11", -9999, "", "Gasto varios"),
		it("l4", "2026-11-05", 40000, "", "Cliente X"),
		it("l5", "2026-11-06", 30000, "", "Cliente Y"),
		it("l6", "2026-11-08", -5000, "", "Ajuste"),
		it("l7", "2026-11-20", 777, "", "No esta en banco"),
	}
	r, err := Run(bank, book, Options{DateWindowDays: 3, SuggestWindowDays: 10})
	if err != nil {
		t.Fatal(err)
	}
	if len(r.Matched) != 2 || r.Matched[0].Layer != LayerExact || r.Matched[1].Layer != LayerRules {
		t.Fatalf("matched %+v", r.Matched)
	}
	// the screens word every reason from its code
	for _, p := range append(append([]Pair{}, r.Matched...), r.Suggested...) {
		if p.ReasonCode == "" {
			t.Errorf("pair %s has no reason code", p.ID)
		}
	}
	if r.Matched[0].ReasonCode != ReasonExact || r.Matched[1].ReasonCode != ReasonSimilarRef || len(r.Matched[1].ReasonArgs) != 1 {
		t.Errorf("codes %q %q %v", r.Matched[0].ReasonCode, r.Matched[1].ReasonCode, r.Matched[1].ReasonArgs)
	}
	for _, u := range append(append([]Unmatched{}, r.UnmatchedA...), r.UnmatchedB...) {
		if u.Code == "" || len(u.Args) == 0 {
			t.Errorf("unmatched %s: code %q args %v", u.Item.ID, u.Code, u.Args)
		}
	}
	if len(r.Suggested) != 2 {
		t.Fatalf("suggested %v", ids(r.Suggested))
	}
	var group *Pair
	for i := range r.Suggested {
		if len(r.Suggested[i].B) == 2 {
			group = &r.Suggested[i]
		}
	}
	if group == nil || strings.Join(group.A, ",") != "b4" || group.Diff != 0 {
		t.Fatalf("group %+v", r.Suggested)
	}
	// nothing suggested counts as matched
	tt := r.Totals()
	if tt.MatchedCountA != 2 || tt.SuggestedCountA != 2 || !tt.Check {
		t.Fatalf("%+v", tt)
	}
	// reasons
	reason := map[string]string{}
	for _, u := range r.UnmatchedA {
		reason[u.Item.ID] = u.Code
	}
	if reason["b5"] != "sin_contraparte" || reason["b6"] != "signo_invertido" {
		t.Fatalf("reasons %v", reason)
	}
	// a person confirms one suggestion and rejects the other
	if err := r.Confirm(group.ID, ""); err == nil {
		t.Fatal("confirm without a person")
	}
	if err := r.Confirm(group.ID, "ana@acme.mx"); err != nil {
		t.Fatal(err)
	}
	if err := r.Confirm(group.ID, "ana@acme.mx"); err == nil {
		t.Fatal("double confirm")
	}
	var other string
	for _, p := range r.Suggested {
		other = p.ID
	}
	if err := r.Reject(other, "ana@acme.mx"); err != nil {
		t.Fatal(err)
	}
	tt = r.Totals()
	if tt.MatchedCountA != 3 || tt.SuggestedCountA != 0 || !tt.Check {
		t.Fatalf("after confirm %+v", tt)
	}
	if r.Matched[2].Layer != LayerConfirmed || r.Matched[2].ConfirmBy != "ana@acme.mx" {
		t.Fatalf("%+v", r.Matched[2])
	}
}

func TestOrderIndependenceAndDeterminism(t *testing.T) {
	rng := rand.New(rand.NewSource(7))
	var a, b []Item
	for i := 0; i < 300; i++ {
		amt := int64(rng.Intn(40)+1) * 1000 // many repeated amounts on purpose
		day := fmt.Sprintf("2026-11-%02d", rng.Intn(20)+1)
		a = append(a, it(fmt.Sprintf("a%d", i), day, amt, fmt.Sprintf("R%d", rng.Intn(60)), ""))
		bday := fmt.Sprintf("2026-11-%02d", rng.Intn(20)+1)
		b = append(b, it(fmt.Sprintf("b%d", i), bday, amt+int64(rng.Intn(3)), fmt.Sprintf("R%d", rng.Intn(60)), ""))
	}
	r1, err := Run(a, b, Options{ToleranceCents: 2})
	if err != nil {
		t.Fatal(err)
	}
	for k := 0; k < 3; k++ {
		a2 := append([]Item(nil), a...)
		b2 := append([]Item(nil), b...)
		rng.Shuffle(len(a2), func(i, j int) { a2[i], a2[j] = a2[j], a2[i] })
		rng.Shuffle(len(b2), func(i, j int) { b2[i], b2[j] = b2[j], b2[i] })
		r2, _ := Run(a2, b2, Options{ToleranceCents: 2})
		if !reflect.DeepEqual(ids(r1.Matched), ids(r2.Matched)) || !reflect.DeepEqual(ids(r1.Suggested), ids(r2.Suggested)) {
			t.Fatal("result depends on input order")
		}
	}
	tt := r1.Totals()
	if !tt.Check {
		t.Fatalf("parts do not add up: %+v", tt)
	}
	// one-to-one: no item in two pairs
	seen := map[string]bool{}
	for _, p := range append(append([]Pair{}, r1.Matched...), r1.Suggested...) {
		for _, id := range append(append([]string{}, p.A...), p.B...) {
			if seen[id] {
				t.Fatalf("item %s in two pairs", id)
			}
			seen[id] = true
		}
	}
}

func TestToleranceAndRoundingBoundary(t *testing.T) {
	a := []Item{it("a", "2026-11-02", 10000, "X1000", "")}
	for _, c := range []struct {
		other int64
		tol   int64
		layer string
	}{{10001, 1, LayerRules}, {10002, 1, ""}, {9999, 1, LayerRules}} {
		r, _ := Run(a, []Item{it("b", "2026-11-02", c.other, "X1000", "")}, Options{ToleranceCents: c.tol})
		got := ""
		if len(r.Matched) == 1 {
			got = r.Matched[0].Layer
		}
		if got != c.layer {
			t.Errorf("other=%d tol=%d: layer %q want %q (%+v)", c.other, c.tol, got, c.layer, r.UnmatchedA)
		}
	}
	// the sum of tolerant matches keeps the difference visible
	r, _ := Run(a, []Item{it("b", "2026-11-02", 10001, "X1000", "")}, Options{ToleranceCents: 1})
	if r.Matched[0].Diff != -1 {
		t.Fatalf("diff %d", r.Matched[0].Diff)
	}
}

func TestReversedSignsWarned(t *testing.T) {
	var a, b []Item
	for i := 0; i < 6; i++ {
		d := fmt.Sprintf("2026-11-%02d", i+1)
		a = append(a, it(fmt.Sprintf("a%d", i), d, int64(1000*(i+1)), "", "x"))
		b = append(b, it(fmt.Sprintf("b%d", i), d, -int64(1000*(i+1)), "", "y")) // ledger with the other convention
	}
	r, _ := Run(a, b, Options{})
	if len(r.Matched) != 0 || len(r.Warnings) == 0 || !strings.Contains(r.Warnings[0], "signos al revés") {
		t.Fatalf("%+v %v", r.Matched, r.Warnings)
	}
	// after flipping one side everything matches (same amount and date, no reference -> suggestions, nothing is confirmed by itself)
	r2, _ := Run(a, FlipSigns(b), Options{})
	if len(r2.Suggested) != 6 || len(r2.Matched) != 0 {
		t.Fatalf("matched=%d suggested=%d", len(r2.Matched), len(r2.Suggested))
	}
}

func TestDifferentIDsDatesAndLimits(t *testing.T) {
	if _, err := Run([]Item{it("x", "2026-13-40", 1, "", "")}, nil, Options{}); err == nil {
		t.Fatal("bad date accepted")
	}
	if _, err := Run([]Item{it("x", "2026-11-01", 1, "", ""), it("x", "2026-11-01", 2, "", "")}, nil, Options{}); err == nil {
		t.Fatal("duplicate IDs accepted")
	}
	if _, err := Run([]Item{it("x", "2026-11-01", 1<<60, "", "")}, nil, Options{}); err == nil {
		t.Fatal("overflowing amount accepted")
	}
	r, err := Run(nil, nil, Options{})
	if err != nil || !r.Totals().Check {
		t.Fatalf("empty: %v", err)
	}
}

func TestCounterpartyStatement(t *testing.T) {
	// our ledger (we owe) against the supplier's statement
	ledger := []Item{it("l1", "2026-10-05", 116000, "FAC-100", "Factura 100"), it("l2", "2026-10-20", 58000, "FAC-101", "Factura 101"), it("l3", "2026-10-25", 23200, "FAC-102", "Factura 102")}
	theirs := []Item{it("s1", "2026-10-05", 116000, "100", ""), it("s2", "2026-10-21", 58000, "FAC-101", ""), it("s3", "2026-10-28", 99900, "FAC-103", "Factura 103")}
	r, err := Run(ledger, theirs, Options{LabelA: "Nuestros libros", LabelB: "Estado del proveedor"})
	if err != nil {
		t.Fatal(err)
	}
	// "FAC-100" against "100" is too short to trust (3 characters): it is left to a person, not matched
	if len(r.Matched) != 1 || len(r.Suggested) != 1 || r.Suggested[0].A[0] != "l1" {
		t.Fatalf("%v sugg %v unmatched %v", ids(r.Matched), ids(r.Suggested), r.UnmatchedA)
	}
	if len(r.UnmatchedA) != 1 || r.UnmatchedA[0].Item.ID != "l3" || len(r.UnmatchedB) != 1 || r.UnmatchedB[0].Item.ID != "s3" {
		t.Fatalf("%+v %+v", r.UnmatchedA, r.UnmatchedB)
	}
	if tt := r.Totals(); tt.PendingDifference != 23200-99900 {
		t.Fatalf("pending %d", tt.PendingDifference)
	}
}

func TestWorkbookTracesEveryNumber(t *testing.T) {
	bank := []Item{it("b1", "2026-11-02", -25050, "FACT-A17", "Pago ACME"), it("b2", "2026-11-09", 500, "", "x")}
	book := []Item{it("l1", "2026-11-02", -25050, "FACT-A17", "Proveedor ACME"), it("l2", "2026-11-12", 500, "", "y")}
	r, _ := Run(bank, book, Options{})
	doc := r.Workbook(Layout{})
	data, err := officedoc.Build("xlsx", doc)
	if err != nil || len(data) < 800 {
		t.Fatalf("%v", err)
	}
	if len(doc.Sheets) != 5 {
		t.Fatalf("sheets %d", len(doc.Sheets))
	}
	// every pair row names the source of its rows
	for _, row := range doc.Sheets[1].Rows {
		if !strings.Contains(fmt.Sprint(row[2]), "fila b1") || !strings.Contains(fmt.Sprint(row[7]), "fila l1") {
			t.Fatalf("no origin: %v", row)
		}
	}
	// the check line says yes
	found := false
	for _, row := range doc.Sheets[0].Rows {
		if strings.Contains(fmt.Sprint(row[0]), "¿Cuadra") && strings.HasPrefix(fmt.Sprint(row[2]), "Sí") {
			found = true
		}
	}
	if !found {
		t.Fatal("summary has no passing check")
	}
	// a customer layout renames and reorders columns without touching the numbers
	custom := Layout{Columns: []string{ColADate, ColAAmount, ColBAmount, ColLayer}, Headers: map[string]string{ColADate: "Fecha banco", ColLayer: "Estatus"}}
	d2 := r.Workbook(custom)
	if d2.Sheets[1].Columns[0].Header != "Fecha banco" || len(d2.Sheets[1].Columns) != 4 || d2.Sheets[1].Columns[3].Header != "Estatus" {
		t.Fatalf("%+v", d2.Sheets[1].Columns)
	}
}

func TestHugeInputIsBounded(t *testing.T) {
	var a, b []Item
	for i := 0; i < 20000; i++ {
		d := fmt.Sprintf("2026-11-%02d", i%28+1)
		a = append(a, it(fmt.Sprintf("a%d", i), d, int64(i%7+1)*100, "", ""))
		b = append(b, it(fmt.Sprintf("b%d", i), d, int64(i%7+1)*100, "", ""))
	}
	r, err := Run(a, b, Options{})
	if err != nil || !r.Totals().Check {
		t.Fatalf("%v", err)
	}
}

func TestConsecutiveInvoiceNumbersAreNotFuzzyMatched(t *testing.T) {
	// same amount, same day, FAC-101 against FAC-102: one digit apart is a different invoice, never a rules match
	a := []Item{it("a", "2026-11-02", 5000, "FAC-102", "")}
	b := []Item{it("b", "2026-11-02", 5000, "FAC-101", "")}
	r, _ := Run(a, b, Options{})
	if len(r.Matched) != 0 || len(r.Suggested) != 1 {
		t.Fatalf("matched=%v suggested=%v", ids(r.Matched), ids(r.Suggested))
	}
}

func TestFindComboDoesNotExplode(t *testing.T) {
	var items []Item
	var pool []int
	for i := 0; i < 60; i++ {
		items = append(items, Item{Amount: int64(i*2 + 2)}) // all even: an odd target has no combination
		pool = append(pool, i)
	}
	if c := findCombo(items, pool, 10001, 0, 4); c != nil {
		t.Fatalf("impossible combo found %v", c)
	}
}
