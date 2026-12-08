package api_test

import (
	"context"
	"encoding/json"
	"sort"
	"strings"
	"testing"
	"time"

	"aiworkforce/backend/internal/academy"
	"aiworkforce/backend/internal/api"
	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/outcomes"
)

type adoWeek struct {
	Start            string   `json:"start"`
	ActivePeople     int      `json:"active_people"`
	Conversations    int      `json:"conversations"`
	RequestsDone     int      `json:"requests_done"`
	ApprovalsDecided int      `json:"approvals_decided"`
	AvgDecisionHours *float64 `json:"avg_decision_hours"`
}

type adoDept struct {
	ID              string `json:"id"`
	Name            string `json:"name"`
	CountsOnly      bool   `json:"counts_only"`
	People          int    `json:"people"`
	ActiveInRange   int    `json:"active_people_range"`
	NotStartedCount int    `json:"not_started_count"`
	NotStarted      []struct {
		UserID string `json:"user_id"`
		Name   string `json:"name"`
	} `json:"not_started"`
	Certified *int      `json:"certified"`
	Trained   *int      `json:"trained"`
	Weeks     []adoWeek `json:"weeks"`
	Totals    struct {
		Conversations    int      `json:"conversations"`
		RequestsDone     int      `json:"requests_done"`
		ApprovalsDecided int      `json:"approvals_decided"`
		AvgDecisionHours *float64 `json:"avg_decision_hours"`
	} `json:"totals"`
	TopAgents []struct {
		AgentID string `json:"agent_id"`
		Name    string `json:"name"`
		Uses    int    `json:"uses"`
	} `json:"top_agents"`
	AgentsUsed int `json:"agents_used"`
}

func (p *officeApprovals) adoption(token, query string, want int) ([]adoDept, []string, string) {
	p.e.t.Helper()
	resp, raw := p.e.do("GET", api1+"/direction/adoption"+query, token, nil, nil)
	if resp.StatusCode != want {
		p.e.t.Fatalf("GET adoption%s = %d, want %d: %s", query, resp.StatusCode, want, raw)
	}
	var out struct {
		Weeks       []string  `json:"weeks"`
		Departments []adoDept `json:"departments"`
	}
	if want == 200 {
		if err := json.Unmarshal(raw, &out); err != nil {
			p.e.t.Fatal(err)
		}
	}
	return out.Departments, out.Weeks, string(raw)
}

func adoByName(rows []adoDept, name string) adoDept {
	for _, r := range rows {
		if r.Name == name {
			return r
		}
	}
	return adoDept{}
}

