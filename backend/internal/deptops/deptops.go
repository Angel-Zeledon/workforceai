// Package deptops is the working records of Finanzas and Compras that the completeness audit left open
// (docs/auditoria-negocio/2026-12-14-completitud-por-departamento.md, WP-9): the month-end close as a tracked
// checklist (F4), the FP&A consolidation of department budgets against actuals with explained variances (F12), the
// supplier file with the validity of its documents (P5), framework contracts with consumption against their ceiling
// (P6), the comparison of supplier quotations as a table with weights (P1) and the spend against budget by category
// and department (P8).
//
// Everything is stored as bizrec records (migration 1500): the department a record belongs to decides who reads it
// (its members and the leaders of the branch above), the rules live here once and a test breaks them. Like the rest of
// the product it prepares and checks; a person decides. No text this package returns to a screen is a sentence: they are
// codes (domain.CodedError, Reason.Code) that the screen writes in the language of the person.
//
// Regulatory facts (REPSE, certificates, tax rules) are only labels the company types: nothing here states what the law
// requires, and every screen that mentions it says «revisa con tu asesor».
package deptops

import (
	"context"
	"errors"
	"sort"
	"strings"
	"sync"
	"time"

	"aiworkforce/backend/internal/bizrec"
	"aiworkforce/backend/internal/domain"
)

// Record kinds of this package.
const (
	KindClosePeriod = "close_period"
	KindCloseTask   = "close_task"
	KindActual      = "fpa_actual"
	KindVariance    = "fpa_variance"
	KindSupplier    = "supplier"
	KindFramework   = "framework"
	KindOrder       = "po_commitment"
	KindQuotes      = "quote_comparison"
	KindProcBudget  = "proc_budget"
)

// Notice is a reminder to a few people.
type Notice struct {
	To    []string
	Title string // a code the push text is built from; the delivery side writes the sentence
	Body  string
	URL   string
}

// Service holds the rules.
type Service struct {
	bizrec.Core
	// Notify delivers a reminder (push). Optional.
	Notify func(ctx context.Context, org string, n Notice)
	// Orgs lists the organizations to scan (nil = only the one asked).
	Orgs func(ctx context.Context) []string
	// Budget reads the budget sheet of a department (directionops) for the FP&A consolidation; nil = no budget.
	Budget BudgetReader
	// Holidays are non-working days by organization (YYYY-MM-DD); nil = only weekends.
	Holidays func(ctx context.Context, org string) map[string]bool
	// Leads names the leaders of a department (the ones told when nobody owns what is late). nil = nobody.
	Leads func(ctx context.Context, org, office string) []string
	// OrgFile says who keeps the company-wide supplier file (besides the administrators). nil = administrators only.
	OrgFile func(ctx context.Context, org string, a bizrec.Actor) bool
	mu      sync.Mutex // serialises the commitments of purchase orders: the ceiling of a framework is checked and consumed in one step
}

// New builds the service over a record core.
func New(core bizrec.Core) *Service { return &Service{Core: core} }

func invalid(code string, kv ...string) error { return domain.Coded(domain.ErrInvalid, code, kv...) }
func forbidden(code string, kv ...string) error {
	return domain.Coded(domain.ErrForbidden, code, kv...)
}
func conflict(code string, kv ...string) error { return domain.Coded(domain.ErrConflict, code, kv...) }
func notFound(code string) error               { return domain.Coded(domain.ErrNotFound, code) }

const day = "2006-01-02"

func parseDay(s string) (time.Time, bool) {
	t, err := time.Parse(day, strings.TrimSpace(s))
	return t, err == nil
}

func fmtDay(t time.Time) string { return t.UTC().Format(day) }

func today(c bizrec.Core) time.Time {
	n := c.Clock()
	return time.Date(n.Year(), n.Month(), n.Day(), 0, 0, 0, 0, time.UTC)
}

// putRec stores a typed value as a record.
func (s *Service) putRec(ctx context.Context, org string, r bizrec.Record, v any) error {
	if err := r.Encode(v); err != nil {
		return err
	}
	return s.Store.Put(ctx, org, r)
}

// memberOf is the single reading/writing rule: the actor belongs to the department (or leads the branch above it). A
// department that does not exist is nobody's, so a record cannot be filed under a department made up by the caller.
func (s *Service) memberOf(ctx context.Context, org string, a bizrec.Actor, office string) (bizrec.View, error) {
	v := s.View(ctx, org)
	if office == "" {
		return v, invalid("office_required")
	}
	if !v.Member(a, office) {
		return v, forbidden("not_your_office")
	}
	return v, nil
}

func (s *Service) leadOf(ctx context.Context, org string, a bizrec.Actor, office string) (bizrec.View, error) {
	v := s.View(ctx, org)
	if office == "" {
		return v, invalid("office_required")
	}
	if !v.Lead(a, office) {
		return v, forbidden("leaders_only")
	}
	return v, nil
}

func isNotFound(err error) bool { return errors.Is(err, domain.ErrNotFound) }

// ---- business days ----

// IsBusinessDay: not a weekend and not one of the company's holidays.
func IsBusinessDay(t time.Time, hol map[string]bool) bool {
	if wd := t.Weekday(); wd == time.Saturday || wd == time.Sunday {
		return false
	}
	return !hol[fmtDay(t)]
}

// NthBusinessDay returns the nth business day (1 = the first) counting from `from` (inclusive).
func NthBusinessDay(from time.Time, n int, hol map[string]bool) time.Time {
	d := time.Date(from.Year(), from.Month(), from.Day(), 0, 0, 0, 0, time.UTC)
	if n < 1 {
		n = 1
	}
	for count := 0; ; d = d.AddDate(0, 0, 1) {
		if IsBusinessDay(d, hol) {
			count++
			if count == n {
				return d
			}
		}
	}
}

// BusinessDaysBetween counts the business days in (from, to]; negative when to is before from.
func BusinessDaysBetween(from, to time.Time, hol map[string]bool) int {
	if to.Before(from) {
		return -BusinessDaysBetween(to, from, hol)
	}
	n := 0
	for d := from.AddDate(0, 0, 1); !d.After(to); d = d.AddDate(0, 0, 1) {
		if IsBusinessDay(d, hol) {
			n++
		}
	}
	return n
}

func (s *Service) holidays(ctx context.Context, org string) map[string]bool {
	if s.Holidays != nil {
		return s.Holidays(ctx, org)
	}
	return nil
}

func (s *Service) notify(ctx context.Context, org string, n Notice) {
	if s.Notify != nil && len(n.To) > 0 {
		s.Notify(ctx, org, n)
	}
}

func uniq(in []string) []string {
	out := []string{}
	for _, v := range in {
		v = strings.TrimSpace(v)
		if v == "" {
			continue
		}
		dup := false
		for _, o := range out {
			if o == v {
				dup = true
			}
		}
		if !dup {
			out = append(out, v)
		}
	}
	return out
}

func sortBy[T any](l []T, less func(a, b T) bool) {
	sort.SliceStable(l, func(i, j int) bool { return less(l[i], l[j]) })
}
