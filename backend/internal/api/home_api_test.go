package api_test

import (
	"testing"

	"aiworkforce/backend/internal/auth"
)

// The simple home (one agent, ChatGPT-like) is for whoever is not an admin and works with one agent of their own;
// admins and people who use several agents keep the full office.
func TestHomeIsSimpleForAPersonWithOneAgent(t *testing.T) {
	p := newPrivateWork(t)
	home := func(tok string) (string, string) {
		t.Helper()
		h := p.e.json("GET", api1+"/me/home", tok, nil, 200)
		return str(h, "view"), str(h, "agent_id")
	}
	if v, _ := home(p.owner.AccessToken); v != "full" {
		t.Fatalf("owner home = %s", v)
	}
	if v, _ := home(p.ana); v != "full" {
		t.Fatalf("admin home = %s", v)
	}
	luis := p.e.member(p.owner, "luis-home@example.com", auth.RoleMember)
	if v, _ := home(luis); v != "full" { // the office's agents are everyone's: several agents
		t.Fatalf("member with several agents = %s", v)
	}
	p.e.json("PUT", api1+"/agents/accounting/access", p.owner.AccessToken, map[string]any{"owner_kind": "person", "owner_id": p.e.userID(luis), "visibility": "private"}, 200)
	if v, a := home(luis); v != "simple" || a != "accounting" {
		t.Fatalf("member with a personal agent = %s %s", v, a)
	}
}
