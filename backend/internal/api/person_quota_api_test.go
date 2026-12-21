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
// message), the request for more that lands in "Te necesitan" of the admin account and of nobody else, and who may see and set
// what: a leader sees the spend of their people and sets nothing.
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

	// "Pedir más": one pending request (a second one returns the same), it reaches the admin account, never the leader,
	// themselves or somebody from another department
	first := e.json("POST", api1+"/quota/me/requests", emp, map[string]any{"note": "cierre de mes"}, 202)
	again := e.json("POST", api1+"/quota/me/requests", emp, nil, 202)
	if first["id"] == "" || first["id"] != again["id"] || first["office_id"] != p.dep || first["note"] != "cierre de mes" || first["scope"] != "account" {
		t.Fatalf("request: %v %v", first, again)
	}
	reqID := first["id"].(string)
	if got := e.json("GET", api1+"/quota/me", emp, nil, 200); got["asked"] != true || got["request_id"] != reqID {
		t.Fatalf("pending request shown: %v", got)
	}
	if n := len(quotaItems(e, ana)); n != 0 {
		t.Fatalf("the leader is not asked: %d", n)
	}
	if n := len(quotaItems(e, owner)); n != 1 {
		t.Fatalf("the admin decides: %d", n)
	}
	if n := len(quotaItems(e, emp)) + len(quotaItems(e, other)); n != 0 {
		t.Fatalf("nobody else sees it: %d", n)
	}
	e.json("POST", api1+"/quota/requests/"+reqID+"/approve", emp, map[string]any{"extra_usd": 5}, 403)
	e.json("POST", api1+"/quota/requests/"+reqID+"/approve", other, map[string]any{"extra_usd": 5}, 403)

	// only the admin approves, by raising this month's quota
	e.json("POST", api1+"/quota/requests/"+reqID+"/approve", ana, map[string]any{"extra_usd": 5}, 403)
	e.json("POST", api1+"/quota/requests/"+reqID+"/deny", ana, nil, 403)
	e.json("POST", api1+"/quota/requests/"+reqID+"/approve", owner, map[string]any{"extra_usd": 0}, 400)
	e.json("POST", api1+"/quota/requests/"+reqID+"/approve", owner, map[string]any{"extra_usd": 8}, 200)
	e.json("POST", api1+"/quota/requests/"+reqID+"/approve", owner, map[string]any{"extra_usd": 8}, 400) // already answered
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

	// exceptions: only the admin sets them: frees a person (0) or goes back to the default (null)
	e.json("PUT", api1+"/quota/people/"+empID, owner, map[string]any{"monthly_usd": 0}, 200)
	start(emp, 202)
	e.json("PUT", api1+"/quota/people/"+empID, ana, map[string]any{"monthly_usd": 5}, 403)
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

	// the monthly limit per account of a department: only the admin sets it and every account of the department has it
	deptURL := api1 + "/quota/departments/" + p.dep
	e.json("PUT", deptURL, ana, map[string]any{"monthly_usd": 40}, 403)
	e.json("PUT", api1+"/quota/departments/nope", owner, map[string]any{"monthly_usd": 40}, 404)
	e.json("PUT", deptURL, owner, map[string]any{"monthly_usd": -1}, 400)
	e.json("PUT", deptURL, owner, map[string]any{"monthly_usd": 40}, 200)
	limit := func(tok string) float64 { return e.json("GET", api1+"/quota/me", tok, nil, 200)["base_usd"].(float64) }
	if limit(emp) != 40 || limit(ana) != 40 || limit(other) != 10 {
		t.Fatalf("limits: %v %v %v", limit(emp), limit(ana), limit(other))
	}
	row := func(tok string) map[string]any {
		for _, x := range e.json("GET", api1+"/quota/people", tok, nil, 200)["departments"].([]any) {
			if d := x.(map[string]any); d["office_id"] == p.dep {
				return d
			}
		}
		return nil
	}
	if d := row(ana); d == nil || d["own_usd"].(float64) != 40 || d["effective_usd"].(float64) != 40 || d["from"] != p.dep {
		t.Fatalf("the leader sees the limit of their department: %v", d)
	}

	// the leader asks for more for the whole department; the admin decides the new limit
	e.json("POST", deptURL+"/requests", emp, map[string]any{"note": "x"}, 403)
	e.json("POST", deptURL+"/requests", other, map[string]any{"note": "x"}, 403)
	e.json("POST", api1+"/quota/departments/general/requests", ana, map[string]any{"note": "x"}, 403)
	dq := e.json("POST", deptURL+"/requests", ana, map[string]any{"note": "Vienen tres auditorías"}, 202)
	if again := e.json("POST", deptURL+"/requests", ana, map[string]any{"note": "otra vez"}, 202); again["id"] != dq["id"] || dq["scope"] != "department" {
		t.Fatalf("department request: %v %v", dq, again)
	}
	if n := len(quotaItems(e, ana)); n != 0 {
		t.Fatalf("the leader does not decide: %d", n)
	}
	its := quotaItems(e, owner)
	if len(its) != 1 || its[0]["params"].(map[string]any)["scope"] != "department" || its[0]["params"].(map[string]any)["note"] != "Vienen tres auditorías" {
		t.Fatalf("the admin decides: %v", its)
	}
	approve := api1 + "/quota/requests/" + dq["id"].(string) + "/approve"
	e.json("POST", approve, ana, map[string]any{"monthly_usd": 90}, 403)
	e.json("POST", approve, owner, map[string]any{"extra_usd": 5}, 400)
	e.json("POST", approve, owner, map[string]any{"monthly_usd": 90}, 200)
	if limit(emp) != 90 || limit(ana) != 90 {
		t.Fatalf("new limit: %v %v", limit(emp), limit(ana))
	}
	e.json("PUT", deptURL, owner, map[string]any{"monthly_usd": nil}, 200)
	if limit(emp) != 10 {
		t.Fatalf("back to the company's: %v", limit(emp))
	}
}
