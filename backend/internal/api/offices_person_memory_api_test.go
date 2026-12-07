package api_test

import (
	"testing"

	"aiworkforce/backend/internal/auth"
)

// "Lo que recuerda tu agente": the employee reads, adds, corrects and deletes what the agents remember about them,
// switches it off, and never sees or touches anybody else's.
func TestPersonMemoryAPI(t *testing.T) {
	e := newEnv(t, opts{auth: true, orgchart: true, deps: withOffices})
	owner := e.register("owner-pm@example.com", "OwnerPM")
	ana := e.member(owner, "ana-pm@example.com", auth.RoleMember)
	marta := e.member(owner, "marta-pm@example.com", auth.RoleMember)
	anaID := e.userID(ana)
	dep := e.json("POST", api1+"/org/departments", owner.AccessToken, map[string]any{"name": "Legal", "head": map[string]any{"kind": "person", "id": anaID}}, 201)
	depID := dep["id"].(string)
	e.json("POST", api1+"/offices", owner.AccessToken, map[string]any{"department_id": depID, "visibility": "private"}, 201)
	e.json("POST", api1+"/memory/notes", ana, map[string]any{"scope": "office", "ref": depID, "text": "Plazo de respuesta: 48 horas"}, 201)

	// add (with the agent that listened), list, correct
	agent := e.agentIDs(marta)[0]
	n := e.json("POST", api1+"/memory/notes", marta, map[string]any{"scope": "person", "text": "Prefiero respuestas cortas", "agent_id": agent}, 201)
	id := n["id"].(string)
	me := e.json("GET", api1+"/memory/me", marta, nil, 200)
	notes := me["notes"].([]any)
	if me["enabled"] != true || len(notes) != 1 || notes[0].(map[string]any)["agent_name"] == "" || notes[0].(map[string]any)["agent_id"] != agent {
		t.Fatalf("me = %v", me)
	}
	ed := e.json("PATCH", api1+"/memory/notes/"+id, marta, map[string]any{"text": "Prefiero respuestas en tres lineas"}, 200)
	if ed["text"] != "Prefiero respuestas en tres lineas" || ed["edited_at"] == nil {
		t.Fatalf("edited = %v", ed)
	}
	e.json("PATCH", api1+"/memory/notes/"+id, marta, map[string]any{"text": "  "}, 400)

	// nobody else reads, edits or deletes it: 404, and their own list is empty
	if l := e.json("GET", api1+"/memory/me", ana, nil, 200); len(l["notes"].([]any)) != 0 {
		t.Fatal("ana reads marta's memory")
	}
	e.json("PATCH", api1+"/memory/notes/"+id, ana, map[string]any{"text": "mio"}, 404)
	e.json("DELETE", api1+"/memory/notes/"+id, ana, nil, 404)
	e.json("DELETE", api1+"/memory/notes/"+id, owner.AccessToken, nil, 404) // not even the owner of the company

	// what the department knows: the member reads it, the outsider does not
	if sh := e.json("GET", api1+"/memory/me", ana, nil, 200)["shared"].([]any); len(sh) != 1 || sh[0].(map[string]any)["office_name"] == "" {
		t.Fatalf("ana's shared = %v", sh)
	}
	if sh := e.json("GET", api1+"/memory/me", marta, nil, 200)["shared"].([]any); len(sh) != 0 {
		t.Fatalf("marta reads a private office she is not in: %v", sh)
	}
	// the office's notes are not corrected through the personal door
	e.json("PATCH", api1+"/memory/notes/"+e.json("GET", api1+"/memory/notes?scope=office&ref="+depID, ana, nil, 200)["notes"].([]any)[0].(map[string]any)["id"].(string),
		marta, map[string]any{"text": "x"}, 403)

	// the switch: off = nothing new is stored (409), what exists is still listed
	e.json("PUT", api1+"/memory/me", marta, map[string]any{"enabled": false}, 200)
	if me := e.json("GET", api1+"/memory/me", marta, nil, 200); me["enabled"] != false || len(me["notes"].([]any)) != 1 {
		t.Fatalf("off: %v", me)
	}
	e.json("POST", api1+"/memory/notes", marta, map[string]any{"scope": "person", "text": "Otra cosa"}, 409)
	if e.json("GET", api1+"/memory/me", ana, nil, 200)["enabled"] != true {
		t.Fatal("marta's switch is not ana's")
	}
	e.json("PUT", api1+"/memory/me", marta, map[string]any{}, 400)
	e.json("PUT", api1+"/memory/me", marta, map[string]any{"enabled": true}, 200)
	e.json("POST", api1+"/memory/notes", marta, map[string]any{"scope": "person", "text": "Segunda preferencia"}, 201)

	// forget everything: only the caller's
	e.json("POST", api1+"/memory/notes", ana, map[string]any{"scope": "person", "text": "Firmo como Ana"}, 201)
	if r := e.json("DELETE", api1+"/memory/me/notes", marta, nil, 200); r["removed"].(float64) != 2 {
		t.Fatalf("removed = %v", r)
	}
	if len(e.json("GET", api1+"/memory/me", marta, nil, 200)["notes"].([]any)) != 0 {
		t.Fatal("marta still has memory")
	}
	if len(e.json("GET", api1+"/memory/me", ana, nil, 200)["notes"].([]any)) != 1 {
		t.Fatal("ana's memory was touched")
	}
}
