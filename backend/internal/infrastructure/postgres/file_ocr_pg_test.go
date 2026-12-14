package postgres

import (
	"context"
	"testing"

	"aiworkforce/backend/internal/application"
)

// Integration test of migration 1410 (TEST_DATABASE_URL, see store_rls_test.go): the structured reading of a scanned
// page round trips with its boxes and tables, a page is replaced by its next reading, versions do not mix, and one
// organization never reads another's pages.
func TestFileOCRPagesPostgres(t *testing.T) {
	env := testStore(t)
	st := &FileOCRStore{S: env.Store}
	ctx := context.Background()
	seedOrg(t, env.Store, "org-a")
	seedOrg(t, env.Store, "org-b")

	page := application.OCRPage{Page: 3,
		Lines:  []application.OCRLine{{Text: "Factura 0042 por 1.250,00", Box: application.OCRBox{X: 0.1, Y: 0.2, W: 0.6, H: 0.03}}},
		Tables: []application.OCRTable{{Box: application.OCRBox{X: 0.1, Y: 0.5, W: 0.8, H: 0.2}, Rows: [][]string{{"Concepto", "Importe"}, {"Servicio", "300"}}}}}
	if err := st.PutPage(ctx, "org-a", "f1", 1, page); err != nil {
		t.Fatal(err)
	}
	got, ok, err := st.Page(ctx, "org-a", "f1", 1, 3)
	if err != nil || !ok || got.Lines[0].Text != page.Lines[0].Text || got.Lines[0].Box.Y != 0.2 || got.Tables[0].Rows[1][1] != "300" {
		t.Fatalf("round trip = %+v %v %v", got, ok, err)
	}
	// a blank page has empty lists, never null
	if err := st.PutPage(ctx, "org-a", "f1", 1, application.OCRPage{Page: 4, Blank: true}); err != nil {
		t.Fatal(err)
	}
	pages, err := st.Pages(ctx, "org-a", "f1", 1)
	if err != nil || len(pages) != 2 || !pages[4].Blank || pages[4].Lines == nil {
		t.Fatalf("pages = %+v %v", pages, err)
	}
	// replaced by the next reading
	page.Lines[0].Text = "Factura 0042 por 1.300,00"
	if err := st.PutPage(ctx, "org-a", "f1", 1, page); err != nil {
		t.Fatal(err)
	}
	if got, _, _ := st.Page(ctx, "org-a", "f1", 1, 3); got.Lines[0].Text != "Factura 0042 por 1.300,00" {
		t.Fatalf("upsert kept %q", got.Lines[0].Text)
	}
	// another version, another organization: nothing
	if _, ok, _ := st.Page(ctx, "org-a", "f1", 2, 3); ok {
		t.Fatal("versions must not mix")
	}
	if p, _ := st.Pages(ctx, "org-b", "f1", 1); len(p) != 0 {
		t.Fatalf("org-b read org-a's pages: %+v", p)
	}
	if _, ok, _ := st.Page(ctx, "org-b", "f1", 1, 3); ok {
		t.Fatal("org-b read org-a's page")
	}
	// the database refuses a page that does not exist
	if err := st.PutPage(ctx, "org-a", "f1", 1, application.OCRPage{Page: 0}); err == nil {
		t.Error("page 0 was stored")
	}
}
