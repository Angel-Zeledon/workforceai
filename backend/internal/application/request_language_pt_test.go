package application

import "testing"

// Portuguese is a request language too: a Brazilian request in a Spanish or English organization is worked in Portuguese.
func TestRequestLanguagePortuguese(t *testing.T) {
	for text, want := range map[string]string{
		"Preciso revisar o contrato do fornecedor e enviar para o jurídico":    "pt",
		"Por favor, escreva uma proposta comercial para o cliente com o preço": "pt",
		"Quero que você revise o pipeline e me diga o que não está bem":        "pt",
		"Necesito revisar el contrato del proveedor y enviarlo a legal":        "es",
		"I need to review the supplier contract and send it to legal":          "en",
	} {
		if got := requestLanguage(text); got != want {
			t.Errorf("%q -> %q, want %q", text, got, want)
		}
	}
	if st := withRequestLanguage(RunStyle{Locale: "es"}, "Preciso revisar o contrato do fornecedor e enviar para o jurídico"); st.Locale != "pt" {
		t.Fatalf("a Portuguese request in a Spanish org = %q", st.Locale)
	}
	if st := withRequestLanguage(RunStyle{Locale: "pt-BR"}, "Preciso revisar o contrato do fornecedor e enviar para o jurídico"); st.Locale != "pt-BR" {
		t.Fatalf("a Portuguese request in a Portuguese org keeps the style = %q", st.Locale)
	}
	if st := withRequestLanguage(RunStyle{Locale: "pt"}, "Prepara una propuesta para el cliente con el precio y el margen"); st.Locale != "es" {
		t.Fatalf("a Spanish request in a Portuguese org = %q", st.Locale)
	}
}
