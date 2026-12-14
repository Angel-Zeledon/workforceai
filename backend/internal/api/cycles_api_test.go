package api_test

import (
	"context"
	"testing"

	"aiworkforce/backend/internal/api"
	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/cycles"
	"aiworkforce/backend/internal/offices"
	"aiworkforce/backend/internal/triggers"
)

type testCycleDir struct{ of *offices.Service }

func (d testCycleDir) Office(ctx context.Context, org, id string) (cycles.Office, bool, error) {
	m, err := d.of.Model(ctx, org)
	if err != nil {
		return cycles.Office{}, false, err
	}
	o, ok := m.Office(id)
	return cycles.Office{ID: o.ID, Name: o.Name, General: o.General, ParentID: m.Parent(id)}, ok, nil
}
func (d testCycleDir) Ancestors(ctx context.Context, org, id string) ([]string, error) {
	m, err := d.of.Model(ctx, org)
	if err != nil {
		return nil, err
	}
	return m.Ancestors(id), nil
}
func (testCycleDir) Agents(context.Context, string, string) ([]cycles.AgentRef, error) {
	return nil, nil
}

// The calendar of a department end to end: only its leader sees and changes it, the country decides which dates it has,
// a task is switched on with one click (it becomes a schedule of the department), paused, and removed.
func TestCyclesEndToEnd(t *testing.T) {
	p := newOfficeApprovals(t, func(o *opts) {
		o.v2 = true
		prev := o.deps
		o.deps = func(d *api.Deps) {
			if prev != nil {
				prev(d)
			}
			trg := triggers.New(triggers.Config{Store: triggers.NewMemStore(), Requests: &apiRequests{}, Sealer: apiSealer{}})
			d.Triggers = trg
			cs := cycles.New(cycles.Config{Store: cycles.NewMemStore(), Directory: testCycleDir{d.Offices}, Triggers: trg})
			trg.SetScheduleGuard(cs.Guard)
			d.Cycles = cs
		}
	})
	e := p.e
	emp := e.member(p.owner, "emp-cyc@example.com", auth.RoleMember)
	var legal string
	for _, o := range e.json("GET", api1+"/offices", p.owner.AccessToken, nil, 200)["offices"].([]any) {
		if row := o.(map[string]any); row["name"] == "Legal" {
			legal = row["id"].(string)
		}
	}
	if legal == "" {
		t.Fatal("office not found")
	}
	base := api1 + "/offices/" + legal + "/cycles"

	// an employee does not see that the department has a calendar
	e.json("GET", base, emp, nil, 404)
	e.json("PUT", base+"/settings", emp, map[string]any{"country": "ES"}, 404)
	e.json("POST", base+"/tasks/legal.vencimientos_semanal", emp, nil, 404)

	// the leader: no country yet, the screen is told to ask for one
	v := e.json("GET", base+"?lang=es", p.ana, nil, 200)
	if v["needs_country"] != true || v["profession"] != "legal" {
		t.Fatalf("view without country: %v", v)
	}
	// nothing is scheduled without a country or a zone: a clear code, not a stack trace
	if got := e.json("POST", base+"/tasks/legal.vencimientos_semanal", p.ana, nil, 400); got["code"] != "cycles_no_zone" {
		t.Fatalf("without a zone: %v", got)
	}
	if got := e.json("PUT", base+"/settings", p.ana, map[string]any{"country": "ESP"}, 400); got["code"] != "cycles_bad_country" {
		t.Fatalf("bad country: %v", got)
	}
	e.json("PUT", base+"/settings", p.ana, map[string]any{"country": "ES", "region": "ES-MD", "extra": []map[string]any{{"date": "2026-12-24", "name": "Cierre de fin de año"}}}, 200)

	v = e.json("GET", base+"?lang=en", p.ana, nil, 200)
	if v["country"] != "ES" || v["timezone"] != "Europe/Madrid" || v["needs_country"] != false {
		t.Fatalf("view: %v", v)
	}
	cal := v["calendar"].(map[string]any)
	if cal["reviewed"] == "" || cal["confirm"] == "" || cal["approximate"] != false {
		t.Fatalf("calendar info: %v", cal)
	}
	var canal map[string]any
	for _, it := range v["items"].([]any) {
		if row := it.(map[string]any); row["event_id"] == "legal.es_canal_denuncias" {
			canal = row
		}
	}
	if canal == nil || canal["legal"] != true || canal["source"] == "" {
		t.Fatalf("Spanish whistleblowing date missing or without source: %v", canal)
	}

	// one click
	a := e.json("POST", base+"/tasks/legal.vencimientos_semanal", p.ana, nil, 201)
	if a["trigger_id"] == "" || a["event_id"] != "legal.vencimientos_semanal" {
		t.Fatalf("activation: %v", a)
	}
	tr := e.json("GET", api1+"/triggers/"+a["trigger_id"].(string), p.ana, nil, 200)
	if tr["kind"] != "schedule" || tr["timezone"] != "Europe/Madrid" || tr["office_id"] != legal {
		t.Fatalf("the task must be a schedule of the department: %v", tr)
	}
	e.json("GET", api1+"/triggers/"+a["trigger_id"].(string), emp, nil, 404)
	e.json("PATCH", base+"/tasks/legal.vencimientos_semanal", p.ana, map[string]any{"enabled": false, "hour": 8}, 200)
	tr = e.json("GET", api1+"/triggers/"+a["trigger_id"].(string), p.ana, nil, 200)
	if tr["enabled"] != false || tr["cron"] != "0 8 * * *" {
		t.Fatalf("paused and moved: %v", tr)
	}
	e.json("PATCH", base+"/tasks/legal.vencimientos_semanal", p.ana, map[string]any{"hour": 30}, 400)
	e.json("PATCH", base+"/tasks/close.d1", p.ana, map[string]any{"enabled": false}, 404)
	e.json("POST", base+"/tasks/mx.diot", p.ana, nil, 404) // a Mexican date in a Spanish department
	e.json("DELETE", base+"/tasks/legal.vencimientos_semanal", p.ana, nil, 204)
	e.json("DELETE", base+"/tasks/legal.vencimientos_semanal", p.ana, nil, 404)
	e.json("GET", api1+"/triggers/"+a["trigger_id"].(string), p.ana, nil, 404) // its schedule went with it

	// the pickers and the suggestions
	got := e.json("GET", api1+"/cycles/countries", p.ana, nil, 200)
	if len(got["countries"].([]any)) != 6 {
		t.Fatalf("countries: %v", got)
	}
	if s := e.json("GET", api1+"/me/suggestions", emp, nil, 200); s["suggestions"] == nil {
		t.Fatalf("an employee always gets a list (maybe empty): %v", s)
	}
	if s := e.json("GET", api1+"/me/suggestions", p.ana, nil, 200); s["suggestions"] == nil {
		t.Fatalf("a leader: %v", s)
	}
}
