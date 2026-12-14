package postgres

import (
	"context"
	"testing"
	"time"

	"github.com/jackc/pgx/v5"

	"aiworkforce/backend/internal/cases"
	"aiworkforce/backend/internal/pricelist"
	"aiworkforce/backend/internal/sdoc"
)

// Migration 1510: the documents of sales and customer service, isolated per organization and per department, under
// forced RLS. The modules run on this store in production, so they are exercised on it here.
// Needs TEST_DATABASE_URL (see store_rls_test.go).
func TestSalesDocsStoreAndRLS(t *testing.T) {
	env := testStore(t)
	ctx := context.Background()
	seedOrg(t, env.Store, "sd-a")
	seedOrg(t, env.Store, "sd-b")
	st := &sdoc.PgStore{DB: env.Store}
	now := time.Date(2026, 12, 14, 10, 0, 0, 0, time.UTC)

	pl := &pricelist.Service{Store: st, Now: func() time.Time { return now }}
	if _, err := pl.Import(ctx, "sd-a", "ventas", "ana", "Lista", "l.csv", []byte("sku,precio,vigencia hasta\nA,10,2026-12-31\nB,5,2026-01-31\n")); err != nil {
		t.Fatal(err)
	}
	q, err := pl.Quote(ctx, "sd-a", "ventas", pricelist.Customer{}, "", []pricelist.Line{{SKU: "A"}, {SKU: "B"}})
	if err != nil || q[0].Status != pricelist.OK || q[1].Status != pricelist.Expired {
		t.Fatalf("on Postgres: %v %+v", err, q)
	}
	if other, _ := pl.Quote(ctx, "sd-b", "ventas", pricelist.Customer{}, "", []pricelist.Line{{SKU: "A"}}); other[0].Status != pricelist.NotFound {
		t.Fatal("another organization reads the price list")
	}
	if l, _ := pl.Lists(ctx, "sd-a", "servicio"); len(l) != 0 {
		t.Fatal("another department reads the price list")
	}

	cs := &cases.Service{Store: st, Now: func() time.Time { return now }}
	c, err := cs.Open(ctx, "sd-a", "servicio", "sys", cases.OpenInput{Customer: "Acme", Subject: "x", Priority: "high"})
	if err != nil {
		t.Fatal(err)
	}
	if got, err := cs.Get(ctx, "sd-a", "servicio", c.ID); err != nil || got.Number != "C-2026-000001" || got.Resolution.Due.IsZero() {
		t.Fatalf("%v %+v", err, got)
	}
	if _, err := cs.Get(ctx, "sd-b", "servicio", c.ID); err == nil {
		t.Fatal("sd-b reads sd-a's case")
	}
	if _, err := cs.Get(ctx, "sd-a", "ventas", c.ID); err == nil {
		t.Fatal("another department reads the case")
	}
	var visible int
	if err := env.Store.WithOrgTx(ctx, "sd-b", func(tx pgx.Tx) error {
		return tx.QueryRow(ctx, `SELECT count(*) FROM sales_docs`).Scan(&visible)
	}); err != nil || visible != 0 {
		t.Fatalf("RLS: sd-b sees %d rows (%v)", visible, err)
	}
	var forced bool
	if err := env.Store.WithOrgTx(ctx, "sd-a", func(tx pgx.Tx) error {
		return tx.QueryRow(ctx, `SELECT relforcerowsecurity FROM pg_class WHERE relname='sales_docs'`).Scan(&forced)
	}); err != nil || !forced {
		t.Fatalf("sales_docs must be under forced RLS (%v)", err)
	}
}
