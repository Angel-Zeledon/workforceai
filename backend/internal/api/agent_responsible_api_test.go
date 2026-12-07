package api_test

import (
	"testing"

	"aiworkforce/backend/internal/auth"
)

// Who answers for each agent (migration 920): set when hired, changed only by the direction and the leader of the
// agent's office, always a person of that office, and shown as "without a responsible" when that person leaves it.
func TestAgentResponsible(t *testing.T) {
	p := newPosEnv(t)
	e, tok := p.e, p.owner.AccessToken
	legal := p.office("Legal")
	dan := e.member(p.owner, "dan-rs@example.com", auth.RoleMember)
	eva := e.member(p.owner, "eva-rs@example.com", auth.RoleMember)
	anaID, betoID, danID, evaID := e.userID(p.ana), e.userID(p.beto), e.userID(dan), e.userID(eva)
	e.json("PUT", api1+"/offices/"+legal+"/members/"+danID, tok, map[string]any{"role": "member"}, 200)

	resp := func(id string) map[string]any { return e.json("GET", api1+"/agents/"+id+"/access", tok, nil, 200) }
	hire := func(body map[string]any, want int) string {
		body["template_id"] = "data_analyst"
		out := e.json("POST", api1+"/agents/from-template", tok, body, want)
		if want != 201 {
			return ""
		}
		return out["agent"].(map[string]any)["id"].(string)
	}

	// an agent that existed before: its office's leader answers for it (the migration gives the same one)
	if a := resp("legal"); a["responsible_id"] != anaID || a["responsible_missing"] != false {
		t.Fatalf("existing agent = %v", a)
	}

	// hiring fixes a responsible: the leader of the office by default (the owner hiring is not in Legal)
	n := len(e.agentIDs(tok))
	a1 := hire(map[string]any{"office_id": legal}, 201)
	if a := resp(a1); a["responsible_id"] != anaID || a["responsible_name"] == "" {
		t.Fatalf("default responsible = %v", a)
	}
	// ...or the one asked for, who must belong to the office (or be the direction)
	a2 := hire(map[string]any{"office_id": legal, "responsible_id": danID}, 201)
	if a := resp(a2); a["responsible_id"] != danID {
		t.Fatalf("asked responsible = %v", a)
	}
	hire(map[string]any{"office_id": legal, "responsible_id": evaID}, 400)
	hire(map[string]any{"office_id": legal, "responsible_id": "u-nobody"}, 400)
	if got := len(e.agentIDs(tok)); got != n+2 {
		t.Fatalf("a refused hire left an agent behind: %d -> %d", n, got)
	}
	// General: the direction answers; a plain member cannot
	g := hire(map[string]any{}, 201)
	if a := resp(g); a["responsible_id"] == "" || a["responsible_missing"] != false {
		t.Fatalf("general = %v", a)
	}
	hire(map[string]any{"responsible_id": danID}, 400)

	// who may change it: the direction and the leader of the agent's office, nobody else
	put := func(token, agent, user string, want int) {
		t.Helper()
		e.json("PUT", api1+"/agents/"+agent+"/responsible", token, map[string]any{"user_id": user}, want)
	}
	put(dan, a1, danID, 403)             // a member of the office
	put(eva, a1, evaID, 403)             // outside the office
	put(p.ana, "accounting", anaID, 403) // she leads Legal, not Finanzas
	put(p.ana, a1, evaID, 400)           // not a member of Legal
	put(p.ana, a1, "u-nobody", 400)      // not in the company
	put(p.ana, a1, danID, 200)           // the leader of the office
	put(tok, a1, betoID, 200)            // the direction: a direction person is always valid
	put(tok, "accounting", danID, 400)   // Finanzas: dan is not in it
	put(tok, "accounting", betoID, 200)  // direction
	e.json("PUT", api1+"/agents/"+a1+"/responsible", tok, map[string]any{}, 400)
	if a := resp(a1); a["responsible_id"] != betoID || a["can_set_responsible"] != true {
		t.Fatalf("after the changes = %v", a)
	}

	// dan leaves Legal: a2 (his) is answered for by the leader of Legal meanwhile (the deputy, P8); the direction is told
	e.json("DELETE", api1+"/offices/"+legal+"/members/"+danID, tok, nil, 200)
	if a := resp(a2); a["responsible_missing"] != false || a["responsible_deputy"] != true || a["responsible_id"] != anaID || a["previous_responsible_name"] == "" {
		t.Fatalf("unowned = %v", a)
	}
	ids := func(token string) []string {
		out := []string{}
		for _, x := range e.json("GET", api1+"/agents/unowned", token, nil, 200)["agents"].([]any) {
			out = append(out, x.(map[string]any)["agent_id"].(string))
		}
		return out
	}
	if got := ids(tok); len(got) != 1 || got[0] != a2 {
		t.Fatalf("direction sees %v", got)
	}
	if got := ids(p.ana); len(got) != 0 { // she is the deputy: nothing to tell her
		t.Fatalf("leader sees %v", got)
	}
	if got := ids(p.carla); len(got) != 1 { // an admin is the direction
		t.Fatalf("admin sees %v", got)
	}
	if got := ids(eva); len(got) != 0 {
		t.Fatalf("a member sees %v", got)
	}
	// ...and they are told in "Te necesitan"
	unowned := func(token string) int {
		n := 0
		for _, x := range e.json("GET", api1+"/needs-you", token, nil, 200)["items"].([]any) {
			if x.(map[string]any)["kind"] == "unowned" {
				n++
			}
		}
		return n
	}
	if unowned(p.ana) != 0 || unowned(tok) != 1 || unowned(eva) != 0 {
		t.Fatalf("needs-you: ana %d owner %d eva %d", unowned(p.ana), unowned(tok), unowned(eva))
	}

	// one click to reassign
	put(p.ana, a2, anaID, 200)
	if len(ids(tok)) != 0 || unowned(tok) != 0 {
		t.Fatal("still unowned after reassigning")
	}

	// the leader loses the leadership: the agents she answered for as leader have none until reassigned
	a3 := hire(map[string]any{"office_id": legal, "responsible_id": anaID}, 201)
	e.json("PUT", api1+"/offices/"+legal+"/members/"+anaID, tok, map[string]any{"role": "member"}, 200)
	if a := resp(a3); a["responsible_missing"] != true {
		t.Fatalf("lost the lead but still answers: %v", a)
	}
	// the office has no leader now: the direction answers by default for the ones never set, and reassigns this one
	put(tok, a3, betoID, 200)
	if a := resp(a3); a["responsible_id"] != betoID || a["responsible_missing"] != false {
		t.Fatalf("reassigned = %v", a)
	}
	// the audit trail has the changes
}
