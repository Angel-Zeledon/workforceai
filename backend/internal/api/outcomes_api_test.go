package api_test

import (
	"context"
	"encoding/json"
	"strings"
	"testing"
	"time"

	"aiworkforce/backend/internal/api"
	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/events"
	"aiworkforce/backend/internal/outcomes"
)

type outGroup struct {
	ID       string `json:"id"`
	Name     string `json:"name"`
	Measures struct {
		Cases            int      `json:"cases"`
		Few              bool     `json:"few"`
		CycleMedianHours *float64 `json:"cycle_median_hours"`
		UnattendedPct    *float64 `json:"unattended_pct"`
		Exceptions       int      `json:"exceptions"`
	} `json:"measures"`
	Baseline *struct {
		BaselineHours float64  `json:"baseline_hours"`
		ChangePct     *float64 `json:"change_pct"`
	} `json:"baseline"`
	CountsOnly bool       `json:"counts_only"`
	Agents     []outGroup `json:"agents"`
	Kinds      []outGroup `json:"kinds"`
}

func (p *officeApprovals) outcomes(token, query string, want int) []outGroup {
	p.e.t.Helper()
	resp, raw := p.e.do("GET", api1+"/direction/outcomes"+query, token, nil, nil)
	if resp.StatusCode != want {
		p.e.t.Fatalf("GET outcomes%s = %d, want %d: %s", query, resp.StatusCode, want, raw)
	}
	var out struct {
		Departments []outGroup `json:"departments"`
	}
	if want == 200 {
		if err := json.Unmarshal(raw, &out); err != nil {
			p.e.t.Fatal(err)
		}
	}
	return out.Departments
}

func outByName(rows []outGroup, name string) outGroup {
	for _, r := range rows {
		if r.Name == name {
			return r
		}
	}
	return outGroup{}
}

func TestDirectionOutcomes(t *testing.T) {
	defer api.SetAdoptionClock(func() time.Time { return time.Date(2030, 3, 13, 10, 0, 0, 0, time.UTC) })()
	p := newOfficeApprovals(t)
	e, ctx := p.e, context.Background()
	if err := e.store.PutUsageDetail(ctx, p.org, outcomes.UsageDetail{Enabled: true, LegalBasis: "Acuerdo con la representación de los trabajadores"}); err != nil { // small groups only show figures with the named detail on
		t.Fatal(err)
	}
	plain := e.member(p.owner, "plain-out@example.com", auth.RoleMember)
	var legalID, privID, finID string
	for _, x := range e.json("GET", api1+"/offices", p.owner.AccessToken, nil, 200)["offices"].([]any) {
		o := x.(map[string]any)
		switch o["name"] {
		case "Legal":
			legalID = o["id"].(string)
		case "Privada":
			privID = o["id"].(string)
		case "Finanzas":
			finID = o["id"].(string)
		}
	}
	at := func(s string) time.Time {
		ts, err := time.Parse(time.RFC3339, s)
		if err != nil {
			t.Fatal(err)
		}
		return ts
	}
	add := func(id, agent, office string, st domain.TaskStatus, hours float64) {
		created := at("2030-03-05T08:00:00Z")
		fin := created.Add(time.Duration(hours * float64(time.Hour)))
		tk := domain.Task{ID: id, RequestID: "r-" + id, Title: "secreto " + id, AgentID: agent, Status: st, CreatedAt: created, FinishedAt: &fin, OfficeID: office,
			Output: &domain.StructuredOutput{Metrics: map[string]any{}}}
		if err := e.store.CreateTask(ctx, p.org, tk); err != nil {
			t.Fatal(err)
		}
	}
	for i, h := range []float64{2, 4, 6, 8, 10, 12} {
		add("l"+string(rune('a'+i)), "legal", legalID, domain.TaskDone, h)
	}
	add("lz", "legal", legalID, domain.TaskFailed, 1)
	add("p1", "hr", privID, domain.TaskDone, 3)
	add("p2", "hr", privID, domain.TaskDone, 3)

	// the owner sees every department; Legal has enough cases, Privada is counts only, Finanzas has nothing yet
	rows := p.outcomes(p.owner.AccessToken, "", 200)
	l, pr, fin := outByName(rows, "Legal"), outByName(rows, "Privada"), outByName(rows, "Finanzas")
	if l.Measures.Cases != 7 || l.Measures.Few || l.Measures.CycleMedianHours == nil || *l.Measures.CycleMedianHours != 7 || l.Measures.Exceptions != 1 {
		t.Fatalf("legal = %+v", l.Measures)
	}
	if len(l.Agents) != 1 || l.Agents[0].ID != "legal" {
		t.Errorf("legal agents = %+v", l.Agents)
	}
	if !pr.CountsOnly || len(pr.Agents) != 0 || pr.Measures.Cases != 2 || !pr.Measures.Few || pr.Measures.CycleMedianHours != nil {
		t.Errorf("a private department the owner is not part of: counts only, few cases: %+v", pr)
	}
	if !fin.Measures.Few || fin.Measures.Cases != 0 {
		t.Errorf("finanzas = %+v", fin.Measures)
	}
	// the lead of Legal sees only Legal; another department is forbidden; a plain member sees nothing
	if got := p.outcomes(p.ana, "", 200); len(got) != 1 || got[0].Name != "Legal" {
		t.Errorf("ana sees %+v", got)
	}
	p.outcomes(p.ana, "?office="+privID, 403)
	p.outcomes(plain, "", 403)
	p.outcomes(p.owner.AccessToken, "?office=nope", 404)
	p.outcomes(p.owner.AccessToken, "?days=3", 400)
	// the lead of the private department sees its agents
	if got := p.outcomes(p.carla, "?office="+privID, 200); len(got) != 1 || got[0].CountsOnly || len(got[0].Agents) != 1 {
		t.Errorf("carla sees %+v", got)
	}

	// baselines: the lead of Legal enters one for all the work; the screen compares: 7 h now against 72 h before
	put := func(token string, body map[string]any, want int) {
		t.Helper()
		resp, raw := e.do("PUT", api1+"/direction/outcomes/baselines", token, body, nil)
		if resp.StatusCode != want {
			t.Fatalf("PUT baseline %v = %d, want %d: %s", body, resp.StatusCode, want, raw)
		}
	}
	put(p.ana, map[string]any{"office": legalID, "kind": "all", "baseline_hours": 72, "note": "antes tardábamos 3 días"}, 200)
	put(p.ana, map[string]any{"office": finID, "kind": "all", "baseline_hours": 72}, 403)   // not hers
	put(plain, map[string]any{"office": legalID, "kind": "all", "baseline_hours": 72}, 403) // not a lead
	put(p.ana, map[string]any{"office": privID, "kind": "all", "baseline_hours": 72}, 404)  // private: outsiders get 404
	put(p.ana, map[string]any{"office": "nope", "kind": "all", "baseline_hours": 72}, 404)
	put(p.ana, map[string]any{"office": legalID, "kind": "all", "baseline_hours": 0}, 400)
	put(p.ana, map[string]any{"office": legalID, "kind": "no-existe", "baseline_hours": 5}, 400)
	l = outByName(p.outcomes(p.ana, "", 200), "Legal")
	if l.Baseline == nil || l.Baseline.BaselineHours != 72 || l.Baseline.ChangePct == nil || *l.Baseline.ChangePct != -90.3 {
		t.Fatalf("legal baseline = %+v", l.Baseline)
	}
	resp, raw := e.do("DELETE", api1+"/direction/outcomes/baselines?office="+legalID+"&kind=all", p.ana, nil, nil)
	if resp.StatusCode != 204 {
		t.Fatalf("delete = %d %s", resp.StatusCode, raw)
	}
	if l = outByName(p.outcomes(p.ana, "", 200), "Legal"); l.Baseline != nil {
		t.Errorf("baseline still there: %+v", l.Baseline)
	}
	if strings.Contains(string(raw), "secreto") {
		t.Error("no work content in the answer")
	}
}

