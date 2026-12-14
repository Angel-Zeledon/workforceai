package finrules

import "testing"

func TestReceiptTextReading(t *testing.T) {
	r := ReadReceiptText("Hotel Centro\nFecha: 2026-12-05\nSubtotal 1,000.00\nTotal 1,160.00\nFolio fiscal 3f2a1b4c-1111-2222-3333-444455556666", "Ana", "MXN", 2)
	if r.Line.Amount != 1160 || r.Line.Date != "2026-12-05" || r.Line.Category != "hospedaje" || !r.Line.Fiscal || len(r.Doubts) != 0 {
		t.Fatalf("%+v", r)
	}
	r = ReadReceiptText("compra varia 12.50 y 40.00", "Ana", "MXN", 3)
	if r.Line.Amount != 40 || len(r.Doubts) < 2 {
		t.Fatalf("no total word, no date: say so: %+v", r)
	}
	if r := ReadReceiptText("   ", "Ana", "MXN", 4); len(r.Doubts) != 1 || r.Line.Amount != 0 {
		t.Fatalf("%+v", r)
	}
}
