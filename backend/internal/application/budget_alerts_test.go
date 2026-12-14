package application_test

import (
	"context"
	"io"
	"log/slog"
	"sync"
	"testing"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/budgetcaps"
	"aiworkforce/backend/internal/domain"
)

func alertHarness(t *testing.T, mode domain.CapMode, pcts []int) (*application.Budget, *budgetcaps.Service, *harness) {
	t.Helper()
	h := newHarness(t, &fakeRuntime{plan: proposalPlan()}, nil)
	ctx := context.Background()
	if err := h.store.SetBudgetCap(ctx, domain.DemoOrgID, domain.ScopeAgent, "sales", 10); err != nil {
		t.Fatal(err)
	}
	svc := &budgetcaps.Service{Store: budgetcaps.NewMemStore()}
	if mode != "" {
		if err := svc.SetMode(ctx, domain.DemoOrgID, domain.ScopeAgent, "sales", mode, "test"); err != nil {
			t.Fatal(err)
		}
	}
	if pcts != nil {
		if _, err := svc.SetAlerts(ctx, domain.DemoOrgID, domain.ScopeAgent, "sales", pcts, "test"); err != nil {
			t.Fatal(err)
		}
	}
	b := h.orch.Budget()
	b.Caps = svc
	return b, svc, h
}

func spend(t *testing.T, b *application.Budget, usd float64) {
	t.Helper()
	if _, err := b.Record(context.Background(), "r1", domain.UsageEntry{AgentID: "sales", Kind: domain.UsageRunTask, Model: "x", InputTokens: 1}, usd); err != nil {
		t.Fatal(err)
	}
}

func agentWarnings(h *harness) []float64 {
	var out []float64
	for _, e := range h.eventsOf(domain.EvBudgetWarning) {
		if p, ok := e.Payload.(map[string]any); ok && p["scope"] == domain.ScopeAgent {
			out = append(out, p["pct"].(float64))
		}
	}
	return out
}

// A cap with a list tells at each threshold once; a jump over several thresholds is one notice.
func TestConfiguredAlertThresholds(t *testing.T) {
	b, _, h := alertHarness(t, domain.CapModeApprove, []int{50, 80, 100})
	spend(t, b, 4)
	if n := len(agentWarnings(h)); n != 0 {
		t.Fatalf("40%% is below every threshold: %d", n)
	}
	spend(t, b, 1.2) // 52%
	spend(t, b, 0.5) // 57%: still the 50 threshold, already told
	if w := agentWarnings(h); len(w) != 1 {
		t.Fatalf("the 50%% notice goes out once: %v", w)
	}
	spend(t, b, 4.6) // 103%: jumps over 80 and reaches 100: one notice for 100
	if w := agentWarnings(h); len(w) != 2 {
		t.Fatalf("the jump to 100%% is one more notice: %v", w)
	}
	spend(t, b, 1) // more spend above 100 in an approve-mode cap: nothing new
	if w := agentWarnings(h); len(w) != 2 {
		t.Fatalf("no spam above the last threshold: %v", w)
	}
}

// Nobody configured the cap: the notice at 80 % it always had, and nothing at 100 % for an approve-mode cap.
func TestDefaultAlertIsUnchanged(t *testing.T) {
	b, _, h := alertHarness(t, domain.CapModeApprove, nil)
	spend(t, b, 6)
	spend(t, b, 2.5) // 85%
	spend(t, b, 3)   // 115%
	if w := agentWarnings(h); len(w) != 1 {
		t.Fatalf("one notice at 80%%: %v", w)
	}
}

// Two instances (each with its own memory) cross the same threshold at the same moment: one notice for the deployment.
func TestAlertNoSpamAcrossInstances(t *testing.T) {
	b1, svc, h1 := alertHarness(t, domain.CapModeWarn, []int{80, 100})
	h2 := newHarness(t, &fakeRuntime{plan: proposalPlan()}, nil)
	_ = h2.store.SetBudgetCap(context.Background(), domain.DemoOrgID, domain.ScopeAgent, "sales", 10)
	b2 := application.NewBudget(application.DefaultConfig(), h2.store, &application.Recorder{OrgID: domain.DemoOrgID, Store: h2.store, Pub: h2.pub,
		Log: slog.New(slog.NewTextHandler(io.Discard, nil))}, slog.New(slog.NewTextHandler(io.Discard, nil)))
	b2.Caps = svc // the shared ledger and rules: what Postgres is in production
	// both cross 85 % at the same moment (each instance has its own memory and its own copy of the ledger of spend)
	var wg sync.WaitGroup
	for _, b := range []*application.Budget{b1, b2} {
		wg.Add(1)
		go func() {
			defer wg.Done()
			spend(t, b, 8.5)
		}()
	}
	wg.Wait()
	total := len(agentWarnings(h1)) + len(agentWarnings(h2))
	if total != 1 {
		t.Fatalf("the 80%% notice must go out once for the whole deployment, got %d", total)
	}
}

// A new period tells again: the key includes the period.
func TestSameThresholdTellsAgainNextPeriod(t *testing.T) {
	_, svc, _ := alertHarness(t, domain.CapModeApprove, []int{80})
	ctx := context.Background()
	if ok, _ := svc.ClaimAlert(ctx, domain.DemoOrgID, "k#80#1700000000"); !ok {
		t.Fatal("first claim wins")
	}
	if ok, _ := svc.ClaimAlert(ctx, domain.DemoOrgID, "k#80#1700000000"); ok {
		t.Fatal("second claim of the same period loses")
	}
	if ok, _ := svc.ClaimAlert(ctx, domain.DemoOrgID, "k#80#1702592000"); !ok {
		t.Fatal("another period is another notice")
	}
}

func TestAlertPctsValidation(t *testing.T) {
	_, svc, _ := alertHarness(t, "", nil)
	ctx := context.Background()
	for _, bad := range [][]int{{0}, {-5}, {301}, {1, 2, 3, 4, 5, 6, 7, 8, 9}} {
		if _, err := svc.SetAlerts(ctx, domain.DemoOrgID, domain.ScopeAgent, "sales", bad, "t"); err == nil {
			t.Errorf("%v must be rejected", bad)
		}
	}
	got, err := svc.SetAlerts(ctx, domain.DemoOrgID, domain.ScopeAgent, "sales", []int{100, 50, 80, 50}, "t")
	if err != nil || len(got) != 3 || got[0] != 50 || got[2] != 100 {
		t.Fatalf("%v %v", got, err)
	}
}
