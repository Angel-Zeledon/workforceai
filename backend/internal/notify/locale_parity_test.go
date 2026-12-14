package notify

import "testing"

// Every user-visible text of the notices exists in es, en and pt: a missing pt key would fall back to Spanish.
func TestTextKeysSameInEveryLanguage(t *testing.T) {
	for _, loc := range []string{"en", "pt"} {
		for k := range text["es"] {
			if v, ok := text[loc][k]; !ok || v == "" {
				t.Errorf("%s: missing key %q", loc, k)
			}
		}
		for k := range text[loc] {
			if _, ok := text["es"][k]; !ok {
				t.Errorf("%s: key %q is not in es", loc, k)
			}
		}
	}
}
