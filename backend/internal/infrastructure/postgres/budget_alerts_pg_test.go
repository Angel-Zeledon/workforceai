package postgres

import (
	"context"
	"sync"
	"sync/atomic"
	"testing"

	"aiworkforce/backend/internal/budgetcaps"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/personquota"
)

// Migration 1370: the alert thresholds of a cap round-trip without touching its mode, the thresholds of the quota per
// person too, and of many instances racing for the same notice exactly one wins (needs TEST_DATABASE_URL).
func TestBudgetAlertsStore(t *testing.T) {
	env := testStore(t)
	ctx := context.Background()
	seedOrg(t, env.Store, "org-a")
	seedOrg(t, env.Store, "org-b")
	st := &budgetcaps.PgStore{DB: env.Store}
	svc := &budgetcaps.Service{Store: st}

	if err := svc.SetMode(ctx, "org-a", domain.ScopeAgent, "sales", domain.CapModeStop, "t"); err != nil {
		t.Fatal(err)
	}
	if _, err := svc.SetAlerts(ctx, "org-a", domain.ScopeAgent, "sales", []int{80, 50, 100}, "t"); err != nil {
		t.Fatal(err)
	}
	sn, err := st.Load(ctx, "org-a")
	if err != nil {
		t.Fatal(err)
	}
	if got := sn.Alerts["agent/sales"]; len(got) != 3 || got[0] != 50 || got[2] != 100 {
		t.Fatalf("alerts: %v", got)
	}
	if sn.Modes["agent/sales"] != domain.CapModeStop {
		t.Fatalf("setting alerts must not change the mode: %v", sn.Modes)
	}
	if err := svc.SetMode(ctx, "org-a", domain.ScopeAgent, "sales", domain.CapModeWarn, "t"); err != nil { // and the mode does not erase them
		t.Fatal(err)
	}
	if sn, _ = st.Load(ctx, "org-a"); len(sn.Alerts["agent/sales"]) != 3 {
		t.Fatalf("a mode change must keep the alerts: %v", sn.Alerts)
	}
	if _, err := svc.SetAlerts(ctx, "org-a", domain.ScopeAgent, "sales", nil, "t"); err != nil { // back to the default
		t.Fatal(err)
	}
	if sn, _ = st.Load(ctx, "org-a"); len(sn.Alerts) != 0 {
		t.Fatalf("empty list = default: %v", sn.Alerts)
	}
	if other, _ := st.Load(ctx, "org-b"); len(other.Alerts) != 0 || len(other.Modes) != 0 {
		t.Fatalf("another organization sees nothing: %+v", other)
	}

	// quota per person
	pq := &personquota.Service{Store: &personquota.PgStore{DB: env.Store}}
	if err := pq.SetConfig(ctx, "org-a", personquota.Config{DefaultUSD: 10, AlertPcts: []int{90, 60}}); err != nil {
		t.Fatal(err)
	}
	if c, err := pq.Store.Config(ctx, "org-a"); err != nil || len(c.AlertPcts) != 2 || c.AlertPcts[0] != 60 {
		t.Fatalf("quota alerts: %+v %v", c, err)
	}

	// the race: 25 callers (instances) claim the same notice, one wins; another key and another org are other notices
	var wins atomic.Int32
	var wg sync.WaitGroup
	for i := 0; i < 25; i++ {
		wg.Add(1)
		go func() {
			defer wg.Done()
			if ok, err := st.ClaimAlert(ctx, "org-a", "org-a|agent|sales#10.000000#80#1700000000"); err != nil {
				t.Error(err)
			} else if ok {
				wins.Add(1)
			}
		}()
	}
	wg.Wait()
	if wins.Load() != 1 {
		t.Fatalf("exactly one instance sends the notice, %d did", wins.Load())
	}
	if ok, _ := st.ClaimAlert(ctx, "org-a", "org-a|agent|sales#10.000000#100#1700000000"); !ok {
		t.Fatal("another threshold is another notice")
	}
	if ok, _ := st.ClaimAlert(ctx, "org-b", "org-a|agent|sales#10.000000#80#1700000000"); !ok {
		t.Fatal("another organization is another ledger")
	}
}
