package application

import (
	"context"
	"fmt"
	"slices"
	"strings"
	"time"

	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/finrules"
	"aiworkforce/backend/internal/policy"
)

// Purchase to pay (audit «Compras»): the three-way match of an invoice against its order and receipts, with the
// tolerances of the company, the ledger of what was already invoiced per order (so repeated invoices are added up),
// the invoices already registered (repeats), and the approver of a blocked invoice from the authority matrix.

const (
	scopeTolerances = "p2p.tolerances"
	scopeInvoiced   = "p2p.invoiced"
	scopeSeen       = "p2p.seen"
	maxSeen         = 20000
)

type invoicedState struct {
	Orders map[string]finrules.PriorInvoicing `json:"orders"`
}

type seenState struct {
	Invoices []finrules.SeenInvoice `json:"invoices"`
}

// Tolerances are the company's (the defaults when it never set them).
func (s *SoD) Tolerances(ctx context.Context) finrules.Tolerances {
	var t finrules.Tolerances
	s.mu.Lock()
	err := s.load(ctx, s.org(ctx), scopeTolerances, &t)
	s.mu.Unlock()
	if err != nil || (t.Default == (finrules.Rule{}) && len(t.ByCategory) == 0) {
		return finrules.DefaultTolerances()
	}
	return t
}

// SetTolerances stores the tolerances of the company; every change is audited.
func (s *SoD) SetTolerances(ctx context.Context, by string, t finrules.Tolerances) error {
	if err := t.Validate(); err != nil {
		return fmt.Errorf("%w: %v", domain.ErrInvalid, err)
	}
	s.mu.Lock()
	err := s.save(ctx, s.org(ctx), scopeTolerances, t)
	s.mu.Unlock()
	if err == nil && s.Rec != nil {
		s.Rec.Audit(ctx, domain.AuditLog{Actor: by, Action: "p2p.tolerances_changed", Entity: "p2p", EntityID: "tolerances",
			Details: map[string]any{"default": t.Default, "categories": len(t.ByCategory), "fx_percent": t.FXPercent}})
	}
	return err
}

// MatchRequest is one invoice to match.
type MatchRequest struct {
	PO, Invoice finrules.MatchDoc
	Receipts    []finrules.MatchDoc
	Rate        float64 // the company's exchange rate (order units per invoice unit); 0 = none
	DeptPath    []string
	// Register records the invoice in the ledger of the order when it is not blocked (a blocked one waits for its
	// exception to be approved).
	Register bool
	By       string
}

// MatchOutcome is the result of the match and, for a blocked invoice, who decides it.
type MatchOutcome struct {
	Result     finrules.MatchResult   `json:"result"`
	Approver   *policy.AuthorityChain `json:"approver,omitempty"`
	Registered bool                   `json:"registered"`
}

// ThreeWay matches an invoice against its order and receipts.
func (s *SoD) ThreeWay(ctx context.Context, req MatchRequest) (MatchOutcome, error) {
	key := policy.PurchaseKey(req.PO.Ref)
	if key == "" {
		return MatchOutcome{}, fmt.Errorf("%w: falta el número del pedido para poder cotejar la factura", domain.ErrInvalid)
	}
	org := s.org(ctx)
	s.mu.Lock()
	var inv invoicedState
	var seen seenState
	_ = s.load(ctx, org, scopeInvoiced, &inv)
	_ = s.load(ctx, org, scopeSeen, &seen)
	s.mu.Unlock()
	res := finrules.Match(finrules.MatchInput{
		PO: req.PO, Receipts: req.Receipts, Invoice: req.Invoice, Prior: inv.Orders[key], Seen: seen.Invoices,
		Rate: req.Rate, Tol: s.Tolerances(ctx),
	})
	out := MatchOutcome{Result: res}
	if res.NeedsApprover {
		out.Approver = s.exceptionChain(ctx, res, req.DeptPath)
		if s.Rec != nil {
			s.Rec.Audit(ctx, domain.AuditLog{Actor: req.By, Action: "p2p.match_blocked", Entity: "purchase_order", EntityID: key,
				Details: map[string]any{"invoice": req.Invoice.Ref, "amount": res.ExceptionAmount, "reasons": reasonCodes(res)}})
		}
		return out, nil
	}
	if req.Register {
		if err := s.registerInvoice(ctx, key, req.Invoice, res); err != nil {
			return out, err
		}
		out.Registered = true
		if s.Rec != nil {
			s.Rec.Audit(ctx, domain.AuditLog{Actor: req.By, Action: "p2p.invoice_registered", Entity: "purchase_order", EntityID: key,
				Details: map[string]any{"invoice": req.Invoice.Ref, "status": string(res.Status), "total": res.Delta.Total}})
		}
	}
	return out, nil
}

