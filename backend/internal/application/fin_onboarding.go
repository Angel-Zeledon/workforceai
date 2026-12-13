package application

import (
	"context"
	"fmt"
	"strings"
	"time"

	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/finrules"
	"aiworkforce/backend/internal/policy"
)

// Client onboarding (audit 2026-12-09, «Alta de cliente»). A client is invoiced only when, on record:
//
//   - the screening against sanctions and PEP lists is done and clean (or a person from compliance reviewed the
//     coincidence, or accepted in writing to work without a list), and it is not overdue for its periodic review;
//   - the fiscal data passed the format validation of its country (Mexico: RFC, name, regime and postal code of the
//     CFDI 4.0; format only: it never queries the SAT);
//   - a person of finance, other than who registered the client, approved a credit limit.
//
// The lists are the ones the company loads (or its own connector behind finrules.Screener): there is no live list
// here, and without one the screening says «sin verificar», never «sin coincidencias».

// Screening is the screening state of a client.
type Screening struct {
	finrules.Result
	NextReview time.Time `json:"next_review"`
	// Resolution is what a person decided about a coincidence («cleared», «blocked») or about the lack of a list
	// («accepted_unverified»).
	Resolution *ScreenResolution `json:"resolution,omitempty"`
}

// ScreenResolution is a person's decision on a screening.
type ScreenResolution struct {
	Decision string    `json:"decision"`
	By       string    `json:"by"`
	Note     string    `json:"note"`
	At       time.Time `json:"at"`
}

// CreditLimit is the approved credit of a client.
type CreditLimit struct {
	Amount     float64   `json:"amount"`
	Currency   string    `json:"currency"`
	ApprovedBy string    `json:"approved_by"`
	ApprovedAt time.Time `json:"approved_at"`
}

// FiscalRecord is the fiscal validation stored for a client.
type FiscalRecord struct {
	finrules.FiscalResult
	CheckedAt time.Time `json:"checked_at"`
	Country   string    `json:"country"`
}

// Customer is a client as the onboarding controls know it.
type Customer struct {
	Key          string        `json:"key"`
	Name         string        `json:"name"`
	Country      string        `json:"country,omitempty"` // ISO 3166-1 alpha-2
	TaxID        string        `json:"tax_id,omitempty"`
	RegisteredBy string        `json:"registered_by,omitempty"`
	RegisteredAt time.Time     `json:"registered_at"`
	Related      []string      `json:"related,omitempty"` // beneficial owners and representatives, also screened
	Fiscal       *FiscalRecord `json:"fiscal,omitempty"`
	Screening    *Screening    `json:"screening,omitempty"`
	Credit       *CreditLimit  `json:"credit,omitempty"`
	HighRisk     bool          `json:"high_risk,omitempty"`
}

// Readiness says what is missing before the first invoice, in plain words.
type Readiness struct {
	Ready bool `json:"ready"`
	// Missing are codes (screening_none, screening_match, screening_blocked, screening_unverified, screening_overdue,
	// fiscal_none, fiscal_errors, credit_none): the screens translate them; MissingText says them in plain Spanish
	// for agents, approvals and the audit.
	Missing []string `json:"missing,omitempty"`
}

type customers struct {
	ByKey map[string]*Customer `json:"by_key"`
}

func (c *customers) ensure() {
	if c.ByKey == nil {
		c.ByKey = map[string]*Customer{}
	}
}

func custKey(name string) string { return policy.SupplierKey(name) }

// find looks a client up by name (without legal suffix) or by tax id.
func (c *customers) find(name, taxID string) *Customer {
	if k := custKey(name); k != "" {
		if cu := c.ByKey[k]; cu != nil {
			return cu
		}
	}
	if t := strings.ToLower(digitsAndLetters(taxID)); t != "" {
		for _, cu := range c.ByKey {
			if strings.ToLower(digitsAndLetters(cu.TaxID)) == t {
				return cu
			}
		}
	}
	return nil
}

func digitsAndLetters(s string) string {
	var b strings.Builder
	for _, r := range strings.ToLower(s) {
		if (r >= '0' && r <= '9') || (r >= 'a' && r <= 'z') {
			b.WriteRune(r)
		}
	}
	return b.String()
}

// CustomerInput is what registers a client.
type CustomerInput struct {
	Name    string
	Country string
	TaxID   string
	Related []string
}

