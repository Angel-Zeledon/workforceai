package main

import (
	"context"
	"sync"
	"time"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/contract"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/policy"
)

// contractPoolFor is the hook of the budget guard for the AI pool of a Corporativo contract (application.Budget.
// ContractPoolFor). The pool is in the contract's currency; the guard works in the model's cost, so the cap is the pool
// divided by the contract's rate. The overage rule picks the mode: «se factura el excedente» -> warn (the work goes on,
// notices at 80 and 100 %); «se avisa y se pide aprobación» -> approve (new work asks for a stated extra through
// internal/budgetcaps; what already runs is never cut). Only an organization on the Corporativo plan has a pool.
func contractPoolFor(st contract.Store, planOf func(ctx context.Context, org string) string, now func() time.Time) func(ctx context.Context, org string) (application.ContractPool, bool) {
	type cached struct {
		at   time.Time
		pool application.ContractPool
		ok   bool
	}
	var mu sync.Mutex
	cache := map[string]cached{}
	return func(ctx context.Context, org string) (application.ContractPool, bool) {
		if st == nil || !policy.IsContractPlan(planOf(ctx, org)) {
			return application.ContractPool{}, false
		}
		mu.Lock()
		if c, ok := cache[org]; ok && now().Sub(c.at) < 5*time.Second {
			mu.Unlock()
			return c.pool, c.ok
		}
		mu.Unlock()
		pool, ok := buildContractPool(ctx, st, org, now())
		mu.Lock()
		cache[org] = cached{at: now(), pool: pool, ok: ok}
		mu.Unlock()
		return pool, ok
	}
}

func buildContractPool(ctx context.Context, st contract.Store, org string, now time.Time) (application.ContractPool, bool) {
	c, ok, err := st.GetContract(ctx, org)
	if err != nil || !ok || c.RatePerCostUSD <= 0 {
		return application.ContractPool{}, false
	}
	l, _, err := st.GetLimits(ctx, org)
	if err != nil {
		return application.ContractPool{}, false
	}
	period, amount := contract.PoolOf(l)
	if amount <= 0 {
		return application.ContractPool{}, false // no pool: nothing to check
	}
	from, to := contract.PeriodBounds(period, c.TermStart, now)
	cost, err := st.CostUSD(ctx, org, from, to)
	if err != nil {
		return application.ContractPool{}, false
	}
	mode := domain.CapModeApprove
	if c.OverageRule == contract.RuleBillExcess {
		mode = domain.CapModeWarn
	}
	return application.ContractPool{CapUSD: amount / c.RatePerCostUSD, SpentUSD: cost, Mode: mode, PeriodStart: from}, true
}
