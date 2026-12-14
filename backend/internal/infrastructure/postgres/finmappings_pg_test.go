package postgres

import (
	"context"
	"testing"

	"aiworkforce/backend/internal/bankstmt"
	"aiworkforce/backend/internal/finreport"
)

// Migration 1470: a column mapping round-trips per account and role, is replaced by a newer one, and an organization
// never reads another's (needs TEST_DATABASE_URL).
func TestFinMappingsStore(t *testing.T) {
	env := testStore(t)
	ctx := context.Background()
	seedOrg(t, env.Store, "org-a")
	seedOrg(t, env.Store, "org-b")
	st := &finreport.PgMappings{DB: env.Store}
	m := bankstmt.Mapping{HeaderRow: 0, Cols: map[string]int{"date": 0, "amount": 1}, Decimal: "."}
	if err := st.Put(ctx, "org-a", "BBVA-0123", "bank", m); err != nil {
		t.Fatal(err)
	}
	got, ok := st.Get(ctx, "org-a", "BBVA-0123", "bank")
	if !ok || got.Cols["amount"] != 1 {
		t.Fatalf("round trip: %+v %v", got, ok)
	}
	m.Cols["amount"] = 3
	if err := st.Put(ctx, "org-a", "BBVA-0123", "bank", m); err != nil {
		t.Fatal(err)
	}
	if got, _ := st.Get(ctx, "org-a", "BBVA-0123", "bank"); got.Cols["amount"] != 3 {
		t.Fatalf("replace: %+v", got)
	}
	if _, ok := st.Get(ctx, "org-b", "BBVA-0123", "bank"); ok {
		t.Fatal("an organization reads another's mapping")
	}
	if _, ok := st.Get(ctx, "org-a", "BBVA-0123", "ledger"); ok {
		t.Fatal("role is part of the key")
	}
}
