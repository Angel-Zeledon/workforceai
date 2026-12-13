package inboxes

import (
	"strings"
	"testing"
)

// ParseEmail tells apart a PASSED, a FAILED and an unknown sender check: unknown is never a pass.
func TestParseEmailAuthVerdict(t *testing.T) {
	pm := func(spf string) []byte {
		h := ""
		if spf != "" {
			h = `,"Headers":[{"Name":"Received-SPF","Value":"` + spf + ` (domain of x)"}]`
		}
		return []byte(`{"From":"Ana <ana@corp.com>","To":"ventas-abc@in.example.com","Subject":"Hola","TextBody":"Factura","MessageID":"m1"` + h + `}`)
	}
	for _, c := range []struct {
		spf          string
		pass, failed bool
	}{{"pass", true, false}, {"fail", false, true}, {"", false, false}, {"softfail", false, false}} {
		m, err := ParseEmail("auto", "application/json", pm(c.spf))
		if err != nil {
			t.Fatal(err)
		}
		if m.AuthPassed != c.pass || m.AuthFailed != c.failed || m.From != "ana@corp.com" || !strings.Contains(m.To, "in.example.com") || m.Text != "Factura" {
			t.Errorf("spf=%q -> %+v", c.spf, m)
		}
	}
	// Mailgun carries its verdict in the message headers
	mg := `{"from":"ana@corp.com","recipient":"x@in.example.com","subject":"s","body-plain":"hola","message-headers":"[[\"X-Mailgun-Spf\",\"Pass\"]]"}`
	m, err := ParseEmail("mailgun", "application/json", []byte(mg))
	if err != nil || !m.AuthPassed || m.AuthFailed {
		t.Fatalf("mailgun = %+v %v", m, err)
	}
	if _, err := ParseEmail("auto", "application/json", []byte(`{"nope":1}`)); err == nil {
		t.Fatal("garbage accepted")
	}
}