func reasonCodes(r finrules.MatchResult) []string {
	out := make([]string, 0, len(r.Reasons))
	for _, x := range r.Reasons {
		out = append(out, x.Code)
	}
	return out
}

func (s *SoD) registerInvoice(ctx context.Context, key string, doc finrules.MatchDoc, res finrules.MatchResult) error {
	org := s.org(ctx)
	s.mu.Lock()
	defer s.mu.Unlock()
	var inv invoicedState
	var seen seenState
	_ = s.load(ctx, org, scopeInvoiced, &inv)
	_ = s.load(ctx, org, scopeSeen, &seen)
	if inv.Orders == nil {
		inv.Orders = map[string]finrules.PriorInvoicing{}
	}
	// a repeat that slipped between the match and the registration (two people at once) is still refused
	for _, x := range seen.Invoices {
		if strings.EqualFold(strings.TrimSpace(x.Ref), strings.TrimSpace(doc.Ref)) && strings.TrimSpace(doc.Ref) != "" {
			return fmt.Errorf("%w: la factura %s ya se registró", domain.ErrConflict, doc.Ref)
		}
	}
	inv.Orders[key] = inv.Orders[key].Add(res.Delta)
	seen.Invoices = append(seen.Invoices, finrules.SeenInvoice{Ref: doc.Ref, Supplier: doc.Supplier, Total: res.InvoiceTotal, Currency: doc.Currency, Date: doc.Date})
	if len(seen.Invoices) > maxSeen {
		seen.Invoices = seen.Invoices[len(seen.Invoices)-maxSeen:]
	}
	if err := s.save(ctx, org, scopeInvoiced, inv); err != nil {
		return err
	}
	return s.save(ctx, org, scopeSeen, seen)
}

// exceptionChain says who decides a blocked invoice: the matrix row for «excepción de cotejo» when the company has one,
// otherwise the one for payments, on the amount in play (the variance, or the whole invoice when the block has no amount).
func (s *SoD) exceptionChain(ctx context.Context, res finrules.MatchResult, dept []string) *policy.AuthorityChain {
	org := s.org(ctx)
	var g *policy.Governance
	cur := res.Currency
	if s.Store != nil {
		if st, err := s.Store.GetOrgSettings(ctx, org); err == nil {
			g = st.Rules.Governance
		}
	}
	if g == nil {
		g = &policy.Governance{}
	}
	m := g.EffectiveAuthority()
	if cur == "" {
		cur = g.OrgCurrency()
	}
	q := policy.AuthorityQuery{Commitment: policy.AuthException, Amount: res.ExceptionAmount, Currency: cur, DeptPath: dept}
	ch := m.Resolve(q, g.OrgCurrency())
	if ch.Fallback && !m.IsZero() {
		q.Commitment = policy.AuthPayment
		ch = m.Resolve(q, g.OrgCurrency())
	}
	return &ch
}

