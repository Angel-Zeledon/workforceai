package api_test

import (
	"context"
	"io"
	"log/slog"
	"testing"

	"aiworkforce/backend/internal/api"
	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/infrastructure/memory"
)

// GET /agents/{id}/config: who sees the screen, who edits what, and where each setting comes from.

func newConfigEnv(t *testing.T) *posEnv {
	t.Helper()
	pe := &posEnv{}
	pe.officeApprovals = newOfficeApprovals(t, func(o *opts) {
		o.skills = true
		o.deps = func(d *api.Deps) {
			withPositions(d)
			d.Drive.SetAgentOffices(testAgentOffices{svc: d.Offices})
			pe.drv = d.Drive
			d.Permissions = &application.PermissionsService{Store: memory.New(), Agents: d.Store, OrgID: d.Cfg.OrgID,
				Log: slog.New(slog.NewTextHandler(io.Discard, nil)),
				SetLevel: func(context.Context, string, string, string) error { return nil }}
		}
	})
	return pe
}

func cfgSettings(t *testing.T, v map[string]any) map[string]map[string]any {
	t.Helper()
	out := map[string]map[string]any{}
	for k, x := range v["settings"].(map[string]any) {
		out[k] = x.(map[string]any)
	}
	return out
}

func TestAgentConfigWhoSeesIt(t *testing.T) {
	p := newConfigEnv(t)
	employee := p.e.member(p.owner, "emp-cfg@example.com", auth.RoleMember)
	cfg := func(agent string) string { return api1 + "/agents/" + agent + "/config" }

	// an employee (neither direction nor leader of Legal) does not get the screen
	if c := p.e.status("GET", cfg("legal"), employee, nil); c != 403 {
		t.Fatalf("employee = %d, want 403", c)
	}
	// the leader of another department neither
	if c := p.e.status("GET", cfg("accounting"), p.ana, nil); c != 403 {
		t.Fatalf("leader of another department = %d, want 403", c)
	}
	// a private department shows its configuration to the direction (an administrator who is not in it, content
	// sealed) and to its leader
	if c := p.e.status("GET", cfg("hr"), p.beto, nil); c != 200 {
		t.Fatalf("private department to the direction = %d, want 200", c)
	}
	if c := p.e.status("GET", cfg("hr"), p.carla, nil); c != 200 {
		t.Fatalf("private department to its leader = %d, want 200", c)
	}

	// the leader of Legal: instructions and tone yes; level and spend only down; the ceiling and the house rules no
	lead := p.e.json("GET", cfg("legal"), p.ana, nil, 200)
	if lead["viewer_level"] != "leader" {
		t.Fatalf("viewer_level = %v", lead["viewer_level"])
	}
	ls := cfgSettings(t, lead)
	for _, k := range []string{"instructions", "tone"} {
		if ls[k]["editable_by_you"] != true || ls[k]["lower_only"] == true {
			t.Fatalf("leader on %s: %v", k, ls[k])
		}
	}
	for _, k := range []string{"autonomy_level", "spend_cap"} {
		if ls[k]["editable_by_you"] != true || ls[k]["lower_only"] != true {
			t.Fatalf("leader on %s must be lower only: %v", k, ls[k])
		}
	}
	for _, k := range []string{"autonomy_ceiling", "house_rules"} {
		if ls[k]["editable_by_you"] == true {
			t.Fatalf("leader must not edit %s", k)
		}
	}

	// the direction edits everything but the ceiling, with no "lower only"
	dir := p.e.json("GET", cfg("legal"), p.owner.AccessToken, nil, 200)
	ds := cfgSettings(t, dir)
	if dir["viewer_level"] != "direction" || ds["autonomy_level"]["lower_only"] == true || ds["spend_cap"]["lower_only"] == true ||
		ds["autonomy_level"]["editable_by_you"] != true || ds["autonomy_ceiling"]["editable_by_you"] == true {
		t.Fatalf("direction: %v", ds)
	}
	// an administrator outside the department is direction for the public ones
	if c := p.e.status("GET", cfg("legal"), p.beto, nil); c != 200 {
		t.Fatalf("administrator = %d", c)
	}
}

func TestAgentConfigSources(t *testing.T) {
	p := newConfigEnv(t)
	owner := p.owner.AccessToken
	cfg := func(agent string) map[string]map[string]any {
		return cfgSettings(t, p.e.json("GET", api1+"/agents/"+agent+"/config", owner, nil, 200))
	}

	// the autonomy level follows the specialty until somebody chooses one for this agent
	before := cfg("legal")
	if s := before["autonomy_level"]; s["source"] != "especialidad" || s["inherited"] != true {
		t.Fatalf("autonomy before: %v", s)
	}
	if s := before["autonomy_ceiling"]; s["source"] != "especialidad" || s["inherited"] != true {
		t.Fatalf("ceiling: %v", s)
	}
	p.e.json("PUT", api1+"/agents/legal/permissions/level", owner, map[string]any{"level": "ask_all"}, 200)
	if s := cfg("legal")["autonomy_level"]; s["source"] != "agente" || s["inherited"] != false {
		t.Fatalf("autonomy after: %v", s)
	}

	// the spend cap: company default until the agent gets its own
	if s := before["spend_cap"]; s["source"] != "empresa" || s["inherited"] != true {
		t.Fatalf("spend before: %v", s)
	}
	p.e.json("PUT", api1+"/agents/legal/budget", owner, map[string]any{"monthly_budget_usd": 25}, 200)
	s := cfg("legal")["spend_cap"]
	if s["source"] != "agente" || s["inherited"] != false || s["value"].(map[string]any)["monthly_usd"] != float64(25) {
		t.Fatalf("spend after: %v", s)
	}

	// skills: from the position, from the specialty or the agent's own, each one with its origin
	legal := p.office("Legal")
	skill := ""
	for _, sk := range p.e.list(api1+"/skills", owner) {
		if sk["status"] == "active" && sk["office_id"] == "" {
			skill = sk["id"].(string)
			break
		}
	}
	pos := p.e.json("POST", api1+"/offices/"+legal+"/positions", owner, map[string]any{"name": "Asistente", "skills": []string{skill}}, 201)
	p.e.json("PUT", api1+"/agents/legal/position", owner, map[string]any{"position_id": pos["id"]}, 200)
	sk := cfg("legal")["skills"]
	found := false
	for _, it := range sk["value"].([]any) {
		m := it.(map[string]any)
		if m["id"] == skill {
			found = true
			if m["source"] != "puesto" || m["source_name"] != "Asistente" || m["inherited"] != true {
				t.Fatalf("position skill: %v", m)
			}
		}
	}
	if !found {
		t.Fatalf("the position skill is not listed: %v", sk)
	}
	if pst := cfg("legal")["position"]; pst["value"] == nil {
		t.Fatalf("position: %v", pst)
	}
}
