package application_test

import (
	"context"
	"testing"
	"time"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/budgetcaps"
	"aiworkforce/backend/internal/domain"
)

// capHarness is a budget with an agent cap of 0.10 USD and the policy of the caps on a memory store.
func capHarness(t *testing.T, mode domain.CapMode) (*application.Budget, *budgetcaps.Service, *harness) {
	t.Helper()
	h := newHarness(t, &fakeRuntime{plan: proposalPlan()}, nil)
	ctx := context.Background()
	if err := h.store.SetBudgetCap(ctx, domain.DemoOrgID, domain.ScopeAgent, "sales", 0.10); err != nil {
		t.Fatal(err)
	}
	svc := &budgetcaps.Service{Store: budgetcaps.NewMemStore()}
	if mode != "" {
		if err := svc.SetMode(ctx, domain.DemoOrgID, domain.ScopeAgent, "sales", mode, "test"); err != nil {
			t.Fatal(err)
		}
	}
	b := h.orch.Budget()
	b.Caps = svc
	return b, svc, h
}

func TestCapModeStopBlocksLikeBefore(t *testing.T) {
	b, svc, _ := capHarness(t, domain.CapModeStop)
	ctx := context.Background()
	_, ex, err := b.Reserve(ctx, "r1", "sales", 0.20)
	if err != nil || ex == nil || ex.Mode != domain.CapModeStop || !ex.Resumable() {
		t.Fatalf("stop must block: %+v %v", ex, err)
	}
	if l, _ := svc.Store.ListOverages(ctx, domain.DemoOrgID, ""); len(l) != 0 {
		t.Fatalf("stop asks nobody: %+v", l)
	}
}

func TestCapModeWarnKeepsWorking(t *testing.T) {
	b, svc, _ := capHarness(t, domain.CapModeWarn)
	ctx := context.Background()
	res, ex, err := b.Reserve(ctx, "r1", "sales", 0.20)
	if err != nil || ex != nil {
		t.Fatalf("warn must not block: %+v %v", ex, err)
	}
	res.Release()
	if l, _ := svc.Store.ListOverages(ctx, domain.DemoOrgID, ""); len(l) != 0 {
		t.Fatalf("warn asks nobody: %+v", l)
	}
	st, _ := b.Status(ctx)
	for _, a := range st.Agents {
		if a.AgentID == "sales" && a.Mode != domain.CapModeWarn {
			t.Fatalf("status shows the mode: %+v", a)
		}
	}
}

func TestCapModeApproveAsksAndExtraRaisesTheCapOnlyForThePeriod(t *testing.T) {
	b, svc, _ := capHarness(t, "") // no row: the default is approve
	ctx := context.Background()
	org := domain.DemoOrgID
	_, ex, _ := b.Reserve(ctx, "", "sales", 0.20)
	if ex == nil || ex.Mode != domain.CapModeApprove || ex.ExtraUSD < 1 {
		t.Fatalf("approve blocks new work and states an extra: %+v", ex)
	}
	if _, ex2, _ := b.Reserve(ctx, "", "sales", 0.20); ex2 == nil {
		t.Fatal("still blocked while waiting")
	}
	pend, _ := svc.Store.ListOverages(ctx, org, budgetcaps.Pending)
	if len(pend) != 1 || pend[0].Scope != domain.ScopeAgent || pend[0].SuggestedUSD != ex.ExtraUSD {
		t.Fatalf("one pending request, not one per call: %+v", pend)
	}
	if _, err := svc.Resolve(ctx, org, pend[0].ID, true, 0, "ana"); err == nil {
		t.Fatal("an approval needs an amount")
	}
	if _, err := svc.Resolve(ctx, org, pend[0].ID, true, 5, "ana"); err != nil {
		t.Fatal(err)
	}
	res, ex, _ := b.Reserve(ctx, "", "sales", 0.20)
	if ex != nil {
		t.Fatalf("approved extra raises the cap: %+v", ex)
	}
	res.Release()
	st, _ := b.Status(ctx)
	for _, a := range st.Agents {
		if a.AgentID == "sales" && (a.ExtraUSD != 5 || !near(a.CapUSD, 5.10)) {
			t.Fatalf("status: %+v", a)
		}
	}
	// next period: the base cap again
	next := st.Period.End
	if x := svc.Extra(ctx, org, domain.ScopeAgent, "sales", next); x != 0 {
		t.Fatalf("the extra belongs to its period only: %v", x)
	}
	if _, err := svc.Resolve(ctx, org, pend[0].ID, false, 0, "ana"); err == nil {
		t.Fatal("an answered request cannot be answered again")
	}
}

