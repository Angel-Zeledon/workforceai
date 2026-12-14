package demodata

import "testing"

func TestTrPortuguese(t *testing.T) {
	p := Params{Locale: "pt-BR"}
	if p.tr("Ventas", "Sales") != "Vendas" || p.tr("texto largo sin traducir", "x") != "texto largo sin traducir" {
		t.Fatal("pt labels or the Spanish fallback")
	}
	if (Params{Locale: "en"}).tr("Ventas", "Sales") != "Sales" {
		t.Fatal("en")
	}
}
