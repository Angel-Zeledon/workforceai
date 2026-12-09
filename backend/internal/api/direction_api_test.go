package api_test

import (
	"context"
	"encoding/json"
	"strings"
	"testing"
	"time"

	"aiworkforce/backend/internal/academy"
	"aiworkforce/backend/internal/api"
	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/domain"
)

type dirRow struct {
	ID              string     `json:"id"`
	Name            string     `json:"name"`
	General         bool       `json:"general"`
	Visibility      string     `json:"visibility"`
	People          int        `json:"people"`
	Agents          int        `json:"agents"`
	WorkInProgress  int        `json:"work_in_progress"`
	PendingApproval int        `json:"pending_approvals"`
	OldestPendingAt *time.Time `json:"oldest_pending_at"`
	SpentMonthUSD   float64    `json:"spent_month_usd"`
	Certified       *int       `json:"certified"`
	Trained         *int       `json:"trained"`
	NeedsAttention  bool       `json:"needs_attention"`
}

func (p *officeApprovals) panel(token string, want int) ([]dirRow, string) {
	p.e.t.Helper()
	resp, raw := p.e.do("GET", api1+"/direction/departments", token, nil, nil)
	if resp.StatusCode != want {
		p.e.t.Fatalf("GET direction = %d, want %d: %s", resp.StatusCode, want, raw)
	}
	var out struct {
		Departments []dirRow `json:"departments"`
	}
	if want == 200 {
		if err := json.Unmarshal(raw, &out); err != nil {
			p.e.t.Fatal(err)
		}
	}
	return out.Departments, string(raw)
}

func dirByName(rows []dirRow, name string) dirRow {
	for _, r := range rows {
		if r.Name == name {
			return r
		}
	}
	return dirRow{}
}