func TestCapModeDeniedStandsForThePeriodAndRunningWorkIsNotCut(t *testing.T) {
	b, svc, h := capHarness(t, domain.CapModeApprove)
	ctx := context.Background()
	org := domain.DemoOrgID
	_, ex, _ := b.Reserve(ctx, "", "sales", 0.20)
	pend, _ := svc.Store.ListOverages(ctx, org, budgetcaps.Pending)
	if ex == nil || len(pend) != 1 {
		t.Fatal("expected a request")
	}
	if _, err := svc.Resolve(ctx, org, pend[0].ID, false, 0, "ana"); err != nil {
		t.Fatal(err)
	}
	_, _, _ = b.Reserve(ctx, "", "sales", 0.20)
	if all, _ := svc.Store.ListOverages(ctx, org, ""); len(all) != 1 {
		t.Fatalf("a denial is not asked again in the same period: %+v", all)
	}
	// A request that already spent something goes on (never cut), a new one waits.
	req, err := h.orch.Submit(ctx, "algo")
	if err != nil {
		t.Fatal(err)
	}
	if err := h.store.AddCost(ctx, org, req, "", 0.01); err != nil {
		t.Fatal(err)
	}
	if r, ex, _ := b.Reserve(ctx, req, "sales", 0.20); ex != nil {
		t.Fatalf("running work is not cut: %+v", ex)
	} else {
		r.Release()
	}
}

func TestFiscalYearAggregatesTheMonthsOfTheYear(t *testing.T) {
	b, svc, h := capHarness(t, domain.CapModeStop)
	ctx := context.Background()
	org := domain.DemoOrgID
	now := time.Now().UTC()
	startMonth := int(now.Month())%12 + 1 // the fiscal year began 11 months ago
	add := func(ago int, usd float64) {
		ts := now.AddDate(0, -ago, 0)
		if err := h.store.AddUsage(ctx, org, domain.UsageEntry{ID: "u" + ts.Format("060102") + time.Now().Format("150405.000000"), AgentID: "sales", CostUSD: usd, TS: ts, Tools: []string{}}); err != nil {
			t.Fatal(err)
		}
	}
	add(5, 0.07)  // inside the fiscal year, outside this month
	add(13, 0.50) // before the fiscal year
	if _, ex, _ := b.Reserve(ctx, "r1", "sales", 0.05); ex != nil {
		t.Fatalf("monthly: the old spend does not count: %+v", ex)
	}
	if err := svc.SetPeriod(ctx, org, domain.BudgetPeriod{Kind: domain.PeriodFiscalYear, StartMonth: startMonth}, "test"); err != nil {
		t.Fatal(err)
	}
	time.Sleep(10 * time.Millisecond)
	svc.OnChange = nil
	_, ex, _ := b.Reserve(ctx, "r1", "sales", 0.05)
	if ex == nil || !near(ex.SpentUSD, 0.07) {
		t.Fatalf("fiscal year adds up the months of the year (0.07) and not the year before: %+v", ex)
	}
	st, _ := b.Status(ctx)
	if st.Period.Kind != domain.PeriodFiscalYear || st.Period.End.Sub(st.Period.Start) < 360*24*time.Hour {
		t.Fatalf("status shows the period: %+v", st.Period)
	}
	if err := svc.SetPeriod(ctx, org, domain.BudgetPeriod{Kind: domain.PeriodFiscalYear, StartMonth: 13}, "test"); err == nil {
		t.Fatal("month 13 is invalid")
	}
	var _ = application.SuggestExtra
}

func TestSuggestExtra(t *testing.T) {
	if got := application.SuggestExtra(100, 103.2); got != 10 {
		t.Fatalf("at least 10%% of the cap: %v", got)
	}
	if got := application.SuggestExtra(10, 25.5); got != 16 {
		t.Fatalf("what the call needs, rounded up: %v", got)
	}
	if got := application.SuggestExtra(0.1, 0.2); got != 1 {
		t.Fatalf("at least 1: %v", got)
	}
}
