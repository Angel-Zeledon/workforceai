package slackapp

import "testing"

// Every text exists in es, en and pt: a missing pt key would fall back to Spanish.
func TestLocaleParity_askText(t *testing.T) {
	for _, loc := range []string{"en", "pt"} {
		for k := range askText["es"] {
			if v, ok := askText[loc][k]; !ok || v == "" {
				t.Errorf("%s: missing %q", loc, k)
			}
		}
	}
}
