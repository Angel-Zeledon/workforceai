package notify

import (
	"context"
	"errors"
	"math"
	"sync"
	"time"

	"aiworkforce/backend/internal/policy"
)

// Plan is the plan of one organization.
type Plan struct {
	OrgID         string     `json:"-"`
	Plan          string     `json:"plan"`
	CapUSD        float64    `json:"cap_usd"`
	CapNotifiedAt *time.Time `json:"cap_notified_at,omitempty"`
	// PeriodStart is the 1st of the month (UTC) of the current period; nil until PlanResetter has seen the plan.
	PeriodStart *time.Time `json:"period_start,omitempty"`
	// SpendBaseUSD is the lifetime spend of the organization when the period started: the plan only counts
	// lifetime - SpendBaseUSD (migration 785).
	SpendBaseUSD float64 `json:"-"`
	// Billing (internal/billing, migrations 785 and 806): the payment provider ("onvo") and its customer; the
	// subscription the plan comes from; a subscription created for a purchase whose first payment is not confirmed yet.
	Provider        string `json:"-"`
	ProviderRef     string `json:"-"`
	ProviderSub     string `json:"-"`
	ProviderPending string `json:"-"`
	// Own are the limits of this organization's contract (org_limits), on top of the plan's: filled by Resolve.
	Own policy.OrgLimits `json:"-"`
}

// Billing is who charges a plan: the provider, its customer, the subscription in force and a pending one.
type Billing struct {
	Provider, Customer, Subscription, Pending string
}

// Hard reports whether the plan has a hard spend cap: every plan of the catalog (free, pro, max) does.
func (p Plan) Hard() bool { return policy.HardCapped(p.Plan) }

// PlanStore persists explicit plans. No row = the deployment default.
type PlanStore interface {
	GetPlan(ctx context.Context, org string) (Plan, bool, error)
	PutPlan(ctx context.Context, p Plan, by string) error
	// MarkCapNotified records that the "cap reached" notice was sent at t.
	MarkCapNotified(ctx context.Context, org string, t time.Time) error
	// ResetPeriod starts the period at periodStart if the plan's period began earlier, recording lifetimeUSD as the
	// new base and clearing the "cap reached" mark. It is atomic: it returns true for exactly one caller per period.
	// A plan whose period was never set only gets its period_start (base and mark are kept, so nobody is unlocked
	// by the first run). A missing plan returns false.
	ResetPeriod(ctx context.Context, org string, periodStart time.Time, lifetimeUSD float64) (bool, error)
}

// Plans resolves the plan of an organization and answers the two questions the
// rest of the system asks: "what is your hard cap?" (the budget hook) and "what
// should the UI show?".
type Plans struct {
	Store PlanStore
	// DefaultFreeCapUSD > 0 makes every organization without an explicit plan a
	// free one with this hard cap (FREE_PLAN_CAP_USD). 0 = no default plan.
	DefaultFreeCapUSD float64
	// CacheTTL bounds how stale a cached plan may be (default 20 s). The budget
	// hook runs on every reservation, so it must not hit the database each time.
	CacheTTL time.Duration
	// OwnLimits (optional) reads the limits of one organization's contract (org_limits, migration 1030). A read error
	// leaves the plan's own limits in force.
	OwnLimits func(ctx context.Context, org string) (policy.OrgLimits, bool, error)
	Now      func() time.Time

	mu    sync.Mutex
	cache map[string]cachedPlan
}

type cachedPlan struct {
	p  Plan
	at time.Time
}

func (s *Plans) now() time.Time {
	if s.Now != nil {
		return s.Now()
	}
	return time.Now()
}

