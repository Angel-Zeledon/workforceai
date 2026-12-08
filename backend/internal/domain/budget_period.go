package domain

import "time"

// CapMode is what a spending cap does when the spend reaches it (owner decision 2026-12-07: at 100 % the service is
// not cut by default). A mode belongs to one cap: a department's or an agent's (the cap of a position inherits the
// mode of the agent that holds it).
type CapMode string

const (
	// CapModeWarn keeps working: the budget owners are told at 80 %, at 100 % and every +10 % above.
	CapModeWarn CapMode = "warn"
	// CapModeApprove (the default): at 100 % new work that would spend asks the budget owner to approve a stated
	// extra amount for the period; the approved extra raises the cap for that period only. Running work goes on.
	CapModeApprove CapMode = "approve"
	// CapModeStop is the hard stop: new calls wait until the cap is raised («para pruebas y experimentos»).
	CapModeStop CapMode = "stop"
)

// DefaultCapMode is the mode of a cap nobody chose one for.
const DefaultCapMode = CapModeApprove

// Valid reports whether m is one of the three modes.
func (m CapMode) Valid() bool { return m == CapModeWarn || m == CapModeApprove || m == CapModeStop }

// NormalCapMode returns m, or the default when it is empty or unknown.
func NormalCapMode(m CapMode) CapMode {
	if m.Valid() {
		return m
	}
	return DefaultCapMode
}

// Strictness orders the modes: warn < approve < stop. A leader may only move a cap toward a stricter mode.
func (m CapMode) Strictness() int {
	switch m {
	case CapModeWarn:
		return 0
	case CapModeStop:
		return 2
	}
	return 1
}

// BudgetPeriodKind says over which span the caps of departments and agents count.
type BudgetPeriodKind string

const (
	// PeriodMonthly (the default): the calendar month, UTC.
	PeriodMonthly BudgetPeriodKind = "monthly"
	// PeriodFiscalYear: twelve months starting at StartMonth. The accounting underneath stays monthly (the ledger
	// is per call); the cap and the spend are just added up over the fiscal year.
	PeriodFiscalYear BudgetPeriodKind = "fiscal_year"
)

// BudgetPeriod is the budget period of one organization.
type BudgetPeriod struct {
	Kind       BudgetPeriodKind `json:"kind"`
	StartMonth int              `json:"start_month"` // 1..12, only for the fiscal year (1 = January)
}

// Normal fills the defaults: monthly, and month 1 for a fiscal year without a valid month.
func (p BudgetPeriod) Normal() BudgetPeriod {
	if p.Kind != PeriodFiscalYear {
		return BudgetPeriod{Kind: PeriodMonthly, StartMonth: 1}
	}
	if p.StartMonth < 1 || p.StartMonth > 12 {
		p.StartMonth = 1
	}
	return p
}

// Valid reports whether p is exactly what the screen may send.
func (p BudgetPeriod) Valid() bool {
	switch p.Kind {
	case PeriodMonthly:
		return true
	case PeriodFiscalYear:
		return p.StartMonth >= 1 && p.StartMonth <= 12
	}
	return false
}

// Start is the first instant (UTC) of the period that contains now.
func (p BudgetPeriod) Start(now time.Time) time.Time {
	p = p.Normal()
	n := now.UTC()
	if p.Kind == PeriodMonthly {
		return time.Date(n.Year(), n.Month(), 1, 0, 0, 0, 0, time.UTC)
	}
	y := n.Year()
	if int(n.Month()) < p.StartMonth {
		y--
	}
	return time.Date(y, time.Month(p.StartMonth), 1, 0, 0, 0, 0, time.UTC)
}

// End is the first instant after the period that contains now.
func (p BudgetPeriod) End(now time.Time) time.Time {
	s := p.Start(now)
	if p.Normal().Kind == PeriodMonthly {
		return s.AddDate(0, 1, 0)
	}
	return s.AddDate(1, 0, 0)
}

// Months lists the first instant of each month of the period that contains now, up to the month of now
// (the monthly accounting that is aggregated into the period).
func (p BudgetPeriod) Months(now time.Time) []time.Time {
	var out []time.Time
	for m := p.Start(now); !m.After(now.UTC()); m = m.AddDate(0, 1, 0) {
		out = append(out, m)
	}
	return out
}
