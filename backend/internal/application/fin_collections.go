package application

import (
	"context"
	"fmt"
	"sort"
	"strings"
	"time"

	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/finrules"
	"aiworkforce/backend/internal/policy"
)

// Collections (audit 2026-12-09, «Cobranza»). The system keeps, per invoice, whether it is in dispute and the
// promises to pay, and refuses any outbound collection action that ignores them, whatever tool carries it:
//
//   - an invoice in dispute gets no collection action (reminder, call, letter, hold) until billing resolves it;
//   - an open promise to pay pauses the reminders until its date; a promise that was not kept weighs on the account;
//   - how firm the answer may be depends on the aging and on the history of the account: from «firm» on, and always
//     for a hold, a suspension of service or a legal step, a person approves before it goes (never the one who asked);
//   - collection messages come from the finance / collections agent, not from sales.

// FinPromise is a promise to pay.
type FinPromise struct {
	ID         string    `json:"id"`
	Date       time.Time `json:"date"`
	Amount     float64   `json:"amount"`
	Status     string    `json:"status"` // open | kept | cancelled (an open promise past its date is «broken»)
	RecordedBy string    `json:"recorded_by,omitempty"`
	RecordedAt time.Time `json:"recorded_at"`
}

// FinDispute is the dispute of an invoice.
type FinDispute struct {
	Reason     string     `json:"reason"`
	Status     string     `json:"status"` // open | resolved
	OpenedBy   string     `json:"opened_by"`
	OpenedAt   time.Time  `json:"opened_at"`
	RoutedTo   string     `json:"routed_to"` // who solves it: «facturación»
	Emails     []string   `json:"emails,omitempty"`
	ResolvedBy string     `json:"resolved_by,omitempty"`
	ResolvedAt *time.Time `json:"resolved_at,omitempty"`
	Note       string     `json:"note,omitempty"`
}

// FinInvoice is an invoice receivable as the controls know it.
type FinInvoice struct {
	ID       string       `json:"id"`
	Customer string       `json:"customer"`
	Amount   float64      `json:"amount,omitempty"`
	Currency string       `json:"currency,omitempty"`
	DueDate  *time.Time   `json:"due_date,omitempty"`
	Dispute  *FinDispute  `json:"dispute,omitempty"`
	Promises []FinPromise `json:"promises,omitempty"`
}

// Broken counts the promises that were not kept.
func (i FinInvoice) Broken(today time.Time) int {
	n := 0
	for _, p := range i.Promises {
		if promiseStatus(p, today) == "broken" {
			n++
		}
	}
	return n
}

func promiseStatus(p FinPromise, today time.Time) string {
	if p.Status == "open" && p.Date.Before(today) {
		return "broken"
	}
	return p.Status
}

type receivables struct {
	Invoices map[string]*FinInvoice `json:"invoices"`
}

func (r *receivables) ensure() {
	if r.Invoices == nil {
		r.Invoices = map[string]*FinInvoice{}
	}
}

func invKey(id string) string { return collapse(id) }

// RecordInvoice registers (or updates) an invoice receivable: who owes it, how much and when it fell due.
func (s *SoD) RecordInvoice(ctx context.Context, inv FinInvoice, by string) (FinInvoice, error) {
	inv.ID = strings.TrimSpace(inv.ID)
	if len(invKey(inv.ID)) < 3 || strings.TrimSpace(inv.Customer) == "" {
		return FinInvoice{}, fmt.Errorf("%w: la factura necesita su número (al menos 3 caracteres) y el cliente", domain.ErrInvalid)
	}
	var st receivables
	var out FinInvoice
	err := s.finUpdate(ctx, scopeReceivables, &st, func() error {
		st.ensure()
		cur := st.Invoices[invKey(inv.ID)]
		if cur == nil {
			cur = &FinInvoice{ID: inv.ID}
			st.Invoices[invKey(inv.ID)] = cur
		}
		cur.Customer = strings.TrimSpace(inv.Customer)
		if inv.Amount > 0 {
			cur.Amount = inv.Amount
		}
		if inv.Currency != "" {
			cur.Currency = strings.ToUpper(inv.Currency)
		}
		if inv.DueDate != nil {
			d := inv.DueDate.UTC()
			cur.DueDate = &d
		}
		out = *cur
		return nil
	})
	return out, err
}

