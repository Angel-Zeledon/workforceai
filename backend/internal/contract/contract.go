// Package contract is the plan by contract (Corporativo): the limits of one organization (org_limits), the contract data
// its direction and finance read (org_contracts) and the consumption of the AI pool in the unit the customer pays.
//
// The platform's operator sets all of it (server ctl contract-set); the company only reads it. The internal cost of
// the model never leaves this package's callers: the view only has amounts in the contract's currency.
package contract

import (
	"context"
	"errors"
	"math"
	"strings"
	"sync"
	"time"

	"github.com/jackc/pgx/v5"

	"aiworkforce/backend/internal/policy"
)

// Overage rules: what happens when the consumption passes the committed pool.
const (
	RuleBillExcess     = "bill_excess"      // «se factura el excedente»
	RuleWarnAndApprove = "warn_and_approve" // «se avisa y se pide aprobación»
)

// Pool periods.
const (
	PeriodMonthly = "monthly"
	PeriodAnnual  = "annual"
)

// Contract is the contract data of one organization.
type Contract struct {
	OrgID            string     `json:"-"`
	TermStart        *time.Time `json:"term_start,omitempty"`
	TermEnd          *time.Time `json:"term_end,omitempty"`
	Currency         string     `json:"currency"`
	RatePerCostUSD   float64    `json:"-"` // contract currency per 1 USD of internal cost: ours, never shown
	OverageRule      string     `json:"overage_rule"`
	BillingContact   string     `json:"billing_contact"`
	PONumber         string     `json:"po_number"`
	InvoiceEmail     string     `json:"invoice_email"`
	TaxID            string     `json:"tax_id"`
	PaymentTermsDays int        `json:"payment_terms_days"`
	UpdatedBy        string     `json:"-"`
}

// Validate checks what the operator typed.
func (c Contract) Validate() error {
	if strings.TrimSpace(c.Currency) == "" || len(c.Currency) > 8 {
		return errors.New("contract: currency is required (for example USD, MXN)")
	}
	if c.RatePerCostUSD <= 0 {
		return errors.New("contract: the rate per USD of cost must be greater than 0")
	}
	if c.OverageRule != RuleBillExcess && c.OverageRule != RuleWarnAndApprove {
		return errors.New("contract: overage rule must be bill_excess or warn_and_approve")
	}
	if c.PaymentTermsDays < 0 {
		return errors.New("contract: payment terms cannot be negative")
	}
	if c.TermStart != nil && c.TermEnd != nil && c.TermEnd.Before(*c.TermStart) {
		return errors.New("contract: the term ends before it starts")
	}
	return nil
}

// Store keeps the limits and the contracts.
type Store interface {
	GetLimits(ctx context.Context, org string) (policy.OrgLimits, bool, error)
	PutLimits(ctx context.Context, org string, l policy.OrgLimits, by string) error
	GetContract(ctx context.Context, org string) (Contract, bool, error)
	PutContract(ctx context.Context, c Contract) error
	// CostUSD is what the model cost us for the organization in [from, to).
	CostUSD(ctx context.Context, org string, from, to time.Time) (float64, error)
}

// View is what the company reads. Every amount is in the contract's currency.
type View struct {
	Active           bool       `json:"active"`
	Currency         string     `json:"currency"`
	TermStart        *time.Time `json:"term_start,omitempty"`
	TermEnd          *time.Time `json:"term_end,omitempty"`
	PoolPeriod       string     `json:"pool_period"` // "monthly", "annual" or "" (no pool)
	PoolCommitted    float64    `json:"pool_committed"`
	PeriodStart      time.Time  `json:"period_start"`
	PeriodEnd        time.Time  `json:"period_end"`
	Consumed         float64    `json:"consumed"`
	Remaining        float64    `json:"remaining"`
	Overage          float64    `json:"overage"`
	PercentUsed      float64    `json:"percent_used"` // 0..100+ (can pass 100: no wall)
	State            string     `json:"state"`        // "ok", "warn" or "over"
	OverageRule      string     `json:"overage_rule"`
	BillingContact   string     `json:"billing_contact"`
	PONumber         string     `json:"po_number"`
	InvoiceEmail     string     `json:"invoice_email"`
	TaxID            string     `json:"tax_id"`
	PaymentTermsDays int        `json:"payment_terms_days"`
	Limits           Limits     `json:"limits"`
}

// Limits are the numbers of the contract the company can see (0 = no limit).
type Limits struct {
	Seats       int `json:"seats"`
	Agents      int `json:"agents"`
	Departments int `json:"departments"`
	Concurrency int `json:"concurrency"`
}

