// Package consumer is the flow of a complaint before a consumer authority such as PROFECO in Mexico (ventas-y-servicio.md,
// C12): register the notification, keep the fatal dates, draft the report and the settlement proposal, register every
// contact with the customer, and let nothing go out until Legal (and Finance, when money is offered) approved it.
//
// The legal deadlines are NOT codified as truth. A date copied from the notification is the date of the document; a date
// the platform computes (notification plus N business days of the department's calendar) is marked «calculada» and stays
// unverified until Legal confirms it: revisa con Legal.
package consumer

import (
	"context"
	"fmt"
	"slices"
	"sort"
	"strings"
	"time"

	"github.com/google/uuid"

	"aiworkforce/backend/internal/cases"
	"aiworkforce/backend/internal/sdoc"
)

const KindComplaint = "consumer_complaint"

// Statuses.
const (
	Received = "received"
	Drafting = "drafting"
	Approved = "approved" // Legal (and Finance) approved what goes out
	Sent     = "sent"
	Settled  = "settled"
	Closed   = "closed"
)

// FatalDate is a date that cannot be missed.
type FatalDate struct {
	Label    string `json:"label"` // audiencia, informe, respuesta
	Date     string `json:"date"`
	Computed bool   `json:"computed"` // calculated by the platform from the notification: not the document's own date
	Verified bool   `json:"verified"` // Legal confirmed it (a date copied from the document is born verified by whoever typed it)
	Note     string `json:"note,omitempty"`
}

// Contact is one contact with the customer.
type Contact struct {
	At   time.Time `json:"at"`
	By   string    `json:"by"`
	Via  string    `json:"via"`
	Note string    `json:"note"`
}

// Proposal is the settlement offered.
type Proposal struct {
	Amount     float64 `json:"amount"`
	Currency   string  `json:"currency"`
	Terms      string  `json:"terms"`
	Draft      string  `json:"draft"`
	DraftedBy  string  `json:"drafted_by"`
	LegalBy    string  `json:"legal_by,omitempty"`
	FinanceBy  string  `json:"finance_by,omitempty"`
}

// Complaint is the file of one complaint.
type Complaint struct {
	ID         string      `json:"id"`
	OfficeID   string      `json:"office_id"`
	File       string      `json:"file"` // expediente
	Authority  string      `json:"authority"`
	Customer   string      `json:"customer"`
	Claim      string      `json:"claim"`
	Claimed    float64     `json:"claimed_amount"`
	NotifiedOn string      `json:"notified_on"`
	Dates      []FatalDate `json:"dates"`
	Evidence   []string    `json:"evidence"`
	Contacts   []Contact   `json:"contacts"`
	Report     string      `json:"report_draft"`
	ReportBy   string      `json:"report_legal_by,omitempty"`
	Proposal   *Proposal   `json:"proposal,omitempty"`
	Status     string      `json:"status"`
	CaseID     string      `json:"case_id,omitempty"`
	CreatedAt  time.Time   `json:"created_at"`
}

// Service holds the rules.
type Service struct {
	Store sdoc.Store
	Now   func() time.Time
	Cal   func(ctx context.Context, org, office string) cases.Calendar
	Audit func(ctx context.Context, org, actor, action, id string, d map[string]any)
}

func (s *Service) now() time.Time {
	if s.Now != nil {
		return s.Now().UTC()
	}
	return time.Now().UTC()
}

func (s *Service) audit(ctx context.Context, org, actor, action, id string, d map[string]any) {
	if s.Audit != nil {
		s.Audit(ctx, org, actor, action, id, d)
	}
}

// RegisterInput registers a notification.
type RegisterInput struct {
	File       string   `json:"file"`
	Authority  string   `json:"authority"`
	Customer   string   `json:"customer"`
	Claim      string   `json:"claim"`
	NotifiedOn string   `json:"notified_on"`
	CaseID     string   `json:"case_id"`
	Claimed    float64  `json:"claimed_amount"`
	Hearing    string   `json:"hearing"` // dates copied from the notification ("" = not given)
	ReportDue  string   `json:"report_due"`
	ReportDays int      `json:"report_days"` // when the report date is not given: business days after the notification (0 = do not compute)
	Evidence   []string `json:"evidence"`
}

