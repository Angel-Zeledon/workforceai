package memory

import "testing"

func TestLooksSecret(t *testing.T) {
	for in, want := range map[string]bool{
		"nuestro cliente principal es Ferretería López":       false,
		"el horario es de 9 a 6 y el pin del portón es 4821":  false, // a short number is not a credential value
		"la contraseña del banco es Hunter2024":               true,
		"the password is abc123xyz":                           true,
		"la tarjeta es 4111 1111 1111 1111":                   true,
		"el token de acceso es nuevo cada mes":                false,
		"clave de acceso: Zq8rT5wLm2":                         true,
	} {
		if got := looksSecret(in); got != want {
			t.Errorf("looksSecret(%q) = %v, want %v", in, got, want)
		}
	}
}