// PoolOf picks the committed pool: the annual one when there is one, else the monthly one.
func PoolOf(l policy.OrgLimits) (period string, amount float64) {
	switch {
	case l.PoolAnnual > 0:
		return PeriodAnnual, l.PoolAnnual
	case l.PoolMonthly > 0:
		return PeriodMonthly, l.PoolMonthly
	}
	return "", 0
}

// PeriodBounds is the pool period in force at now: the calendar month (UTC) for a monthly pool; for an annual one the
// contract year, counted from the anniversary of the term's start (January 1st when the term has no start).
func PeriodBounds(period string, termStart *time.Time, now time.Time) (from, to time.Time) {
	now = now.UTC()
	if period != PeriodAnnual {
		from = time.Date(now.Year(), now.Month(), 1, 0, 0, 0, 0, time.UTC)
		return from, from.AddDate(0, 1, 0)
	}
	m, d := time.January, 1
	if termStart != nil {
		m, d = termStart.UTC().Month(), termStart.UTC().Day()
	}
	from = time.Date(now.Year(), m, d, 0, 0, 0, 0, time.UTC)
	if from.After(now) {
		from = from.AddDate(-1, 0, 0)
	}
	return from, from.AddDate(1, 0, 0)
}

// Build computes the view from the stored data and the cost of the period. Going over the pool is never a wall.
func Build(c Contract, l policy.OrgLimits, costUSD float64, now time.Time) View {
	period, pool := PoolOf(l)
	from, to := PeriodBounds(period, c.TermStart, now)
	consumed := math.Max(costUSD, 0) * c.RatePerCostUSD
	v := View{Active: true, Currency: c.Currency, TermStart: c.TermStart, TermEnd: c.TermEnd,
		PoolPeriod: period, PoolCommitted: pool, PeriodStart: from, PeriodEnd: to, Consumed: round2(consumed),
		OverageRule: c.OverageRule, BillingContact: c.BillingContact, PONumber: c.PONumber, InvoiceEmail: c.InvoiceEmail,
		TaxID: c.TaxID, PaymentTermsDays: c.PaymentTermsDays, State: "ok",
		Limits: Limits{Seats: l.Seats, Agents: l.Agents, Departments: l.Departments, Concurrency: l.Concurrency}}
	if pool > 0 {
		v.Remaining = round2(math.Max(pool-consumed, 0))
		v.Overage = round2(math.Max(consumed-pool, 0))
		v.PercentUsed = round2(consumed / pool * 100)
		switch {
		case consumed > pool:
			v.State = "over"
		case consumed >= pool*0.8:
			v.State = "warn"
		}
	}
	return v
}

func round2(f float64) float64 { return math.Round(f*100) / 100 }

// ViewOf reads the store and builds the view of org. active=false when the organization has no contract.
func ViewOf(ctx context.Context, st Store, org string, now time.Time) (View, error) {
	c, ok, err := st.GetContract(ctx, org)
	if err != nil {
		return View{}, err
	}
	if !ok {
		return View{Active: false}, nil
	}
	l, _, err := st.GetLimits(ctx, org)
	if err != nil {
		return View{}, err
	}
	period, _ := PoolOf(l)
	from, to := PeriodBounds(period, c.TermStart, now)
	cost, err := st.CostUSD(ctx, org, from, to)
	if err != nil {
		return View{}, err
	}
	return Build(c, l, cost, now), nil
}

// ---- Postgres ------------------------------------------------------------------------------------------------------

// TxRunner runs fn in a transaction scoped to one organization (*postgres.Store implements it).
type TxRunner interface {
	WithOrgTx(ctx context.Context, orgID string, fn func(tx pgx.Tx) error) error
}

// PG implements Store on Postgres (migration 1030).
type PG struct{ DB TxRunner }

var _ Store = (*PG)(nil)

func (p *PG) GetLimits(ctx context.Context, org string) (policy.OrgLimits, bool, error) {
	var l policy.OrgLimits
	found := true
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		err := tx.QueryRow(ctx, `SELECT seats, agents, departments, concurrency, pool_monthly, pool_annual FROM org_limits WHERE org_id=$1`, org).
			Scan(&l.Seats, &l.Agents, &l.Departments, &l.Concurrency, &l.PoolMonthly, &l.PoolAnnual)
		if errors.Is(err, pgx.ErrNoRows) {
			found = false
			return nil
		}
		return err
	})
	return l, found, err
}

