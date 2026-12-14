package commands

import "testing"

func TestFailMessagesHavePortuguese(t *testing.T) {
	for es, want := range map[string]string{
		"No encuentro al agente «Rita».":                "Não encontro o agente «Rita».",
		"Esa sala está ocupada a esa hora.":             "Essa sala está ocupada nesse horário.",
		"Tu rol no puede hacer ese cambio.":             "O seu papel não pode fazer essa alteração.",
		"Reportes no está disponible en este servidor.": "Reportes não está disponível neste servidor.",
	} {
		if got := (L{ES: es, EN: "x"}).PT(); got != want {
			t.Errorf("%q -> %q, want %q", es, got, want)
		}
	}
}