// RegisterCustomer registers (or updates the name data of) a client. Who registers it carries the duty of the
// customer master: they will not be the one who approves its credit.
func (s *SoD) RegisterCustomer(ctx context.Context, in CustomerInput, by string) (Customer, error) {
	name := strings.TrimSpace(in.Name)
	if len([]rune(name)) < 2 {
		return Customer{}, fmt.Errorf("%w: el cliente necesita un nombre", domain.ErrInvalid)
	}
	var st customers
	var out Customer
	err := s.finUpdate(ctx, scopeCustomers, &st, func() error {
		st.ensure()
		cu := st.find(name, in.TaxID)
		if cu == nil {
			cu = &Customer{Key: custKey(name), Name: name, RegisteredBy: PersonID(by), RegisteredAt: s.now()}
			st.ByKey[cu.Key] = cu
		}
		if in.Country != "" {
			cu.Country = strings.ToUpper(strings.TrimSpace(in.Country))
		}
		if in.TaxID != "" {
			cu.TaxID = strings.TrimSpace(in.TaxID)
		}
		if len(in.Related) > 0 {
			cu.Related = uniqueNames(append(cu.Related, in.Related...))
		}
		out = *cu
		return nil
	})
	if err != nil {
		return Customer{}, err
	}
	s.Note(ctx, by, policy.Classification{Duty: policy.DutyCustomerMaster, Subjects: []string{"customer:" + out.Key}}, "customer:"+out.Key, "customer.register")
	s.audit(ctx, by, "customer.registered", "customer", out.Key, map[string]any{"country": out.Country})
	return out, nil
}

func uniqueNames(in []string) []string {
	seen := map[string]bool{}
	var out []string
	for _, v := range in {
		v = strings.TrimSpace(v)
		if k := finrules.Fold(v); k != "" && !seen[k] {
			seen[k] = true
			out = append(out, v)
		}
	}
	return out
}

// Customers lists the clients the controls know.
func (s *SoD) Customers(ctx context.Context) []Customer {
	var st customers
	s.finRead(ctx, scopeCustomers, &st)
	out := make([]Customer, 0, len(st.ByKey))
	for _, c := range st.ByKey {
		out = append(out, *c)
	}
	sortCustomers(out)
	return out
}

func sortCustomers(c []Customer) {
	for i := 1; i < len(c); i++ {
		for j := i; j > 0 && c[j].Key < c[j-1].Key; j-- {
			c[j], c[j-1] = c[j-1], c[j]
		}
	}
}

// CustomerByName finds one client.
func (s *SoD) CustomerByName(ctx context.Context, name string) (Customer, bool) {
	var st customers
	s.finRead(ctx, scopeCustomers, &st)
	if c := st.find(name, ""); c != nil {
		return *c, true
	}
	return Customer{}, false
}

// CheckFiscal validates the fiscal data of a client and stores the answer. Only Mexico has a format validation; for
// another country the check only asks for a tax id and says plainly that nothing else was checked.
func (s *SoD) CheckFiscal(ctx context.Context, name string, in finrules.MXFiscal, country, by string) (FiscalRecord, error) {
	var st customers
	var rec FiscalRecord
	err := s.finUpdate(ctx, scopeCustomers, &st, func() error {
		st.ensure()
		cu := st.find(name, in.RFC)
		if cu == nil {
			return fmt.Errorf("%w: ese cliente no está dado de alta", domain.ErrNotFound)
		}
		if country == "" {
			country = cu.Country
		}
		country = strings.ToUpper(strings.TrimSpace(country))
		if country == "" {
			country = "MX"
		}
		cu.Country = country
		if country == "MX" {
			rec = FiscalRecord{FiscalResult: finrules.ValidateMX(in), Country: country}
		} else {
			r := finrules.FiscalResult{Level: finrules.FiscalLevel, Valid: strings.TrimSpace(in.RFC) != "", Disclaimer: "Solo se comprobó que hay un identificador fiscal; no se validó su formato ni se consultó a la autoridad fiscal de " + country + ".", DisclaimerCode: "id_presence_only"}
			if !r.Valid {
				r.Problems = []string{"Falta la identificación fiscal del cliente."}
			}
			rec = FiscalRecord{FiscalResult: r, Country: country}
		}
		rec.CheckedAt = s.now()
		cu.Fiscal = &rec
		if strings.TrimSpace(in.RFC) != "" {
			cu.TaxID = strings.TrimSpace(in.RFC)
		}
		return nil
	})
	if err == nil {
		s.audit(ctx, by, "customer.fiscal_checked", "customer", custKey(name), map[string]any{"valid": rec.Valid, "level": rec.Level, "country": rec.Country})
	}
	return rec, err
}