// ApproveException lets a blocked invoice through. The person must not hold an incompatible duty on that order
// (asked for it, approved it, received it, registered the invoice), is written to the ledger as the one who did, and
// the decision is audited with the match. Who may decide (the approver of the matrix) is checked by the caller with
// the chain MatchOutcome returned.
func (s *SoD) ApproveException(ctx context.Context, req MatchRequest, approver, note string) (MatchOutcome, error) {
	if len([]rune(strings.TrimSpace(note))) < MinReopenNote {
		return MatchOutcome{}, fmt.Errorf("%w: para aprobar una factura que no cuadraba hay que dejar el motivo por escrito (al menos %d letras)", domain.ErrInvalid, MinReopenNote)
	}
	key := policy.PurchaseKey(req.PO.Ref)
	out, err := s.ThreeWay(ctx, MatchRequest{PO: req.PO, Invoice: req.Invoice, Receipts: req.Receipts, Rate: req.Rate, DeptPath: req.DeptPath, By: approver})
	if err != nil {
		return out, err
	}
	if !out.Result.NeedsApprover {
		return out, fmt.Errorf("%w: esa factura cuadra, no necesita una excepción", domain.ErrInvalid)
	}
	person := s.canon(ctx, s.org(ctx), PersonID(approver))
	if person == "" {
		return out, fmt.Errorf("%w: solo una persona puede aprobar una excepción", domain.ErrForbidden)
	}
	s.mu.Lock()
	var st dutyState
	_ = s.load(ctx, s.org(ctx), scopeSoDDuties, &st)
	s.mu.Unlock()
	subj := []string{"po:" + key}
	for _, r := range st.Records {
		if r.Person == person && r.Duty != "" && policy.Incompatible(r.Duty, policy.DutyMatchOverride) && policy.OverlapSubjects(r.Subjects, subj) {
			if s.Rec != nil {
				s.Rec.Audit(ctx, domain.AuditLog{Actor: approver, Action: "p2p.exception_refused", Entity: "purchase_order", EntityID: key,
					Details: map[string]any{"prior": string(r.Duty), "invoice": req.Invoice.Ref}})
			}
			return out, fmt.Errorf("%w: %s", domain.ErrForbidden, SoDConflict{Person: approver, Prior: r.Duty, Now: policy.DutyMatchOverride}.Words())
		}
	}
	if err := s.registerInvoice(ctx, key, req.Invoice, out.Result); err != nil {
		return out, err
	}
	s.Note(ctx, approver, policy.Classification{Duty: policy.DutyMatchOverride, Subjects: subj}, "p2p:"+key+":"+req.Invoice.Ref, "exception")
	out.Registered = true
	if s.Rec != nil {
		s.Rec.Audit(ctx, domain.AuditLog{Actor: approver, Action: "p2p.exception_approved", Entity: "purchase_order", EntityID: key,
			Details: map[string]any{"invoice": req.Invoice.Ref, "amount": out.Result.ExceptionAmount, "reasons": reasonCodes(out.Result), "note": note,
				"chain": chainLabels(out.Approver)}})
	}
	return out, nil
}

func chainLabels(c *policy.AuthorityChain) []string {
	if c == nil {
		return nil
	}
	var out []string
	for _, st := range c.Steps {
		out = append(out, st.Label)
	}
	return out
}

// ChainNamesPerson reports whether a person is named in the chain (a named person approves it themselves).
func ChainNamesPerson(c *policy.AuthorityChain, person string) bool {
	if c == nil {
		return false
	}
	for _, st := range c.Steps {
		if st.Approver.Kind == policy.ApproverPerson && st.Approver.Ref == person {
			return true
		}
	}
	return false
}

