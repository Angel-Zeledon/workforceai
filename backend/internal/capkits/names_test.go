package capkits

import "testing"

// The cards of the company's own MCP and database have a name per language: «Base de datos de la empresa» showed in
// the English catalog.
func TestGenericCardsAreNamedInEveryLanguage(t *testing.T) {
	for _, id := range []string{"company_mcp", "company_database"} {
		e, ok := Get(id)
		if !ok {
			t.Fatalf("%s is not in the catalog", id)
		}
		es, en, pt := e.NameIn("es"), e.NameIn("en"), e.NameIn("pt-BR")
		if es == "" || en == "" || pt == "" {
			t.Fatalf("%s: a name is missing: %q %q %q", id, es, en, pt)
		}
		if en == es || pt == es {
			t.Errorf("%s: a language keeps the Spanish name: %q %q %q", id, es, en, pt)
		}
	}
	// a vendor system keeps its own name in every language
	if e, ok := Get("docusign"); !ok || e.NameIn("en") != e.NameIn("es") {
		t.Errorf("a vendor name must not change with the language: %+v", e)
	}
}

// Sending for signature binds the company: it is always approved by a person (DESTRUCTIVE is the class that always
// asks), whatever the label of the group says.
func TestSendingForSignatureAlwaysAsksForApproval(t *testing.T) {
	for _, c := range []struct{ id, tool string }{{"adobe_sign", "send_agreement"}, {"docusign", "send_envelope"}} {
		e, ok := Get(c.id)
		if !ok {
			t.Fatalf("%s missing", c.id)
		}
		found := false
		for _, tl := range e.Tools {
			if tl.Name == c.tool {
				found = true
				if Approval(tl.Risk) != "always" {
					t.Errorf("%s/%s: approval %q, it must always ask", c.id, c.tool, Approval(tl.Risk))
				}
			}
		}
		if !found {
			t.Errorf("%s has no %s", c.id, c.tool)
		}
	}
}
