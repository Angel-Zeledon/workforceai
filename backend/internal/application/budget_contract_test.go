package application_test

import (
	"context"
	"testing"
	"time"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/budgetcaps"
	"aiworkforce/backend/internal/domain"
)

// contractHarness is a budget whose organization has a contract pool of 1 USD of model cost, already at 0.95 spent.
func contractHarness(t *testing.T, mode domain.CapMode) (*application.Budget, *budgetcaps.Service) {
	t.Helper()
	h := newHarness(t, &fakeRuntime{plan: proposalPlan()}, nil)
	svc := &budgetcaps.Service{Store: budgetcaps.NewMemStore()}
	b := h.orch.Budget()
	b.Caps = svc
	start := time.Date(2026, 1, 1, 0, 0, 0, 0, time.UTC)
	b.ContractPoolFor = func(context.Context, string) (application.ContractPool, bool) {
		return application.ContractPool{CapUSD: 1, SpentUSD: 0.95, Mode: mode, PeriodStart: start}, true
	}
	return b, svc
}

// «Se avisa y se pide aprobación»: new work that would pass the pool asks for a stated extra through budgetcaps;
// work that already runs is never cut; an approved extra lets new work through.
func TestContractPoolApproveAsksForAnExtraAndNeverCutsRunningWork(t *testing.T) {
	b, svc := contractHarness(t, domain.CapModeApprove)
	ctx := context.Background()
	org := domain.DemoOrgID
	_, ex, _ := b.Reserve(ctx, "", "sales", 0.20)
	if ex == nil || ex.Scope != domain.ScopeContract || ex.Mode != domain.CapModeApprove || ex.ExtraUSD < 1 {
		t.Fatalf("new work past the pool asks for an extra: %+v", ex)
	}
	pend, _ := svc.Store.ListOverages(ctx, org, budgetcaps.Pending)
	if len(pend) != 1 || pend[0].Scope != domain.ScopeContract || pend[0].OfficeID != "" { // OfficeID "" = the direction decides
		t.Fatalf("one request for the direction: %+v", pend)
	}
	if _, ex2, _ := b.Reserve(ctx, "", "sales", 0.20); ex2 == nil {
		t.Fatal("still waiting for the answer")
	}
	if l, _ := svc.Store.ListOverages(ctx, org, ""); len(l) != 1 {
		t.Fatalf("not one request per call: %+v", l)
	}
	if _, err := svc.Resolve(ctx, org, pend[0].ID, true, 5, "finanzas"); err != nil {
		t.Fatal(err)
	}
	res, ex, _ := b.Reserve(ctx, "", "sales", 0.20)
	if ex != nil {
		t.Fatalf("the approved extra lets new work through: %+v", ex)
	}
	res.Release()
}

// «Se factura el excedente»: the pool never blocks and never asks.
func TestContractPoolBillExcessNeverBlocksNorAsks(t *testing.T) {
	b, svc := contractHarness(t, domain.CapModeWarn)
	ctx := context.Background()
	res, ex, err := b.Reserve(ctx, "", "sales", 5)
	if err != nil || ex != nil {
		t.Fatalf("billing the excess does not block: %+v %v", ex, err)
	}
	res.Release()
	if l, _ := svc.Store.ListOverages(ctx, domain.DemoOrgID, ""); len(l) != 0 {
		t.Fatalf("billing the excess asks nobody: %+v", l)
	}
}

// Without a contract pool the budget behaves as before.
func TestNoContractPoolChangesNothing(t *testing.T) {
	b, _ := contractHarness(t, domain.CapModeApprove)
	b.ContractPoolFor = func(context.Context, string) (application.ContractPool, bool) {
		return application.ContractPool{}, false
	}
	res, ex, _ := b.Reserve(context.Background(), "", "sales", 0.20)
	if ex != nil {
		t.Fatalf("%+v", ex)
	}
	res.Release()
}
