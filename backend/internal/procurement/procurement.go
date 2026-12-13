// Package procurement is what a corporate purchase needs beyond the contract (internal/contract keeps the term, the PO
// number, the currency and the payment terms): the INVOICE records, with the buyer's fiscal data, the payment terms and
// the status Accounts Payable follows, and the ANNUAL BUDGET per department / cost centre split into months
// (docs/auditoria-negocio/dinero-compra-y-precios.md #2 and #3).
//
// The platform's operator issues the invoices (server ctl invoice-*): the company only reads them, like the contract.
// Finanzas drafts and approves the annual budget; once approved, the month of a department becomes its monthly limit in
// the budget guard (the cap's own mode still decides what happens at the limit: warn, ask or stop).
//
// Money is kept in cents (int64) in the contract's currency; it never mixes with the internal cost of the model.
package procurement

import (
	"context"
	"errors"
	"fmt"
	"regexp"
	"strings"
	"time"

	"aiworkforce/backend/internal/contract"
	"aiworkforce/backend/internal/domain"
)

// Invoice states.
const (
	InvoiceIssued = "issued"
	InvoicePaid   = "paid"
	InvoiceVoid   = "void"
)

// MaxCents is the largest amount accepted (10^13 cents = 10^11 currency units): sums of many lines never overflow.
const MaxCents int64 = 1e13

var (
	ErrDuplicate  = fmt.Errorf("%w: that invoice number already exists", domain.ErrConflict)
	ErrNotFound   = fmt.Errorf("%w: not found", domain.ErrNotFound)
	ErrNoContract = fmt.Errorf("%w: the organization has no contract", domain.ErrConflict)

	dayRe = regexp.MustCompile(`^\d{4}-\d{2}-\d{2}$`)
)

// Invoice is one invoice of the platform to the organization.
type Invoice struct {
	ID               string     `json:"id"`
	Number           string     `json:"number"`
	PONumber         string     `json:"po_number"`
	Currency         string     `json:"currency"`
	IssueDate        string     `json:"issue_date"` // YYYY-MM-DD
	DueDate          string     `json:"due_date"`
	PaymentTermsDays int        `json:"payment_terms_days"`
	PeriodFrom       string     `json:"period_from,omitempty"`
	PeriodTo         string     `json:"period_to,omitempty"`
	AmountCents      int64      `json:"amount_cents"` // before tax
	TaxCents         int64      `json:"tax_cents"`
	TotalCents       int64      `json:"total_cents"`
	LegalName        string     `json:"legal_name"` // the buyer's fiscal data as it was when the invoice was issued
	TaxID            string     `json:"tax_id"`
	FiscalAddress    string     `json:"fiscal_address"`
	Country          string     `json:"country"`
	Status           string     `json:"status"`
	PaidAt           *time.Time `json:"paid_at,omitempty"`
	PaymentRef       string     `json:"payment_ref,omitempty"`
	VoidReason       string     `json:"void_reason,omitempty"`
	Notes            string     `json:"notes,omitempty"`
	CreatedBy        string     `json:"-"`
	CreatedAt        time.Time  `json:"created_at"`
	// Overdue is computed when it is read: issued and past its due date.
	Overdue     bool `json:"overdue"`
	DaysOverdue int  `json:"days_overdue,omitempty"`
}

// Store keeps invoices and annual budgets.
type Store interface {
	AddInvoice(ctx context.Context, org string, in Invoice) error // ErrDuplicate on a repeated number
	Invoices(ctx context.Context, org string) ([]Invoice, error)
	GetInvoice(ctx context.Context, org, id string) (Invoice, error)
	// SetInvoiceStatus moves an invoice from one status to another atomically (false when it was not in from).
	SetInvoiceStatus(ctx context.Context, org, id, from string, to Invoice) (bool, error)

	Plan(ctx context.Context, org string, year int) (Plan, bool, error)
	Plans(ctx context.Context, org string) ([]Plan, error)
	// SavePlan replaces the plan and its lines atomically. When from is not "" the stored plan must be in that status.
	SavePlan(ctx context.Context, org string, p Plan, from string) (bool, error)
}

