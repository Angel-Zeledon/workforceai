package procurement

import (
	"context"
	"crypto/rand"
	"encoding/hex"
	"fmt"
	"slices"
	"time"

	"aiworkforce/backend/internal/domain"
)

// Plan states.
const (
	PlanDraft    = "draft"
	PlanApproved = "approved"
)

func newID(prefix string) string {
	b := make([]byte, 8)
	_, _ = rand.Read(b)
	return prefix + hex.EncodeToString(b)
}

// Line is the budget of one department (and so of its cost centre) for the fiscal year: the annual amount and how it is
// split in the 12 months of the year (Months[0] is the first month of the fiscal year).
type Line struct {
	DeptID      string    `json:"dept_id"`
	AnnualCents int64     `json:"annual_cents"`
	MonthsCents [12]int64 `json:"months_cents"`
}

// Plan is the annual budget of the organization for one fiscal year, in the contract's currency.
type Plan struct {
	FiscalYear int    `json:"fiscal_year"` // the year the fiscal year starts in
	StartMonth int    `json:"start_month"` // 1..12: the month the fiscal year starts (1 = calendar year)
	Currency   string `json:"currency"`
	// TotalCents is the amount Finanzas gives the whole company for the year; the top-level departments split it.
	TotalCents int64      `json:"total_cents"`
	Status     string     `json:"status"`
	Lines      []Line     `json:"lines"`
	UpdatedBy  string     `json:"updated_by"`
	ApprovedBy string     `json:"approved_by,omitempty"`
	ApprovedAt *time.Time `json:"approved_at,omitempty"`
	UpdatedAt  time.Time  `json:"updated_at"`
}

// Start is the first instant of the fiscal year.
func (p Plan) Start() time.Time {
	return time.Date(p.FiscalYear, time.Month(p.StartMonth), 1, 0, 0, 0, 0, time.UTC)
}

// End is the first instant after the fiscal year.
func (p Plan) End() time.Time { return p.Start().AddDate(1, 0, 0) }

// MonthIndex is the position (0..11) of the month of t in the fiscal year, false when t is outside it.
func (p Plan) MonthIndex(t time.Time) (int, bool) {
	t = t.UTC()
	if t.Before(p.Start()) || !t.Before(p.End()) {
		return 0, false
	}
	return (int(t.Month()) - p.StartMonth + 12) % 12, true
}

// Validate checks the plan: the amounts are not negative, the months of a line never add up to more than its annual
// amount, the lines of the departments under a department never add up to more than that department, and the top-level
// departments never add up to more than the total. Every figure has to be in range, so no sum can overflow.
func (s *Service) Validate(ctx context.Context, org string, p Plan) error {
	if p.FiscalYear < 2000 || p.FiscalYear > 2200 {
		return invalid("the fiscal year is not valid")
	}
	if p.StartMonth < 1 || p.StartMonth > 12 {
		return invalid("the fiscal year starts in a month from 1 to 12")
	}
	if p.TotalCents < 0 || p.TotalCents > MaxCents {
		return invalid("the total budget is out of range")
	}
	byDept := map[string]Line{}
	for _, l := range p.Lines {
		if l.DeptID == "" {
			return invalid("every line needs a department")
		}
		if _, dup := byDept[l.DeptID]; dup {
			return invalid("a department appears twice in the budget")
		}
		if s.Tree != nil {
			if _, ok := s.Tree.Parent(ctx, org, l.DeptID); !ok {
				return invalid("a department of the budget does not exist")
			}
		}
		if l.AnnualCents < 0 || l.AnnualCents > MaxCents {
			return invalid("the annual amount of a department is out of range")
		}
		var sum int64
		for _, m := range l.MonthsCents {
			if m < 0 || m > MaxCents {
				return invalid("a month cannot be negative")
			}
			sum += m
		}
		if sum > l.AnnualCents {
			return invalid("the months of a department add up to more than its annual budget")
		}
		byDept[l.DeptID] = l
	}
	// the nearest ancestor of a line that has a line too
	parentLine := func(dept string) (string, bool) {
		if s.Tree == nil {
			return "", false
		}
		cur := dept
		for guard := 0; guard < 64; guard++ {
			par, ok := s.Tree.Parent(ctx, org, cur)
			if !ok || par == "" {
				return "", false
			}
			if _, has := byDept[par]; has {
				return par, true
			}
			cur = par
		}
		return "", false
	}
	type acc struct {
		annual int64
		months [12]int64
	}
	children := map[string]*acc{}
	var top int64
	for _, l := range p.Lines {
		par, ok := parentLine(l.DeptID)
		if !ok {
			top += l.AnnualCents
			continue
		}
		a := children[par]
		if a == nil {
			a = &acc{}
			children[par] = a
		}
		a.annual += l.AnnualCents
		for i, m := range l.MonthsCents {
			a.months[i] += m
		}
	}
	if top > p.TotalCents {
		return invalid("the departments add up to more than the total budget of the year")
	}
	for par, a := range children {
		l := byDept[par]
		if a.annual > l.AnnualCents {
			return invalid("the departments under a department add up to more than its annual budget")
		}
		for i := range a.months {
			if a.months[i] > l.MonthsCents[i] {
				return invalid("the departments under a department add up to more than its budget of a month")
			}
		}
	}
	return nil
}

