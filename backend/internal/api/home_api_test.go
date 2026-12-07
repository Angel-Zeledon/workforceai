package api_test

import (
	"encoding/json"
	"testing"

	"aiworkforce/backend/internal/auth"
)

type homeOut struct {
	View      string   `json:"view"`
	Level     string   `json:"level"`
	AgentID   string   `json:"agent_id"`
	AgentIDs  []string `json:"agent_ids"`
	OfficeIDs []string `json:"office_ids"`
}

func getHomeOf(t *testing.T, p *privateWork, tok string) homeOut {
	t.Helper()
	h := p.e.json("GET", api1+"/me/home", tok, nil, 200)
	raw, _ := json.Marshal(h)
	var o homeOut
	if err := json.Unmarshal(raw, &o); err != nil {
		t.Fatal(err)
	}
	if o.AgentIDs == nil || o.OfficeIDs == nil {
		t.Fatalf("lists must be [] not null: %s", raw)
	}
	return o
}

// Three levels (docs/superpowers/specs/2026-12-06-vista-simple-y-ensenale-una-vez-design.md): direction sees the whole
// office, a lead lands on their department, an employee chats with their agent(s).
func TestHomeThreeLevels(t *testing.T) {
	p := newPrivateWork(t)

	// direction: the owner and an admin (ana also leads Legal: still direction)
	for name, tok := range map[string]string{"owner": p.owner.AccessToken, "admin": p.ana} {
		if h := getHomeOf(t, p, tok); h.Level != "direction" || h.View != "full" {
			t.Fatalf("%s home = %+v", name, h)
		}
	}

	// an employee with several agents (the office's agents are everyone's) chats with all of them
	luis := p.e.member(p.owner, "luis-home@example.com", auth.RoleMember)
	h := getHomeOf(t, p, luis)
	if h.Level != "person" || h.View != "simple" || len(h.AgentIDs) < 2 || h.AgentID != h.AgentIDs[0] {
		t.Fatalf("member with several agents = %+v", h)
	}
	// a personal agent comes first, and the others stay in the list, each once
	p.e.json("PUT", api1+"/agents/accounting/access", p.owner.AccessToken, map[string]any{"owner_kind": "person", "owner_id": p.e.userID(luis), "visibility": "private"}, 200)
	h = getHomeOf(t, p, luis)
	if h.Level != "person" || h.AgentID != "accounting" || h.AgentIDs[0] != "accounting" || len(h.AgentIDs) < 2 {
		t.Fatalf("personal agent first = %+v", h)
	}
	seen := map[string]int{}
	for _, id := range h.AgentIDs {
		seen[id]++
	}
	for id, n := range seen {
		if n != 1 {
			t.Fatalf("%s listed %d times in %v", id, n, h.AgentIDs)
		}
	}

	// a department lead who is not an admin: their department, not the chat
	marta := p.e.member(p.owner, "marta-home@example.com", auth.RoleMember)
	dep := p.e.json("POST", api1+"/org/departments", p.owner.AccessToken, map[string]any{"name": "Compras", "head": map[string]any{"kind": "person", "id": p.e.userID(marta)}}, 201)
	off := p.e.json("POST", api1+"/offices", p.owner.AccessToken, map[string]any{"department_id": dep["id"], "visibility": "private"}, 201)
	h = getHomeOf(t, p, marta)
	if h.Level != "department" || h.View != "full" || len(h.OfficeIDs) != 1 || h.OfficeIDs[0] != off["id"] {
		t.Fatalf("lead home = %+v (office %v)", h, off["id"])
	}
}

// An employee with exactly one agent: a list of one.
func TestHomePersonWithOneAgent(t *testing.T) {
	p := newPrivateWork(t)
	luis := p.e.member(p.owner, "luis-one@example.com", auth.RoleMember)
	p.e.json("PUT", api1+"/agents/accounting/access", p.owner.AccessToken, map[string]any{"owner_kind": "person", "owner_id": p.e.userID(luis), "visibility": "private"}, 200)
	h := getHomeOf(t, p, luis)
	if h.Level != "person" || h.View != "simple" || h.AgentID != "accounting" || h.AgentIDs[0] != "accounting" {
		t.Fatalf("home = %+v", h)
	}
}