// Resolve returns the plan in force for org. A store error fails CLOSED for a
// deployment with a default free plan (the cap applies), and open otherwise.
func (s *Plans) Resolve(ctx context.Context, org string) Plan {
	ttl := s.CacheTTL
	if ttl <= 0 {
		ttl = 20 * time.Second
	}
	s.mu.Lock()
	if c, ok := s.cache[org]; ok && s.now().Sub(c.at) < ttl {
		s.mu.Unlock()
		return c.p
	}
	s.mu.Unlock()
	p := Plan{OrgID: org, Plan: policy.PlanPaid}
	if s.DefaultFreeCapUSD > 0 {
		p = Plan{OrgID: org, Plan: policy.PlanFree, CapUSD: s.DefaultFreeCapUSD}
	}
	if s.Store != nil {
		if sp, ok, err := s.Store.GetPlan(ctx, org); err == nil && ok {
			p = sp
		}
	}
	if s.OwnLimits != nil {
		if l, ok, err := s.OwnLimits(ctx, org); err == nil && ok {
			p.Own = l
		}
	}
	s.mu.Lock()
	if s.cache == nil {
		s.cache = map[string]cachedPlan{}
	}
	s.cache[org] = cachedPlan{p: p, at: s.now()}
	s.mu.Unlock()
	return p
}

// Limits returns the catalog limits of the plan in force. A plan outside the catalog (the legacy paid plan of a
// deployment without plans) has none: zero counts, only the system-wide maximums apply.
func (s *Plans) Limits(ctx context.Context, org string) policy.Tier {
	if s == nil {
		return policy.Tier{ID: policy.PlanPaid}
	}
	p := s.Resolve(ctx, org)
	t, _ := policy.TierOf(p.Plan)
	return p.Own.Apply(t)
}

// ErrUnknownPlan is returned by Change for a plan outside the catalog.
var ErrUnknownPlan = errors.New("unknown plan")

// Change moves org to a plan of the catalog, with the plan's AI allowance as its cap. The month in course keeps its
// base: an upgrade raises the cap at once, a downgrade may leave the organization over the new cap until the 1st.
func (s *Plans) Change(ctx context.Context, org, plan, by string) (Plan, error) {
	t, ok := policy.TierOf(plan)
	if !ok {
		return Plan{}, ErrUnknownPlan
	}
	capUSD := t.AIAllowanceUSD
	if plan == policy.PlanFree && s.DefaultFreeCapUSD > 0 {
		capUSD = s.DefaultFreeCapUSD
	}
	if err := s.Store.PutPlan(ctx, Plan{OrgID: org, Plan: plan, CapUSD: capUSD}, by); err != nil {
		return Plan{}, err
	}
	s.Invalidate(org)
	return s.Resolve(ctx, org), nil
}

// BillingStore is implemented by the plan stores that keep who charges a plan (org_plans.provider, provider_ref,
// provider_sub, provider_pending: migrations 785 and 806).
type BillingStore interface {
	// SetBilling records the billing of org's plan row (which must exist).
	SetBilling(ctx context.Context, org string, b Billing) error
}

// SetBilling records who charges org (after Change, which creates the row). A store without billing columns fails.
func (s *Plans) SetBilling(ctx context.Context, org string, b Billing) error {
	bs, ok := s.Store.(BillingStore)
	if !ok {
		return errors.New("notify: the plan store does not keep a payment provider")
	}
	if err := bs.SetBilling(ctx, org, b); err != nil {
		return err
	}
	s.Invalidate(org)
	return nil
}

// Invalidate drops the cached plan (after a change).
func (s *Plans) Invalidate(org string) {
	s.mu.Lock()
	delete(s.cache, org)
	s.mu.Unlock()
}

// OrgCap is the hook for application.Budget.OrgCapFor: the hard cap of a free
// plan, 0 for a plan without one.
func (s *Plans) OrgCap(ctx context.Context, org string) float64 {
	if s == nil {
		return 0
	}
	if p := s.Resolve(ctx, org); p.Hard() {
		if p.CapUSD <= 0 {
			return 1e-9 // a free plan with a broken cap blocks everything instead of allowing everything
		}
		// The budget compares this with the lifetime spend, so the allowance of the month sits on top of the base.
		return p.SpendBaseUSD + p.CapUSD
	}
	return 0
}