func TestUsageDetailSwitchAndAdoptionNames(t *testing.T) {
	p := newOfficeApprovals(t, func(o *opts) {
		o.deps = func(d *api.Deps) { // an audit trail, to see the change recorded
			d.Rec = &application.Recorder{OrgID: d.Cfg.OrgID, Store: d.Store, Pub: events.LocalBus{Hub: d.Hub}, Log: d.Log}
		}
	})
	e := p.e
	plain := e.member(p.owner, "plain-ud@example.com", auth.RoleMember)
	ownerTok := p.owner.AccessToken
	notStarted := func() (count, names int, flag bool) {
		rows, _, raw := p.adoption(ownerTok, "?weeks=4", 200)
		var o struct {
			PersonDetail bool `json:"person_detail"`
		}
		if err := json.Unmarshal([]byte(raw), &o); err != nil {
			t.Fatal(err)
		}
		g := adoByName(rows, "General")
		return g.NotStartedCount, len(g.NotStarted), o.PersonDetail
	}

	// default: aggregated. The count of people who have not started stays, their names do not.
	if c, n, flag := notStarted(); c == 0 || n != 0 || flag {
		t.Fatalf("default = count %d names %d detail %v", c, n, flag)
	}
	if got := e.json("GET", api1+"/settings/usage-detail", plain, nil, 200); got["enabled"] != false || got["legal_basis"] != nil {
		t.Errorf("a member reads: %v", got)
	}
	// only who manages the organization turns it on, and not without a declared legal basis
	e.json("PUT", api1+"/settings/usage-detail", plain, map[string]any{"enabled": true, "legal_basis": "Acuerdo con la representación de los trabajadores"}, 403)
	e.json("PUT", api1+"/settings/usage-detail", ownerTok, map[string]any{"enabled": true}, 400)
	e.json("PUT", api1+"/settings/usage-detail", ownerTok, map[string]any{"enabled": true, "legal_basis": "corto"}, 400)
	e.json("PUT", api1+"/settings/usage-detail", ownerTok, map[string]any{"enabled": true, "legal_basis": "Acuerdo con la representación de los trabajadores, acta 12"}, 200)

	if c, n, flag := notStarted(); c == 0 || n == 0 || !flag {
		t.Fatalf("per-person detail on = count %d names %d detail %v", c, n, flag)
	}
	// employees are told (for the notice in the assistant) but never read the legal basis text
	if got := e.json("GET", api1+"/settings/usage-detail", plain, nil, 200); got["enabled"] != true || got["legal_basis"] != nil {
		t.Errorf("a member reads with it on: %v", got)
	}
	if got := e.json("GET", api1+"/settings/usage-detail", ownerTok, nil, 200); got["enabled"] != true || got["legal_basis"] == "" {
		t.Errorf("the owner reads: %v", got)
	}
	// the change is in the audit trail with the basis declared
	res, err := e.store.QueryAudit(context.Background(), p.org, domain.AuditQuery{Action: "usage_detail.changed", Limit: 10})
	if err != nil || len(res.Items) != 1 {
		t.Fatalf("audit = %v %+v", err, res)
	}
	// and off again returns to aggregated
	e.json("PUT", api1+"/settings/usage-detail", ownerTok, map[string]any{"enabled": false}, 200)
	if c, n, flag := notStarted(); c == 0 || n != 0 || flag {
		t.Errorf("off again = count %d names %d detail %v", c, n, flag)
	}
}
