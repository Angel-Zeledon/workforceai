package artifacts_test

import (
	"strings"
	"testing"
)

// The method of a sheet is its formulas told in plain language, and the workbook that is downloaded keeps them.
func TestMethodTellsTheFormulasInPlainLanguage(t *testing.T) {
	e := newEnv(t, nil)
	a := e.sheetArt(`{"A1":{"v":"Concepto"},"B1":{"v":"Importe"},"A2":{"v":"Servicio"},"B2":{"v":300},"A3":{"v":"Licencias"},"B3":{"v":200},` +
		`"A4":{"v":"Total"},"B4":{"v":500,"f":"=SUM(B2:B3)"},"A5":{"v":"Margen"},"B5":{"v":0.4,"f":"=ROUND(B4/1250,2)"},"C2":{"v":"=1+1"}}`)
	m, err := e.svc.Method(e.ctx, a.ID, 0, "es")
	if err != nil {
		t.Fatal(err)
	}
	if m.Formulas != 2 || m.Values < 4 || len(m.Steps) != 2 {
		t.Fatalf("counts: %+v", m)
	}
	s := m.Steps[0]
	if s.Cell != "B4" || s.Label != "Total" || s.Formula != "SUM(B2:B3)" || s.Text != "suma de (B2:B3)" {
		t.Fatalf("step 1: %+v", s)
	}
	if s := m.Steps[1]; s.Cell != "B5" || !strings.Contains(s.Text, "redondeo de") || !strings.Contains(s.Text, "÷") {
		t.Fatalf("step 2: %+v", s)
	}
	for loc, want := range map[string]string{"en": "sum of (B2:B3)", "pt": "soma de (B2:B3)", "xx": "suma de (B2:B3)"} {
		m, _ := e.svc.Method(e.ctx, a.ID, 0, loc)
		if m.Steps[0].Text != want {
			t.Errorf("%s: %q", loc, m.Steps[0].Text)
		}
	}
	// the typed-in text "=1+1" is data, not a formula of the sheet
	for _, st := range m.Steps {
		if st.Cell == "C2" {
			t.Errorf("a text that merely starts with = is not a formula: %+v", st)
		}
	}
	// the download keeps the formulas, not only the values
	f, err := e.svc.Export(e.ctx, e.me, a.ID, 0, "xlsx")
	if err != nil {
		t.Fatal(err)
	}
	sh := unzip(t, f.Data)["xl/worksheets/sheet1.xml"]
	if !strings.Contains(sh, "<f>SUM(B2:B3)</f>") || !strings.Contains(sh, "<f>ROUND(B4/1250,2)</f>") {
		t.Fatalf("the workbook lost its formulas: %s", sh)
	}
}
