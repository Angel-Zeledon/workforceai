package postgres

import (
	"context"
	"errors"
	"testing"
	"time"

	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/requestlib"
)

// Integration test of migration 860 (see store_rls_test.go: TEST_DATABASE_URL). Not run without a database.

func TestRequestLibraryStoreRLSAndUses(t *testing.T) {
	env := testStore(t)
	ctx := context.Background()
	seedOrg(t, env.Store, "org-a")
	seedOrg(t, env.Store, "org-b")
	st := &RequestLibraryStore{S: env.Store}
	now := time.Now().UTC().Truncate(time.Millisecond)
	it := requestlib.Item{ID: "rl_1", Title: "Resumir contrato", Text: "Resume el contrato de {{cliente}}", OfficeID: "legal", AgentID: "legal",
		Status: requestlib.Published, Author: "ana", CreatedAt: now, UpdatedAt: now}
	if err := st.Put(ctx, "org-a", it); err != nil {
		t.Fatal(err)
	}
	for i := 0; i < 2; i++ {
		if _, err := st.AddUse(ctx, "org-a", "rl_1"); err != nil {
			t.Fatal(err)
		}
	}
	it.Title, it.Status = "Resumir contrato (nuevo)", requestlib.Archived // an update never resets the counter
	if err := st.Put(ctx, "org-a", it); err != nil {
		t.Fatalf("upsert: %v", err)
	}
	got, err := st.Get(ctx, "org-a", "rl_1")
	if err != nil || got.Uses != 2 || got.Title != "Resumir contrato (nuevo)" || got.Status != requestlib.Archived || got.OfficeID != "legal" || got.Author != "ana" {
		t.Fatalf("get: %+v %v", got, err)
	}
	if l, err := st.List(ctx, "org-a"); err != nil || len(l) != 1 {
		t.Fatalf("list: %+v %v", l, err)
	}
	// another organization sees nothing and cannot count a use
	if _, err := st.Get(ctx, "org-b", "rl_1"); !errors.Is(err, domain.ErrNotFound) {
		t.Fatalf("another organization must not see the request: %v", err)
	}
	if l, _ := st.List(ctx, "org-b"); len(l) != 0 {
		t.Fatalf("another organization lists requests: %+v", l)
	}
	if _, err := st.AddUse(ctx, "org-b", "rl_1"); !errors.Is(err, domain.ErrNotFound) {
		t.Fatalf("a use in another organization: %v", err)
	}
	// the database enforces the limits too
	bad := it
	bad.ID, bad.Status = "rl_2", "weird"
	if err := st.Put(ctx, "org-a", bad); err == nil {
		t.Fatal("an unknown status must be refused")
	}
}