// listScreener serves the lists the company loaded.
func (s *SoD) screener(ctx context.Context) finrules.Screener {
	if s.Screener != nil {
		return s.Screener
	}
	var lists []finrules.List
	s.finRead(ctx, scopeScreenLists, &lists)
	return finrules.LocalScreener{Lists: lists, Now: s.now}
}

// Screening lists the lists the company loaded (without their entries).
func (s *SoD) ScreeningLists(ctx context.Context) []finrules.ListInfo {
	var lists []finrules.List
	s.finRead(ctx, scopeScreenLists, &lists)
	out := make([]finrules.ListInfo, 0, len(lists))
	for _, l := range lists {
		out = append(out, finrules.ListInfo{Name: l.Name, Kind: l.Kind, Version: l.Version, Test: l.Test})
	}
	return out
}

// SetScreeningLists replaces the lists the company screens against.
func (s *SoD) SetScreeningLists(ctx context.Context, lists []finrules.List, by string) error {
	for i := range lists {
		lists[i].Name = strings.TrimSpace(lists[i].Name)
		if lists[i].Name == "" || (lists[i].Kind != finrules.KindSanctions && lists[i].Kind != finrules.KindPEP) {
			return fmt.Errorf("%w: cada lista necesita un nombre y ser de sanciones o de personas expuestas políticamente", domain.ErrInvalid)
		}
		if lists[i].Version == "" {
			lists[i].Version = s.now().Format("2006-01-02")
		}
		if lists[i].LoadedAt.IsZero() {
			lists[i].LoadedAt = s.now()
		}
	}
	var cur []finrules.List
	if err := s.finUpdate(ctx, scopeScreenLists, &cur, func() error { cur = lists; return nil }); err != nil {
		return err
	}
	s.audit(ctx, by, "screening.lists_loaded", "screening", "lists", map[string]any{"lists": len(lists)})
	return nil
}

// ScreenCustomer screens a client (and the persons related to it) now, stores the result and schedules the next
// review. A previous decision of a person is kept only when the result is the same kind of result.
func (s *SoD) ScreenCustomer(ctx context.Context, name, by string) (Screening, error) {
	cu, ok := s.CustomerByName(ctx, name)
	if !ok {
		return Screening{}, fmt.Errorf("%w: ese cliente no está dado de alta", domain.ErrNotFound)
	}
	names := append([]string{cu.Name}, cu.Related...)
	res, err := s.screener(ctx).Screen(ctx, finrules.Subject{Names: names, TaxID: cu.TaxID})
	if err != nil {
		return Screening{}, fmt.Errorf("%w: no se pudo consultar la lista de sanciones; vuelve a intentarlo o avisa a TI", domain.ErrConflict)
	}
	cfg := s.FinConfig(ctx)
	var st customers
	var out Screening
	err = s.finUpdate(ctx, scopeCustomers, &st, func() error {
		st.ensure()
		c := st.ByKey[cu.Key]
		if c == nil {
			return fmt.Errorf("%w: ese cliente no está dado de alta", domain.ErrNotFound)
		}
		sc := &Screening{Result: res, NextReview: s.now().AddDate(0, 0, cfg.rescreenDays(c.HighRisk || res.Status == finrules.ScreenMatch))}
		// a person's earlier decision on the same kind of answer stands until the next review
		if prev := c.Screening; prev != nil && prev.Resolution != nil {
			if (prev.Resolution.Decision == finrules.ScreenCleared && res.Status == finrules.ScreenMatch && sameHits(prev.Hits, res.Hits)) ||
				(prev.Resolution.Decision == finrules.ScreenAccepted && res.Status == finrules.ScreenUnverified) {
				sc.Resolution = prev.Resolution
			}
		}
		if res.Status == finrules.ScreenMatch {
			c.HighRisk = true
		}
		c.Screening = sc
		out = *sc
		return nil
	})
	if err == nil {
		s.audit(ctx, by, "customer.screened", "customer", cu.Key, map[string]any{"status": out.Status, "hits": len(out.Hits), "lists": len(out.Lists), "source": out.Source})
	}
	return out, err
}

func sameHits(a, b []finrules.Hit) bool {
	if len(a) != len(b) {
		return false
	}
	set := map[string]bool{}
	for _, h := range a {
		set[h.List+"|"+h.Entry+"|"+h.Matched] = true
	}
	for _, h := range b {
		if !set[h.List+"|"+h.Entry+"|"+h.Matched] {
			return false
		}
	}
	return true
}