// Save stores the plan as a draft. An approved plan is not edited: it is re-opened first (Reopen).
func (s *Service) Save(ctx context.Context, org string, p Plan, by string) (Plan, error) {
	c, err := s.contractOf(ctx, org)
	if err != nil {
		return Plan{}, err
	}
	p.Currency, p.Status, p.UpdatedBy, p.UpdatedAt, p.ApprovedBy, p.ApprovedAt = c.Currency, PlanDraft, by, s.now(), "", nil
	slices.SortFunc(p.Lines, func(a, b Line) int {
		if a.DeptID < b.DeptID {
			return -1
		}
		if a.DeptID > b.DeptID {
			return 1
		}
		return 0
	})
	for i := range p.Lines { // «reparto por mes» is optional: a department with no months is split evenly
		p.Lines[i] = EvenSplit(p.Lines[i])
	}
	if err := s.Validate(ctx, org, p); err != nil {
		return Plan{}, err
	}
	cur, exists, err := s.Store.Plan(ctx, org, p.FiscalYear)
	if err != nil {
		return Plan{}, err
	}
	if exists && cur.Status == PlanApproved {
		return Plan{}, fmt.Errorf("%w: the budget is approved: re-open it with a reason to change it", domain.ErrConflict)
	}
	from := ""
	if exists {
		from = PlanDraft
	}
	ok, err := s.Store.SavePlan(ctx, org, p, from)
	if err != nil {
		return Plan{}, err
	}
	if !ok {
		return Plan{}, fmt.Errorf("%w: the budget changed meanwhile", domain.ErrConflict)
	}
	s.audit(ctx, org, "budget_plan.saved", "budget_plan", fmt.Sprint(p.FiscalYear), map[string]any{"total_cents": p.TotalCents, "lines": len(p.Lines), "by": by})
	return p, nil
}

