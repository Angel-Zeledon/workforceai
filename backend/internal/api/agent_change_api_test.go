package api_test

import (
	"strings"
	"testing"

	"aiworkforce/backend/internal/agentchange"
	"aiworkforce/backend/internal/api"
	"aiworkforce/backend/internal/auth"
)

// changeItems lists the "agent_change" items of the needs-you list of a token.
func changeItems(e *env, tok string) []map[string]any {
	var out []map[string]any
	for _, x := range e.json("GET", api1+"/needs-you", tok, nil, 200)["items"].([]any) {
		if it := x.(map[string]any); it["kind"] == "agent_change" {
			out = append(out, it)
		}
	}
	return out
}

// "Pedir un cambio a mi agente": an employee asks for a change in their agent; it waits in "Te necesitan" of the agent's
// responsible (else the leader of its department, else the direction), who answers it with a note the employee reads.
// A private department is invisible to outsiders and nobody answers their own request.
func TestAgentChangeRequestFlow(t *testing.T) {
	p := newPrivateWork(t, func(o *opts) {
		prev := o.deps
		o.deps = func(d *api.Deps) {
			prev(d)
			d.AgentChange = &agentchange.Service{Store: agentchange.NewMemStore()}
		}
	})
	e, owner := p.e, p.owner.AccessToken
	lead := e.member(p.owner, "lead-chg@example.com", auth.RoleMember) // a plain member who leads Legal
	emp := e.member(p.owner, "emp-chg@example.com", auth.RoleMember)   // a member of Legal
	out := e.member(p.owner, "out-chg@example.com", auth.RoleMember)   // outside the private department
	empID, leadID := e.userID(emp), e.userID(lead)
	e.json("PUT", api1+"/offices/"+p.dep+"/members/"+empID, owner, map[string]any{"role": "member"}, 200)
	e.json("PUT", api1+"/offices/"+p.dep+"/members/"+leadID, owner, map[string]any{"role": "lead"}, 200)
	e.json("PUT", api1+"/agents/legal/responsible", owner, map[string]any{"user_id": leadID}, 200)

	ask := func(tok, agent, text string, want int) map[string]any {
		t.Helper()
		return e.json("POST", api1+"/agent-changes", tok, map[string]any{"agent_id": agent, "text": text}, want)
	}
	// who may ask: somebody who works with the agent; the private department does not exist for an outsider
	ask(out, "legal", "que responda más corto", 404)
	ask(emp, "no-such-agent", "que responda más corto", 404)
	ask(emp, "legal", "   ", 400)
	ask(emp, "legal", strings.Repeat("a", agentchange.MaxText+1), 400)
	req := ask(emp, "legal", "que tenga acceso a la carpeta de contratos", 202)
	id := req["id"].(string)
	if req["status"] != "pending" || req["agent_id"] != "legal" {
		t.Fatalf("request = %v", req)
	}

	// "Te necesitan": the responsible sees it with the text and the agent; nobody else does
	items := changeItems(e, lead)
	if len(items) != 1 || items[0]["id"] != id || items[0]["agent_id"] != "legal" || items[0]["target"] != "/agents/legal" ||
		!strings.Contains(items[0]["detail"].(string), "carpeta de contratos") || !strings.Contains(items[0]["title"].(string), "pide un cambio") {
		t.Fatalf("lead sees %v", items)
	}
	if got := changeItems(e, emp); len(got) != 0 {
		t.Fatalf("the employee sees their own request as something to answer: %v", got)
	}
	if got := changeItems(e, out); len(got) != 0 {
		t.Fatalf("an outsider sees it: %v", got)
	}
	if got := changeItems(e, p.beto); len(got) != 0 { // an admin outside the private department
		t.Fatalf("an admin outside the private department sees it: %v", got)
	}
	if got := changeItems(e, owner); len(got) != 0 { // the direction answers only when nobody else can
		t.Fatalf("the direction sees it while the responsible exists: %v", got)
	}

	// who may answer: not the employee, not an outsider (404: it does not exist for them)
	e.json("POST", api1+"/agent-changes/"+id+"/done", emp, map[string]any{"note": "yo mismo"}, 403)
	e.json("POST", api1+"/agent-changes/"+id+"/done", out, map[string]any{"note": "x"}, 404)
	e.json("POST", api1+"/agent-changes/"+id+"/done", p.beto, map[string]any{"note": "x"}, 404)
	e.json("POST", api1+"/agent-changes/ac_nope/done", lead, map[string]any{"note": "x"}, 404)

	// declining needs the reason; done may go without a note
	e.json("POST", api1+"/agent-changes/"+id+"/decline", lead, map[string]any{"note": "  "}, 400)
	got := e.json("POST", api1+"/agent-changes/"+id+"/decline", lead, map[string]any{"note": "Esa carpeta es solo de socios."}, 200)
	if got["status"] != "declined" || got["note"] != "Esa carpeta es solo de socios." {
		t.Fatalf("declined = %v", got)
	}
	e.json("POST", api1+"/agent-changes/"+id+"/done", lead, map[string]any{"note": "ya"}, 400) // answered once
	if got := changeItems(e, lead); len(got) != 0 {
		t.Fatalf("an answered request stays in the list: %v", got)
	}

	// the employee reads the answer (with a name, never an identifier), once
	second := ask(emp, "legal", "que responda más corto", 202)
	e.json("POST", api1+"/agent-changes/"+second["id"].(string)+"/done", lead, map[string]any{"note": "Listo: ahora responde en tres líneas."}, 200)
	mine := e.json("GET", api1+"/agent-changes/mine", emp, nil, 200)
	rows := mine["requests"].([]any)
	if len(rows) != 2 || mine["unseen"] != float64(2) {
		t.Fatalf("mine = %v", mine)
	}
	if r := rows[0].(map[string]any); r["id"] != second["id"] || r["status"] != "done" || r["agent_name"] == "" || r["note"] != "Listo: ahora responde en tres líneas." || r["answered_by"] == "" || r["resolved_by"] != nil {
		t.Fatalf("newest first, with the answer: %v", r)
	}
	if o := e.json("GET", api1+"/agent-changes/mine", out, nil, 200); len(o["requests"].([]any)) != 0 {
		t.Fatalf("an outsider reads somebody else's requests: %v", o)
	}
	if s := e.json("PUT", api1+"/agent-changes/mine/seen", emp, nil, 200); s["marked"] != float64(2) {
		t.Fatalf("seen = %v", s)
	}
	if mine := e.json("GET", api1+"/agent-changes/mine", emp, nil, 200); mine["unseen"] != float64(0) {
		t.Fatalf("after reading: %v", mine)
	}

	// nobody answers for a General agent: the direction does (and only they)
	g := ask(emp, "sales", "que use un tono más formal", 202)
	if got := changeItems(e, owner); len(got) != 1 || got[0]["id"] != g["id"] {
		t.Fatalf("the direction does not see a request nobody else answers: %v", got)
	}
	if got := changeItems(e, lead); len(got) != 0 {
		t.Fatalf("the leader sees a General request: %v", got)
	}

	// at most MaxPending waiting at once
	for i := 1; i < agentchange.MaxPending; i++ {
		ask(emp, "legal", "otro cambio", 202)
	}
	ask(emp, "legal", "uno más", 400)
	if got := changeItems(e, lead); len(got) != agentchange.MaxPending-1 {
		t.Fatalf("the leader sees %d, want only Legal's %d", len(got), agentchange.MaxPending-1)
	}
	e.json("POST", api1+"/agent-changes/"+g["id"].(string)+"/done", owner, map[string]any{}, 200)

	// audited: who asked and who answered, never the text
	for _, action := range []string{"agent_change.requested", "agent_change.declined", "agent_change.done"} {
		_, raw := e.do("GET", api1+"/audit?type="+action, owner, nil, nil)
		if !strings.Contains(string(raw), action) {
			t.Errorf("no %s in the audit: %s", action, raw)
		}
		if strings.Contains(string(raw), "carpeta de contratos") {
			t.Errorf("the audit carries the text of the request: %s", raw)
		}
	}
}
