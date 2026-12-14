package application

import (
	"strings"
	"testing"
)

// The approval card of an email is written in the language of the run: an English organization never reads «Enviar
// correo», «Para:» or «Asunto:».
func TestApprovalCardSpeaksTheLanguageOfTheRun(t *testing.T) {
	tr := ToolRequest{Tool: "email", Action: "send", Args: map[string]any{"to": "ana@acme.com", "subject": "Quote", "body": "Hello", "attachments": []any{"a"}}}
	cases := map[string][]string{
		"en": {"Send email: Follow up", "To: ana@acme.com", "Subject: Quote", "Attachments: 1"},
		"pt": {"Enviar e-mail: Follow up", "Para: ana@acme.com", "Assunto: Quote", "Anexos: 1"},
		"es": {"Enviar correo: Follow up", "Para: ana@acme.com", "Asunto: Quote", "Adjuntos: 1"},
	}
	for loc, want := range cases {
		title, details := approvalTextIn(loc, tr, "Follow up")
		all := title + "\n" + details
		for _, w := range want {
			if !strings.Contains(all, w) {
				t.Errorf("%s: %q is missing in %q", loc, w, all)
			}
		}
	}
	title, details := approvalTextIn("en-US", tr, "Follow up")
	for _, es := range []string{"Enviar", "Asunto", "Adjuntos", "Para:"} {
		if strings.Contains(title+details, es) {
			t.Errorf("English card has Spanish %q: %s %s", es, title, details)
		}
	}
}

func TestApprovalMCPCardAndFallback(t *testing.T) {
	args := map[string]any{"tool": "x", "arguments": map[string]any{"a": ""}}
	title, details := MCPApprovalTextIn("en", args, nil)
	if !strings.HasPrefix(title, "Run an external tool") || !strings.Contains(details, "Tool: x") || !strings.Contains(details, "(empty)") {
		t.Fatalf("%q %q", title, details)
	}
	if ApprovalLocale("") != "es" || ApprovalLocale("pt_BR") != "pt" || ApprovalLocale("EN-gb") != "en" {
		t.Fatal("locale normalization")
	}
	// every fixed word has the three languages
	for k, v := range approvalWords {
		for i, s := range v {
			if s == "" {
				t.Errorf("word %s has no text at %d", k, i)
			}
		}
	}
}
