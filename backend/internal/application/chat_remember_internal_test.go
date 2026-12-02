package application

import "testing"

func TestParseRemember(t *testing.T) {
	for _, tc := range []struct{ in, want string }{
		{"Recuerda esto para el futuro: nuestro cliente principal es Ferretería López.", "nuestro cliente principal es Ferretería López."},
		{"recuerda que el horario es de 9 a 6", "el horario es de 9 a 6"},
		{"Ten en cuenta que no trabajamos los domingos", "no trabajamos los domingos"},
		{"Acuérdate de que López paga a 30 días", "López paga a 30 días"},
		{"No olvides que el IVA es del 16%", "el IVA es del 16%"},
		{"Apunta que la reunión es el lunes a las 10", "la reunión es el lunes a las 10"},
		{"por favor, recuerda: facturamos los viernes", "facturamos los viernes"},
		{"Remember that our main client is Lopez Hardware", "our main client is Lopez Hardware"},
		{"Keep in mind we never ship on Sundays", "we never ship on Sundays"},
		{"remember this for the future: invoices go out on Fridays", "invoices go out on Fridays"},
		// not a remember message
		{"hola, qué tal", ""},
		{"¿Recuerdas el contrato de ayer?", ""},
		{"Recuérdame llamar a López mañana", ""},
		{"recuerda que", ""},
		{"recuerda cuál es el horario de la oficina?", ""},
		{"Necesito que recuerdes lo del contrato de López", ""},
	} {
		if got := parseRemember(tc.in); got != tc.want {
			t.Errorf("parseRemember(%q) = %q, want %q", tc.in, got, tc.want)
		}
	}
}

func TestParseRememberCapsTheFact(t *testing.T) {
	long := "recuerda que "
	for i := 0; i < 100; i++ {
		long += "palabra "
	}
	if got := []rune(parseRemember(long)); len(got) > maxRememberRunes {
		t.Fatalf("fact has %d runes", len(got))
	}
}