// SaveAuthority stores the imported matrix with the rules of the organization (it replaces the previous one; every
// change is audited with who and how many rows). The matrix must have no errors.
func (s *SoD) SaveAuthority(ctx context.Context, by string, m policy.AuthorityMatrix, issues []policy.AuthorityIssue) error {
	if policy.HasErrors(issues) {
		return fmt.Errorf("%w: la matriz tiene errores: corrígelos en la hoja y vuelve a cargarla", domain.ErrInvalid)
	}
	if s.Store == nil {
		return fmt.Errorf("%w: las reglas de la empresa no están disponibles", domain.ErrInvalid)
	}
	org := s.org(ctx)
	st, err := s.Store.GetOrgSettings(ctx, org)
	if err != nil {
		return err
	}
	if st.Rules.Governance == nil {
		st.Rules.Governance = &policy.Governance{}
	}
	old := st.Rules.Governance.Authority
	if old != nil && m.Rates == nil {
		m.Rates = old.Rates // a new sheet keeps the exchange rates the company loaded
	}
	if old != nil && m.SplitWindowDays == 0 {
		m.SplitWindowDays = old.SplitWindowDays
	}
	m.ImportedBy, m.ImportedAt = by, s.now().Format(time.RFC3339)
	st.Rules.Governance.Authority = &m
	if err := st.Rules.Governance.Validate(); err != nil {
		return fmt.Errorf("%w: %v", domain.ErrInvalid, err)
	}
	if err := s.Store.PutOrgSettings(ctx, org, st); err != nil {
		return err
	}
	if s.Rec != nil {
		prev := 0
		if old != nil {
			prev = len(old.Rows)
		}
		s.Rec.Audit(ctx, domain.AuditLog{Actor: by, Action: "authority.imported", Entity: "rules", EntityID: "authority",
			Details: map[string]any{"rows": len(m.Rows), "previous_rows": prev, "warnings": countIssues(issues, policy.IssueWarning)}})
	}
	return nil
}

// SetAuthorityRates stores the exchange rates of the matrix (units of the organization's currency per 1 unit).
func (s *SoD) SetAuthorityRates(ctx context.Context, by string, rates map[string]float64, windowDays int) error {
	if s.Store == nil {
		return fmt.Errorf("%w: las reglas de la empresa no están disponibles", domain.ErrInvalid)
	}
	org := s.org(ctx)
	st, err := s.Store.GetOrgSettings(ctx, org)
	if err != nil {
		return err
	}
	if st.Rules.Governance == nil || st.Rules.Governance.Authority.IsZero() {
		return fmt.Errorf("%w: primero carga la matriz de autoridad", domain.ErrInvalid)
	}
	m := *st.Rules.Governance.Authority
	m.Rates = map[string]float64{}
	for c, r := range rates {
		m.Rates[policy.NormalizeCurrency(c)] = r
	}
	if windowDays > 0 {
		m.SplitWindowDays = windowDays
	}
	st.Rules.Governance.Authority = &m
	if err := st.Rules.Governance.Validate(); err != nil {
		return fmt.Errorf("%w: %v", domain.ErrInvalid, err)
	}
	if err := s.Store.PutOrgSettings(ctx, org, st); err != nil {
		return err
	}
	if s.Rec != nil {
		cs := make([]string, 0, len(m.Rates))
		for c := range m.Rates {
			cs = append(cs, c)
		}
		slices.Sort(cs)
		s.Rec.Audit(ctx, domain.AuditLog{Actor: by, Action: "authority.rates_changed", Entity: "rules", EntityID: "authority", Details: map[string]any{"currencies": cs, "window_days": m.SplitWindowDays}})
	}
	return nil
}

func countIssues(is []policy.AuthorityIssue, sev policy.IssueSeverity) int {
	n := 0
	for _, i := range is {
		if i.Severity == sev {
			n++
		}
	}
	return n
}

// Authority is the matrix stored today (nil when none).
func (s *SoD) Authority(ctx context.Context) *policy.AuthorityMatrix {
	if s.Store == nil {
		return nil
	}
	st, err := s.Store.GetOrgSettings(ctx, s.org(ctx))
	if err != nil || st.Rules.Governance == nil {
		return nil
	}
	return st.Rules.Governance.Authority
}

// OrgCurrency is the currency of the organization's amounts ("" when the rules cannot be read).
func (s *SoD) OrgCurrency(ctx context.Context) string {
	if s.Store == nil {
		return ""
	}
	st, err := s.Store.GetOrgSettings(ctx, s.org(ctx))
	if err != nil || st.Rules.Governance == nil {
		return ""
	}
	return st.Rules.Governance.OrgCurrency()
}