// Approve makes the plan the one in force. The person who last edited it does not approve it, and an organization whose
// annual pool is smaller than the budget is told so (the plan is approved anyway: the budget may exceed the pool, and
// the overage rule of the contract decides what happens then).
func (s *Service) Approve(ctx context.Context, org string, year int, by string) (Plan, error) {
	p, ok, err := s.Store.Plan(ctx, org, year)
	if err != nil {
		return Plan{}, err
	}
	if !ok {
		return Plan{}, ErrNotFound
	}
	if p.Status != PlanDraft {
		return Plan{}, fmt.Errorf("%w: the budget is already approved", domain.ErrConflict)
	}
	if p.UpdatedBy != "" && p.UpdatedBy == by {
		return Plan{}, fmt.Errorf("%w: the person who wrote the budget does not approve it", domain.ErrForbidden)
	}
	if err := s.Validate(ctx, org, p); err != nil { // a plan is validated again: the org chart may have changed since the draft
		return Plan{}, err
	}
	// two approved plans may not overlap: the fiscal years of the organization follow each other
	all, err := s.Store.Plans(ctx, org)
	if err != nil {
		return Plan{}, err
	}
	for _, o := range all {
		if o.Status == PlanApproved && o.FiscalYear != p.FiscalYear && o.Start().Before(p.End()) && p.Start().Before(o.End()) {
			return Plan{}, fmt.Errorf("%w: another approved budget covers part of that fiscal year", domain.ErrConflict)
		}
	}
	now := s.now()
	p.Status, p.ApprovedBy, p.ApprovedAt = PlanApproved, by, &now
	ok, err = s.Store.SavePlan(ctx, org, p, PlanDraft)
	if err != nil {
		return Plan{}, err
	}
	if !ok {
		return Plan{}, fmt.Errorf("%w: the budget changed meanwhile", domain.ErrConflict)
	}
	s.audit(ctx, org, "budget_plan.approved", "budget_plan", fmt.Sprint(year), map[string]any{"by": by, "total_cents": p.TotalCents})
	return p, nil
}

// Reopen turns an approved plan back into a draft, with a written reason; until it is approved again the departments
// keep the monthly limits they had before the plan.
func (s *Service) Reopen(ctx context.Context, org string, year int, reason, by string) (Plan, error) {
	if len([]rune(reason)) < 10 {
		return Plan{}, invalid("write why the budget is re-opened (at least 10 letters)")
	}
	p, ok, err := s.Store.Plan(ctx, org, year)
	if err != nil {
		return Plan{}, err
	}
	if !ok {
		return Plan{}, ErrNotFound
	}
	if p.Status != PlanApproved {
		return Plan{}, fmt.Errorf("%w: the budget is not approved", domain.ErrConflict)
	}
	p.Status, p.ApprovedBy, p.ApprovedAt, p.UpdatedBy, p.UpdatedAt = PlanDraft, "", nil, by, s.now()
	if ok, err := s.Store.SavePlan(ctx, org, p, PlanApproved); err != nil || !ok {
		if err == nil {
			err = fmt.Errorf("%w: the budget changed meanwhile", domain.ErrConflict)
		}
		return Plan{}, err
	}
	s.audit(ctx, org, "budget_plan.reopened", "budget_plan", fmt.Sprint(year), map[string]any{"by": by, "reason": reason})
	return p, nil
}

// MonthLimits are the monthly limits (in cents, contract currency) the approved plan gives each department at t; ok is
// false when no approved plan covers t.
func (s *Service) MonthLimits(ctx context.Context, org string, t time.Time) (limits map[string]int64, currency string, ok bool) {
	plans, err := s.Store.Plans(ctx, org)
	if err != nil {
		return nil, "", false
	}
	for _, p := range plans {
		if p.Status != PlanApproved {
			continue
		}
		if i, in := p.MonthIndex(t); in {
			out := make(map[string]int64, len(p.Lines))
			for _, l := range p.Lines {
				out[l.DeptID] = l.MonthsCents[i]
			}
			return out, p.Currency, true
		}
	}
	return nil, "", false
}

// EvenSplit gives a line with an annual amount and no months an even split (the remainder goes to the first months).
func EvenSplit(l Line) Line {
	for _, m := range l.MonthsCents {
		if m != 0 {
			return l
		}
	}
	if l.AnnualCents <= 0 || l.AnnualCents > MaxCents {
		return l
	}
	for i := range l.MonthsCents {
		l.MonthsCents[i] = l.AnnualCents / 12
		if int64(i) < l.AnnualCents%12 {
			l.MonthsCents[i]++
		}
	}
	return l
}
