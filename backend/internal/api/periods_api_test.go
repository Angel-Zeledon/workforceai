package api_test

import (
	"context"
	"testing"

	"aiworkforce/backend/internal/api"
	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/events"
)

// POST /periods/{period}/reopen: only the function of finance reopens a closed period, with a written reason; every
// refusal and the reopening itself are audited, and an open (or unknown) period cannot be «reopened».
func TestReopenPeriodPermissionsAuditAndClosedBehavior(t *testing.T) {
	var sod *application.SoD
	e := newEnv(t, opts{auth: true, deps: func(d *api.Deps) {
		rec := &application.Recorder{OrgID: d.Cfg.OrgID, Store: d.Store, Pub: events.LocalBus{Hub: d.Hub}, Log: d.Log}
		sod = &application.SoD{Rec: rec, OrgID: d.Cfg.OrgID}
		d.SoD = sod
	}})
	owner := e.register("owner-per@example.com", "OwnerPer")
	fin := e.member(owner, "fin-per@example.com", auth.RoleAdmin)
	e.json("PUT", api1+"/members/"+e.userID(fin)+"/functions", owner.AccessToken, map[string]any{"functions": []string{"finance"}}, 200)
	ti := e.member(owner, "ti-per@example.com", auth.RoleAdmin)
	e.json("PUT", api1+"/members/"+e.userID(ti)+"/functions", owner.AccessToken, map[string]any{"functions": []string{"platform"}}, 200)
	employee := e.member(owner, "emp-per@example.com", auth.RoleMember)

	ctx := application.WithOrg(context.Background(), owner.OrgID)
	sod.Close(ctx, "2026-11", []string{"controller"})
	if !sod.IsClosed(ctx, "2026-11") {
		t.Fatal("the signature closed the period")
	}
	audits := func(action string) int {
		n := 0
		for _, a := range e.store.Audit() {
			if a.Action == action && a.EntityID == "2026-11" {
				n++
			}
		}
		return n
	}
	url := api1 + "/periods/2026-11/reopen"
	reason := map[string]any{"reason": "el auxiliar olvidó la provisión de noviembre"}

	// nobody without the function of finance, however high their role: refused, audited, still closed
	if c := e.status("POST", url, "", reason); c != 401 {
		t.Fatalf("anonymous: %d", c)
	}
	for _, tok := range []string{employee, ti} {
		e.json("POST", url, tok, reason, 403)
	}
	if audits("period.reopen_refused") != 2 {
		t.Fatalf("every refusal is audited: %d", audits("period.reopen_refused"))
	}
	if !sod.IsClosed(ctx, "2026-11") || audits("period.reopened") != 0 {
		t.Fatal("a refused reopening changes nothing")
	}

	// the reason is mandatory
	e.json("POST", url, fin, map[string]any{"reason": "  ya  "}, 400)
	e.json("POST", url, fin, map[string]any{}, 400)
	if !sod.IsClosed(ctx, "2026-11") {
		t.Fatal("without a written reason the period stays closed")
	}

	// a period that was never closed (or does not exist) cannot be reopened
	e.json("POST", api1+"/periods/2026-10/reopen", fin, reason, 404)
	e.json("POST", api1+"/periods/no-es-periodo/reopen", fin, reason, 404)

	// finance reopens it: the answer lists the period as open with who and why; the audit says it
	got := e.json("POST", url, fin, reason, 200)
	ps, _ := got["periods"].([]any)
	if len(ps) != 1 {
		t.Fatalf("periods: %v", got)
	}
	p := ps[0].(map[string]any)
	if p["period"] != "2026-11" || p["closed"] != false || p["reason"] != reason["reason"] || p["reopened_by"] == "" || p["reopened_by"] == nil {
		t.Fatalf("reopened period: %v", p)
	}
	if sod.IsClosed(ctx, "2026-11") || audits("period.reopened") != 1 {
		t.Fatal("the period is open again and the reopening audited")
	}
	// it is no longer closed: reopening it again is refused, and closing it again locks it
	e.json("POST", url, fin, reason, 404)
	sod.Close(ctx, "2026-11", []string{"controller"})
	if !sod.IsClosed(ctx, "2026-11") {
		t.Fatal("a new signature closes it again")
	}
	// the owner of another organization sees nothing of this one
	other := e.register("owner-per2@example.com", "OtherPer")
	e.json("POST", url, other.AccessToken, reason, 404) // their own organization has no such closed period
	if !sod.IsClosed(ctx, "2026-11") {
		t.Fatal("another organization cannot reopen it")
	}
}
