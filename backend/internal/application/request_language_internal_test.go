package application

import "testing"

func TestRequestLanguage(t *testing.T) {
	for text, want := range map[string]string{
		"Write a short thank-you note to a customer who just renewed their annual contract.": "en",
		"Prepara una propuesta comercial para Ferretería López con el precio y el margen":     "es",
		"Hola":                          "",
		"Revisa el CRM y el pipeline":   "es",
		"CRM pipeline Q4 KPI":           "",
		"Please send the report to Ana": "en",
	} {
		if got := requestLanguage(text); got != want {
			t.Errorf("%q -> %q, want %q", text, got, want)
		}
	}
	if st := withRequestLanguage(RunStyle{}, "Write a short thank-you note to a customer who just renewed their contract."); st.Locale != "en" {
		t.Fatalf("an English request in a Spanish org = %q", st.Locale)
	}
	if st := withRequestLanguage(RunStyle{Locale: "en"}, "Prepara una propuesta para el cliente con el precio y el margen"); st.Locale != "es" {
		t.Fatalf("a Spanish request in an English org = %q", st.Locale)
	}
	if st := withRequestLanguage(RunStyle{Locale: "es", Tone: "cl"}, "Revisa el CRM"); st.Locale != "es" || st.Tone != "cl" {
		t.Fatalf("unsure keeps the org style: %+v", st)
	}
}
