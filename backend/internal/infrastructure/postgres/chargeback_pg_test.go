package postgres

import (
	"context"
	"errors"
	"testing"
	"time"

	"aiworkforce/backend/internal/chargeback"
)

// Migration 1140: the cost centres, the rule, the frozen months and their history, per organization (RLS).
func TestChargebackStorePgRLSAndClose(t *testing.T) {
	env := testStore(t)
	ctx := context.Background()
	seedOrg(t, env.Store, "org-a")
	seedOrg(t, env.Store, "org-b")
	st := &chargeback.PG{DB: env.Store}

	if err := st.PutCentre(ctx, "org-a", chargeback.Centre{DepartmentID: "ven", Code: "CC-1", GLAccount: "6100"}, "u"); err != nil {
		t.Fatal(err)
	}
	if err := st.PutCentre(ctx, "org-a", chargeback.Centre{DepartmentID: "ven", Code: "CC-2"}, "u"); err != nil {
		t.Fatal(err)
	}
	if c, _ := st.Centres(ctx, "org-a"); len(c) != 1 || c["ven"].Code != "CC-2" || c["ven"].GLAccount != "" {
		t.Fatalf("%+v", c)
	}
	if c, _ := st.Centres(ctx, "org-b"); len(c) != 0 {
		t.Fatalf("org-b sees the centres of org-a: %+v", c)
	}
	if err := st.PutRule(ctx, "org-a", chargeback.RuleByUsage, "u"); err != nil {
		t.Fatal(err)
	}
	if r, _ := st.Rule(ctx, "org-b"); r != chargeback.RuleNone {
		t.Fatalf("rule of org-b: %v", r)
	}

	at := time.Date(2026, 12, 1, 0, 0, 0, 0, time.UTC)
	rep := chargeback.Report{Period: "2026-11", Currency: "MXN", Status: chargeback.StatusClosed, Total: 12.35, Rate: 20,
		Depts: []chargeback.DeptLine{{ID: "ven", Name: "Ventas", Total: 12.35}}}
	e := chargeback.LogEntry{ID: "l1", Period: "2026-11", Action: "close", Actor: "u", Total: 12.35, Currency: "MXN", At: at}
	if err := st.Close(ctx, "org-a", rep, "u", e); err != nil {
		t.Fatal(err)
	}
	if err := st.Close(ctx, "org-a", rep, "u", chargeback.LogEntry{ID: "l2", Period: "2026-11", Action: "close", Actor: "u", At: at}); !errors.Is(err, chargeback.ErrAlreadyClosed) {
		t.Fatalf("closing twice: %v", err)
	}
	if l, _ := st.Log(ctx, "org-a"); len(l) != 1 {
		t.Fatalf("the failed second close left a log entry: %+v", l)
	}
	got, ok, err := st.Closed(ctx, "org-a", "2026-11")
	if err != nil || !ok || got.Total != 12.35 || got.Rate != 20 || len(got.Depts) != 1 {
		t.Fatalf("%+v %v %v", got, ok, err)
	}
	if _, ok, _ := st.Closed(ctx, "org-b", "2026-11"); ok {
		t.Fatal("org-b sees the closed month of org-a")
	}
	if l, _ := st.Log(ctx, "org-b"); len(l) != 0 {
		t.Fatalf("%+v", l)
	}
	if err := st.Reopen(ctx, "org-a", "2026-11", chargeback.LogEntry{ID: "l3", Period: "2026-11", Action: "reopen", Actor: "u", Reason: "motivo valido", At: at}); err != nil {
		t.Fatal(err)
	}
	if _, ok, _ := st.Closed(ctx, "org-a", "2026-11"); ok {
		t.Fatal("still closed")
	}
	if err := st.Reopen(ctx, "org-a", "2026-11", chargeback.LogEntry{ID: "l4", Period: "2026-11", Action: "reopen", Actor: "u", At: at}); !errors.Is(err, chargeback.ErrNotClosed) {
		t.Fatalf("%v", err)
	}
}
