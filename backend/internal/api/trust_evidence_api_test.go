package api_test

import (
	"context"
	"testing"

	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/roles"
)

// Rules 1 and 4 of the evidence: the organization may ask for MORE than the floors (20 cases, 10 shadow tasks), never less,
// and only the owner changes it. Everyone who may see the agents reads it.
func TestTrustEvidenceSettingsOverHTTP(t *testing.T) {
	e := newEnv(t, opts{auth: true, trust: true})
	owner := e.register("owner-ts@example.com", "OwnerTS")
	viewer := e.member(owner, "viewer-ts@example.com", auth.RoleViewer)
	tpl, _ := roles.Get("data_analyst")
	if err := e.store.CreateAgent(context.Background(), owner.OrgID, roles.Instantiate(tpl, "es", "data_analyst", "Dana")); err != nil {
		t.Fatal(err)
	}
	got := e.json("GET", api1+"/trust/settings", viewer, nil, 200)
	s := got["settings"].(map[string]any)
	if s["min_cases"] != float64(20) || s["shadow_tasks"] != float64(20) || s["hasty_seconds"] != float64(5) {
		t.Fatalf("defaults: %v", got)
	}
	if c := e.status("PUT", api1+"/trust/settings", viewer, map[string]any{"min_cases": 30, "shadow_tasks": 20, "hasty_seconds": 5}); c != 403 {
		t.Fatalf("viewer saved the rules = %d", c)
	}
	if c := e.status("PUT", api1+"/trust/settings", owner.AccessToken, map[string]any{"min_cases": 5, "shadow_tasks": 20, "hasty_seconds": 5}); c != 400 {
		t.Fatalf("under the floor = %d", c)
	}
	e.json("PUT", api1+"/trust/settings", owner.AccessToken, map[string]any{"min_cases": 30, "shadow_tasks": 25, "hasty_seconds": 8}, 200)
	s = e.json("GET", api1+"/trust/settings", viewer, nil, 200)["settings"].(map[string]any)
	if s["min_cases"] != float64(30) || s["shadow_tasks"] != float64(25) || s["hasty_seconds"] != float64(8) {
		t.Fatalf("saved: %v", s)
	}
	// the methodology the screens show follows the organization's rules
	m := e.json("GET", api1+"/agents/data_analyst/trust", viewer, nil, 200)["methodology"].(map[string]any)
	if m["min_cases"] != float64(30) {
		t.Fatalf("methodology: %v", m)
	}
}