// MinScreenNote is the shortest reason of a person who decides on a screening.
const MinScreenNote = 10

// ResolveScreening records what a person from compliance decides: «cleared» (the coincidence is not this client),
// «blocked» (it is), or «accepted_unverified» (work without a list, in writing). Never the one who registered the
// client; the caller checks the function of compliance.
func (s *SoD) ResolveScreening(ctx context.Context, name, decision, note, by string, authorized bool) (Screening, error) {
	if !authorized {
		s.audit(ctx, by, "screening.resolve_refused", "customer", custKey(name), map[string]any{"reason": "not_authorized"})
		return Screening{}, fmt.Errorf("%w: solo quien tiene la función de cumplimiento decide sobre una coincidencia o acepta trabajar sin lista", domain.ErrForbidden)
	}
	note = strings.TrimSpace(note)
	if len([]rune(note)) < MinScreenNote {
		return Screening{}, fmt.Errorf("%w: deja por escrito el motivo de tu decisión (al menos %d letras)", domain.ErrInvalid, MinScreenNote)
	}
	switch decision {
	case finrules.ScreenCleared, finrules.ScreenBlocked, finrules.ScreenAccepted:
	default:
		return Screening{}, fmt.Errorf("%w: la decisión debe ser descartar la coincidencia, confirmarla o aceptar trabajar sin lista", domain.ErrInvalid)
	}
	var st customers
	var out Screening
	err := s.finUpdate(ctx, scopeCustomers, &st, func() error {
		st.ensure()
		c := st.find(name, "")
		if c == nil || c.Screening == nil {
			return fmt.Errorf("%w: ese cliente aún no tiene una revisión de listas", domain.ErrNotFound)
		}
		if c.RegisteredBy != "" && c.RegisteredBy == PersonID(by) {
			return fmt.Errorf("%w: quien dio de alta al cliente no decide sobre su revisión de sanciones", domain.ErrForbidden)
		}
		switch {
		case decision == finrules.ScreenAccepted && c.Screening.Status != finrules.ScreenUnverified:
			return fmt.Errorf("%w: solo se puede aceptar trabajar sin lista cuando la revisión quedó sin verificar", domain.ErrInvalid)
		case decision != finrules.ScreenAccepted && c.Screening.Status != finrules.ScreenMatch:
			return fmt.Errorf("%w: no hay una coincidencia que decidir", domain.ErrInvalid)
		}
		c.Screening.Resolution = &ScreenResolution{Decision: decision, By: PersonID(by), Note: note, At: s.now()}
		out = *c.Screening
		return nil
	})
	if err == nil {
		s.audit(ctx, by, "customer.screening_resolved", "customer", custKey(name), map[string]any{"decision": decision})
	}
	return out, err
}

// ApproveCredit records the credit limit a person of finance approves for a client. Never the person who registered
// the client (sales) nor an agent; the caller checks the function of finance. A person of finance who is also the
// one who set the limit through a tool is refused too by the matrix of incompatible functions.
func (s *SoD) ApproveCredit(ctx context.Context, name string, amount float64, currency, by string, authorized bool) (CreditLimit, error) {
	if !authorized {
		s.audit(ctx, by, "customer.credit_refused", "customer", custKey(name), map[string]any{"reason": "not_authorized"})
		return CreditLimit{}, fmt.Errorf("%w: solo una persona de finanzas o crédito aprueba un límite de crédito", domain.ErrForbidden)
	}
	if PersonID(by) == "" {
		return CreditLimit{}, fmt.Errorf("%w: un límite de crédito solo lo aprueba una persona", domain.ErrForbidden)
	}
	if amount <= 0 {
		return CreditLimit{}, fmt.Errorf("%w: el límite de crédito debe ser mayor que cero", domain.ErrInvalid)
	}
	currency = strings.ToUpper(strings.TrimSpace(currency))
	if currency == "" {
		return CreditLimit{}, fmt.Errorf("%w: indica la moneda del límite de crédito", domain.ErrInvalid)
	}
	var st customers
	var out CreditLimit
	err := s.finUpdate(ctx, scopeCustomers, &st, func() error {
		st.ensure()
		c := st.find(name, "")
		if c == nil {
			return fmt.Errorf("%w: ese cliente no está dado de alta", domain.ErrNotFound)
		}
		if c.RegisteredBy != "" && c.RegisteredBy == PersonID(by) {
			return fmt.Errorf("%w: quien dio de alta al cliente no aprueba su crédito: lo debe aprobar otra persona", domain.ErrForbidden)
		}
		c.Credit = &CreditLimit{Amount: amount, Currency: currency, ApprovedBy: PersonID(by), ApprovedAt: s.now()}
		out = *c.Credit
		return nil
	})
	if err != nil {
		return CreditLimit{}, err
	}
	// the matrix: whoever worked the customer master (here or by a tool) cannot approve its credit
	if c, ok := s.CustomerByName(ctx, name); ok {
		if conf, bad := s.priorDuty(ctx, PersonID(by), policy.DutyCreditApprove, "customer:"+c.Key); bad {
			s.finUpdate(ctx, scopeCustomers, &st, func() error { // take the approval back
				st.ensure()
				if cc := st.find(name, ""); cc != nil {
					cc.Credit = nil
				}
				return nil
			})
			s.audit(ctx, by, "approval.incompatible_duty", "customer", c.Key, map[string]any{"prior": conf.Prior, "now": conf.Now})
			return CreditLimit{}, fmt.Errorf("%w: %s", domain.ErrForbidden, conf.Words())
		}
	}
	s.audit(ctx, by, "customer.credit_approved", "customer", custKey(name), map[string]any{"amount": amount, "currency": currency})
	return out, nil
}

