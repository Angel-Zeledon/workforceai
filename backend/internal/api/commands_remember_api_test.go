package api_test

import (
	"context"
	"encoding/json"
	"strings"
	"testing"

	"aiworkforce/backend/internal/auth"
)

// /recordar saves to the person's OWN memory ("Lo que recuerda tu agente") and respects their switch; only whoever
// leads the agent's department (or the direction) saves to the department's with "/recordar departamento …".
func TestRememberCommandSavesToPersonalMemory(t *testing.T) {
	p := newPrivateWork(t)
	e, owner := p.e, p.owner.AccessToken
	lead := e.member(p.owner, "lead-rem@example.com", auth.RoleMember) // a plain member who leads Legal
	emp := e.member(p.owner, "emp-rem@example.com", auth.RoleMember)   // a member of Legal
	e.json("PUT", api1+"/offices/"+p.dep+"/members/"+e.userID(emp), owner, map[string]any{"role": "member"}, 200)
	e.json("PUT", api1+"/offices/"+p.dep+"/members/"+e.userID(lead), owner, map[string]any{"role": "lead"}, 200)

	run := func(tok, raw string) map[string]any {
		t.Helper()
		resp, body := e.do("POST", api1+"/commands/run", tok, map[string]any{"raw": raw, "context": map[string]any{"surface": "office"}}, nil)
		var out map[string]any
		if err := json.Unmarshal(body, &out); err != nil || resp.StatusCode != 200 || out["status"] == "error" {
			t.Fatalf("%s = %d %s", raw, resp.StatusCode, body)
		}
		return out["result"].(map[string]any)
	}
	notes := func(tok string) []any { return e.json("GET", api1+"/memory/me", tok, nil, 200)["notes"].([]any) }
	deptMemory := func() int {
		ms, err := e.store.ListMemory(context.Background(), p.owner.OrgID, "legal")
		if err != nil {
			t.Fatal(err)
		}
		return len(ms)
	}

	// an employee: their own memory, listed in "Lo que recuerda tu agente" with the agent that heard it
	r := run(emp, "/recordar prefiero las respuestas cortas @legal")
	if d := r["data"].(map[string]any); d["scope"] != "person" || !strings.Contains(r["title"].(string), "tu memoria") {
		t.Fatalf("result = %v", r)
	}
	if ns := notes(emp); len(ns) != 1 || ns[0].(map[string]any)["text"] != "prefiero las respuestas cortas" || ns[0].(map[string]any)["agent_id"] != "legal" {
		t.Fatalf("notes = %v", ns)
	}
	if deptMemory() != 0 {
		t.Fatal("a personal note reached the agent's (department) memory")
	}
	// the word "departamento" means nothing special for somebody who does not manage it: it is part of the note
	run(emp, "/recordar departamento de ventas cierra el viernes @legal")
	if ns := notes(emp); len(ns) != 2 || deptMemory() != 0 {
		t.Fatalf("an employee wrote to the department's memory: %v", ns)
	}

	// the switch off: nothing is saved and the chat says how to turn it on
	e.json("PUT", api1+"/memory/me", emp, map[string]any{"enabled": false}, 200)
	r = run(emp, "/recordar otra cosa @legal")
	if d := r["data"].(map[string]any); d["memory_off"] != true || !strings.Contains(r["text"].(string), "apagada") || !strings.Contains(r["text"].(string), "Lo que recuerda tu agente") {
		t.Fatalf("memory off: %v", r)
	}
	if ns := notes(emp); len(ns) != 2 {
		t.Fatalf("saved with the memory off: %v", ns)
	}

	// the leader: personal by default, the department's only when they say so
	run(lead, "/recordar prefiero reuniones por la mañana @legal")
	if ns := notes(lead); len(ns) != 1 || deptMemory() != 0 {
		t.Fatalf("the leader's default is not personal: %v / %d", ns, deptMemory())
	}
	r = run(lead, "/recordar departamento el plazo de respuesta es de 48 horas @legal")
	if d := r["data"].(map[string]any); d["scope"] != "department" {
		t.Fatalf("department note: %v", r)
	}
	if ns := notes(lead); len(ns) != 1 || deptMemory() != 1 {
		t.Fatalf("department note went to the person: %v / %d", ns, deptMemory())
	}
	ms, _ := e.store.ListMemory(context.Background(), p.owner.OrgID, "legal")
	if !strings.Contains(ms[0].Value, "plazo de respuesta") || strings.HasPrefix(ms[0].Value, "departamento") {
		t.Fatalf("department memory = %q", ms[0].Value)
	}
}
