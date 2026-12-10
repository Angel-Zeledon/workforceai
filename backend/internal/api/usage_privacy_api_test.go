package api_test

import (
	"context"
	"encoding/json"
	"testing"

	"aiworkforce/backend/internal/api"
	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/events"
	"aiworkforce/backend/internal/outcomes"
)

// Aggregated usage by default (docs/auditoria-negocio/adopcion-y-despliegue.md #6): a department with fewer people than
// the smallest group shows no figures of use at all (with two or three people the aggregate says who did what), the
// named detail is the company's decision through the compliance function, and a try to infer a person from a group of
// two fails whichever way it is asked.
func TestUsageIsAggregatedByDefaultAPI(t *testing.T) {
	p := newOfficeApprovals(t, func(o *opts) {
		o.deps = func(d *api.Deps) {
			d.Rec = &application.Recorder{OrgID: d.Cfg.OrgID, Store: d.Store, Pub: events.LocalBus{Hub: d.Hub}, Log: d.Log}
		}
	})
	e, ctx := p.e, context.Background()
	owner := p.owner.AccessToken
	// General has the five people; Legal, Finanzas and Privada keep their one or two members
	for _, em := range []string{"a1-up@example.com", "a2-up@example.com"} {
		e.member(p.owner, em, auth.RoleMember)
	}
	type row struct {
		People     int  `json:"people"`
		Suppressed bool `json:"suppressed"`
		MinGroup   int  `json:"min_group"`
	}
	load := func(tok string) map[string]adoDept {
		t.Helper()
		rows, _, _ := p.adoption(tok, "?weeks=4", 200)
		out := map[string]adoDept{}
		for _, r := range rows {
			out[r.Name] = r
		}
		return out
	}
	suppressed := func(tok string) map[string]bool {
		t.Helper()
		_, _, raw := p.adoption(tok, "?weeks=4", 200)
		var o struct {
			Departments []struct {
				Name string `json:"name"`
				row
			} `json:"departments"`
			MinGroup int `json:"min_group"`
		}
		if err := json.Unmarshal([]byte(raw), &o); err != nil {
			t.Fatal(err)
		}
		if o.MinGroup != 5 {
			t.Fatalf("the report must say the smallest group: %d", o.MinGroup)
		}
		out := map[string]bool{}
		for _, d := range o.Departments {
			out[d.Name] = d.Suppressed
			if d.Suppressed && d.MinGroup != 5 {
				t.Fatalf("%s: a suppressed department says the group size: %+v", d.Name, d.row)
			}
		}
		return out
	}

	// default: General (everybody) shows; every department under 5 people shows nothing, not even who has not started
	sup := suppressed(owner)
	if sup["General"] {
		t.Fatalf("General has the whole company and must show: %v", sup)
	}
	small := 0
	for name, d := range load(owner) {
		if !sup[name] {
			continue
		}
		small++
		if d.ActiveInRange != 0 || d.NotStartedCount != 0 || len(d.NotStarted) != 0 || d.AgentsUsed != 0 || len(d.TopAgents) != 0 ||
			d.Totals.Conversations != 0 || d.Totals.RequestsDone != 0 || d.Totals.ApprovalsDecided != 0 || d.Certified != nil || d.Trained != nil {
			t.Fatalf("%s is suppressed but carries figures: %+v", name, d)
		}
		for _, w := range d.Weeks {
			if w.ActivePeople != 0 || w.Conversations != 0 || w.RequestsDone != 0 || w.ApprovalsDecided != 0 || w.AvgDecisionHours != nil {
				t.Fatalf("%s: a week of a suppressed department carries figures: %+v", name, w)
			}
		}
	}
	if small == 0 {
		t.Fatal("the world must have a department under 5 people")
	}
	// the leader of a small department asks for their own: the same silence
	if sup := suppressed(p.ana); !sup["Legal"] {
		t.Fatalf("the leader of Legal sees figures of a group of %d: %v", load(p.ana)["Legal"].People, sup)
	}
	// raising the smallest group hides General too; lowering it under 5 is refused
	e.json("PUT", api1+"/settings/usage-detail", owner, map[string]any{"enabled": false, "min_group": 4}, 400)
	e.json("PUT", api1+"/settings/usage-detail", owner, map[string]any{"enabled": false, "min_group": 51}, 400)
	e.json("PUT", api1+"/settings/usage-detail", owner, map[string]any{"enabled": false, "min_group": 40}, 200)
	_, _, raw := p.adoption(owner, "?weeks=4", 200)
	var all struct {
		Departments []struct {
			Name       string `json:"name"`
			Suppressed bool   `json:"suppressed"`
		} `json:"departments"`
	}
	if err := json.Unmarshal([]byte(raw), &all); err != nil {
		t.Fatal(err)
	}
	for _, d := range all.Departments {
		if !d.Suppressed {
			t.Fatalf("with a group of 40 %s still shows figures", d.Name)
		}
	}
	// the outcomes report takes the same road: a small department shows its totals only (no agent, no kind of work)
	rep := e.json("GET", api1+"/direction/outcomes", owner, nil, 200)
	for _, x := range rep["departments"].([]any) {
		d := x.(map[string]any)
		if d["counts_only"] != true {
			t.Fatalf("outcomes of a department under the smallest group give names: %v", d["name"])
		}
	}

	// the named detail is Cumplimiento's: an administrator of the business and the platform cannot turn it on
	ti := e.member(p.owner, "ti-up@example.com", auth.RoleAdmin)
	e.json("PUT", api1+"/settings/usage-detail", ti, map[string]any{"enabled": true, "legal_basis": "Acuerdo con la representación de los trabajadores"}, 403)
	cumpl := e.member(p.owner, "cumpl-up@example.com", auth.RoleAdmin)
	e.json("PUT", api1+"/members/"+e.userID(cumpl)+"/functions", owner, map[string]any{"functions": []string{"compliance"}}, 200)
	e.json("PUT", api1+"/settings/usage-detail", cumpl, map[string]any{"enabled": true, "legal_basis": "Acuerdo con la representación de los trabajadores, acta 12"}, 200)
	for name, s := range suppressedAfterDetail(t, p, owner) {
		if s {
			t.Fatalf("with the legal basis recorded %s still hides its figures", name)
		}
	}
	// turning it on (and every look at the named report) is in the audit trail
	res, err := e.store.QueryAudit(ctx, p.org, domain.AuditQuery{Action: "usage_detail.changed", Limit: 10})
	if err != nil || len(res.Items) < 2 {
		t.Fatalf("audit of the switch = %v %+v", err, res)
	}
	if res, err = e.store.QueryAudit(ctx, p.org, domain.AuditQuery{Action: "usage_detail.viewed", Limit: 10}); err != nil || len(res.Items) == 0 {
		t.Fatalf("a named look at the adoption must be audited: %v %+v", err, res)
	}
	// and off again returns to aggregated
	e.json("PUT", api1+"/settings/usage-detail", cumpl, map[string]any{"enabled": false}, 200)
	if sup := suppressed(owner); !sup["Legal"] {
		t.Fatal("off again must hide the small groups")
	}
	_ = outcomes.DefaultMinGroup
}

func suppressedAfterDetail(t *testing.T, p *officeApprovals, tok string) map[string]bool {
	t.Helper()
	_, _, raw := p.adoption(tok, "?weeks=4", 200)
	var o struct {
		Departments []struct {
			Name       string `json:"name"`
			Suppressed bool   `json:"suppressed"`
		} `json:"departments"`
	}
	if err := json.Unmarshal([]byte(raw), &o); err != nil {
		t.Fatal(err)
	}
	out := map[string]bool{}
	for _, d := range o.Departments {
		out[d.Name] = d.Suppressed
	}
	return out
}
