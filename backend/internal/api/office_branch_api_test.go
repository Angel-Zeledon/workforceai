package api_test

import (
	"testing"

	"aiworkforce/backend/internal/api"
	"aiworkforce/backend/internal/branch"
)

// The branch operations through the API: a move needs the confirmation of its preview (and a changed tree rejects the
// confirmation), a leader cannot reorganize what is above or beside, closing and restoring a branch, ceilings and the
// split of a budget answer with stable codes.
func TestBranchOperationsThroughTheAPI(t *testing.T) {
	p := newOfficeApprovals(t, func(o *opts) {
		o.deps = func(d *api.Deps) { // runs after withOffices: the branch service reads the same offices and org chart
			d.Branch = branch.New(branch.Config{Offices: d.Offices, Chart: d.OrgChart, Store: branch.NewMemStore()})
		}
	})
	e, owner := p.e, p.owner.AccessToken
	officeID := map[string]string{}
	for _, x := range e.json("GET", api1+"/offices", owner, nil, 200)["offices"].([]any) {
		o := x.(map[string]any)
		officeID[o["path"].(string)] = o["id"].(string)
	}
	fin, legal := officeID["Finanzas"], officeID["Legal"]
	cxp := e.json("POST", api1+"/offices/"+fin+"/children", owner, map[string]any{"name": "Cuentas por pagar"}, 201)["id"].(string)
	tes := e.json("POST", api1+"/offices/"+fin+"/children", owner, map[string]any{"name": "Tesorería"}, 201)["id"].(string)

	// no confirmation, no move
	body := e.json("POST", api1+"/offices/"+cxp+"/move", owner, map[string]any{"parent_id": legal}, 400)
	if body["code"] != "confirmation_required" {
		t.Fatalf("body = %v", body)
	}
	pv := e.json("POST", api1+"/offices/"+cxp+"/move/preview", owner, map[string]any{"parent_id": legal}, 200)
	token, _ := pv["token"].(string)
	if token == "" || pv["from_path"] != "Finanzas › Cuentas por pagar" || pv["to_path"] != "Legal › Cuentas por pagar" {
		t.Fatalf("preview = %v", pv)
	}
	// the tree changes while the person reads: a ceiling on Legal
	e.json("PUT", api1+"/offices/"+legal+"/autonomy-ceiling", owner, map[string]any{"level": "approve_each"}, 200)
	body = e.json("POST", api1+"/offices/"+cxp+"/move", owner, map[string]any{"parent_id": legal, "confirm_token": token}, 409)
	if body["code"] != "tree_changed" || body["details"].(map[string]any)["token"] == token {
		t.Fatalf("a stale confirmation must come back as tree_changed with the new preview: %v", body)
	}
	token = e.json("POST", api1+"/offices/"+cxp+"/move/preview", owner, map[string]any{"parent_id": legal}, 200)["token"].(string)
	moved := e.json("POST", api1+"/offices/"+cxp+"/move", owner, map[string]any{"parent_id": legal, "confirm_token": token}, 200)
	if moved["parent_id"] != legal || moved["path"] != "Legal › Cuentas por pagar" {
		t.Fatalf("moved = %v", moved)
	}
	// cycles and nonsense
	e.json("POST", api1+"/offices/"+legal+"/move/preview", owner, map[string]any{"parent_id": cxp}, 400)
	e.json("POST", api1+"/offices/ghost/move/preview", owner, map[string]any{"parent_id": legal}, 404)

	// Ana leads Legal: she sees its branch, she cannot reorganize Finanzas, its children or close her own department
	e.json("POST", api1+"/offices/"+tes+"/move/preview", p.ana, map[string]any{"parent_id": legal}, 403)
	e.json("POST", api1+"/offices/"+legal+"/archive/preview", p.ana, nil, 403)
	e.json("PUT", api1+"/offices/"+fin+"/autonomy-ceiling", p.ana, map[string]any{"level": "suggest"}, 403)
	e.json("PUT", api1+"/offices/"+legal+"/autonomy-ceiling", p.ana, map[string]any{"level": "autonomous"}, 403)
	e.json("PUT", api1+"/offices/"+legal+"/autonomy-ceiling", p.ana, map[string]any{"level": "suggest"}, 200)
	// the private office answers 404 to whoever is not in it
	e.json("POST", api1+"/offices/"+officeID["Privada"]+"/archive/preview", p.ana, nil, 404)

	// closing and restoring Tesorería
	ap := e.json("POST", api1+"/offices/"+tes+"/archive/preview", owner, nil, 200)
	e.json("POST", api1+"/offices/"+tes+"/archive", owner, map[string]any{}, 400)
	e.json("POST", api1+"/offices/"+tes+"/archive", owner, map[string]any{"confirm_token": ap["token"]}, 200)
	closed := e.json("GET", api1+"/offices/closed", owner, nil, 200)["closed"].([]any)
	if len(closed) != 1 || closed[0].(map[string]any)["id"] != tes || closed[0].(map[string]any)["can_restore"] != true {
		t.Fatalf("closed = %v", closed)
	}
	e.json("POST", api1+"/offices/"+tes+"/restore", owner, map[string]any{}, 200)
	if got := e.json("GET", api1+"/offices/closed", owner, nil, 200)["closed"].([]any); len(got) != 0 {
		t.Fatalf("closed after the restore = %v", got)
	}

	// the budget split
	body = e.json("PUT", api1+"/offices/"+fin+"/budget-split", owner, map[string]any{"shares": []any{map[string]any{"child_id": tes, "pct": 50}}}, 409)
	if body["code"] != "no_limit_to_split" {
		t.Fatalf("split = %v", body)
	}
	v := e.json("GET", api1+"/offices/"+fin+"/budget-split", owner, nil, 200)
	if len(v["children"].([]any)) != 1 {
		t.Fatalf("split view = %v", v)
	}

	// the direction panel is a tree: every row knows its parent and carries the totals of its branch
	rows := map[string]map[string]any{}
	for _, x := range e.json("GET", api1+"/direction/departments", owner, nil, 200)["departments"].([]any) {
		r := x.(map[string]any)
		rows[r["id"].(string)] = r
	}
	if rows[cxp]["parent_id"] != legal || rows[cxp]["depth"].(float64) != 2 || rows[cxp]["path"] != "Legal › Cuentas por pagar" {
		t.Fatalf("cxp row = %v", rows[cxp])
	}
	br := func(id, key string) float64 { return rows[id]["branch"].(map[string]any)[key].(float64) }
	if br(legal, "departments") != 2 || br(fin, "departments") != 2 || br(cxp, "departments") != 1 || br("general", "departments") != float64(len(rows)) {
		t.Fatalf("branch sizes: legal=%v fin=%v cxp=%v general=%v rows=%d", br(legal, "departments"), br(fin, "departments"), br(cxp, "departments"), br("general", "departments"), len(rows))
	}
	if br(legal, "agents") < br(cxp, "agents") || br("general", "agents") < br(legal, "agents") {
		t.Fatal("a branch holds at least what its children hold")
	}
	if kids := rows[legal]["children"].([]any); len(kids) != 1 || kids[0] != cxp {
		t.Fatalf("legal children = %v", kids)
	}
}
