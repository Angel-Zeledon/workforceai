package api_test

import (
	"context"
	"strings"
	"testing"

	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/promotion"
)

// dora is a plain member who leads a department of her own (Compras) with one agent: the leader of ANOTHER branch.
func (a *almEnv) dora(agent string) (token, office string) {
	e := a.e
	token = e.member(a.owner, "dora-alm@example.com", auth.RoleMember)
	dep := e.json("POST", api1+"/org/departments", a.owner.AccessToken, map[string]any{"name": "Compras", "head": map[string]any{"kind": "person", "id": e.userID(token)}}, 201)
	id := dep["id"].(string)
	e.json("PUT", api1+"/agents/"+agent+"/job", a.owner.AccessToken, map[string]any{"department_id": id}, 200)
	e.json("POST", api1+"/offices", a.owner.AccessToken, map[string]any{"department_id": id, "visibility": "open"}, 201)
	return token, id
}

func (a *almEnv) spareAgent() string {
	for _, ag := range a.e.list(api1+"/agents", a.owner.AccessToken) {
		id := ag["id"].(string)
		if id != "legal" && id != "accounting" && id != "hr" && id != "sales" {
			return id
		}
	}
	a.e.t.Fatal("no spare agent")
	return ""
}

func TestEvaluationCenterAndPromotionOverHTTP(t *testing.T) {
	a := newALMEnv(t)
	e, owner, ana, beto, carla := a.e, a.owner.AccessToken, a.ana, a.beto, a.carla // beto and carla are administrators: the direction
	legal, privada := a.office("Legal"), a.office("Privada")
	spare := a.spareAgent()
	dora, _ := a.dora(spare)

	// ---- eval sets: written by whoever manages the department; others do not read the cases ----
	e.json("POST", api1+"/eval-sets", dora, set(legal, "30 dias"), 403) // the leader of another office
	got := e.json("POST", api1+"/eval-sets", ana, set(legal, "30 dias"), 201)
	setID := got["id"].(string)
	if got["can_edit"] != true || len(got["cases"].([]any)) != 1 {
		t.Fatalf("set: %v", got)
	}
	seen := e.json("GET", api1+"/eval-sets/"+setID, dora, nil, 200) // Legal is open: she knows it exists, not what it asks
	if seen["can_edit"] != false || len(seen["cases"].([]any)) != 0 || seen["case_count"].(float64) != 1 {
		t.Fatalf("another office must not read the cases: %v", seen)
	}
	e.json("PUT", api1+"/eval-sets/"+setID, dora, set(legal, "x"), 403)
	e.json("DELETE", api1+"/eval-sets/"+setID, dora, nil, 403)
	private := e.json("POST", api1+"/eval-sets", carla, set(privada, "reglamento"), 201)
	e.json("GET", api1+"/eval-sets/"+private["id"].(string), ana, nil, 404) // a private department's sets do not exist for outsiders
	for _, s := range e.list(api1+"/eval-sets", ana) {
		if s["id"] == private["id"] {
			t.Fatalf("the sets of a private department leak in the list: %v", s)
		}
	}

	// ---- a set of another branch never runs on this agent (no data of another office is read) ----
	e.json("POST", api1+"/agents/"+spare+"/evals/"+setID+"/run", dora, nil, 403)                  // Legal's set on Compras' agent
	e.json("POST", api1+"/agents/legal/evals/"+private["id"].(string)+"/run", ana, nil, 403)      // Privada's set on Legal's agent
	e.json("POST", api1+"/agents/legal/evals/"+private["id"].(string)+"/estimate", ana, nil, 403) // not even an estimate

	// ---- the run: rehearsal only, scored, tied to the version ----
	est := e.json("POST", api1+"/agents/legal/evals/"+setID+"/estimate", ana, nil, 200)
	if est["cases"].(float64) != 1 {
		t.Fatalf("estimate: %v", est)
	}
	e.json("POST", api1+"/agents/legal/evals/"+setID+"/run", ana, nil, 202)
	a.wait()
	if len(a.orch.rehearsal) != 1 {
		t.Logf("runs: %v", e.list(api1+"/agents/legal/evals/runs", ana))
		t.Fatalf("requests: %v", a.orch.rehearsal)
	}
	for i, on := range a.orch.rehearsal {
		if !on {
			t.Fatalf("request %d of the evaluation was NOT a rehearsal", i)
		}
	}
	runs := e.list(api1+"/agents/legal/evals/runs?set_id="+setID, ana)
	if len(runs) != 1 || runs[0]["score"].(float64) != 100 || runs[0]["status"] != "done" || runs[0]["config_hash"] == "" || runs[0]["version"].(float64) < 1 {
		t.Fatalf("runs: %v", runs)
	}
	run1 := runs[0]["id"].(string)
	red := e.json("GET", api1+"/eval-runs/"+run1, dora, nil, 200) // she sees the agent's work (open office) but not the texts of Legal's set
	if c := red["results"].([]any)[0].(map[string]any); c["prompt"] != "" || c["output"] != "" || c["title"] == "plazo" {
		t.Fatalf("the cases of another department's set leak in the run: %v", c)
	}

	// ---- environments: draft -> test -> production, approved by someone else ----
	env0 := e.json("GET", api1+"/agents/legal/environments", ana, nil, 200)
	if env0["can_request"] != true || env0["can_decide"] != true || env0["can_override"] != false || env0["production"] != nil {
		t.Fatalf("environments: %v", env0)
	}
	e.json("POST", api1+"/agents/legal/environments/production", ana, map[string]any{}, 409) // not in test yet
	e.json("POST", api1+"/agents/legal/environments/test", dora, map[string]any{}, 403)
	e.json("POST", api1+"/agents/legal/environments/test", ana, map[string]any{"note": "listo"}, 201)
	req := e.json("POST", api1+"/agents/legal/environments/production", ana, map[string]any{"note": "a producción"}, 201)
	pid := req["id"].(string)
	e.json("POST", api1+"/promotions/"+pid+"/approve", ana, map[string]any{}, 403)  // nobody approves what they asked for
	e.json("POST", api1+"/promotions/"+pid+"/approve", dora, map[string]any{}, 403) // the leader of ANOTHER department does not decide this one
	done := e.json("POST", api1+"/promotions/"+pid+"/approve", beto, map[string]any{"note": "ok"}, 200)
	if done["status"] != "applied" || done["decided_by"] == "" {
		t.Fatalf("approved: %v", done)
	}
	env1 := e.json("GET", api1+"/agents/legal/environments", ana, nil, 200)
	if env1["production"] == nil || env1["drift"] != false {
		t.Fatalf("after: %v", env1)
	}

	// ---- mandatory evaluations: the department requires the set; a new version is blocked with a plain explanation ----
	e.json("POST", api1+"/promotion-requirements", dora, map[string]any{"office_id": legal, "set_id": setID, "min_score": 80}, 403)
	e.json("POST", api1+"/promotion-requirements", ana, map[string]any{"office_id": legal, "set_id": setID, "min_score": 80}, 200)
	e.json("DELETE", api1+"/eval-sets/"+setID, ana, nil, 409)                         // a set that is required cannot be deleted
	e.json("PUT", api1+"/agents/legal/tone", beto, map[string]any{"tone": "mx"}, 200) // beto writes the next version
	a.hist.Flush()
	e.json("POST", api1+"/agents/legal/environments/test", ana, map[string]any{}, 201)
	req2 := e.json("POST", api1+"/agents/legal/environments/production", ana, map[string]any{"note": "tono nuevo"}, 201)
	r2 := api1 + "/promotions/" + req2["id"].(string)
	if c := code(e.json("POST", r2+"/approve", beto, map[string]any{}, 403)); c != "own_change" {
		t.Fatalf("the author approved their own change: %s", c)
	}
	if c := code(e.json("POST", r2+"/approve", ana, map[string]any{}, 403)); c != "own_request" {
		t.Fatalf("%s", c)
	}
	blocked := e.json("POST", r2+"/approve", owner, map[string]any{}, 409)
	if code(blocked) != "gate_failed" || !strings.Contains(blocked["error"].(string), "falta evaluar esta versión con «Plazos»") {
		t.Fatalf("the block must explain itself in Spanish: %v", blocked)
	}
	e.json("POST", api1+"/agents/legal/evals/"+setID+"/run", ana, nil, 202)
	a.wait()
	// the version changes AFTER it was evaluated and requested: what is there is not what was reviewed
	e.json("PUT", api1+"/agents/legal/tone", beto, map[string]any{"tone": "es"}, 200)
	a.hist.Flush()
	if c := code(e.json("POST", r2+"/approve", owner, map[string]any{}, 409)); c != "stale_version" {
		t.Fatalf("promoting a version other than the one reviewed: %s", c)
	}
	// the new version has no evidence: blocked; a leader cannot override; the direction needs a reason
	e.json("POST", api1+"/agents/legal/environments/test", ana, map[string]any{}, 201)
	req3 := e.json("POST", api1+"/agents/legal/environments/production", owner, map[string]any{}, 201)
	r3 := api1 + "/promotions/" + req3["id"].(string)
	if c := code(e.json("POST", r3+"/approve", ana, map[string]any{"override": true, "reason": "es urgente por el cliente grande"}, 403)); c != "override_not_allowed" {
		t.Fatalf("a leader overrode the gate: %s", c)
	}
	e.json("POST", r3+"/approve", carla, map[string]any{"override": true, "reason": "corto"}, 400)
	ov := e.json("POST", r3+"/approve", carla, map[string]any{"override": true, "reason": "es urgente por el cliente grande"}, 200)
	if ov["override"] != true || ov["status"] != "applied" {
		t.Fatalf("override: %v", ov)
	}
	// a second run on the new version is comparable with the first
	e.json("POST", api1+"/agents/legal/evals/"+setID+"/run", ana, nil, 202)
	a.wait()
	runs = e.list(api1+"/agents/legal/evals/runs?set_id="+setID, ana)
	if len(runs) != 3 {
		t.Fatalf("runs: %d", len(runs))
	}
	cmp := e.json("GET", api1+"/eval-runs/compare?a="+run1+"&b="+runs[0]["id"].(string), ana, nil, 200)
	if cmp["same_set"] != true || cmp["score_diff"].(float64) != 0 {
		t.Fatalf("compare: %v", cmp)
	}

	// ---- rollback to a version production held; the requirements of TODAY apply ----
	second := e.json("POST", api1+"/eval-sets", ana, set(legal, "reembolso"), 201)["id"].(string)
	rq2 := e.json("POST", api1+"/promotion-requirements", ana, map[string]any{"office_id": legal, "set_id": second, "min_score": 50}, 200)
	targets := e.json("GET", api1+"/agents/legal/environments", ana, nil, 200)["rollback_targets"].([]any)
	if len(targets) == 0 {
		t.Fatal("production held an earlier version")
	}
	rb := e.json("POST", api1+"/agents/legal/environments/rollback", ana, map[string]any{"version": targets[len(targets)-1], "note": "falla"}, 201)
	rbURL := api1 + "/promotions/" + rb["id"].(string)
	if c := code(e.json("POST", rbURL+"/approve", carla, map[string]any{}, 409)); c != "gate_failed" {
		t.Fatalf("a rollback to a version that does not pass an evaluation that is mandatory today must be blocked: %s", c)
	}
	// ana leads the department but cannot change agents: the restore goes through the services of each field with the approver's rights
	if c := code(e.json("POST", rbURL+"/approve", ana, map[string]any{}, 403)); c != "forbidden" {
		t.Fatalf("%s", c)
	}
	// the department drops the new requirement: the version it held passed the first one, so the rollback goes through and restores it
	e.json("DELETE", api1+"/promotion-requirements/"+rq2["id"].(string), ana, nil, 204)
	back := e.json("POST", rbURL+"/approve", carla, map[string]any{"note": "volvemos"}, 200)
	if back["status"] != "applied" || back["applied_version"].(float64) <= targets[0].(float64) {
		t.Fatalf("rollback: %v", back)
	}
	after := e.json("GET", api1+"/agents/legal/environments", ana, nil, 200)
	if after["production"].(map[string]any)["version"] != back["applied_version"] {
		t.Fatalf("production must hold the version the restore wrote: %v", after["production"])
	}
}

