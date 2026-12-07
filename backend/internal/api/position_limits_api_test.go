package api_test

import "testing"

// A position with capacity, a suggested specialty and its own limits, over HTTP (spec 2026-12-07, P4): the server
// refuses a hire or an assignment into a full position, the new fields travel on the position and a leader only
// lowers what the direction set.
func TestPositionCapacityAndLimitsOverHTTP(t *testing.T) {
	p := newPosEnv(t)
	legal := p.office("Legal")
	tok := p.owner.AccessToken
	base := api1 + "/offices/" + legal + "/positions"

	pos := p.e.json("POST", base, tok, map[string]any{"name": "Analista", "capacity": 1, "suggested_specialty": "data_analyst",
		"autonomy_ceiling": "rules", "spend_cap_usd": 25.5, "default_level": "approve_each", "default_tone": "mx"}, 201)
	id := pos["id"].(string)
	if pos["capacity"] != float64(1) || pos["suggested_specialty"] != "data_analyst" || pos["autonomy_ceiling"] != "rules" ||
		pos["spend_cap_usd"] != 25.5 || pos["default_level"] != "approve_each" || pos["default_tone"] != "mx" {
		t.Fatalf("created: %v", pos)
	}
	// the list carries them (the hire wizard and the editor read them from here)
	var listed map[string]any
	for _, x := range p.e.json("GET", base, tok, nil, 200)["positions"].([]any) {
		if m := x.(map[string]any); m["id"] == id {
			listed = m
		}
	}
	if listed == nil || listed["capacity"] != float64(1) || listed["suggested_specialty"] != "data_analyst" {
		t.Fatalf("listed: %v", listed)
	}
	// bad values say which one
	for code, body := range map[string]map[string]any{
		"capacity_invalid":      {"name": "X1", "capacity": -2},
		"specialty_invalid":     {"name": "X2", "suggested_specialty": "brujo"},
		"ceiling_invalid":       {"name": "X3", "autonomy_ceiling": "todo"},
		"spend_cap_invalid":     {"name": "X4", "spend_cap_usd": -1},
		"default_level_invalid": {"name": "X5", "default_level": "loco"},
		"tone_invalid":          {"name": "X6", "default_tone": "klingon"},
	} {
		if r := p.e.json("POST", base, tok, body, 400); r["code"] != code {
			t.Fatalf("%s: %v", code, r)
		}
	}

	// hiring into it: the first one fits, the second finds it full (409, position_full) and nothing is left behind
	before := p.agentCount()
	hire := map[string]any{"template_id": "data_analyst", "office_id": legal, "position_id": id}
	res := p.e.json("POST", api1+"/agents/from-template", tok, hire, 201)
	first := res["agent"].(map[string]any)["id"].(string)
	if r := p.e.json("POST", api1+"/agents/from-template", tok, hire, 409); r["code"] != "position_full" {
		t.Fatalf("full position on hire: %v", r)
	}
	if n := p.agentCount(); n != before+1 {
		t.Fatalf("the refused hire left an agent behind (%d -> %d)", before, n)
	}
	// without naming a specialty the hire starts from the position's suggestion
	// (a second position with room, to prove it)
	open := p.e.json("POST", base, tok, map[string]any{"name": "Abierto", "suggested_specialty": "data_analyst"}, 201)["id"].(string)
	r2 := p.e.json("POST", api1+"/agents/from-template", tok, map[string]any{"office_id": legal, "position_id": open}, 201)
	if r2["agent"].(map[string]any)["role"] != "data_analyst" {
		t.Fatalf("suggested specialty: %v", r2["agent"])
	}

	// assigning an existing agent into the full position is refused too; the one who holds it may stay
	if r := p.e.json("PUT", api1+"/agents/legal/position", tok, map[string]any{"position_id": id}, 409); r["code"] != "position_full" {
		t.Fatalf("full position on assign: %v", r)
	}
	p.e.json("PUT", api1+"/agents/"+first+"/position", tok, map[string]any{"position_id": id}, 200)
	// the capacity cannot go under the holders
	if r := p.e.json("PUT", base+"/"+id, tok, map[string]any{"name": "Analista", "capacity": 0}, 200); r["position"] == nil {
		t.Fatalf("unlimited: %v", r)
	}
	p.e.json("PUT", api1+"/agents/legal/position", tok, map[string]any{"position_id": id}, 200)
	if r := p.e.json("PUT", base+"/"+id, tok, map[string]any{"name": "Analista", "capacity": 1}, 409); r["code"] != "capacity_below_occupants" {
		t.Fatalf("below the holders: %v", r)
	}
	// an old client that omits the new fields does not wipe them
	got := p.e.json("PUT", base+"/"+id, tok, map[string]any{"name": "Analista"}, 200)["position"].(map[string]any)
	if got["autonomy_ceiling"] != "rules" || got["spend_cap_usd"] != 25.5 || got["suggested_specialty"] != "data_analyst" {
		t.Fatalf("omitted fields: %v", got)
	}
	// the responsible of Legal (a leader) only lowers
	if r := p.e.json("PUT", base+"/"+id, p.ana, map[string]any{"name": "Analista", "autonomy_ceiling": "autonomous"}, 403); r["code"] != "limits_only_down" {
		t.Fatalf("a leader raises the ceiling: %v", r)
	}
	if r := p.e.json("PUT", base+"/"+id, p.ana, map[string]any{"name": "Analista", "spend_cap_usd": 10}, 200); r["position"].(map[string]any)["spend_cap_usd"] != float64(10) {
		t.Fatalf("a leader lowers the cap: %v", r)
	}
}
