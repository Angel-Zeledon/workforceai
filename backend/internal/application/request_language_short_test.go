package application

import "testing"

// Short first-person requests are the usual ones in the chat: «I need to review a supplier contract» must not be worked
// (and answered, also by the simulated runtime) in the organization's other language.
func TestRequestLanguageShortFirstPerson(t *testing.T) {
	for text, want := range map[string]string{
		"I need to review a supplier contract":        "en",
		"Necesito revisar un contrato de proveedor":   "es",
		"Quiero revisar mi contrato con el proveedor": "es",
	} {
		if got := requestLanguage(text); got != want {
			t.Errorf("%q -> %q, want %q", text, got, want)
		}
	}
	if st := withRequestLanguage(RunStyle{Locale: "es"}, "I need to review a supplier contract"); st.Locale != "en" {
		t.Fatalf("locale = %q", st.Locale)
	}
}