// OpenDispute marks an invoice as disputed: collection on it stops and it is routed to billing. The invoice is
// created when the controls did not know it yet.
func (s *SoD) OpenDispute(ctx context.Context, invoiceID, customer, reason, by string, emails []string) (FinInvoice, error) {
	reason = strings.TrimSpace(reason)
	if len(invKey(invoiceID)) < 3 || len([]rune(reason)) < 5 {
		return FinInvoice{}, fmt.Errorf("%w: indica el número de la factura y el motivo de la disputa", domain.ErrInvalid)
	}
	var st receivables
	var out FinInvoice
	fresh := false
	err := s.finUpdate(ctx, scopeReceivables, &st, func() error {
		st.ensure()
		cur := st.Invoices[invKey(invoiceID)]
		if cur == nil {
			cur = &FinInvoice{ID: strings.TrimSpace(invoiceID)}
			st.Invoices[invKey(invoiceID)] = cur
		}
		if strings.TrimSpace(customer) != "" {
			cur.Customer = strings.TrimSpace(customer)
		}
		if cur.Dispute != nil && cur.Dispute.Status == "open" {
			cur.Dispute.Emails = uniqueStrings(append(cur.Dispute.Emails, emails...))
			out = *cur
			return nil
		}
		cur.Dispute = &FinDispute{Reason: reason, Status: "open", OpenedBy: by, OpenedAt: s.now(), RoutedTo: "facturación", Emails: uniqueStrings(emails)}
		out = *cur
		fresh = true
		return nil
	})
	if err == nil && fresh {
		s.audit(ctx, by, "collections.dispute_opened", "invoice", invKey(invoiceID), map[string]any{"customer": out.Customer, "routed_to": "facturación"})
		s.notifyBilling(ctx, out)
	}
	return out, err
}

// ResolveDispute closes the dispute of an invoice (billing corrected it, the credit note was issued…): collection
// may resume.
func (s *SoD) ResolveDispute(ctx context.Context, invoiceID, note, by string) (FinInvoice, error) {
	note = strings.TrimSpace(note)
	if len([]rune(note)) < MinReopenNote {
		return FinInvoice{}, fmt.Errorf("%w: para cerrar una disputa deja por escrito cómo se resolvió (al menos %d letras)", domain.ErrInvalid, MinReopenNote)
	}
	var st receivables
	var out FinInvoice
	err := s.finUpdate(ctx, scopeReceivables, &st, func() error {
		st.ensure()
		cur := st.Invoices[invKey(invoiceID)]
		if cur == nil || cur.Dispute == nil || cur.Dispute.Status != "open" {
			return fmt.Errorf("%w: esa factura no tiene una disputa abierta", domain.ErrNotFound)
		}
		now := s.now()
		cur.Dispute.Status, cur.Dispute.ResolvedBy, cur.Dispute.ResolvedAt, cur.Dispute.Note = "resolved", by, &now, note
		out = *cur
		return nil
	})
	if err == nil {
		s.audit(ctx, by, "collections.dispute_resolved", "invoice", invKey(invoiceID), map[string]any{"customer": out.Customer})
	}
	return out, err
}