// Usage is what GET /plan/usage returns.
type Usage struct {
	policy.CapStatus
	// OperatorCapUSD is the organization-wide cap of the deployment (0 = none), shown for transparency.
	OperatorCapUSD float64 `json:"operator_cap_usd,omitempty"`
}

// Status builds the usage for the UI from the ledger numbers.
func (s *Plans) Status(ctx context.Context, org string, operatorCap, spent, reserved float64) Usage {
	p := s.Resolve(ctx, org)
	capUSD := policy.EffectiveCap(operatorCap, 0)
	base := 0.0
	if p.Hard() {
		// Both caps are lifetime numbers (the operator cap is not monthly); the plan's own is base + monthly cap.
		// The card shows the month: spent and cap are both moved down by the base.
		planCap := p.CapUSD
		if planCap > 0 {
			planCap += p.SpendBaseUSD
		}
		capUSD = policy.EffectiveCap(operatorCap, planCap)
		if capUSD > 0 {
			base = math.Min(p.SpendBaseUSD, spent)
		}
	}
	if base > 0 {
		capUSD = math.Max(capUSD-base, 0)
		if capUSD == 0 {
			capUSD = 1e-9 // the operator cap is already used up: still exhausted, never unlimited
		}
	}
	return Usage{CapStatus: policy.EvaluateCap(p.Plan, p.Hard(), capUSD, spent-base, reserved), OperatorCapUSD: operatorCap}
}

// MemPlans is the in-memory PlanStore.
type MemPlans struct {
	mu sync.Mutex
	m  map[string]Plan
}

// NewMemPlans returns an empty store.
func NewMemPlans() *MemPlans { return &MemPlans{m: map[string]Plan{}} }

func (m *MemPlans) GetPlan(_ context.Context, org string) (Plan, bool, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	p, ok := m.m[org]
	return p, ok, nil
}

func (m *MemPlans) PutPlan(_ context.Context, p Plan, _ string) error {
	m.mu.Lock()
	if old, ok := m.m[p.OrgID]; ok { // like the SQL upsert: only plan and cap change
		old.Plan, old.CapUSD = p.Plan, p.CapUSD
		p = old
	}
	m.m[p.OrgID] = p
	m.mu.Unlock()
	return nil
}

// SetBilling implements BillingStore.
func (m *MemPlans) SetBilling(_ context.Context, org string, b Billing) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	p, ok := m.m[org]
	if !ok {
		return errors.New("notify: no plan row for " + org)
	}
	p.Provider, p.ProviderRef, p.ProviderSub, p.ProviderPending = b.Provider, b.Customer, b.Subscription, b.Pending
	m.m[org] = p
	return nil
}

func (m *MemPlans) ResetPeriod(_ context.Context, org string, start time.Time, lifetime float64) (bool, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	p, ok := m.m[org]
	if !ok || (p.PeriodStart != nil && !p.PeriodStart.Before(start)) {
		return false, nil
	}
	if p.PeriodStart != nil {
		p.SpendBaseUSD, p.CapNotifiedAt = lifetime, nil
	}
	p.PeriodStart = &start
	m.m[org] = p
	return true, nil
}

// StampDefaultPlan implements PlanStamper.
func (m *MemPlans) StampDefaultPlan(_ context.Context, org string, capUSD float64, start time.Time) (bool, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	if _, ok := m.m[org]; ok {
		return false, nil
	}
	m.m[org] = Plan{OrgID: org, Plan: policy.PlanFree, CapUSD: capUSD, PeriodStart: &start}
	return true, nil
}

func (m *MemPlans) MarkCapNotified(_ context.Context, org string, t time.Time) error {
	m.mu.Lock()
	if p, ok := m.m[org]; ok { // only an explicit plan keeps the mark; the default plan is deduplicated in memory
		p.CapNotifiedAt = &t
		m.m[org] = p
	}
	m.mu.Unlock()
	return nil
}
