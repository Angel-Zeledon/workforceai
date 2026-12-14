package api_test

import (
	"strings"
	"testing"

	"aiworkforce/backend/internal/auth"
)

// Bands and NOM-035 over HTTP: only the people HR named read them; an individual answer is refused with a code.
func TestBandsAndNom035OverHTTP(t *testing.T) {
	p := hrEnv(t)
	e, owner := p.e, p.owner.AccessToken
	hr := e.member(p.owner, "hr-bands@example.com", auth.RoleMember)
	lead := e.member(p.owner, "lead-bands@example.com", auth.RoleMember)
	e.json("PUT", api1+"/offices/"+p.dep+"/members/"+e.userID(lead), owner, map[string]any{"role": "lead"}, 200)
	ti := e.member(p.owner, "ti-bands@example.com", auth.RoleAdmin)
	e.json("PUT", api1+"/members/"+e.userID(ti)+"/functions", owner, map[string]any{"functions": []string{"platform"}}, 200)
	e.json("PUT", api1+"/hr-legal/settings", owner, map[string]any{"hr_confidential": []string{e.userID(hr)}}, 200)

	band := map[string]any{"position": "Analista Sr", "country": "MX", "currency": "MXN", "period": "monthly", "min": 30000, "max": 50000, "as_of": "2026-01-01", "source": "Encuesta 2026"}
	for _, who := range []string{lead, ti, owner} {
		e.json("POST", api1+"/hr-legal/bands", who, band, 404)
		e.json("GET", api1+"/hr-legal/bands", who, nil, 404)
	}
	// NOM-035 aggregates: not the leader nor TI; compliance (the owner holds it) reads aggregates, never answers
	for _, who := range []string{lead, ti} {
		e.json("GET", api1+"/hr-legal/nom035", who, nil, 404)
	}
	e.json("POST", api1+"/hr-legal/bands", hr, band, 200)
	if l := e.json("GET", api1+"/hr-legal/bands", hr, nil, 200)["bands"].([]any); len(l) != 1 {
		t.Fatalf("%v", l)
	}
	// a refusal is a code the screen translates, not a sentence
	bad := map[string]any{"position": "X", "country": "MX", "currency": "MXN", "min": 10, "max": 5, "as_of": "2026-01-01", "source": "s"}
	if r := e.json("POST", api1+"/hr-legal/bands", hr, bad, 400); r["code"] != "band_range" {
		t.Fatalf("%v", r)
	}
	// NOM-035: an aggregate goes in, a person's answers never do
	okBody := map[string]any{"center": "Planta", "period": "2026", "respondents": 10, "levels": map[string]any{"environment": map[string]any{"nulo": 10}}}
	e.json("POST", api1+"/hr-legal/nom035", hr, okBody, 200)
	for _, bad := range []map[string]any{
		{"center": "Planta", "period": "2026", "respondents": 10, "levels": map[string]any{"environment": map[string]any{"nulo": 10}}, "employee": "ana"},
		{"center": "Planta", "period": "2026", "respondents": 10, "levels": map[string]any{"ana lopez": map[string]any{"nulo": 10}}},
	} {
		if r := e.json("POST", api1+"/hr-legal/nom035", hr, bad, 400); r["code"] != "nom035_individual_refused" {
			t.Fatalf("%v", r)
		}
	}
	if l := e.json("GET", api1+"/hr-legal/nom035", hr, nil, 200)["results"].([]any); len(l) != 1 {
		t.Fatalf("%v", l)
	}
	resp, raw := e.do("GET", api1+"/hr-legal/nom035", hr, nil, nil)
	if resp.StatusCode != 200 || strings.Contains(string(raw), "ana") {
		t.Fatalf("%d %s", resp.StatusCode, raw)
	}
}
