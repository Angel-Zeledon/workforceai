package api_test

import (
	"context"
	"strings"
	"testing"

	"aiworkforce/backend/internal/api"
	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/budgetcaps"
	"aiworkforce/backend/internal/outcomes"
)

// The department tree through the API: the leader of a department creates the sub-departments under it (never
// under another one, never a first-level one), names are unique among siblings only, a branch is reorganized only by
// who holds both places, the leader of a department leads its whole branch (and the leader of the child leads nothing
// above or beside it), and a private child stays sealed for the content even to the leader above it.
func TestDepartmentTreeThroughTheAPI(t *testing.T) {
	p := newOfficeApprovals(t, func(o *opts) {
		prev := o.deps
		o.deps = func(d *api.Deps) {
			if prev != nil {
				prev(d)
			}
			d.BudgetCaps = &budgetcaps.Service{Store: budgetcaps.NewMemStore()}
		}
	})
	e, owner := p.e, p.owner.AccessToken
	if err := e.store.PutUsageDetail(context.Background(), p.org, outcomes.UsageDetail{Enabled: true, LegalBasis: "Acuerdo con la representación de los trabajadores"}); err != nil { // small groups only show figures with the named detail on
		t.Fatal(err)
	}
	const cxpPath, provPath = "Finanzas › Cuentas por pagar", "Finanzas › Cuentas por pagar › Proveedores nacionales"
	officeID := map[string]string{}
	byID := func(rows []outGroup, id string) outGroup {
		for _, r := range rows {
			if r.ID == id {
				return r
			}
		}
		return outGroup{}
	}
	offs := func(tok string) map[string]map[string]any {
		out := map[string]map[string]any{}
		for _, x := range e.json("GET", api1+"/offices", tok, nil, 200)["offices"].([]any) {
			o := x.(map[string]any)
			out[o["path"].(string)] = o
			officeID[o["path"].(string)] = o["id"].(string)
		}
		return out
	}
	offs(owner)
	fin, legal, priv := officeID["Finanzas"], officeID["Legal"], officeID["Privada"]
	dora := e.member(p.owner, "dora-tree@example.com", auth.RoleMember)
	// Ana leads Finanzas (and Legal, where she is the head)
	e.json("PUT", api1+"/offices/"+fin+"/members/"+e.userID(p.ana), owner, map[string]any{"role": "lead"}, 200)

	child := func(tok, parent, name string, want int) map[string]any {
		t.Helper()
		return e.json("POST", api1+"/offices/"+parent+"/children", tok, map[string]any{"name": name}, want)
	}
	// Ana creates under her department; not under General, not under a private one that is not hers
	cxp := child(p.ana, fin, "Cuentas por pagar", 201)
	if cxp["parent_id"] != fin || cxp["path"] != "Finanzas › Cuentas por pagar" || cxp["depth"].(float64) != 2 {
		t.Fatalf("child = %v", cxp)
	}
	cxpID := cxp["id"].(string)
	child(p.ana, "general", "Nueva", 403)
	child(p.ana, priv, "Intrusa", 404)
	child(dora, fin, "Otra", 403)
	// the same name under another branch is fine, between siblings it is not
	child(p.ana, legal, "Cuentas por pagar", 201)
	child(p.ana, fin, "cuentas por pagar", 400)

	// Dora leads Cuentas por pagar and creates Proveedores nacionales under it, but nothing above or beside
	e.json("PUT", api1+"/offices/"+cxpID+"/members/"+e.userID(dora), owner, map[string]any{"role": "lead"}, 200)
	prov := child(dora, cxpID, "Proveedores nacionales", 201)
	provID := prov["id"].(string)
	if prov["path"] != "Finanzas › Cuentas por pagar › Proveedores nacionales" || prov["depth"].(float64) != 3 {
		t.Fatalf("grandchild = %v", prov)
	}
	child(dora, fin, "Hermana", 403)
	mine := offs(dora)
	for name, want := range map[string]bool{cxpPath: true, provPath: true, "Finanzas": false} {
		if got, _ := mine[name]["can_manage"].(bool); got != want {
			t.Fatalf("Dora can_manage %s = %v, want %v", name, got, want)
		}
	}
	if mine["Finanzas"]["is_lead"] != false || mine[provPath]["is_lead"] != true {
		t.Fatalf("Dora's leadership: fin=%v prov=%v", mine["Finanzas"]["is_lead"], mine[provPath]["is_lead"])
	}
	// Ana leads the whole branch
	hers := offs(p.ana)
	for _, name := range []string{"Finanzas", cxpPath, provPath} {
		if hers[name]["can_manage"] != true || hers[name]["is_lead"] != true {
			t.Fatalf("Ana does not lead %s: %v", name, hers[name])
		}
	}
	if hers["Finanzas"]["child_count"].(float64) != 1 {
		t.Fatalf("Finanzas child_count = %v", hers["Finanzas"]["child_count"])
	}

	// the direction numbers: the leader above sees the branch, the leader below only their part
	rows := p.outcomes(p.ana, "", 200)
	if byID(rows, cxpID).ID == "" || byID(rows, provID).ID == "" {
		t.Fatalf("Ana must see her whole branch: %+v", rows)
	}
	rows = p.outcomes(dora, "", 200)
	if byID(rows, provID).ID == "" || byID(rows, fin).ID != "" {
		t.Fatalf("Dora sees her branch only: %+v", rows)
	}
	// the caps she may touch
	managed := func(tok string) string {
		var s []string
		for _, id := range e.json("GET", api1+"/budget/caps", tok, nil, 200)["managed_offices"].([]any) {
			s = append(s, id.(string))
		}
		return strings.Join(s, ",")
	}
	if got := managed(p.ana); !strings.Contains(got, fin) || !strings.Contains(got, cxpID) || !strings.Contains(got, provID) {
		t.Fatalf("Ana's caps = %s", got)
	}
	if got := managed(dora); strings.Contains(got, fin) || !strings.Contains(got, provID) {
		t.Fatalf("Dora's caps = %s", got)
	}

	// closing Cuentas por pagar seals it and what hangs from it: the numbers stay, the content does not
	e.json("PUT", api1+"/offices/"+cxpID, p.ana, map[string]any{"visibility": "private"}, 200)
	e.json("PUT", api1+"/offices/"+provID, dora, map[string]any{"visibility": "open"}, 400)
	rows = p.outcomes(p.ana, "", 200)
	if g := byID(rows, cxpID); g.ID == "" || !g.CountsOnly {
		t.Fatalf("the private child must come as numbers only for the leader above: %+v", g)
	}
	if g := byID(rows, provID); g.ID == "" || !g.CountsOnly {
		t.Fatalf("what hangs from a private office is private too: %+v", g)
	}
	// Dora is a member of Cuentas por pagar, so she sees it in full; Proveedores nacionales below it is a department of
	// its own, sealed for whoever is not in it, and she is not
	if g := byID(p.outcomes(dora, "", 200), cxpID); g.ID == "" || g.CountsOnly {
		t.Fatalf("Dora is in Cuentas por pagar and sees it in full: %+v", g)
	}

	// reorganizing: the leader of the moved department alone cannot, who holds both places can; no loops
	e.json("POST", api1+"/offices/"+cxpID+"/move", dora, map[string]any{"parent_id": legal}, 403)
	e.json("POST", api1+"/offices/"+fin+"/move", p.ana, map[string]any{"parent_id": provID}, 400)
	// an open department does not go under a private one
	e.json("POST", api1+"/offices/"+legal+"/move", owner, map[string]any{"parent_id": cxpID}, 409)
	e.json("POST", api1+"/offices/"+legal+"/move", p.ana, map[string]any{"parent_id": fin}, 403) // a first-level department is the direction's
	// the owner moves the branch: it goes with its children
	e.json("PUT", api1+"/offices/"+cxpID, owner, map[string]any{"visibility": "open"}, 200)
	// Legal already has a department called like it: refused until it is renamed
	e.json("POST", api1+"/offices/"+cxpID+"/move", owner, map[string]any{"parent_id": legal}, 400)
	moved := e.json("POST", api1+"/offices/"+provID+"/move", p.ana, map[string]any{"parent_id": fin}, 200)
	if moved["parent_id"] != fin || moved["path"] != "Finanzas › Proveedores nacionales" || moved["depth"].(float64) != 2 {
		t.Fatalf("moved = %v", moved)
	}
}
