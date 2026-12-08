package api_test

import (
	"slices"
	"testing"

	"aiworkforce/backend/internal/auth"
)

// The single entry routes only among the agents the person may already use: Legal lives in a private office, so for an
// employee outside it a contract request is never sent to Legal, a choice or a pin on Legal changes nothing, and
// the person's own agent answers an invoice request.
func TestEntryRouteRespectsRights(t *testing.T) {
	p := newPrivateWork(t)
	luis := p.e.member(p.owner, "luis-entry@example.com", auth.RoleMember)
	p.e.json("PUT", api1+"/agents/accounting/access", p.owner.AccessToken, map[string]any{"owner_kind": "person", "owner_id": p.e.userID(luis), "visibility": "private"}, 200)
	home := getHomeOf(t, p, luis)
	if slices.Contains(home.AgentIDs, "legal") {
		t.Fatalf("precondition: luis must not use legal: %v", home.AgentIDs)
	}
	route := func(body map[string]any, status int) map[string]any {
		return p.e.json("POST", api1+"/me/entry/route", luis, body, status)
	}

	r := route(map[string]any{"text": "Necesito revisar la factura del trimestre"}, 200)
	if r["action"] != "send" || r["agent"] != "accounting" {
		t.Fatalf("invoice request = %v", r)
	}
	for _, a := range r["agents"].([]any) {
		if a.(map[string]any)["id"] == "legal" {
			t.Fatalf("the list of agents shows Legal: %v", r["agents"])
		}
	}
	// a contract request is never sent to an agent the person cannot use
	r = route(map[string]any{"text": "Revisa la cláusula de este contrato"}, 200)
	if r["agent"] == "legal" {
		t.Fatalf("routed to legal: %v", r)
	}
	// a pin on Legal is ignored; a choice of Legal is refused
	r = route(map[string]any{"text": "Necesito revisar la factura", "pinned": "legal"}, 200)
	if r["agent"] == "legal" || r["reason"] == "pinned" {
		t.Fatalf("pin on legal obeyed: %v", r)
	}
	route(map[string]any{"text": "hola", "choice": "legal"}, 403)
	// a pin on their own agent is obeyed
	r = route(map[string]any{"text": "Revisa la cláusula de este contrato", "pinned": "accounting"}, 200)
	if r["agent"] != "accounting" || r["reason"] != "pinned" {
		t.Fatalf("pin = %v", r)
	}
	// empty text and no session
	route(map[string]any{"text": "  "}, 400)
	if c := p.e.status("POST", api1+"/me/entry/route", "", map[string]any{"text": "hola"}); c != 401 {
		t.Fatalf("no token = %d", c)
	}
}
