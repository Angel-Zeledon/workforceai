package api_test

import (
	"context"
	"encoding/json"
	"testing"

	"aiworkforce/backend/internal/api"
	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/intake"
)

// Whoever hired a medium or high agent does not approve its ficha, except when nobody else could (no other person with
// Cumplimiento or Dirección de negocio): then with a written reason, audited and marked. A second eligible person
// ends the exception.
func TestIntakeSoleApproverException(t *testing.T) {
	svc := intake.New(intake.Config{Store: intake.NewMemStore(), OrgID: "org", Derive: func(context.Context, string, string) (intake.Derived, error) {
		return intake.Derived{Actions: []string{intake.ActionSend}}, nil
	}})
	e := newEnv(t, opts{auth: true, deps: func(d *api.Deps) { d.Intake = svc }})
	owner := e.register("sole-int@example.com", "SoleInt")
	tok := owner.AccessToken
	_, raw := e.do("GET", api1+"/agents", tok, nil, nil)
	var list []map[string]any
	if err := json.Unmarshal(raw, &list); err != nil || len(list) < 2 {
		t.Fatalf("agents = %s", raw)
	}
	a, b := list[0]["id"].(string), list[1]["id"].(string)
	body := map[string]any{"purpose": "Envía los resúmenes a los clientes", "data": []string{"public"}}

	// alone: the owner may approve their own medium ficha, but only with a reason
	got := e.json("PUT", api1+"/agents/"+a+"/intake", tok, body, 200)
	if got["status"] != "review" || got["level"] != "medium" || got["can_decide"] != true || got["sole_approver"] != true {
		t.Fatalf("alone = %v", got)
	}
	e.json("POST", api1+"/agents/"+a+"/intake/decision", tok, map[string]any{"approve": true}, 400)
	e.json("POST", api1+"/agents/"+a+"/intake/decision", tok, map[string]any{"approve": true, "note": "corto"}, 400)
	got = e.json("POST", api1+"/agents/"+a+"/intake/decision", tok, map[string]any{"approve": true, "note": "Soy la única persona con función de dirección."}, 200)
	if got["status"] != "approved" || got["self_approved"] != true || got["held"] != false || got["decision_note"] == "" {
		t.Fatalf("self-approved = %v", got)
	}

	// a second administrator with Dirección de negocio exists: the exception is gone
	e.member(owner, "second-int@example.com", auth.RoleAdmin)
	got = e.json("PUT", api1+"/agents/"+b+"/intake", tok, body, 200)
	if got["status"] != "review" || got["can_decide"] != false || got["sole_approver"] != false {
		t.Fatalf("with a second approver = %v", got)
	}
	e.json("POST", api1+"/agents/"+b+"/intake/decision", tok, map[string]any{"approve": true, "note": "Soy la única persona con función de dirección."}, 403)
	if got = e.json("GET", api1+"/agents/"+b+"/intake", tok, nil, 200); got["status"] != "review" {
		t.Fatalf("the ficha must stay in review: %v", got)
	}
}