// A promotion can only be asked by whoever manages the agent, and nobody learns about the agents of a private department.
func TestPromotionVisibilityAndBindings(t *testing.T) {
	a := newALMEnv(t)
	e, ana, beto, carla := a.e, a.ana, a.beto, a.carla
	e.json("POST", api1+"/agents/hr/environments/test", ana, map[string]any{}, 404) // hr is in a private office ana is not part of
	e.json("GET", api1+"/agents/hr/environments", ana, nil, 404)
	e.json("POST", api1+"/agents/hr/environments/test", carla, map[string]any{}, 201)
	e.json("POST", api1+"/agents/sales/environments/test", ana, map[string]any{}, 403) // General: only the direction
	e.json("POST", api1+"/agents/sales/environments/test", beto, map[string]any{}, 201)
	e.json("PUT", api1+"/agents/legal/environments/test/bindings", ana, map[string]any{"connector": "erp", "connection_id": "nope"}, 404)
	e.json("PUT", api1+"/agents/legal/environments/staging/bindings", ana, map[string]any{"connector": "erp", "connection_id": "x"}, 400)
	if _, err := a.prom.RequestProduction(context.Background(), "agent:legal", "legal", ""); promotion.CodeOf(err) != "humans_only" {
		t.Fatalf("an agent must not request a promotion: %v", err)
	}
}
