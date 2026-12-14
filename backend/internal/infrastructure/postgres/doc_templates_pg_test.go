package postgres

import (
	"context"
	"strings"
	"testing"
	"time"

	"aiworkforce/backend/internal/doctemplate"
	"aiworkforce/backend/internal/glossary"
)

// Integration test of migrations 1520 and 1521 (TEST_DATABASE_URL, see store_rls_test.go): a template and its versions
// round trip with their analysis and mapping, a mapping-only version still gives the file, the versions are append-only,
// organizations do not mix, and the glossary stores terms and countries by layer.
func TestDocTemplatesAndGlossaryPostgres(t *testing.T) {
	env := testStore(t)
	ctx := context.Background()
	seedOrg(t, env.Store, "org-a")
	seedOrg(t, env.Store, "org-b")
	st := env.Store.DocTemplates()
	now := time.Now().UTC().Truncate(time.Microsecond)

	an := doctemplate.Analysis{Format: "xlsx", Sheets: []doctemplate.SheetInfo{{Name: "Hoja1", HeaderRow: 3, Rows: 6}}}
	tp := doctemplate.Template{ID: "tpl_1", Scope: "office", Ref: "d-fin", Name: "Conciliación", Description: "d", Format: "xlsx", Uses: []string{"conciliación"},
		Status: "draft", CreatedBy: "u1", CreatedAt: now, UpdatedAt: now}
	v1 := doctemplate.Version{TemplateID: "tpl_1", FileName: "c.xlsx", Size: 3, Hash: "h1", Analysis: an, Mapping: doctemplate.Mapping{Cells: []doctemplate.CellMap{{Sheet: "Hoja1", Cell: "B1", Field: "cliente", Type: "text"}}},
		CreatedBy: "u1", CreatedAt: now}
	if err := st.Create(ctx, "org-a", tp, v1, []byte("xyz")); err != nil {
		t.Fatal(err)
	}
	got, ok, err := st.Get(ctx, "org-a", "tpl_1")
	if err != nil || !ok || got.Version != 1 || got.Analysis.Sheets[0].HeaderRow != 3 || got.Mapping.Cells[0].Field != "cliente" || got.Confirmed || got.Uses[0] != "conciliación" {
		t.Fatalf("get: %+v %v %v", got, ok, err)
	}
	// a version that only confirms the mapping carries no bytes
	v2 := v1
	v2.Confirmed, v2.Note, v2.ContentFrom = true, "confirmado", 1
	nv, err := st.AddVersion(ctx, "org-a", "tpl_1", v2, nil)
	if err != nil || nv.Version != 2 {
		t.Fatalf("add version: %+v %v", nv, err)
	}
	if b, ok, err := st.Content(ctx, "org-a", "tpl_1", 2); err != nil || !ok || string(b) != "xyz" {
		t.Fatalf("content of a mapping-only version: %q %v %v", b, ok, err)
	}
	v3 := v1
	v3.Hash = "h3"
	if _, err := st.AddVersion(ctx, "org-a", "tpl_1", v3, []byte("new")); err != nil {
		t.Fatal(err)
	}
	if b, _, _ := st.Content(ctx, "org-a", "tpl_1", 3); string(b) != "new" {
		t.Fatalf("v3 content %q", b)
	}
	if b, _, _ := st.Content(ctx, "org-a", "tpl_1", 1); string(b) != "xyz" {
		t.Fatalf("v1 content %q", b)
	}
	vs, _ := st.Versions(ctx, "org-a", "tpl_1")
	if len(vs) != 3 || vs[0].Version != 3 || !vs[1].Confirmed {
		t.Fatalf("versions: %+v", vs)
	}
	if err := st.SetMeta(ctx, "org-a", "tpl_1", "Nuevo", "x", []string{"a", "b"}, "active", now); err != nil {
		t.Fatal(err)
	}
	list, _ := st.List(ctx, "org-a", "office", "d-fin")
	if len(list) != 1 || list[0].Name != "Nuevo" || list[0].Status != "active" || list[0].Version != 3 || len(list[0].Uses) != 2 {
		t.Fatalf("list: %+v", list)
	}
	if l, _ := st.List(ctx, "org-a", "office", "d-ventas"); len(l) != 0 {
		t.Fatalf("another owner's list: %+v", l)
	}
	// organizations do not mix
	if _, ok, _ := st.Get(ctx, "org-b", "tpl_1"); ok {
		t.Fatal("org-b read org-a's template")
	}
	if u, _ := st.ListUsable(ctx, "org-b"); len(u) != 0 {
		t.Fatal("org-b lists org-a's templates")
	}
	// the versions are append-only: the application role cannot rewrite them
	err = env.Store.exec(ctx, "org-a", `UPDATE doc_template_versions SET note='x' WHERE org_id='org-a'`)
	if err == nil || (!strings.Contains(err.Error(), "permission denied") && !strings.Contains(err.Error(), "append-only")) {
		t.Fatalf("update of a version: %v", err)
	}
	if err := env.Store.exec(ctx, "org-a", `DELETE FROM doc_template_versions WHERE org_id='org-a'`); err == nil {
		t.Fatal("delete of a version")
	}
	// the database refuses a bad scope
	if err := env.Store.exec(ctx, "org-a", `INSERT INTO doc_templates (org_id, id, scope, owner_ref, name, format) VALUES ('org-a','x','team','r','n','xlsx')`); err == nil {
		t.Fatal("bad scope accepted")
	}

	// glossary
	gl := env.Store.Glossary()
	term := glossary.Term{ID: "gl_1", Scope: "office", Ref: "d-fin", Country: "MX", Term: "póliza", Definition: "Registro contable.", Aliases: []string{"asiento"},
		Forbidden: []string{"asiento contable"}, Source: "starter", Pack: "finanzas-mx", UpdatedBy: "u1", UpdatedAt: now}
	if err := gl.Put(ctx, "org-a", term); err != nil {
		t.Fatal(err)
	}
	term.Definition = "Cambiada."
	term.Source = "manual"
	if err := gl.Put(ctx, "org-a", term); err != nil {
		t.Fatal(err)
	}
	terms, _ := gl.List(ctx, "org-a", "office", "d-fin")
	if len(terms) != 1 || terms[0].Definition != "Cambiada." || terms[0].Forbidden[0] != "asiento contable" || terms[0].Source != "manual" {
		t.Fatalf("terms: %+v", terms)
	}
	// org-b cannot overwrite or read it; another layer's id cannot be hijacked
	other := term
	other.Definition = "robada"
	_ = gl.Put(ctx, "org-b", other)
	if b, ok, _ := gl.Get(ctx, "org-b", "gl_1"); ok && b.Definition != "robada" { // org-b only ever sees its own row
		t.Fatal("org-b read org-a's term")
	}
	if got, _, _ := gl.Get(ctx, "org-a", "gl_1"); got.Definition != "Cambiada." {
		t.Fatalf("org-a's term changed by org-b: %+v", got)
	}
	hijack := term
	hijack.Ref = "d-ventas"
	hijack.Definition = "otra capa"
	_ = gl.Put(ctx, "org-a", hijack)
	if got, _, _ := gl.Get(ctx, "org-a", "gl_1"); got.Definition != "Cambiada." || got.Ref != "d-fin" {
		t.Fatalf("a term moved to another layer by id: %+v", got)
	}
	if err := gl.SetCountries(ctx, "org-a", "office", "d-fin", []string{"MX", "ES"}); err != nil {
		t.Fatal(err)
	}
	if cs, _ := gl.Countries(ctx, "org-a", "office", "d-fin"); len(cs) != 2 || cs[0] != "MX" {
		t.Fatalf("countries: %v", cs)
	}
	if cs, _ := gl.Countries(ctx, "org-a", "office", "d-ventas"); len(cs) != 0 {
		t.Fatalf("countries of another layer: %v", cs)
	}
	if err := gl.Delete(ctx, "org-a", "gl_1"); err != nil {
		t.Fatal(err)
	}
	if terms, _ := gl.List(ctx, "org-a", "office", "d-fin"); len(terms) != 0 {
		t.Fatalf("after delete: %+v", terms)
	}
	if err := env.Store.exec(ctx, "org-a", `INSERT INTO glossary_terms (org_id, id, scope, ref, term, definition) VALUES ('org-a','z','office','','t','d')`); err == nil {
		t.Fatal("an office term without an office accepted")
	}
}
