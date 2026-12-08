package api_test

import (
	"encoding/json"
	"testing"

	"aiworkforce/backend/internal/api"
	"aiworkforce/backend/internal/intake"
)

// The starter agents work from the first minute (not held) and bother nobody.
func TestStarterAgentsAreRegisteredNotHeld(t *testing.T) {
	svc := intake.New(intake.Config{Store: intake.NewMemStore(), OrgID: "org"})
	e := newEnv(t, opts{auth: true, deps: func(d *api.Deps) { d.Intake = svc }})
	owner := e.register("starter-int@example.com", "StarterInt")
	_, raw := e.do("GET", api1+"/agents", owner.AccessToken, nil, nil)
	var list []map[string]any
	if err := json.Unmarshal(raw, &list); err != nil {
		t.Fatalf("agents = %s", raw)
	}
	if len(list) == 0 {
		t.Fatalf("no starter agents: %s", raw)
	}
	for _, x := range list {
		id := x["id"].(string)
		got := e.json("GET", api1+"/agents/"+id+"/intake", owner.AccessToken, nil, 200)
		if got["held"] != false {
			t.Fatalf("starter agent %s is held: %v", id, got)
		}
		if got["exists"] == true && (got["status"] != "approved" || got["purpose"] == "" || got["registered"] != false) {
			t.Fatalf("starter agent %s ficha = %v", id, got)
		}
	}
	if n := len(intakeItems(e, owner.AccessToken, "intake")); n != 0 {
		t.Fatalf("starter agents must not bother the leader: %d", n)
	}
}