// Tree is the department tree the budget follows.
type Tree interface {
	// Parent says whether the department exists and which one is above it ("" at the top).
	Parent(ctx context.Context, org, dept string) (parent string, ok bool)
}

// Service is the invoices and the annual budgets.
type Service struct {
	Store     Store
	Contracts contract.Store
	Tree      Tree
	Audit     func(ctx context.Context, org, action, entity, id string, d map[string]any)
	Now       func() time.Time
}

func (s *Service) now() time.Time {
	if s.Now != nil {
		return s.Now().UTC()
	}
	return time.Now().UTC()
}

func (s *Service) audit(ctx context.Context, org, action, entity, id string, d map[string]any) {
	if s.Audit != nil {
		s.Audit(ctx, org, action, entity, id, d)
	}
}

func (s *Service) contractOf(ctx context.Context, org string) (contract.Contract, error) {
	if s.Contracts == nil {
		return contract.Contract{}, ErrNoContract
	}
	c, ok, err := s.Contracts.GetContract(ctx, org)
	if err != nil {
		return c, err
	}
	if !ok {
		return c, ErrNoContract
	}
	return c, nil
}

// IssueInput is what the operator types.
type IssueInput struct {
	Number           string
	PONumber         string // "" = the contract's
	IssueDate        string
	DueDate          string // "" = issue date + payment terms
	PaymentTermsDays int    // 0 = the contract's
	PeriodFrom       string
	PeriodTo         string
	AmountCents      int64
	TaxCents         int64
	LegalName        string
	TaxID            string // "" = the contract's
	FiscalAddress    string
	Country          string
	Notes            string
}

func day(s string) (time.Time, error) {
	if !dayRe.MatchString(s) {
		return time.Time{}, errors.New("a date must look like 2027-01-31")
	}
	return time.Parse("2006-01-02", s)
}

func invalid(format string, a ...any) error {
	return fmt.Errorf("%w: "+format, append([]any{domain.ErrInvalid}, a...)...)
}

// Issue registers an invoice. It takes the currency from the contract (an invoice in another currency is refused), and
// the PO number, the tax id and the payment terms from the contract unless the operator says otherwise.
func (s *Service) Issue(ctx context.Context, org string, in IssueInput, by string) (Invoice, error) {
	c, err := s.contractOf(ctx, org)
	if err != nil {
		return Invoice{}, err
	}
	number := strings.TrimSpace(in.Number)
	if number == "" || len(number) > 40 {
		return Invoice{}, invalid("the invoice needs a number of up to 40 characters")
	}
	if in.AmountCents <= 0 || in.AmountCents > MaxCents || in.TaxCents < 0 || in.TaxCents > MaxCents {
		return Invoice{}, invalid("the amount must be greater than 0 and the tax cannot be negative")
	}
	issue, err := day(in.IssueDate)
	if err != nil {
		return Invoice{}, invalid("%v", err)
	}
	terms := in.PaymentTermsDays
	if terms == 0 {
		terms = c.PaymentTermsDays
	}
	if terms < 0 || terms > 365 {
		return Invoice{}, invalid("payment terms go from 0 to 365 days")
	}
	due := issue.AddDate(0, 0, terms)
	if in.DueDate != "" {
		if due, err = day(in.DueDate); err != nil {
			return Invoice{}, invalid("%v", err)
		}
		if due.Before(issue) {
			return Invoice{}, invalid("the invoice cannot be due before it is issued")
		}
	}
	for _, d := range []string{in.PeriodFrom, in.PeriodTo} {
		if d != "" {
			if _, err := day(d); err != nil {
				return Invoice{}, invalid("%v", err)
			}
		}
	}
	if in.PeriodFrom != "" && in.PeriodTo != "" && in.PeriodTo < in.PeriodFrom {
		return Invoice{}, invalid("the billed period ends before it starts")
	}
	inv := Invoice{ID: newID("inv_"), Number: number, PONumber: firstNonEmpty(strings.TrimSpace(in.PONumber), c.PONumber), Currency: c.Currency,
		IssueDate: in.IssueDate, DueDate: due.Format("2006-01-02"), PaymentTermsDays: terms, PeriodFrom: in.PeriodFrom, PeriodTo: in.PeriodTo,
		AmountCents: in.AmountCents, TaxCents: in.TaxCents, TotalCents: in.AmountCents + in.TaxCents,
		LegalName: strings.TrimSpace(in.LegalName), TaxID: firstNonEmpty(strings.TrimSpace(in.TaxID), c.TaxID), FiscalAddress: strings.TrimSpace(in.FiscalAddress),
		Country: strings.TrimSpace(in.Country), Status: InvoiceIssued, Notes: strings.TrimSpace(in.Notes), CreatedBy: by, CreatedAt: s.now()}
	if inv.TaxID == "" || inv.LegalName == "" {
		return Invoice{}, invalid("an invoice carries the buyer's legal name and tax id")
	}
	if err := s.Store.AddInvoice(ctx, org, inv); err != nil {
		return Invoice{}, err
	}
	s.audit(ctx, org, "invoice.issued", "invoice", inv.ID, map[string]any{"number": number, "total_cents": inv.TotalCents, "currency": inv.Currency, "po_number": inv.PONumber})
	return s.view(inv), nil
}

