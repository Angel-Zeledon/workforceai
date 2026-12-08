package postgres

import (
	"context"
	"os"
	"testing"
	"time"

	"aiworkforce/backend/internal/orgchart"
)

// Migration 1100 (the department tree): the name of a department is unique among its siblings, not in the whole
// company; the tree is stored (parent) and read back; another organization is unaffected; the down refuses to
// restore the global name while two branches share one, and the up can run again.
func TestPGDepartmentTree(t *testing.T) {
	env := testStore(t)
	st := env.Store
	ctx := context.Background()
	seedOrg(t, st, "org-a")
	seedOrg(t, st, "org-b")
	oc := &OrgChartStore{S: st}
	now := time.Now().UTC().Truncate(time.Second)
	put := func(org, id, name, parent string) error {
		return oc.PutDepartment(ctx, org, orgchart.Department{ID: id, Name: name, ParentID: parent, CreatedAt: now, UpdatedAt: now})
	}
	for _, d := range [][3]string{{"fin", "Finanzas", ""}, {"cxp", "Cuentas por pagar", "fin"}, {"prov", "Proveedores nacionales", "cxp"},
		{"tes", "Tesorería", "fin"}, {"ven", "Ventas", ""}} {
		if err := put("org-a", d[0], d[1], d[2]); err != nil {
			t.Fatalf("%s: %v", d[0], err)
		}
	}
	// the same name under another branch is fine (this was refused by the global index)
	if err := put("org-a", "prov2", "proveedores nacionales", "tes"); err != nil {
		t.Fatalf("same name under another branch: %v", err)
	}
	// ...and a department of another organization may repeat any name
	if err := put("org-b", "fin", "Finanzas", ""); err != nil {
		t.Fatal(err)
	}
	// between siblings it is still refused, whatever the case
	if err := put("org-a", "dup", "CUENTAS POR PAGAR", "fin"); err == nil {
		t.Fatal("two siblings with the same name were accepted")
	}
	if err := put("org-a", "dup2", "ventas", ""); err == nil {
		t.Fatal("two departments of the first level with the same name were accepted")
	}
	// the tree reads back
	got, err := oc.ListDepartments(ctx, "org-a")
	if err != nil {
		t.Fatal(err)
	}
	parent := map[string]string{}
	for _, d := range got {
		parent[d.ID] = d.ParentID
	}
	if len(got) != 6 || parent["prov"] != "cxp" || parent["cxp"] != "fin" || parent["fin"] != "" || parent["prov2"] != "tes" {
		t.Fatalf("tree = %v", parent)
	}
	// a move is the update of the parent, and the id (and what hangs from it) stays
	if err := put("org-a", "cxp", "Cuentas por pagar", "ven"); err != nil {
		t.Fatal(err)
	}
	if got, _ := oc.ListDepartments(ctx, "org-a"); len(got) != 6 {
		t.Fatalf("a move changed the number of departments: %d", len(got))
	}
	if err := put("org-a", "cxp", "Cuentas por pagar", "fin"); err != nil {
		t.Fatal(err)
	}

	// the migration: the down refuses while two branches share a name; once renamed it restores the global name; the up is idempotent
	owner := env.owner(t)
	exec := func(sql string) error {
		_, err := owner.Exec(ctx, sql)
		return err
	}
	down, err := os.ReadFile("../../../migrations/down/1100_department_tree_down.sql")
	if err != nil {
		t.Fatal(err)
	}
	if err := exec(string(down)); err == nil {
		t.Fatal("the down went through with two branches sharing a name")
	}
	if err := put("org-a", "prov2", "Proveedores de tesorería", "tes"); err != nil {
		t.Fatal(err)
	}
	if err := exec(string(down)); err != nil {
		t.Fatalf("down: %v", err)
	}
	var idx *string
	_ = owner.QueryRow(ctx, `SELECT to_regclass('departments_sibling_name_uq')::text`).Scan(&idx)
	if idx != nil {
		t.Fatalf("down left the sibling index: %s", *idx)
	}
	if err := put("org-a", "x", "FINANZAS", "ven"); err == nil {
		t.Fatal("after the down the name is unique in the whole company again")
	}
	up, err := migrationsFS.ReadFile("migrations/1100_department_tree.sql")
	if err != nil {
		t.Fatal(err)
	}
	for i := 0; i < 2; i++ {
		if err := exec(string(up)); err != nil {
			t.Fatalf("up #%d: %v", i+1, err)
		}
	}
	if err := put("org-a", "x", "FINANZAS", "ven"); err != nil {
		t.Fatalf("after the up the name is unique among siblings only: %v", err)
	}
}