// Register opens the file of a complaint and its fatal dates.
func (s *Service) Register(ctx context.Context, org, office, actor string, in RegisterInput) (Complaint, error) {
	if strings.TrimSpace(in.File) == "" || strings.TrimSpace(in.Customer) == "" {
		return Complaint{}, sdoc.Invalid("complaint_incomplete", "Falta el número de expediente o el nombre del consumidor.")
	}
	notified, ok, err := sdoc.ParseDate(in.NotifiedOn)
	if err != nil || !ok {
		return Complaint{}, sdoc.Invalid("complaint_date", "Escribe la fecha en que se notificó la queja.")
	}
	if in.Authority == "" {
		in.Authority = "PROFECO"
	}
	c := Complaint{ID: uuid.NewString(), OfficeID: office, File: in.File, Authority: in.Authority, Customer: in.Customer, Claim: in.Claim, Claimed: in.Claimed,
		NotifiedOn: notified, Evidence: in.Evidence, Status: Received, CaseID: in.CaseID, CreatedAt: s.now()}
	addDate := func(label, v string) error {
		d, ok, err := sdoc.ParseDate(v)
		if err != nil {
			return sdoc.Invalid("complaint_date", "La fecha de «"+label+"» no se entiende.")
		}
		if ok {
			c.Dates = append(c.Dates, FatalDate{Label: label, Date: d, Verified: true, Note: "Copiada de la notificación."})
		}
		return nil
	}
	if err := addDate("Audiencia", in.Hearing); err != nil {
		return c, err
	}
	if err := addDate("Informe", in.ReportDue); err != nil {
		return c, err
	}
	hasReport := false
	for _, d := range c.Dates {
		hasReport = hasReport || d.Label == "Informe"
	}
	if !hasReport && in.ReportDays > 0 && s.Cal != nil {
		t, _ := time.Parse(sdoc.DateLayout, notified)
		due := s.Cal(ctx, org, office).AddBusinessDays(t.Add(12*time.Hour), in.ReportDays)
		c.Dates = append(c.Dates, FatalDate{Label: "Informe", Date: due.Format(sdoc.DateLayout), Computed: true,
			Note: fmt.Sprintf("Calculada: %d días hábiles después de la notificación. Revisa con Legal antes de confiar en ella.", in.ReportDays)})
	}
	if err := s.save(ctx, org, c); err != nil {
		return c, err
	}
	s.audit(ctx, org, actor, "complaint.registered", c.ID, map[string]any{"office_id": office, "file": c.File})
	return c, nil
}

func (s *Service) save(ctx context.Context, org string, c Complaint) error {
	return sdoc.PutJSON(ctx, s.Store, org, KindComplaint, c.ID, c.OfficeID, c, s.now())
}

// Get returns a complaint of the department.
func (s *Service) Get(ctx context.Context, org, office, id string) (Complaint, error) {
	c, err := sdoc.GetJSON[Complaint](ctx, s.Store, org, KindComplaint, id)
	if err != nil || c.OfficeID != office {
		return Complaint{}, sdoc.NotFound("Esa queja")
	}
	return c, nil
}

// List returns the complaints of a department.
func (s *Service) List(ctx context.Context, org, office string) ([]Complaint, error) {
	all, err := sdoc.ListJSON[Complaint](ctx, s.Store, org, KindComplaint)
	if err != nil {
		return nil, err
	}
	var out []Complaint
	for _, c := range all {
		if c.OfficeID == office {
			out = append(out, c)
		}
	}
	return out, nil
}