func TestDirectionAdoption(t *testing.T) {
	// "now" is Wednesday 2030-03-13; four weeks start on Monday 02-18, 02-25, 03-04 and 03-11 (UTC)
	defer api.SetAdoptionClock(func() time.Time { return time.Date(2030, 3, 13, 10, 0, 0, 0, time.UTC) })()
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
	// names of people only appear when the company declared its legal basis (the default, aggregated, is tested in outcomes_api_test.go)
	if err := e.store.PutUsageDetail(ctx, p.org, outcomes.UsageDetail{Enabled: true, LegalBasis: "Acuerdo con la representación de los trabajadores"}); err != nil {
		t.Fatal(err)
	}
	plainTok := e.member(p.owner, "plain-ado@example.com", auth.RoleMember)
	plain := e.userID(plainTok)
	ana, owner, beto, carla := e.userID(p.ana), e.userID(p.owner.AccessToken), e.userID(p.beto), e.userID(p.carla)
	var legalID, privID string
	for _, x := range e.json("GET", api1+"/offices", p.owner.AccessToken, nil, 200)["offices"].([]any) {
		o := x.(map[string]any)
		switch o["name"] {
		case "Legal":
			legalID = o["id"].(string)
		case "Privada":
			privID = o["id"].(string)
		}
	}
	at := func(s string) time.Time {
		ts, err := time.Parse(time.RFC3339, s)
		if err != nil {
			t.Fatal(err)
		}
		return ts
	}
	turn := func(ts, actor, conv, office string, agents ...string) domain.AuditLog {
		return domain.AuditLog{TS: at(ts), Actor: actor, Action: "chat.turn", Entity: "conversation", EntityID: conv,
			Details: map[string]any{"turn_id": ts, "intent": "chat", "responders": agents, "office": office}}
	}
	logs := []domain.AuditLog{
		turn("2030-02-10T09:00:00Z", ana, "c0", legalID, "legal"), // before the range: she has started, no week counts it
		turn("2030-02-19T10:00:00Z", ana, "c1", legalID, "legal"),
		turn("2030-02-20T10:00:00Z", ana, "c1", legalID, "legal"), // the same conversation
		turn("2030-02-21T10:00:00Z", ana, "c2", legalID, "legal"),
		turn("2030-02-24T23:59:59Z", ana, "c7", legalID, "legal"),            // last second of the first week
		turn("2030-02-25T00:00:00Z", ana, "c3", legalID, "legal"),            // first second of the second
		turn("2030-02-27T10:00:00Z", owner, "c4", "", "sales"),               // no office recorded: the one of the agent (General)
		{TS: at("2030-02-28T08:00:00Z"), Actor: beto, Action: "request.created", Entity: "request", EntityID: "r20", Details: map[string]any{"office": ""}},
		{TS: at("2030-02-28T12:00:00Z"), Actor: "system", Action: "request.status.done", Entity: "request", EntityID: "r10"},
		turn("2030-03-01T10:00:00Z", carla, "c5", privID, "hr"),
		turn("2030-03-11T09:00:00Z", ana, "c6", legalID, "legal"),
		{TS: at("2030-03-12T10:00:00Z"), Actor: "system", Action: "request.status.done", Entity: "request", EntityID: "r11"},
		{TS: at("2030-03-12T11:00:00Z"), Actor: "system", Action: "request.status.done", Entity: "request", EntityID: "r12"},
		{TS: at("2030-03-13T09:00:00Z"), Actor: "system", Action: "request.status.done", Entity: "request", EntityID: "r13"},
		turn("2030-03-20T09:00:00Z", ana, "c8", legalID, "legal"), // next week: outside the range
	}
	// before the range: a finished request that no week counts
	logs = append([]domain.AuditLog{{TS: at("2030-02-01T10:00:00Z"), Actor: "system", Action: "request.status.done", Entity: "request", EntityID: "r14"}}, logs...)
	sort.SliceStable(logs, func(i, j int) bool { return logs[i].TS.Before(logs[j].TS) })
	for _, l := range logs {
		if err := e.store.AddAudit(ctx, p.org, l); err != nil {
			t.Fatal(err)
		}
	}
	for id, office := range map[string]string{"r10": legalID, "r11": legalID, "r12": legalID, "r13": privID, "r14": legalID} {
		if err := e.store.CreateRequest(ctx, p.org, domain.Request{ID: id, Text: "secreto " + id, Status: domain.RequestDone, OfficeID: office, CreatedAt: at("2030-01-01T00:00:00Z")}); err != nil {
			t.Fatal(err)
		}
	}
	approval := func(id, agent, created, resolved string, st domain.ApprovalStatus, decisions ...domain.ApprovalDecision) {
		ap := domain.Approval{ID: id, TaskID: "t-" + id, AgentID: agent, Action: "send", Title: "titulo " + id, Risk: "low", Status: st,
			CreatedAt: at(created), RequiredApprovals: 1, Decisions: decisions}
		if resolved != "" {
			r := at(resolved)
			ap.ResolvedAt = &r
		}
		if err := e.store.CreateApproval(ctx, p.org, ap); err != nil {
			t.Fatal(err)
		}
	}
	approval("a1", "legal", "2030-03-10T08:00:00Z", "2030-03-10T10:00:00Z", domain.ApprovalApproved, domain.ApprovalDecision{By: ana}) // Sunday: still week 3
	approval("a2", "legal", "2030-03-05T10:00:00Z", "2030-03-05T14:00:00Z", domain.ApprovalRejected)
	approval("a3", "legal", "2030-03-05T10:00:00Z", "2030-03-05T10:00:00Z", domain.ApprovalApproved, domain.ApprovalDecision{By: "standing:s1"}) // nobody was asked
	approval("a4", "legal", "2030-03-06T10:00:00Z", "", domain.ApprovalPending)
	approval("a5", "hr", "2030-03-12T08:00:00Z", "2030-03-12T09:30:00Z", domain.ApprovalApproved, domain.ApprovalDecision{By: carla})
	approval("a6", "legal", "2030-01-30T08:00:00Z", "2030-02-01T08:00:00Z", domain.ApprovalApproved, domain.ApprovalDecision{By: ana}) // before the range
	for i, c := range []struct{ user, cert string }{{ana, "lider"}, {beto, "direccion"}, {ana, "empleado"}} { // the old employee certificate counts for nothing
		if err := st.AddCertificate(ctx, p.org, academy.Certificate{Code: "AD" + string(rune('A'+i)), UserID: c.user, Cert: c.cert, IssuedAt: at("2030-03-01T00:00:00Z")}); err != nil {
			t.Fatal(err)
		}
	}
	if err := st.AddTrainingRecord(ctx, p.org, academy.TrainingRecord{UserID: ana, Module: "empleado", Version: academy.EmbeddedTraining().Version, CompletedAt: at("2030-03-01T00:00:00Z")}); err != nil {
		t.Fatal(err)
	}

	rows, weeks, _ := p.adoption(p.owner.AccessToken, "?weeks=4", 200)
	if strings.Join(weeks, ",") != "2030-02-18,2030-02-25,2030-03-04,2030-03-11" {
		t.Fatalf("weeks = %v", weeks)
	}
	l, g, pr := adoByName(rows, "Legal"), adoByName(rows, "General"), adoByName(rows, "Privada")
	if len(rows) != 4 || len(l.Weeks) != 4 {
		t.Fatalf("rows = %d, legal weeks = %d", len(rows), len(l.Weeks))
	}
	hours := func(f *float64) float64 {
		if f == nil {
			return -1
		}
		return *f
	}
	want := []adoWeek{
		{Start: "2030-02-18", ActivePeople: 1, Conversations: 3}, // c1 twice counts once; the second of 02-24 belongs here
		{Start: "2030-02-25", ActivePeople: 1, Conversations: 1, RequestsDone: 1},
		{Start: "2030-03-04", ApprovalsDecided: 2},
		{Start: "2030-03-11", ActivePeople: 1, Conversations: 1, RequestsDone: 2},
	}
	for i, w := range want {
		got := l.Weeks[i]
		if got.Start != w.Start || got.ActivePeople != w.ActivePeople || got.Conversations != w.Conversations || got.RequestsDone != w.RequestsDone || got.ApprovalsDecided != w.ApprovalsDecided {
			t.Fatalf("legal week %d = %+v, want %+v", i, got, w)
		}
	}
	if hours(l.Weeks[2].AvgDecisionHours) != 3 || l.Weeks[0].AvgDecisionHours != nil || hours(l.Totals.AvgDecisionHours) != 3 {
		t.Fatalf("legal decision times = %v %v %v", l.Weeks[2].AvgDecisionHours, l.Weeks[0].AvgDecisionHours, l.Totals.AvgDecisionHours)
	}
	if l.Totals.Conversations != 5 || l.Totals.RequestsDone != 3 || l.Totals.ApprovalsDecided != 2 || l.ActiveInRange != 1 || l.AgentsUsed != 1 {
		t.Fatalf("legal totals = %+v active=%d agents=%d", l.Totals, l.ActiveInRange, l.AgentsUsed)
	}
	if len(l.TopAgents) != 1 || l.TopAgents[0].AgentID != "legal" || l.TopAgents[0].Uses != 6 {
		t.Fatalf("legal agents = %+v", l.TopAgents)
	}
	if l.People != 1 || l.NotStartedCount != 0 || l.CountsOnly || l.Certified == nil || *l.Certified != 1 {
		t.Fatalf("legal = %+v", l)
	}
	// General: the turn without an office goes to the office of its agent; a request counts its asker as active
	if g.Weeks[1].ActivePeople != 2 || g.Weeks[1].Conversations != 1 || g.ActiveInRange != 2 {
		t.Fatalf("general = %+v", g)
	}
	if g.NotStartedCount != 1 || len(g.NotStarted) != 1 || g.NotStarted[0].UserID != plain {
		t.Fatalf("not started = %+v", g.NotStarted)
	}
	if g.Certified == nil || *g.Certified != 2 {
		t.Fatalf("general certified = %v", g.Certified)
	}
	if l.Trained == nil || *l.Trained != 1 || g.Trained == nil || *g.Trained != 1 {
		t.Fatalf("trained legal=%v general=%v", l.Trained, g.Trained)
	}
	// a private office the owner is not part of: numbers only
	if !pr.CountsOnly || pr.Weeks[1].ActivePeople != 1 || pr.Weeks[3].RequestsDone != 1 || pr.Weeks[3].ApprovalsDecided != 1 || hours(pr.Weeks[3].AvgDecisionHours) != 1.5 {
		t.Fatalf("privada (owner) = %+v", pr)
	}
	if len(pr.TopAgents) != 0 || len(pr.NotStarted) != 0 {
		t.Fatalf("privada leaks names: %+v", pr)
	}
	// its own lead sees the names
	carlaRows, _, _ := p.adoption(p.carla, "?weeks=4", 200)
	if cp := adoByName(carlaRows, "Privada"); cp.CountsOnly || len(cp.TopAgents) != 1 || cp.TopAgents[0].AgentID != "hr" {
		t.Fatalf("privada (lead) = %+v", cp)
	}

	// the lead of Legal sees Legal only; asking for another department is refused; a plain member sees nothing
	anaRows, _, _ := p.adoption(p.ana, "", 200)
	if len(anaRows) != 1 || anaRows[0].Name != "Legal" || len(anaRows[0].Weeks) != 8 {
		t.Fatalf("lead sees %+v", anaRows)
	}
	p.adoption(p.ana, "?office="+privID, 403)
	if one, _, _ := p.adoption(p.ana, "?office="+legalID+"&weeks=12", 200); len(one) != 1 || len(one[0].Weeks) != 12 {
		t.Fatalf("filtered = %+v", one)
	}
	p.adoption(plainTok, "", 403)
	p.adoption(p.owner.AccessToken, "?weeks=3", 400)
	p.adoption(p.owner.AccessToken, "?weeks=13", 400)
	p.adoption(p.owner.AccessToken, "?office=nope", 404)
	if only, _, _ := p.adoption(p.beto, "?office="+privID, 200); len(only) != 1 || only[0].Name != "Privada" {
		t.Fatalf("admin filter = %+v", only)
	}

	// use only: no text of any work, no savings
	_, _, raw := p.adoption(p.owner.AccessToken, "", 200)
	for _, leak := range []string{"secreto", "titulo", `"text"`, `"title"`, `"details"`, "saved", "ahorr"} {
		if strings.Contains(raw, leak) {
			t.Fatalf("the report carries %q: %s", leak, raw)
		}
	}
}