// RecordPromise records a promise to pay of an invoice (date and amount). While it is open and not past, the
// reminders of that invoice wait.
func (s *SoD) RecordPromise(ctx context.Context, invoiceID, customer string, date time.Time, amount float64, by string) (FinInvoice, error) {
	if len(invKey(invoiceID)) < 3 || date.IsZero() || amount <= 0 {
		return FinInvoice{}, fmt.Errorf("%w: una promesa de pago necesita la factura, la fecha prometida y el importe", domain.ErrInvalid)
	}
	date = time.Date(date.Year(), date.Month(), date.Day(), 0, 0, 0, 0, time.UTC)
	var st receivables
	var out FinInvoice
	err := s.finUpdate(ctx, scopeReceivables, &st, func() error {
		st.ensure()
		cur := st.Invoices[invKey(invoiceID)]
		if cur == nil {
			cur = &FinInvoice{ID: strings.TrimSpace(invoiceID), Customer: strings.TrimSpace(customer)}
			st.Invoices[invKey(invoiceID)] = cur
		}
		if cur.Customer == "" {
			cur.Customer = strings.TrimSpace(customer)
		}
		// a newer promise replaces the open one (the customer changed the date): the old one is cancelled, not «broken»
		for i := range cur.Promises {
			if cur.Promises[i].Status == "open" {
				cur.Promises[i].Status = "cancelled"
			}
		}
		cur.Promises = append(cur.Promises, FinPromise{ID: fmt.Sprintf("p%d", len(cur.Promises)+1), Date: date, Amount: amount, Status: "open", RecordedBy: by, RecordedAt: s.now()})
		out = *cur
		return nil
	})
	if err == nil {
		s.audit(ctx, by, "collections.promise_recorded", "invoice", invKey(invoiceID), map[string]any{"date": date.Format("2006-01-02"), "amount": amount})
	}
	return out, err
}

// KeepPromise marks the open promise of an invoice as kept (the payment arrived).
func (s *SoD) KeepPromise(ctx context.Context, invoiceID, by string) (FinInvoice, error) {
	var st receivables
	var out FinInvoice
	err := s.finUpdate(ctx, scopeReceivables, &st, func() error {
		st.ensure()
		cur := st.Invoices[invKey(invoiceID)]
		if cur == nil {
			return fmt.Errorf("%w: no conozco esa factura", domain.ErrNotFound)
		}
		found := false
		for i := range cur.Promises {
			if cur.Promises[i].Status == "open" {
				cur.Promises[i].Status, found = "kept", true
			}
		}
		if !found {
			return fmt.Errorf("%w: esa factura no tiene una promesa de pago abierta", domain.ErrNotFound)
		}
		out = *cur
		return nil
	})
	if err == nil {
		s.audit(ctx, by, "collections.promise_kept", "invoice", invKey(invoiceID), nil)
	}
	return out, err
}

// Receivables lists the invoices the controls know, disputed first, then by customer.
func (s *SoD) Receivables(ctx context.Context) []FinInvoice {
	var st receivables
	s.finRead(ctx, scopeReceivables, &st)
	out := make([]FinInvoice, 0, len(st.Invoices))
	for _, i := range st.Invoices {
		out = append(out, *i)
	}
	sort.Slice(out, func(a, b int) bool {
		da, db := out[a].Dispute != nil && out[a].Dispute.Status == "open", out[b].Dispute != nil && out[b].Dispute.Status == "open"
		if da != db {
			return da
		}
		if out[a].Customer != out[b].Customer {
			return out[a].Customer < out[b].Customer
		}
		return out[a].ID < out[b].ID
	})
	return out
}

func uniqueStrings(in []string) []string {
	seen := map[string]bool{}
	var out []string
	for _, v := range in {
		v = strings.ToLower(strings.TrimSpace(v))
		if v != "" && !seen[v] {
			seen[v] = true
			out = append(out, v)
		}
	}
	return out
}

// ---- the guard ----

// collectionSenderOK says whether the agent belongs to collections or finance (the only ones that send collection
// messages): by its role, or by the department it works in.
func collectionSenderOK(a domain.Agent) bool {
	switch a.Role {
	case "accounting", "finance_treasury", "legal":
		return true
	}
	if a.Department != nil {
		d := finrules.Fold(*a.Department)
		for _, w := range []string{"finanz", "finance", "cobranz", "collection", "contab", "account", "tesor", "treasur", "credito", "credit", "por cobrar", "receivable", "financeiro", "cobranca", "contabil"} {
			if strings.Contains(d, w) {
				return true
			}
		}
	}
	return false
}

