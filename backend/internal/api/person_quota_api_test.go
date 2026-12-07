package api_test

import (
	"context"
	"testing"
	"time"

	"aiworkforce/backend/internal/api"
	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/personquota"
)

// quotaItems lists the "quota" items of the needs-you list of a token.
func quotaItems(e *env, tok string) []map[string]any {
	var out []map[string]any
	for _, x := range e.json("GET", api1+"/needs-you", tok, nil, 200)["items"].([]any) {
		if it := x.(map[string]any); it["kind"] == "quota" {
			out = append(out, it)
		}
	}
	return out
}

// The monthly quota per person: default and exceptions, the 80% notice, the 100% stop of NEW work (a request and a chat
// message), the request for more that lands in "Te necesitan" of the leader (or the direction), approval within the
// ceiling the direction allows, and who may see and set what.
func TestPersonQuotaFlow(t *testing.T) {
	p := newPrivateWork(t, func(o *opts) {
		prev := o.deps
		o.deps = func(d *api.Deps) {
			prev(d)
			d.PersonQuota = &personquota.Service{Store: personquota.NewMemStore()}
		}
	})
	e, owner := p.e, p.owner.AccessToken
	ana := e.member(p.owner, "lead-quota@example.com", auth.RoleMember) // a plain member who leads Legal (not an admin)
	emp := e.member(p.owner, "emp-quota@example.com", auth.RoleMember)
	other := e.member(p.owner, "other-quota@example.com", auth.RoleMember)
	empID, anaID := e.userID(emp), e.userID(ana)
	e.json("PUT", api1+"/offices/"+p.dep+"/members/"+empID, owner, map[string]any{"role": "member"}, 200)
	e.json("PUT", api1+"/offices/"+p.dep+"/members/"+anaID, owner, map[string]any{"role": "lead"}, 200)

	// nobody has a quota until the direction sets one; only the direction sets the default
	if got := e.json("GET", api1+"/quota/me", emp, nil, 200); got["state"] != "none" {
		t.Fatalf("no quota yet: %v", got)
	}
	e.json("PUT", api1+"/quota/config", emp, map[string]any{"default_usd": 5}, 403)
	e.json("PUT", api1+"/quota/config", ana, map[string]any{"default_usd": 5}, 403)
	e.json("PUT", api1+"/quota/config", owner, map[string]any{"default_usd": -1}, 400)
	e.json("PUT", api1+"/quota/config", owner, map[string]any{"default_usd": 10, "leader_max_usd": 20}, 200)

	spend := func(person string, usd float64) {
		t.Helper()
		if err := e.store.AddUsage(context.Background(), p.owner.OrgID, domain.UsageEntry{ID: "u-" + person + time.Now().Format("150405.000000000"),
			AgentID: "legal", Kind: domain.UsageChat, CostUSD: usd, TS: time.Now().UTC(), UserID: person}); err != nil {
			t.Fatal(err)
		}
	}
	start := func(tok string, want int) map[string]any {
		t.Helper()
		return e.json("POST", api1+"/requests", tok, map[string]any{"text": "algo nuevo"}, want)
	}

	// below 80%: nothing to say; at 80% a kind notice, and the person still starts work
	spend(empID, 3)
	if got := e.json("GET", api1+"/quota/me", emp, nil, 200); got["state"] != "ok" || got["limit_usd"].(float64) != 10 {
		t.Fatalf("below 80%%: %v", got)
	}
	spend(empID, 5.5)
	if got := e.json("GET", api1+"/quota/me", emp, nil, 200); got["state"] != "near" || got["used_pct"].(float64) != 85 {
		t.Fatalf("85%% is a notice: %v", got)
	}
	start(emp, 202)

	// at 100% what is NEW does not start (a request, a chat message), with a plain sentence; others are not affected
	spend(empID, 2)
	got := start(emp, 402)
	if got["code"] != "person_quota_reached" {
		t.Fatalf("clear refusal: %v", got)
	}
	if got := e.json("POST", api1+"/messages", emp, map[string]any{"text": "hola"}, 402); got["code"] != "person_quota_reached" {
		t.Fatalf("a chat message does not start either: %v", got)
	}
	start(other, 202)
	if got := e.json("GET", api1+"/quota/me", emp, nil, 200); got["state"] != "over" || got["asked"] != false {
		t.Fatalf("over: %v", got)
	}
	e.json("GET", api1+"/requests", emp, nil, 200) // what already exists stays readable

	// "Pedir más a mi responsable": one pending request (a second one returns the same), it reaches the leader of
	// their department and the direction, never themselves or somebody from another department
	first := e.json("POST", api1+"/quota/me/requests", emp, nil, 202)
	again := e.json("POST", api1+"/quota/me/requests", emp, nil, 202)
	if first["id"] == "" || first["id"] != again["id"] || first["office_id"] != p.dep {
		t.Fatalf("request: %v %v", first, again)
	}
	reqID := first["id"].(string)
	if got := e.json("GET", api1+"/quota/me", emp, nil, 200); got["asked"] != true || got["request_id"] != reqID {
		t.Fatalf("pending request shown: %v", got)
	}
	if n := len(quotaItems(e, ana)); n != 1 {
		t.Fatalf("the leader is asked: %d", n)
	}
	if n := len(quotaItems(e, owner)); n != 1 {
		t.Fatalf("the direction sees it too: %d", n)
	}
	if n := len(quotaItems(e, emp)) + len(quotaItems(e, other)); n != 0 {
		t.Fatalf("nobody else sees it: %d", n)
	}
	e.json("POST", api1+"/quota/requests/"+reqID+"/approve", emp, map[string]any{"extra_usd": 5}, 403)
	e.json("POST", api1+"/quota/requests/"+reqID+"/approve", other, map[string]any{"extra_usd": 5}, 403)

	// the leader approves by raising this month's quota, never above what the direction allows (20)
	if got := e.json("POST", api1+"/quota/requests/"+reqID+"/approve", ana, map[string]any{"extra_usd": 15}, 403); got["code"] != "person_quota_ceiling" {
		t.Fatalf("above the ceiling: %v", got)
	}
	e.json("POST", api1+"/quota/requests/"+reqID+"/approve", ana, map[string]any{"extra_usd": 0}, 400)
	e.json("POST", api1+"/quota/requests/"+reqID+"/approve", ana, map[string]any{"extra_usd": 8}, 200)
	e.json("POST", api1+"/quota/requests/"+reqID+"/approve", ana, map[string]any{"extra_usd": 8}, 400) // already answered
	if got := e.json("GET", api1+"/quota/me", emp, nil, 200); got["limit_usd"].(float64) != 18 || got["state"] != "ok" || got["asked"] != false {
		t.Fatalf("raised for this month: %v", got)
	}
	start(emp, 202)
	if n := len(quotaItems(e, ana)) + len(quotaItems(e, owner)); n != 0 {
		t.Fatalf("answered: %d", n)
	}

	// a refusal leaves the quota as it was
	spend(empID, 9)
	e.json("POST", api1+"/quota/me/requests", emp, nil, 202)
	if its := quotaItems(e, owner); len(its) != 1 {
		t.Fatalf("new request: %v", its)
	} else {
		e.json("POST", api1+"/quota/requests/"+its[0]["id"].(string)+"/deny", owner, nil, 200)
	}
	start(emp, 402)

	// exceptions: the direction frees a person (0) or goes back to the default (null); a leader only inside the ceiling
	// and only for their department
	e.json("PUT", api1+"/quota/people/"+empID, owner, map[string]any{"monthly_usd": 0}, 200)
	start(emp, 202)
	e.json("PUT", api1+"/quota/people/"+empID, ana, map[string]any{"monthly_usd": 0}, 403) // a leader may not remove it
	e.json("PUT", api1+"/quota/people/"+empID, ana, map[string]any{"monthly_usd": 21}, 403)
	if got := e.json("PUT", api1+"/quota/people/"+empID, ana, map[string]any{"monthly_usd": 20}, 200); got["base_usd"].(float64) != 20 || got["custom"] != true {
		t.Fatalf("leader inside the ceiling: %v", got)
	}
	e.json("PUT", api1+"/quota/people/"+e.userID(other), ana, map[string]any{"monthly_usd": 5}, 403) // not in their department
	e.json("PUT", api1+"/quota/people/"+empID, emp, map[string]any{"monthly_usd": 500}, 403)
	if got := e.json("PUT", api1+"/quota/people/"+empID, owner, map[string]any{"monthly_usd": nil}, 200); got["base_usd"].(float64) != 10 || got["custom"] != false {
		t.Fatalf("back to the default: %v", got)
	}

	// who sees whom: the direction everybody, the leader the people of their department, a plain member nothing
	names := func(tok string) map[string]bool {
		out := map[string]bool{}
		for _, x := range e.json("GET", api1+"/quota/people", tok, nil, 200)["people"].([]any) {
			out[x.(map[string]any)["user_id"].(string)] = true
		}
		return out
	}
	if all := names(owner); !all[empID] || !all[e.userID(other)] {
		t.Fatalf("direction sees everybody: %v", all)
	}
	if mine := names(ana); !mine[empID] || mine[e.userID(other)] {
		t.Fatalf("leader sees their department only: %v", mine)
	}
	e.json("GET", api1+"/quota/people", emp, nil, 403)
}
