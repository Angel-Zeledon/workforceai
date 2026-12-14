package m365

import "testing"

// Every text exists in es, en and pt: a missing pt key would fall back to Spanish.
func TestLocaleParity_msgs(t *testing.T) {
	for _, loc := range []string{"en", "pt"} {
		for k := range msgs["es"] {
			if v, ok := msgs[loc][k]; !ok || v == "" {
				t.Errorf("%s: missing %q", loc, k)
			}
		}
	}
}
