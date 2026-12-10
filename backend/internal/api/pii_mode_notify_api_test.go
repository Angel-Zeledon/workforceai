package api_test

import (
	"context"
	"strings"
	"sync"
	"testing"

	"aiworkforce/backend/internal/api"
	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/mailer"
	"aiworkforce/backend/internal/notify"
	"aiworkforce/backend/internal/piimode"
)

type piiMailbox struct {
	mu   sync.Mutex
	sent []mailer.Message
}

func (m *piiMailbox) Send(_ context.Context, msg mailer.Message) error {
	m.mu.Lock()
	m.sent = append(m.sent, msg)
	m.mu.Unlock()
	return nil
}

func (m *piiMailbox) to() map[string]string {
	m.mu.Lock()
	defer m.mu.Unlock()
	out := map[string]string{}
	for _, s := range m.sent {
		out[strings.ToLower(s.To)] = s.Subject + "\n" + s.Text
	}
	return out
}

func (m *piiMailbox) count() int {
	m.mu.Lock()
	defer m.mu.Unlock()
	return len(m.sent)
}

// The request of a leader to change the personal-data mode reaches the people who can decide it (platform
// administration and compliance holders, the owner included) and nobody else; it is audited with how many were told.
func TestPIIModeRequestNotifiesITAndCompliance(t *testing.T) {
	box := &piiMailbox{}
	p := newOfficeApprovals(t, func(o *opts) {
		o.v2 = true
		prev := o.deps
		o.deps = func(d *api.Deps) {
			if prev != nil {
				prev(d)
			}
			d.PIIMode = &piimode.Service{Store: piimode.NewMemStore(), Offices: d.Offices}
			if d.Notify == nil {
				d.Notify = &notify.Service{}
			}
			d.Notify.Mail = box
		}
	})
	e := p.e
	e.member(p.owner, "ti-pii@example.com", auth.RoleAdmin) // business + platform by default
	legalAdm := e.member(p.owner, "cumpl-pii@example.com", auth.RoleAdmin)
	finAdm := e.member(p.owner, "fin-pii@example.com", auth.RoleAdmin)
	emp := e.member(p.owner, "emp-pii2@example.com", auth.RoleMember)
	setFns := func(token string, fns ...string) {
		pr, err := e.svc.Authenticate(context.Background(), token)
		if err != nil {
			t.Fatal(err)
		}
		e.json("PUT", api1+"/members/"+pr.UserID+"/functions", p.owner.AccessToken, map[string]any{"functions": fns}, 200)
	}
	setFns(legalAdm, "compliance")
	setFns(finAdm, "finance")

	var legal string
	for _, o := range e.json("GET", api1+"/offices", p.owner.AccessToken, nil, 200)["offices"].([]any) {
		if row := o.(map[string]any); row["name"] == "Legal" {
			legal = row["id"].(string)
		}
	}
	if legal == "" {
		t.Fatal("Legal not found")
	}
	got := e.json("POST", api1+"/offices/"+legal+"/pii-mode/request", p.ana, map[string]any{"mode": "allow", "note": "la nómina de Legal necesita el RFC"}, 202)
	if got["notified"] != float64(5) {
		t.Fatalf("notified = %v, want 5 (owner, the fixture admins, TI, compliance): %v", got["notified"], box.to())
	}
	to := box.to()
	for _, want := range []string{p.owner.User.Email, "ti-pii@example.com", "cumpl-pii@example.com", "beto-ap@example.com", "carla-ap@example.com"} {
		body, ok := to[strings.ToLower(want)]
		if !ok {
			t.Errorf("%s was not told: %v", want, to)
			continue
		}
		if !strings.Contains(body, "Legal") || !strings.Contains(body, "RFC") {
			t.Errorf("notice for %s does not say the department and the reason: %q", want, body)
		}
		if strings.Contains(body, "allow") || strings.Contains(body, "mask") {
			t.Errorf("notice shows a technical mode name: %q", body)
		}
	}
	for _, not := range []string{"fin-pii@example.com", "emp-pii2@example.com"} {
		if _, ok := to[not]; ok {
			t.Errorf("%s must not be told", not)
		}
	}
	if len(to) != 5 {
		t.Errorf("recipients = %v", to)
	}
	_, raw := e.do("GET", api1+"/audit?type=pii_mode.requested", p.owner.AccessToken, nil, nil)
	if !strings.Contains(string(raw), `"notified":5`) {
		t.Errorf("audit does not say how many were told: %s", raw)
	}

	// a refused or invalid request tells nobody
	e.json("POST", api1+"/offices/"+legal+"/pii-mode/request", emp, map[string]any{"mode": "allow"}, 403)
	e.json("POST", api1+"/offices/"+legal+"/pii-mode/request", p.ana, map[string]any{"mode": "nope"}, 400)
	if box.count() != 5 {
		t.Errorf("a refused request sent mail: %d", box.count())
	}
}
