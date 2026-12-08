package api_test

import (
	"context"
	"io"
	"net/http"
	"strings"
	"testing"

	"aiworkforce/backend/internal/api"
	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/intake"
)

func intakeItems(e *env, tok, kind string) []map[string]any {
	var out []map[string]any
	for _, x := range e.json("GET", api1+"/needs-you", tok, nil, 200)["items"].([]any) {
		if it := x.(map[string]any); it["kind"] == kind {
			out = append(out, it)
		}
	}
	return out
}

// The ficha of an agent: low risk is approved by the leader of the department, medium and high by the direction; a
// private department is invisible to outsiders; a change of the data re-opens the review; the inventory is for the
// direction only.
func TestAgentIntakeApprovalRouting(t *testing.T) {
	svc := intake.New(intake.Config{Store: intake.NewMemStore(), OrgID: "org"})
	p := newPrivateWork(t, func(o *opts) {
		prev := o.deps
		o.deps = func(d *api.Deps) {
			prev(d)
			d.Intake = svc
		}
	})
	e, owner := p.e, p.owner.AccessToken
	lead := e.member(p.owner, "lead-int@example.com", auth.RoleMember)
	emp := e.member(p.owner, "emp-int@example.com", auth.RoleMember)
	out := e.member(p.owner, "out-int@example.com", auth.RoleMember)
	empID, leadID := e.userID(emp), e.userID(lead)
	e.json("PUT", api1+"/offices/"+p.dep+"/members/"+empID, owner, map[string]any{"role": "member"}, 200)
	e.json("PUT", api1+"/offices/"+p.dep+"/members/"+leadID, owner, map[string]any{"role": "lead"}, 200)
	e.json("PUT", api1+"/agents/legal/responsible", owner, map[string]any{"user_id": leadID}, 200)

	// an agent from before the ficha: no ficha, keeps working; an outsider never learns the agent exists
	got := e.json("GET", api1+"/agents/legal/intake", lead, nil, 200)
	if got["exists"] != false || got["held"] != false || got["status"] != "pending" || got["can_edit"] != true {
		t.Fatalf("legacy ficha = %v", got)
	}
	e.json("GET", api1+"/agents/legal/intake", out, nil, 404)
	e.json("PUT", api1+"/agents/legal/intake", out, map[string]any{"purpose": "Revisa contratos de proveedores", "data": []string{"public"}}, 404)
	e.json("PUT", api1+"/agents/legal/intake", emp, map[string]any{"purpose": "Revisa contratos de proveedores", "data": []string{"public"}}, 403)
	e.json("PUT", api1+"/agents/legal/intake", lead, map[string]any{"purpose": "corto", "data": []string{"public"}}, 400)
	e.json("PUT", api1+"/agents/legal/intake", lead, map[string]any{"purpose": "Revisa contratos de proveedores", "data": []string{}}, 400)

	// low risk: the leader approves it; still working all along (it is from before the ficha)
	got = e.json("PUT", api1+"/agents/legal/intake", lead, map[string]any{"purpose": "Revisa contratos de proveedores", "data": []string{"public"}}, 200)
	if got["status"] != "review" || got["level"] != "low" || got["route"] != "leader" || got["held"] != false || got["can_decide"] != true {
		t.Fatalf("saved = %v", got)
	}
	if n := len(intakeItems(e, lead, "intake")); n != 1 {
		t.Fatalf("the leader should be asked to approve it: %d", n)
	}
	e.json("POST", api1+"/agents/legal/intake/decision", emp, map[string]any{"approve": true}, 403)
	got = e.json("POST", api1+"/agents/legal/intake/decision", lead, map[string]any{"approve": true}, 200)
	if got["status"] != "approved" || got["held"] != false {
		t.Fatalf("approved = %v", got)
	}
	e.json("POST", api1+"/agents/legal/intake/decision", lead, map[string]any{"approve": true}, 400) // nothing waits

	// a change of the data re-opens the review, now at medium risk: the leader may not decide it, the direction does
	got = e.json("PUT", api1+"/agents/legal/intake", lead, map[string]any{"purpose": "Revisa contratos de proveedores", "data": []string{"personal_employees"}}, 200)
	if got["status"] != "review" || got["level"] != "medium" || got["route"] != "direction" || got["held"] != true || got["can_decide"] != false {
		t.Fatalf("re-review = %v", got)
	}
	e.json("POST", api1+"/agents/legal/intake/decision", lead, map[string]any{"approve": true}, 403)
	if n := len(intakeItems(e, lead, "intake")); n != 0 {
		t.Fatalf("the leader is asked about a review that is not theirs: %d", n)
	}
	if n := len(intakeItems(e, owner, "intake")); n != 1 {
		t.Fatalf("the direction should be asked: %d", n)
	}
	e.json("POST", api1+"/agents/legal/intake/decision", owner, map[string]any{"approve": false}, 400) // a return needs a note
	got = e.json("POST", api1+"/agents/legal/intake/decision", owner, map[string]any{"approve": false, "note": "Falta decir quién ve los datos."}, 200)
	if got["status"] != "returned" || got["held"] != true {
		t.Fatalf("returned = %v", got)
	}
	if n := len(intakeItems(e, lead, "intake_card")); n != 1 {
		t.Fatalf("the leader should be told to correct it: %d", n)
	}
	e.json("PUT", api1+"/agents/legal/intake", lead, map[string]any{"purpose": "Revisa contratos de proveedores", "data": []string{"personal_employees"}}, 200)
	got = e.json("POST", api1+"/agents/legal/intake/decision", owner, map[string]any{"approve": true}, 200)
	if got["status"] != "approved" || got["held"] != false {
		t.Fatalf("approved by the direction = %v", got)
	}
	if h, _ := svc.Held(context.Background(), "org", "legal"); h {
		t.Fatal("approved agent is held")
	}

	// the inventory: the direction only, a CSV with the ficha and a spreadsheet-safe text
	e.json("GET", api1+"/intake", lead, nil, 200)
	req, _ := http.NewRequest("GET", e.srv.URL+api1+"/intake/export.csv", nil)
	req.Header.Set("Authorization", "Bearer "+lead)
	res, err := http.DefaultClient.Do(req)
	if err != nil || res.StatusCode != 403 {
		t.Fatalf("the leader exports the inventory: %v %v", res, err)
	}
	req.Header.Set("Authorization", "Bearer "+owner)
	res, err = http.DefaultClient.Do(req)
	if err != nil || res.StatusCode != 200 || !strings.HasPrefix(res.Header.Get("Content-Type"), "text/csv") {
		t.Fatalf("export: %v %v", res, err)
	}
	body, _ := io.ReadAll(res.Body)
	res.Body.Close()
	if !strings.Contains(string(body), "Nivel de riesgo") || !strings.Contains(string(body), "Datos personales de empleados") || !strings.Contains(string(body), "Medio") {
		t.Fatalf("csv = %s", body)
	}
}