// priorDuty says whether the person did, on the subject, a function incompatible with `now`.
func (s *SoD) priorDuty(ctx context.Context, person string, now policy.Duty, subject string) (SoDConflict, bool) {
	if s.mode(ctx, s.org(ctx)) == policy.SoDOff {
		return SoDConflict{}, false
	}
	s.mu.Lock()
	defer s.mu.Unlock()
	var st dutyState
	if err := s.load(ctx, s.org(ctx), scopeSoDDuties, &st); err != nil {
		return SoDConflict{}, false
	}
	for _, r := range st.Records {
		if r.Person == person && r.Duty != "" && policy.Incompatible(r.Duty, now) && policy.OverlapSubjects(r.Subjects, []string{subject}) {
			return SoDConflict{Mode: policy.SoDBlock, Person: person, Prior: r.Duty, Now: now}, true
		}
	}
	return SoDConflict{}, false
}

// Readiness says what a client still needs before its first invoice.
func (s *SoD) Readiness(ctx context.Context, c Customer) Readiness {
	var miss []string
	now := s.now()
	switch {
	case c.Screening == nil:
		miss = append(miss, "screening_none")
	default:
		sc := c.Screening
		resolved := sc.Resolution
		switch {
		case sc.Status == finrules.ScreenMatch && (resolved == nil || resolved.Decision != finrules.ScreenCleared):
			if resolved != nil && resolved.Decision == finrules.ScreenBlocked {
				miss = append(miss, "screening_blocked")
			} else {
				miss = append(miss, "screening_match")
			}
		case sc.Status == finrules.ScreenUnverified && (resolved == nil || resolved.Decision != finrules.ScreenAccepted):
			miss = append(miss, "screening_unverified")
		}
		if now.After(sc.NextReview) {
			miss = append(miss, "screening_overdue")
		}
	}
	if c.Fiscal == nil {
		miss = append(miss, "fiscal_none")
	} else if !c.Fiscal.Valid {
		miss = append(miss, "fiscal_errors")
	}
	if c.Credit == nil || c.Credit.Amount <= 0 {
		miss = append(miss, "credit_none")
	}
	return Readiness{Ready: len(miss) == 0, Missing: miss}
}

// RescreenDue screens again every client whose periodic review is due (or never happened). It returns how many it
// screened. A review that fails leaves the client overdue, which keeps its invoices blocked.
func (s *SoD) RescreenDue(ctx context.Context, by string) int {
	n := 0
	for _, c := range s.Customers(ctx) {
		if c.Screening == nil || s.now().After(c.Screening.NextReview) {
			if _, err := s.ScreenCustomer(ctx, c.Name, by); err == nil {
				n++
			}
		}
	}
	return n
}