// VerifyDate lets Legal confirm a date (the API allows only the Legal role).
func (s *Service) VerifyDate(ctx context.Context, org, office, id, actor, label, newDate string) (Complaint, error) {
	c, err := s.Get(ctx, org, office, id)
	if err != nil {
		return c, err
	}
	for i := range c.Dates {
		if c.Dates[i].Label != label {
			continue
		}
		if newDate != "" {
			d, ok, e := sdoc.ParseDate(newDate)
			if e != nil || !ok {
				return c, sdoc.Invalid("complaint_date", "La fecha no se entiende.")
			}
			c.Dates[i].Date, c.Dates[i].Computed = d, false
		}
		c.Dates[i].Verified, c.Dates[i].Note = true, "Confirmada por Legal ("+actor+")."
		s.audit(ctx, org, actor, "complaint.date_verified", c.ID, map[string]any{"label": label})
		return c, s.save(ctx, org, c)
	}
	return c, sdoc.NotFound("Esa fecha")
}

// LogContact registers a contact with the customer.
func (s *Service) LogContact(ctx context.Context, org, office, id, actor, via, note string) (Complaint, error) {
	c, err := s.Get(ctx, org, office, id)
	if err != nil {
		return c, err
	}
	if strings.TrimSpace(note) == "" {
		return c, sdoc.Invalid("contact_note", "Anota qué se habló.")
	}
	c.Contacts = append(c.Contacts, Contact{At: s.now(), By: actor, Via: via, Note: note})
	return c, s.save(ctx, org, c)
}

// DraftReport writes the draft of the report to the authority from the file. It is a draft: it carries its own warning.
func DraftReport(c Complaint) string {
	var b strings.Builder
	fmt.Fprintf(&b, "BORRADOR — no se presenta sin la aprobación de Legal.\n\nAutoridad: %s\nExpediente: %s\nConsumidor: %s\nFecha de notificación: %s\n", c.Authority, c.File, c.Customer, c.NotifiedOn)
	for _, d := range c.Dates {
		v := ""
		if !d.Verified {
			v = " (sin confirmar por Legal)"
		}
		fmt.Fprintf(&b, "%s: %s%s\n", d.Label, d.Date, v)
	}
	fmt.Fprintf(&b, "\nHechos que reclama el consumidor:\n%s\n", c.Claim)
	if c.Claimed > 0 {
		fmt.Fprintf(&b, "Monto reclamado: %.2f\n", c.Claimed)
	}
	b.WriteString("\nContactos con el consumidor:\n")
	if len(c.Contacts) == 0 {
		b.WriteString("- (ninguno registrado)\n")
	}
	for _, x := range c.Contacts {
		fmt.Fprintf(&b, "- %s · %s: %s\n", x.At.Format("2006-01-02"), x.Via, x.Note)
	}
	b.WriteString("\nEvidencia que se anexa:\n")
	if len(c.Evidence) == 0 {
		b.WriteString("- (sin evidencia cargada)\n")
	}
	for _, e := range c.Evidence {
		fmt.Fprintf(&b, "- %s\n", e)
	}
	b.WriteString("\nPosición de la empresa: [Legal completa aquí la posición y los fundamentos]\n")
	return b.String()
}

// DraftReportFor stores the report draft in the file.
func (s *Service) DraftReportFor(ctx context.Context, org, office, id, actor string) (Complaint, error) {
	c, err := s.Get(ctx, org, office, id)
	if err != nil {
		return c, err
	}
	c.Report, c.ReportBy = DraftReport(c), ""
	if c.Status == Received {
		c.Status = Drafting
	}
	return c, s.save(ctx, org, c)
}

// Propose stores a settlement proposal draft. Money in it needs Legal AND Finance; no money needs Legal only.
func (s *Service) Propose(ctx context.Context, org, office, id, actor string, amount float64, currency, terms string) (Complaint, error) {
	c, err := s.Get(ctx, org, office, id)
	if err != nil {
		return c, err
	}
	if amount < 0 {
		return c, sdoc.Invalid("proposal_amount", "El monto no puede ser negativo.")
	}
	if currency == "" {
		currency = "MXN"
	}
	p := &Proposal{Amount: amount, Currency: strings.ToUpper(currency), Terms: terms, DraftedBy: actor}
	p.Draft = fmt.Sprintf("BORRADOR de propuesta de conciliación — expediente %s\nConsumidor: %s\nSe ofrece: %.2f %s\nCondiciones: %s\n\nNo se envía sin aprobación de Legal%s.",
		c.File, c.Customer, amount, p.Currency, terms, map[bool]string{true: " y de Finanzas", false: ""}[amount > 0])
	c.Proposal = p
	if c.Status == Received {
		c.Status = Drafting
	}
	s.audit(ctx, org, actor, "complaint.proposal_drafted", c.ID, map[string]any{"amount": amount})
	return c, s.save(ctx, org, c)
}