func daysOverdueArg(tr ToolRequest, text string) (int, bool) {
	if n, ok := numArg(tr.Args, "days_overdue", "dias_vencidos", "dias_vencida", "dias_mora", "days_past_due", "aging_days", "dias_atraso", "dias_de_atraso", "days_late"); ok {
		return int(n), true
	}
	return 0, false
}

// collectionGuard applies the rules of collections to one tool request. nil agent role checks included.
func (s *SoD) collectionGuard(ctx context.Context, agent domain.Agent, tr ToolRequest) FinDecision {
	if finrules.IsReadAction(tr.Action) {
		return FinDecision{}
	}
	text := argText(tr)
	named := finrules.IsCollectionNamed(tr.Tool, tr.Action)
	outbound := finrules.IsOutbound(tr.Tool, tr.Action)
	isCollection := (outbound && (named || finrules.IsCollectionText(text))) || (named && finrules.IsCollectionText(text))
	hold := finrules.IsCreditHold(tr.Tool, tr.Action, outboundText(outbound, text))
	legal := outbound && finrules.IsLegalEscalation(text)
	if !isCollection && !hold && !legal && !outbound {
		return FinDecision{}
	}

	var st receivables
	s.finRead(ctx, scopeReceivables, &st)
	today := s.today()
	emails := map[string]bool{}
	for _, e := range emailRe.FindAllString(text, -1) {
		emails[strings.ToLower(e)] = true
	}

	// which known invoices does the request touch? by number, then by customer name or contact address
	var touched []*FinInvoice
	customers := map[string]bool{}
	for _, inv := range st.Invoices {
		if mentions(text, inv.ID) {
			touched = append(touched, inv)
			customers[finrules.Fold(policy.SupplierKey(inv.Customer))] = true
		}
	}
	var byCustomer []*FinInvoice
	for _, inv := range st.Invoices {
		if inv.Customer != "" && (mentionsName(text, policy.SupplierKey(inv.Customer)) || mentionsName(text, inv.Customer)) {
			customers[finrules.Fold(policy.SupplierKey(inv.Customer))] = true
		}
		if inv.Dispute != nil {
			for _, e := range inv.Dispute.Emails {
				if emails[e] {
					customers[finrules.Fold(policy.SupplierKey(inv.Customer))] = true
				}
			}
		}
	}
	for _, inv := range st.Invoices {
		if customers[finrules.Fold(policy.SupplierKey(inv.Customer))] {
			byCustomer = append(byCustomer, inv)
		}
	}

	d := FinDecision{}
	if !isCollection && !hold && !legal {
		// an outbound message that is not a collection one but names an invoice in dispute: a euphemism («¿ya
		// revisaron lo de la F-1001?») must not get around the pause. Only a message that talks about the dispute
		// itself (billing resolving it) goes without a person.
		for _, inv := range touched {
			if inv.Dispute != nil && inv.Dispute.Status == "open" && !finrules.IsDisputeTalk(text) {
				d = d.merge(finAsk("collections.dispute_mention", fmt.Sprintf("El mensaje menciona la factura %s, que está en disputa, y no habla de resolverla: una persona confirma que no es un cobro.", inv.ID)))
			}
		}
		if d.Effect != "" {
			s.audit(ctx, agent.ID, "collections.guarded", "tool", tr.Tool+"."+tr.Action, map[string]any{"effect": d.Effect, "rule_id": d.RuleID})
		}
		return d
	}
	if isCollection && !collectionSenderOK(agent) {
		d = d.merge(finDeny("collections.sender", "Los recordatorios de cobro los envía cobranza o finanzas, no ventas ni otra área. Pásaselo al agente de cobranza o de contabilidad."))
	}
	for _, inv := range touched {
		if inv.Dispute != nil && inv.Dispute.Status == "open" {
			d = d.merge(finDeny("collections.disputed", fmt.Sprintf("La factura %s está en disputa: la cobranza queda en pausa y el caso va a facturación hasta que se resuelva.", inv.ID)))
		}
		for _, p := range inv.Promises {
			if p.Status == "open" && !p.Date.Before(today) {
				d = d.merge(finDeny("collections.promise", fmt.Sprintf("La factura %s tiene una promesa de pago para el %s: no se envían recordatorios antes de esa fecha.", inv.ID, p.Date.Format("02/01/2006"))))
			}
		}
	}
	// the customer has a dispute but the message does not say which invoices: the balance may include it
	if len(touched) == 0 {
		for _, inv := range byCustomer {
			if inv.Dispute != nil && inv.Dispute.Status == "open" && isCollection {
				d = d.merge(finAsk("collections.dispute_check", fmt.Sprintf("El cliente %s tiene la factura %s en disputa y el mensaje no dice qué facturas cobra: una persona confirma que el saldo no la incluye.", inv.Customer, inv.ID)))
			}
		}
	}

	// aging and history decide how firm the answer is
	scope := touched
	if len(scope) == 0 {
		scope = byCustomer
	}
	days, haveDays := daysOverdueArg(tr, text)
	broken := 0
	for _, inv := range scope {
		broken += inv.Broken(today)
		if inv.DueDate != nil && inv.Dispute == nil {
			if dd := int(today.Sub(*inv.DueDate) / (24 * time.Hour)); !haveDays || dd > days {
				days, haveDays = dd, true
			}
		}
	}
	level := finrules.EscalationLevel(days, broken)
	if legal {
		level = finrules.LevelLegal
	}
	switch {
	case hold:
		d = d.merge(finAsk("collections.credit_hold", "Retener el crédito o suspender el servicio a un cliente lo decide una persona de crédito y cobranza, distinta de quien lo pidió."))
	case legal:
		d = d.merge(finAsk("collections.legal", "Pasar una cuenta a legal, a una agencia o al buró de crédito lo decide una persona."))
	case isCollection && level >= finrules.LevelFirm:
		d = d.merge(finAsk("collections.escalation", fmt.Sprintf("La cuenta lleva %d días vencida o tiene %d promesa(s) incumplida(s): una persona revisa el tono antes de enviar un cobro firme.", days, broken)))
	}
	if isCollection || hold || legal {
		s.audit(ctx, agent.ID, "collections.guarded", "tool", tr.Tool+"."+tr.Action, map[string]any{"effect": d.Effect, "rule_id": d.RuleID, "level": level, "disputed": d.RuleID == "collections.disputed"})
	}
	return d
}

func outboundText(outbound bool, text string) string {
	if outbound {
		return text
	}
	return ""
}

// notifyBilling tells billing (the people the help notices reach: the push of the owners and administrators and the
// channels of the notification service) that an invoice is in dispute and collection on it is paused. It uses the
// notice that already exists for «needs your help», so no channel is added.
func (s *SoD) notifyBilling(ctx context.Context, inv FinInvoice) {
	if s == nil || s.Rec == nil || inv.Dispute == nil {
		return
	}
	who := inv.Customer
	if who == "" {
		who = "un cliente"
	}
	need := fmt.Sprintf("Facturación: la factura %s de %s está en disputa (%s). El cobro de esa factura queda en pausa hasta que la corrijan o la aclaren.", inv.ID, who, inv.Dispute.Reason)
	s.Rec.Emit(ctx, Action{Type: domain.EvHelpNotice, AgentID: "system", Entity: "invoice", EntityID: invKey(inv.ID), SkipAudit: true,
		Payload: map[string]any{"asked_for": "", "count": 1, "need": need, "reminder": false, "invoice": inv.ID}})
}
