package sanitize

import (
	"slices"
	"testing"
)

func TestDetectPIIValidatesBeforeAlarming(t *testing.T) {
	for text, want := range map[string][]string{
		"Transfiere a ES91 2100 0418 4502 0005 1332 hoy":  {"iban"},
		"Mi DNI es 12345678Z y el NIE X1234567L":          {"dni"},
		"Factura 12345678A (no es un DNI válido)":          nil,
		"Cuenta ES00 0000 0000 0000 0000 0000 (inventada)": nil,
		"Total 3.000 €, margen 40 %, pedido 2026-11":       nil,
	} {
		got := DetectPII(text)
		if !slices.Equal(got, want) {
			t.Errorf("%q -> %v, want %v", text, got, want)
		}
	}
}

func TestFindPlaceholders(t *testing.T) {
	got := FindPlaceholders("Saludos,\n[Nombre del Gerente de Ventas]\n[Teléfono opcional] [adjunta] [ref 2026-11] [NOMBRE]")
	if len(got) != 3 || got[0] != "[Nombre del Gerente de Ventas]" || got[2] != "[NOMBRE]" {
		t.Fatalf("placeholders = %q", got)
	}
}