// Approve records the approval of Legal or Finance. Nobody approves what they drafted, and Legal and Finance are two people.
func (s *Service) Approve(ctx context.Context, org, office, id, actor, role string) (Complaint, error) {
	c, err := s.Get(ctx, org, office, id)
	if err != nil {
		return c, err
	}
	if c.Proposal == nil {
		return c, sdoc.Conflict("proposal_missing", "Todavía no hay propuesta que aprobar.")
	}
	p := c.Proposal
	if actor == p.DraftedBy {
		return c, sdoc.Forbidden("proposal_self", "Quien redactó la propuesta no la aprueba.")
	}
	switch role {
	case "legal":
		p.LegalBy = actor
	case "finance":
		if p.Amount <= 0 {
			return c, sdoc.Conflict("proposal_no_money", "Esta propuesta no ofrece dinero: no necesita Finanzas.")
		}
		if actor == p.LegalBy {
			return c, sdoc.Forbidden("proposal_same_person", "Legal y Finanzas deben ser dos personas distintas.")
		}
		p.FinanceBy = actor
	default:
		return c, sdoc.Invalid("proposal_role", "Quien aprueba es Legal o Finanzas.")
	}
	if p.LegalBy == p.FinanceBy && p.FinanceBy != "" {
		p.FinanceBy = ""
		return c, sdoc.Forbidden("proposal_same_person", "Legal y Finanzas deben ser dos personas distintas.")
	}
	if p.LegalBy != "" && (p.Amount <= 0 || p.FinanceBy != "") {
		c.Status = Approved
	}
	s.audit(ctx, org, actor, "complaint.approved_"+role, c.ID, nil)
	return c, s.save(ctx, org, c)
}

// MarkSent records that the proposal went out; it refuses unless every needed approval is there.
func (s *Service) MarkSent(ctx context.Context, org, office, id, actor string) (Complaint, error) {
	c, err := s.Get(ctx, org, office, id)
	if err != nil {
		return c, err
	}
	p := c.Proposal
	if p == nil || p.LegalBy == "" || p.Amount > 0 && p.FinanceBy == "" {
		return c, sdoc.Forbidden("proposal_not_approved", "No se puede enviar: falta la aprobación de Legal"+map[bool]string{true: " y de Finanzas", false: ""}[p != nil && p.Amount > 0]+".")
	}
	c.Status = Sent
	s.audit(ctx, org, actor, "complaint.sent", c.ID, nil)
	return c, s.save(ctx, org, c)
}

// Alert is a fatal date that is close.
type Alert struct {
	ComplaintID string `json:"complaint_id"`
	File        string `json:"file"`
	Label       string `json:"label"`
	Date        string `json:"date"`
	DaysLeft    int    `json:"days_left"`
	Unverified  bool   `json:"unverified"`
}

// Upcoming lists the fatal dates within `within` calendar days (overdue ones with negative days), nearest first.
func (s *Service) Upcoming(ctx context.Context, org, office string, within int) ([]Alert, error) {
	cs, err := s.List(ctx, org, office)
	if err != nil {
		return nil, err
	}
	today, _ := time.Parse(sdoc.DateLayout, s.now().Format(sdoc.DateLayout))
	var out []Alert
	for _, c := range cs {
		if slices.Contains([]string{Settled, Closed}, c.Status) {
			continue
		}
		for _, d := range c.Dates {
			t, err := time.Parse(sdoc.DateLayout, d.Date)
			if err != nil {
				continue
			}
			left := int(t.Sub(today).Hours() / 24)
			if left <= within {
				out = append(out, Alert{c.ID, c.File, d.Label, d.Date, left, !d.Verified})
			}
		}
	}
	sort.SliceStable(out, func(i, j int) bool { return out[i].DaysLeft < out[j].DaysLeft })
	return out, nil
}