// invoiceGuard refuses to issue an invoice to a client that is not ready.
func (s *SoD) invoiceGuard(ctx context.Context, agent domain.Agent, tr ToolRequest) FinDecision {
	if finrules.IsReadAction(tr.Action) || !finrules.IsInvoiceIssue(tr.Tool, tr.Action) {
		return FinDecision{}
	}
	names := strArgs(tr.Args, customerFieldKeys)
	taxes := strArgs(tr.Args, taxFieldKeys)
	if len(names) == 0 && len(taxes) == 0 {
		return finAsk("onboarding.unknown_customer", "La factura no dice a qué cliente se emite: una persona la revisa antes de emitirla.")
	}
	var st customers
	s.finRead(ctx, scopeCustomers, &st)
	found := map[string]*Customer{}
	label := ""
	if len(names) > 0 {
		label = names[0]
	} else {
		label = taxes[0]
	}
	for _, n := range names {
		if c := st.find(n, ""); c != nil {
			found[c.Key] = c
		}
	}
	for _, t := range taxes {
		if c := st.find("", t); c != nil {
			found[c.Key] = c
		}
	}
	if len(found) == 0 {
		return finDeny("onboarding.no_customer", fmt.Sprintf("«%s» no tiene el alta de cliente completa: falta la revisión de sanciones, los datos fiscales y un límite de crédito aprobado antes de la primera factura.", label))
	}
	d := FinDecision{}
	for _, c := range found {
		if r := s.Readiness(ctx, *c); !r.Ready {
			d = d.merge(finDeny("onboarding.not_ready", fmt.Sprintf("No se puede facturar a %s todavía. %s", c.Name, MissingText(r.Missing, *c))))
		} else if amt, ok := numArg(tr.Args, "amount", "total", "importe", "monto", "valor", "grand_total"); ok && amt > c.Credit.Amount {
			d = d.merge(finAsk("onboarding.over_limit", fmt.Sprintf("La factura (%.2f) supera el límite de crédito aprobado de %s (%.2f %s): una persona de finanzas decide.", amt, c.Name, c.Credit.Amount, c.Credit.Currency)))
		}
	}
	if d.Effect != "" {
		s.audit(ctx, agent.ID, "onboarding.invoice_guarded", "tool", tr.Tool+"."+tr.Action, map[string]any{"effect": d.Effect, "rule_id": d.RuleID})
	}
	return d
}

var customerFieldKeys = map[string]bool{"customer": true, "customer_name": true, "client": true, "client_name": true, "cliente": true, "nombre_cliente": true,
	"razon_social": true, "receptor": true, "receptor_nombre": true, "nombre_receptor": true, "bill_to": true, "nome_cliente": true, "cliente_nome": true, "receptor_name": true}

var taxFieldKeys = map[string]bool{"rfc": true, "tax_id": true, "receptor_rfc": true, "rfc_receptor": true, "nit": true, "ruc": true, "cuit": true, "cnpj": true, "vat": true, "vat_id": true, "ein": true}

var missingText = map[string]string{
	"screening_none":       "Falta la revisión contra listas de sanciones y de personas expuestas políticamente.",
	"screening_blocked":    "Cumplimiento confirmó una coincidencia en una lista de sanciones: no se factura a este cliente.",
	"screening_match":      "Hay una coincidencia en una lista de sanciones o de personas expuestas políticamente: cumplimiento debe revisarla.",
	"screening_unverified": "La revisión de sanciones quedó sin verificar (no hay una lista cargada): cumplimiento debe cargar una lista o aceptar por escrito trabajar sin ella.",
	"screening_overdue":    "La revisión periódica de sanciones está vencida: hay que repetirla.",
	"fiscal_none":          "Faltan los datos fiscales validados.",
	"fiscal_errors":        "Los datos fiscales tienen errores.",
	"credit_none":          "Falta el límite de crédito aprobado por una persona de finanzas.",
}

// MissingText says the readiness codes in plain Spanish (for an agent, an approval or the audit); the screens use the
// codes instead and write them in the language of the person.
func MissingText(codes []string, c Customer) string {
	var out []string
	for _, code := range codes {
		t := missingText[code]
		if code == "fiscal_errors" && c.Fiscal != nil {
			t = "Los datos fiscales tienen errores: " + strings.Join(c.Fiscal.Problems, " ")
		}
		if t != "" {
			out = append(out, t)
		}
	}
	return strings.Join(out, " ")
}

// Public is the client as the screens receive it: the fiscal result carries codes, not Spanish sentences.
func (c Customer) Public() Customer {
	if c.Fiscal != nil {
		f := *c.Fiscal
		f.FiscalResult = f.FiscalResult.Public()
		c.Fiscal = &f
	}
	return c
}

// Public is the fiscal record as the screens receive it.
func (f FiscalRecord) Public() FiscalRecord {
	f.FiscalResult = f.FiscalResult.Public()
	return f
}
