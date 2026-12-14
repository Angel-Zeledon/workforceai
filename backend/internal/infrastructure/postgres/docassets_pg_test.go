package postgres

import (
	"bytes"
	"context"
	"sync"
	"testing"
	"time"

	"aiworkforce/backend/internal/docassets"
)

// Integration test of migrations 1400 and 1401 (see store_rls_test.go: TEST_DATABASE_URL). Not run without a database.

func TestDocAssetsStoreVersionsTemplatesAndIsolation(t *testing.T) {
	env := testStore(t)
	ctx := context.Background()
	seedOrg(t, env.Store, "org-a")
	seedOrg(t, env.Store, "org-b")
	st := &DocAssetsStore{S: env.Store}
	now := time.Now().UTC().Truncate(time.Millisecond)
	cl := []docassets.Clause{{Type: "Pagos", Standard: "30 dias", Fallbacks: []string{"45 dias"}, RedLines: []string{"90 dias"}}}

	// concurrent saves get consecutive versions, none is lost
	var wg sync.WaitGroup
	for i := 0; i < 4; i++ {
		wg.Add(1)
		go func() {
			defer wg.Done()
			if _, err := st.AddPlaybook(ctx, "org-a", docassets.Playbook{DepartmentID: "legal", Name: "P", Clauses: cl, CreatedBy: "u1", CreatedAt: now}); err != nil {
				t.Error(err)
			}
		}()
	}
	wg.Wait()
	vs, err := st.PlaybookVersions(ctx, "org-a", "legal")
	if err != nil || len(vs) != 4 {
		t.Fatalf("versions: %d %v", len(vs), err)
	}
	last, ok, _ := st.LatestPlaybook(ctx, "org-a", "legal")
	if !ok || last.Version != 4 || last.Clauses[0].RedLines[0] != "90 dias" {
		t.Fatalf("latest: %+v", last)
	}
	// another organization sees nothing
	if _, ok, _ := st.LatestPlaybook(ctx, "org-b", "legal"); ok {
		t.Fatal("playbook leaked across organizations")
	}
	if v, _ := st.PlaybookVersions(ctx, "org-b", "legal"); len(v) != 0 {
		t.Fatal("versions leaked across organizations")
	}

	// templates: replace and delete
	data := []byte("PKtemplate")
	tp := docassets.Template{DepartmentID: "legal", FileName: "a.potx", Layouts: []string{"A", "B"}, UploadedBy: "u1", UploadedAt: now}
	if err := st.PutTemplate(ctx, "org-a", tp, data); err != nil {
		t.Fatal(err)
	}
	tp.FileName = "b.potx"
	if err := st.PutTemplate(ctx, "org-a", tp, []byte("PKnew")); err != nil {
		t.Fatal(err)
	}
	got, b, ok, err := st.GetTemplate(ctx, "org-a", "legal")
	if err != nil || !ok || got.FileName != "b.potx" || !bytes.Equal(b, []byte("PKnew")) || len(got.Layouts) != 2 {
		t.Fatalf("template: %+v %q %v %v", got, b, ok, err)
	}
	if _, _, ok, _ := st.GetTemplate(ctx, "org-b", "legal"); ok {
		t.Fatal("template leaked across organizations")
	}
	if err := st.DeleteTemplate(ctx, "org-a", "legal"); err != nil {
		t.Fatal(err)
	}
	if _, _, ok, _ := st.GetTemplate(ctx, "org-a", "legal"); ok {
		t.Fatal("template not deleted")
	}
}