// MarkPaid records the payment of an invoice (once).
func (s *Service) MarkPaid(ctx context.Context, org, id, ref, by string) (Invoice, error) {
	inv, err := s.Store.GetInvoice(ctx, org, id)
	if err != nil {
		return Invoice{}, err
	}
	now := s.now()
	next := inv
	next.Status, next.PaidAt, next.PaymentRef = InvoicePaid, &now, strings.TrimSpace(ref)
	ok, err := s.Store.SetInvoiceStatus(ctx, org, id, InvoiceIssued, next)
	if err != nil {
		return Invoice{}, err
	}
	if !ok {
		return Invoice{}, fmt.Errorf("%w: only an issued invoice is paid", domain.ErrConflict)
	}
	s.audit(ctx, org, "invoice.paid", "invoice", id, map[string]any{"ref": next.PaymentRef, "by": by})
	return s.view(next), nil
}

// Void cancels an invoice that was not paid; the reason is kept.
func (s *Service) Void(ctx context.Context, org, id, reason, by string) (Invoice, error) {
	reason = strings.TrimSpace(reason)
	if len([]rune(reason)) < 10 {
		return Invoice{}, invalid("write why the invoice is cancelled (at least 10 letters)")
	}
	inv, err := s.Store.GetInvoice(ctx, org, id)
	if err != nil {
		return Invoice{}, err
	}
	next := inv
	next.Status, next.VoidReason = InvoiceVoid, reason
	ok, err := s.Store.SetInvoiceStatus(ctx, org, id, InvoiceIssued, next)
	if err != nil {
		return Invoice{}, err
	}
	if !ok {
		return Invoice{}, fmt.Errorf("%w: only an issued invoice is cancelled", domain.ErrConflict)
	}
	s.audit(ctx, org, "invoice.void", "invoice", id, map[string]any{"reason": reason, "by": by})
	return s.view(next), nil
}

func (s *Service) view(inv Invoice) Invoice {
	if inv.Status == InvoiceIssued {
		if due, err := day(inv.DueDate); err == nil {
			if today := s.now().Truncate(24 * time.Hour); today.After(due) {
				inv.Overdue, inv.DaysOverdue = true, int(today.Sub(due).Hours()/24)
			}
		}
	}
	return inv
}

// Invoices lists the invoices of the organization, newest first, with the overdue flag.
func (s *Service) Invoices(ctx context.Context, org string) ([]Invoice, error) {
	all, err := s.Store.Invoices(ctx, org)
	if err != nil {
		return nil, err
	}
	for i := range all {
		all[i] = s.view(all[i])
	}
	return all, nil
}

// Invoice reads one.
func (s *Service) Invoice(ctx context.Context, org, id string) (Invoice, error) {
	inv, err := s.Store.GetInvoice(ctx, org, id)
	return s.view(inv), err
}

func firstNonEmpty(a, b string) string {
	if a != "" {
		return a
	}
	return b
}
