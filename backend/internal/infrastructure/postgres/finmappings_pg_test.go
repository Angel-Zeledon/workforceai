package postgres

import (
	"context"
	"errors"
	"testing"

	"aiworkforce/backend/internal/bankstmt"
	"aiworkforce/backend/internal/finreport"
	"aiworkforce/backend/internal/recon"
	"aiworkforce/backend/internal/reconreview"
)

// Migration 1470: a column mapping round-trips per department, account and role, is replaced by a newer one, and
// neither another department nor another organization reads it; a reconciliation kept for review keeps its decisions,
// refuses a stale write and is invisible to another organization (needs TEST_DATABASE_URL).
func TestFinMappingsAndReviewStore(t *testing.T) {
	env := testStore(t)
	ctx := context.Background()
	seedOrg(t, env.Store, "org-a")
	seedOrg(t, env.Store, "org-b")
	st := &finreport.PgMappings{DB: env.Store}
	m := bankstmt.Mapping{HeaderRow: 0, Cols: map[string]int{"date": 0, "amount": 1}, Decimal: "."}
	if err := st.Put(ctx, "org-a", "fin", "BBVA-0123", "bank", "ana", m); err != nil {
		t.Fatal(err)
	}
	got, ok := st.Get(ctx, "org-a", "fin", "BBVA-0123", "bank")
	if !ok || got.Cols["amount"] != 1 {
		t.Fatalf("round trip: %+v %v", got, ok)
	}
	m.Cols["amount"] = 3
	if err := st.Put(ctx, "org-a", "fin", "BBVA-0123", "bank", "ana", m); err != nil {
		t.Fatal(err)
	}
	if got, _ := st.Get(ctx, "org-a", "fin", "BBVA-0123", "bank"); got.Cols["amount"] != 3 {
		t.Fatalf("replace: %+v", got)
	}
	if _, ok := st.Get(ctx, "org-a", "ventas", "BBVA-0123", "bank"); ok {
		t.Fatal("another department reads the mapping")
	}
	if _, ok := st.Get(ctx, "org-b", "fin", "BBVA-0123", "bank"); ok {
		t.Fatal("an organization reads another's mapping")
	}
	if l, _ := st.List(ctx, "org-a", "fin"); len(l) != 1 || l[0].Account != "BBVA-0123" || l[0].Role != "bank" {
		t.Fatalf("list: %+v", l)
	}
	if l, _ := st.List(ctx, "org-a", "ventas"); len(l) != 0 {
		t.Fatalf("list of another department: %+v", l)
	}
	if err := st.Delete(ctx, "org-a", "fin", "BBVA-0123", "bank"); err != nil {
		t.Fatal(err)
	}
	if _, ok := st.Get(ctx, "org-a", "fin", "BBVA-0123", "bank"); ok {
		t.Fatal("not deleted")
	}

	svc := &reconreview.Service{Store: &reconreview.PgStore{DB: env.Store}}
	res, err := recon.Run(
		[]recon.Item{{ID: "A1", Source: "b", Date: "2026-11-03", Amount: 150000, Text: "Cobro"}},
		[]recon.Item{{ID: "B1", Source: "l", Date: "2026-11-04", Amount: 150000, Ref: "X", Text: "Cobro cliente"}}, recon.Options{})
	if err != nil || len(res.Suggested) != 1 {
		t.Fatalf("setup: %v %+v", err, res.Suggested)
	}
	rv, err := svc.Create(ctx, "org-a", "fin", "ana", "Noviembre", res)
	if err != nil {
		t.Fatal(err)
	}
	after, out, err := svc.Decide(ctx, "org-a", rv.ID, "ana", []string{res.Suggested[0].ID}, nil)
	if err != nil || out.Confirmed != 1 || after.Version != 2 {
		t.Fatalf("decide: %+v %+v %v", out, after, err)
	}
	back, err := svc.Get(ctx, "org-a", rv.ID)
	if err != nil || len(back.Result.Matched) != 1 || back.Result.Matched[0].ConfirmBy != "ana" || len(back.Decisions) != 1 {
		t.Fatalf("stored: %+v %v", back, err)
	}
	stale := back
	stale.Version = 2 // saves as version 2 again: the stored one is already 2, so the write is stale
	if err := (&reconreview.PgStore{DB: env.Store}).Save(ctx, "org-a", stale); !errors.Is(err, reconreview.ErrConflict) {
		t.Fatalf("stale write: %v", err)
	}
	if _, err := svc.Get(ctx, "org-b", rv.ID); !errors.Is(err, reconreview.ErrNotFound) {
		t.Fatalf("cross-org: %v", err)
	}
	if l, _ := svc.List(ctx, "org-a", "fin", 10); len(l) != 1 || l[0].Pending != 0 {
		t.Fatalf("list: %+v", l)
	}
	if l, _ := svc.List(ctx, "org-a", "ventas", 10); len(l) != 0 {
		t.Fatalf("list of another department: %+v", l)
	}
}