func (p *PG) PutLimits(ctx context.Context, org string, l policy.OrgLimits, by string) error {
	return p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		_, err := tx.Exec(ctx, `INSERT INTO org_limits (org_id, seats, agents, departments, concurrency, pool_monthly, pool_annual, updated_by)
			VALUES ($1,$2,$3,$4,$5,$6,$7,$8)
			ON CONFLICT (org_id) DO UPDATE SET seats=EXCLUDED.seats, agents=EXCLUDED.agents, departments=EXCLUDED.departments,
				concurrency=EXCLUDED.concurrency, pool_monthly=EXCLUDED.pool_monthly, pool_annual=EXCLUDED.pool_annual,
				updated_by=EXCLUDED.updated_by, updated_at=now()`,
			org, l.Seats, l.Agents, l.Departments, l.Concurrency, l.PoolMonthly, l.PoolAnnual, by)
		return err
	})
}

func (p *PG) GetContract(ctx context.Context, org string) (Contract, bool, error) {
	c := Contract{OrgID: org}
	found := true
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		err := tx.QueryRow(ctx, `SELECT term_start, term_end, currency, rate_per_cost_usd, overage_rule, billing_contact, po_number,
			invoice_email, tax_id, payment_terms_days FROM org_contracts WHERE org_id=$1`, org).
			Scan(&c.TermStart, &c.TermEnd, &c.Currency, &c.RatePerCostUSD, &c.OverageRule, &c.BillingContact, &c.PONumber,
				&c.InvoiceEmail, &c.TaxID, &c.PaymentTermsDays)
		if errors.Is(err, pgx.ErrNoRows) {
			found = false
			return nil
		}
		return err
	})
	return c, found, err
}

func (p *PG) PutContract(ctx context.Context, c Contract) error {
	if err := c.Validate(); err != nil {
		return err
	}
	return p.DB.WithOrgTx(ctx, c.OrgID, func(tx pgx.Tx) error {
		_, err := tx.Exec(ctx, `INSERT INTO org_contracts (org_id, term_start, term_end, currency, rate_per_cost_usd, overage_rule,
			billing_contact, po_number, invoice_email, tax_id, payment_terms_days, updated_by)
			VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12)
			ON CONFLICT (org_id) DO UPDATE SET term_start=EXCLUDED.term_start, term_end=EXCLUDED.term_end, currency=EXCLUDED.currency,
				rate_per_cost_usd=EXCLUDED.rate_per_cost_usd, overage_rule=EXCLUDED.overage_rule, billing_contact=EXCLUDED.billing_contact,
				po_number=EXCLUDED.po_number, invoice_email=EXCLUDED.invoice_email, tax_id=EXCLUDED.tax_id,
				payment_terms_days=EXCLUDED.payment_terms_days, updated_by=EXCLUDED.updated_by, updated_at=now()`,
			c.OrgID, c.TermStart, c.TermEnd, c.Currency, c.RatePerCostUSD, c.OverageRule, c.BillingContact, c.PONumber,
			c.InvoiceEmail, c.TaxID, c.PaymentTermsDays, c.UpdatedBy)
		return err
	})
}

func (p *PG) CostUSD(ctx context.Context, org string, from, to time.Time) (float64, error) {
	var v float64
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		return tx.QueryRow(ctx, `SELECT COALESCE(SUM(cost_usd),0) FROM usage_entries WHERE org_id=$1 AND ts >= $2 AND ts < $3`, org, from, to).Scan(&v)
	})
	return v, err
}

// ---- Memory (tests, demo) ------------------------------------------------------------------------------------------

// Mem is the in-memory Store.
type Mem struct {
	mu        sync.Mutex
	limits    map[string]policy.OrgLimits
	contracts map[string]Contract
	// Cost is what CostUSD answers (tests).
	Cost float64
}

var _ Store = (*Mem)(nil)

// NewMem returns an empty store.
func NewMem() *Mem {
	return &Mem{limits: map[string]policy.OrgLimits{}, contracts: map[string]Contract{}}
}

func (m *Mem) GetLimits(_ context.Context, org string) (policy.OrgLimits, bool, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	l, ok := m.limits[org]
	return l, ok, nil
}

func (m *Mem) PutLimits(_ context.Context, org string, l policy.OrgLimits, _ string) error {
	m.mu.Lock()
	m.limits[org] = l
	m.mu.Unlock()
	return nil
}

func (m *Mem) GetContract(_ context.Context, org string) (Contract, bool, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	c, ok := m.contracts[org]
	return c, ok, nil
}

func (m *Mem) PutContract(_ context.Context, c Contract) error {
	if err := c.Validate(); err != nil {
		return err
	}
	m.mu.Lock()
	m.contracts[c.OrgID] = c
	m.mu.Unlock()
	return nil
}

func (m *Mem) CostUSD(context.Context, string, time.Time, time.Time) (float64, error) {
	return m.Cost, nil
}
