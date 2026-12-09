package api_test

import (
	"context"
	"testing"
	"time"

	"aiworkforce/backend/internal/api"
	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/budgetcaps"
	"aiworkforce/backend/internal/domain"
)

// Mode and period of the caps: the direction sets the period and any mode, a leader only makes the cap of their own
// department stricter, an outsider gets 404; a request for an extra amount reaches the leader and the direction in
// "Te necesitan", and only they may answer it.
func TestBudgetCapsFlow(t *testing.T) {
	var svc *budgetcaps.Service
	p := newPrivateWork(t, func(o *opts) {
		prev := o.deps
		o.deps = func(d *api.Deps) {
			prev(d)
			svc = &budgetcaps.Service{Store: budgetcaps.NewMemStore()}
			d.BudgetCaps = svc
		}
	})
	e, owner := p.e, p.owner.AccessToken
	lead := e.member(p.owner, "lead-caps@example.com", auth.RoleMember)
	other := e.member(p.owner, "other-caps@example.com", auth.RoleMember)
	e.json("PUT", api1+"/offices/"+p.dep+"/members/"+e.userID(lead), owner, map[string]any{"role": "lead"}, 200)

	// period: the direction only; default monthly
	if got := e.json("GET", api1+"/budget/caps", lead, nil, 200); got["period"].(map[string]any)["kind"] != "monthly" || got["default_mode"] != "approve" {
		t.Fatalf("defaults: %v", got)
	}
	e.json("PUT", api1+"/budget/caps/period", lead, map[string]any{"kind": "fiscal_year", "start_month": 4}, 403)
	e.json("PUT", api1+"/budget/caps/period", owner, map[string]any{"kind": "fiscal_year", "start_month": 13}, 400)
	got := e.json("PUT", api1+"/budget/caps/period", owner, map[string]any{"kind": "fiscal_year", "start_month": 4}, 200)
	if per := got["period"].(map[string]any); per["kind"] != "fiscal_year" || per["start_month"].(float64) != 4 {
		t.Fatalf("period: %v", got)
	}

	// modes: a leader only tightens, only in their department; an outsider sees nothing
	set := func(tok, scope, id, mode string, want int) {
		t.Helper()
		e.json("PUT", api1+"/budget/caps/mode", tok, map[string]any{"scope": scope, "id": id, "mode": mode}, want)
	}
	set(owner, "department", p.dep, "warn", 200)
	set(lead, "department", p.dep, "approve", 200) // warn -> approve: stricter
	set(lead, "department", p.dep, "warn", 403)    // looser: no
	set(other, "department", p.dep, "stop", 404)
	set(lead, "department", "general", "stop", 404) // not theirs
	set(lead, "department", p.dep, "bogus", 400)

	// the request for an extra amount
	ctx := context.Background()
	org := p.owner.OrgID
	since := time.Date(2026, 12, 1, 0, 0, 0, 0, time.UTC)
	svc.AskOverage(ctx, org, application.OverageAsk{Scope: domain.ScopeDepartment, ScopeID: p.dep, PeriodStart: since, CapUSD: 100, SpentUSD: 100, NeededUSD: 101, SuggestedUSD: 10})
	items := func(tok string) int {
		n := 0
		for _, x := range e.json("GET", api1+"/needs-you", tok, nil, 200)["items"].([]any) {
			if x.(map[string]any)["kind"] == "overage" {
				n++
			}
		}
		return n
	}
	if items(lead) != 1 || items(owner) != 1 || items(other) != 0 {
		t.Fatalf("the leader and the direction are asked, nobody else: %d %d %d", items(lead), items(owner), items(other))
	}
	list := e.json("GET", api1+"/budget/overages", lead, nil, 200)["requests"].([]any)
	if len(list) != 1 {
		t.Fatalf("list: %v", list)
	}
	id := list[0].(map[string]any)["id"].(string)
	e.json("POST", api1+"/budget/overages/"+id+"/approve", other, map[string]any{"extra_usd": 10}, 404)
	e.json("POST", api1+"/budget/overages/"+id+"/approve", lead, map[string]any{"extra_usd": 0}, 400)
	e.json("POST", api1+"/budget/overages/"+id+"/approve", lead, map[string]any{"extra_usd": 10}, 200)
	if x := svc.Extra(ctx, org, domain.ScopeDepartment, p.dep, since); x != 10 {
		t.Fatalf("extra for that period: %v", x)
	}
	if x := svc.Extra(ctx, org, domain.ScopeDepartment, p.dep, since.AddDate(0, 1, 0)); x != 0 {
		t.Fatalf("not for the next one: %v", x)
	}
	e.json("POST", api1+"/budget/overages/"+id+"/deny", owner, nil, 400)
}

// Finanzas answers the requests for an extra amount; an administrator who only runs the platform does not (the
// request is not even visible to them: 404, like for any outsider).
func TestBudgetOveragesDecidedByFinance(t *testing.T) {
	var svc *budgetcaps.Service
	p := newPrivateWork(t, func(o *opts) {
		prev := o.deps
		o.deps = func(d *api.Deps) {
			prev(d)
			svc = &budgetcaps.Service{Store: budgetcaps.NewMemStore()}
			d.BudgetCaps = svc
		}
	})
	e, owner := p.e, p.owner.AccessToken
	admin := func(email string, fns ...string) string {
		tok := e.member(p.owner, email, auth.RoleAdmin)
		e.json("PUT", api1+"/members/"+e.userID(tok)+"/functions", owner, map[string]any{"functions": fns}, 200)
		return tok
	}
	finance, platform := admin("fin-caps@example.com", "finance"), admin("ti-caps@example.com", "platform")

	ctx := context.Background()
	org := p.owner.OrgID
	since := time.Date(2026, 12, 1, 0, 0, 0, 0, time.UTC)
	svc.AskOverage(ctx, org, application.OverageAsk{Scope: domain.ScopeDepartment, ScopeID: p.dep, PeriodStart: since, CapUSD: 100, SpentUSD: 100, NeededUSD: 101, SuggestedUSD: 10})

	if got := e.json("GET", api1+"/budget/overages", platform, nil, 200)["requests"].([]any); len(got) != 0 {
		t.Fatalf("platform-only sees the requests: %v", got)
	}
	list := e.json("GET", api1+"/budget/overages", finance, nil, 200)["requests"].([]any)
	if len(list) != 1 {
		t.Fatalf("finance sees %d requests, want 1", len(list))
	}
	id := list[0].(map[string]any)["id"].(string)
	e.json("POST", api1+"/budget/overages/"+id+"/approve", platform, map[string]any{"extra_usd": 10}, 404)
	e.json("POST", api1+"/budget/overages/"+id+"/deny", platform, nil, 404)
	if x := svc.Extra(ctx, org, domain.ScopeDepartment, p.dep, since); x != 0 {
		t.Fatalf("platform-only raised the cap: %v", x)
	}
	e.json("POST", api1+"/budget/overages/"+id+"/approve", finance, map[string]any{"extra_usd": 10}, 200)
	if x := svc.Extra(ctx, org, domain.ScopeDepartment, p.dep, since); x != 10 {
		t.Fatalf("finance approved but the extra is %v", x)
	}
}
