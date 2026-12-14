package notifytext

import (
	"strings"
	"testing"
)

func TestRenderInThreeLanguages(t *testing.T) {
	cases := map[string]string{"es": "venció el 2026-12-01", "en": "expired on 2026-12-01", "pt": "venceu em 2026-12-01"}
	for loc, want := range cases {
		got, ok := Render(loc, "supplier_doc_expired", "Proveedora SA|insurance|2026-12-01")
		if !ok || !strings.Contains(got, want) || strings.Contains(got, "{") || strings.Contains(got, "insurance") {
			t.Errorf("%s: %q", loc, got)
		}
	}
	if got, _ := Render("en", "close_task_overdue", "bank_recs|2026-11"); got != "Close 2026-11: the task «Bank reconciliations» is late" {
		t.Errorf("%q", got)
	}
	if got, _ := Render("pt", "pld_missed", "vehicles|2026-11|2026-12-17"); !strings.Contains(got, "veículos") {
		t.Errorf("%q", got)
	}
	if _, ok := Render("es", "Nueva solicitud", ""); ok {
		t.Error("an unknown title was rendered")
	}
	if got, _ := Render("", "repse_expired", "Acme|2026-12-01"); !strings.Contains(got, "terminó") {
		t.Errorf("%q", got)
	}
}