func TestDirectionPanel(t *testing.T) {
	st := academy.NewMemStore()
	p := newOfficeApprovals(t, func(o *opts) {
		prev := o.deps
		o.deps = func(d *api.Deps) {
			if prev != nil {
				prev(d)
			}
			d.Academy = academy.New(academy.Config{Store: st, Catalog: academy.LoadDir("../academy/testdata", nil, 30),
				People: func(ctx context.Context, org string) ([]academy.Person, error) {
					pr, _ := auth.PrincipalFrom(ctx)
					ms, err := d.Auth.ListMembers(ctx, auth.Principal{UserID: pr.UserID, OrgID: org, Role: auth.RoleOwner})
					out := []academy.Person{}
					for _, m := range ms {
						out = append(out, academy.Person{UserID: m.UserID, Name: m.Name, Email: m.Email})
					}
					return out, err
				}})
		}
	})
	e, ctx := p.e, context.Background()
	listing := e.json("GET", api1+"/offices", p.owner.AccessToken, nil, 200)
	var legalID, privID string
	for _, x := range listing["offices"].([]any) {
		o := x.(map[string]any)
		switch o["name"] {
		case "Legal":
			legalID = o["id"].(string)
		case "Privada":
			privID = o["id"].(string)
		}
	}
	now := time.Now().UTC()
	old := now.Add(-50 * time.Hour)
	for _, r := range []domain.Request{
		{ID: "r1", Text: "secreto de la privada", Status: domain.RequestRunning, OfficeID: privID},
		{ID: "r2", Text: "x", Status: domain.RequestRunning, OfficeID: legalID},
		{ID: "r3", Text: "x", Status: domain.RequestAwaitingApproval, OfficeID: legalID},
		{ID: "r4", Text: "x", Status: domain.RequestDone, OfficeID: legalID},
	} {
		r.CreatedAt = now
		if err := e.store.CreateRequest(ctx, p.org, r); err != nil {
			t.Fatal(err)
		}
	}
	p.approval("a1", "legal")
	p.approval("a2", "legal")
	p.approval("a3", "hr")
	if err := e.store.CreateApproval(ctx, p.org, domain.Approval{ID: "a4", TaskID: "t-a4", AgentID: "sales", Action: "send", Title: "viejo", Risk: "low",
		Status: domain.ApprovalPending, CreatedAt: old, RequiredApprovals: 1, Decisions: []domain.ApprovalDecision{}}); err != nil {
		t.Fatal(err)
	}
	for _, u := range []domain.UsageEntry{
		{ID: "u1", AgentID: "legal", CostUSD: 1.5, TS: now},
		{ID: "u2", AgentID: "legal", CostUSD: 0.5, TS: now},
		{ID: "u3", AgentID: "hr", CostUSD: 3, TS: now},
		{ID: "u4", AgentID: "legal", CostUSD: 100, TS: now.AddDate(0, -2, 0)}, // another month
	} {
		if err := e.store.AddUsage(ctx, p.org, u); err != nil {
			t.Fatal(err)
		}
	}
	// Ana (Legal) and Beto (admin, General only) hold a leader/direction certificate; Ana also has the old employee
	// certificate and a current training record, Beto only the training (the old certificate counts for nothing now)
	for i, c := range []struct{ user, cert string }{{e.userID(p.ana), "lider"}, {e.userID(p.beto), "direccion"}, {e.userID(p.ana), "empleado"}} {
		if err := st.AddCertificate(ctx, p.org, academy.Certificate{Code: "C" + string(rune('A'+i)), UserID: c.user, Cert: c.cert, IssuedAt: now}); err != nil {
			t.Fatal(err)
		}
	}
	if err := st.AddTrainingRecord(ctx, p.org, academy.TrainingRecord{UserID: e.userID(p.ana), Module: "empleado", Version: academy.EmbeddedTraining().Version, CompletedAt: now}); err != nil {
		t.Fatal(err)
	}

	// the owner and any admin (even one outside every office) see every department; leads and members do not
	p.panel(p.ana, 403) // the lead of Legal
	rows, _ := p.panel(p.owner.AccessToken, 200)
	if len(rows) != 4 {
		t.Fatalf("rows = %+v", rows)
	}
	if beto, _ := p.panel(p.beto, 200); len(beto) != 4 {
		t.Fatalf("admin sees %d offices", len(beto))
	}
	p.panel(e.member(p.owner, "plain-dir@example.com", auth.RoleMember), 403)

	l, pr, g, f := dirByName(rows, "Legal"), dirByName(rows, "Privada"), dirByName(rows, "General"), dirByName(rows, "Finanzas")
	if l.WorkInProgress != 2 || l.PendingApproval != 2 || l.SpentMonthUSD != 2 || l.Agents != 1 || l.Visibility != "open" {
		t.Fatalf("legal = %+v", l)
	}
	if pr.WorkInProgress != 1 || pr.PendingApproval != 1 || pr.SpentMonthUSD != 3 || pr.Visibility != "private" {
		t.Fatalf("privada = %+v", pr)
	}
	if !g.General || g.PendingApproval != 1 || g.OldestPendingAt == nil || time.Since(*g.OldestPendingAt) < 49*time.Hour {
		t.Fatalf("general = %+v", g)
	}
	if f.PendingApproval != 0 || f.NeedsAttention || f.WorkInProgress != 0 || f.SpentMonthUSD != 0 {
		t.Fatalf("finanzas = %+v", f)
	}
	if l.Certified == nil || *l.Certified != 1 || g.Certified == nil || *g.Certified != 2 || f.Certified == nil || *f.Certified != 0 {
		t.Fatalf("certified: legal=%v general=%v finanzas=%v", l.Certified, g.Certified, f.Certified)
	}
	if l.Trained == nil || *l.Trained != 1 || g.Trained == nil || *g.Trained != 1 || f.Trained == nil || *f.Trained != 0 {
		t.Fatalf("trained: legal=%v general=%v finanzas=%v", *l.Trained, *g.Trained, *f.Trained)
	}
	// the oldest approval waiting goes first, the quiet office last
	if rows[0].Name != "General" || !rows[0].NeedsAttention || rows[3].Name != "Finanzas" {
		t.Fatalf("order = %+v", rows)
	}
	if l.People < 1 || g.People < 4 {
		t.Fatalf("people: legal=%d general=%d", l.People, g.People)
	}

	// privacy: counts only, never the content of the work of a private office
	_, raw := p.panel(p.owner.AccessToken, 200)
	for _, leak := range []string{"secreto de la privada", "aprobación a3"} {
		if strings.Contains(raw, leak) {
			t.Fatalf("the panel leaks %q: %s", leak, raw)
		}
	}
	for _, field := range []string{`"title"`, `"text"`, `"details"`, `"action"`} {
		if strings.Contains(raw, field) {
			t.Fatalf("the panel carries %s: %s", field, raw)
		}
	}
}

func TestDirectionPanelWithoutTraining(t *testing.T) {
	p := newOfficeApprovals(t)
	rows, _ := p.panel(p.owner.AccessToken, 200)
	for _, r := range rows {
		if r.Certified != nil || r.Trained != nil {
			t.Fatalf("certified must be omitted without the training centre: %+v", r)
		}
	}
}
