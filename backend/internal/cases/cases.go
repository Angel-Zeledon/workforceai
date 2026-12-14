// Package cases is the customer case (ventas-y-servicio.md, C5, C6, C18 and C19): a record with number, channel,
// customer, category, priority, status, owner and an SLA clock, that the service team works inside «Te necesitan»
// without replacing the help desk the company already runs (a ticket export opens cases; the agent reads and proposes).
//
//   - The SLA runs in business hours of the department's calendar (hours per weekday, holidays), pauses while the case
//     waits on the customer and warns before it breaches. A due time is stored when the clock starts or resumes, so
//     editing the calendar later never rewrites the cases already running.
//   - «Hablar con una persona» is always offered: every reply the agent sends ends with it, a customer who asks for a
//     person (in any of the usual words) hands the case over at once, with a summary so nobody repeats anything.
//   - CSAT and NPS are asked when a case is solved; a detractor becomes a follow-up with an owner and a deadline.
//
// A case belongs to one department; another department never lists, reads or touches it.
package cases

import (
	"context"
	"fmt"
	"slices"
	"sort"
	"strings"
	"time"

	"github.com/google/uuid"

	"aiworkforce/backend/internal/sdoc"
)

const (
	KindCase     = "case"
	KindSLA      = "sla_policy"
	KindCalendar = "case_calendar"
	KindSeq      = "case_seq"
)

// Status of a case.
const (
	New      = "new"
	Open     = "open"
	Pending  = "pending" // waiting on the customer: the resolution clock is paused
	OnHold   = "on_hold" // waiting on someone inside (also paused)
	Solved   = "solved"
	Closed   = "closed"
	HandedTo = "person" // handed to a person on request: nobody but people answer
)

// Priorities.
var Priorities = []string{"low", "normal", "high", "urgent"}

// Target is the SLA goal of one priority, in business minutes.
type Target struct {
	FirstResponseMin int `json:"first_response_min"`
	ResolutionMin    int `json:"resolution_min"`
}

// Policy is the SLA policy of a department.
type Policy struct {
	OfficeID    string            `json:"office_id"`
	CalendarID  string            `json:"calendar_id"`
	Targets     map[string]Target `json:"targets"`     // by priority
	PauseOn     []string          `json:"pause_on"`    // statuses that stop the resolution clock (default: pending, on_hold)
	WarnMin     int               `json:"warn_min"`    // warn this many business minutes before a due time (default 120)
	Contractual map[string]string `json:"contractual"` // customer -> priority forced up ("Acme": "urgent") for contractual SLAs
}

// DefaultPolicy: first answer in 1 business hour (urgent 15 min), resolution in 1 to 5 business days.
func DefaultPolicy(office string) Policy {
	return Policy{OfficeID: office, CalendarID: "default", WarnMin: 120, PauseOn: []string{Pending, OnHold}, Targets: map[string]Target{
		"urgent": {15, 4 * 60}, "high": {60, 8 * 60}, "normal": {4 * 60, 3 * 8 * 60}, "low": {8 * 60, 5 * 8 * 60}}}
}

// Message is one line of the conversation of a case.
type Message struct {
	At   time.Time `json:"at"`
	From string    `json:"from"` // customer | agent | person | system
	By   string    `json:"by,omitempty"`
	Text string    `json:"text"`
}

// Handoff is a case passed to a person.
type Handoff struct {
	At      time.Time `json:"at"`
	By      string    `json:"by"` // customer | agent | <person>
	Reason  string    `json:"reason"`
	Summary string    `json:"summary"`
}

// Clock is one SLA clock.
type Clock struct {
	Due       time.Time  `json:"due"`
	Remaining int64      `json:"remaining_ns,omitempty"` // business time left while paused
	Paused    bool       `json:"paused"`
	DoneAt    *time.Time `json:"done_at,omitempty"`
	Warned    bool       `json:"warned"`
	Breached  bool       `json:"breached"`
}

// Case is the customer case.
type Case struct {
	ID          string     `json:"id"`
	Number      string     `json:"number"` // C-2026-000123
	OfficeID    string     `json:"office_id"`
	Channel     string     `json:"channel"` // chat | email | phone | portal | import
	Customer    string     `json:"customer"`
	ContactRef  string     `json:"contact_ref,omitempty"`
	Subject     string     `json:"subject"`
	Category    string     `json:"category"`
	Priority    string     `json:"priority"`
	Status      string     `json:"status"`
	OwnerID     string     `json:"owner_id,omitempty"`
	ExternalID  string     `json:"external_id,omitempty"` // the id in their own help desk
	Messages    []Message  `json:"messages"`
	First       Clock      `json:"first_response"`
	Resolution  Clock      `json:"resolution"`
	NeedsPerson bool       `json:"needs_person"`
	Handoff     *Handoff   `json:"handoff,omitempty"`
	CreatedAt   time.Time  `json:"created_at"`
	UpdatedAt   time.Time  `json:"updated_at"`
	SolvedAt    *time.Time `json:"solved_at,omitempty"`
	Reopened    int        `json:"reopened"`
}

// HumanFooter is the line every customer-facing reply ends with (C18).
const HumanFooter = "Si prefieres hablar con una persona, responde «persona» y te paso con alguien de nuestro equipo."

var humanWords = []string{"persona", "humano", "una persona real", "agente humano", "asesor", "ejecutivo", "representante", "supervisor", "gerente",
	"hablar con alguien", "hablar con un", "quiero hablar", "comunicarme con", "pasame con", "pasarme con", "human", "real person", "speak to someone", "talk to someone", "operator", "operador"}

// WantsHuman reports whether a message of the customer asks for a person.
func WantsHuman(text string) bool {
	n := " " + fold(text) + " "
	for _, w := range humanWords {
		if strings.Contains(n, w) {
			return true
		}
	}
	return false
}

func fold(s string) string {
	r := strings.NewReplacer("á", "a", "é", "e", "í", "i", "ó", "o", "ú", "u", "ü", "u", "ñ", "n", "¿", " ", "?", " ", "¡", " ", "!", " ", ",", " ", ".", " ")
	return strings.Join(strings.Fields(r.Replace(strings.ToLower(s))), " ")
}

// Summary is what the person who receives the case reads first.
func (c Case) Summary() string {
	var b strings.Builder
	cat := c.Category
	if cat == "" {
		cat = "sin categoría"
	}
	fmt.Fprintf(&b, "Caso %s · %s · prioridad %s · canal %s.\nCliente: %s.\nAsunto: %s.", c.Number, cat, c.Priority, c.Channel, c.Customer, c.Subject)
	var firstCust, lastCust string
	tried := 0
	for _, m := range c.Messages {
		switch m.From {
		case "customer":
			if firstCust == "" {
				firstCust = m.Text
			}
			lastCust = m.Text
		case "agent":
			tried++
		}
	}
	fmt.Fprintf(&b, "\nEl agente respondió %d vez/veces.", tried)
	if firstCust != "" && firstCust != lastCust {
		fmt.Fprintf(&b, "\nPrimer mensaje del cliente: «%s»", trunc(firstCust, 400))
	}
	if lastCust != "" {
		fmt.Fprintf(&b, "\nÚltimo mensaje del cliente: «%s»", trunc(lastCust, 400))
	}
	if !c.Resolution.Due.IsZero() {
		fmt.Fprintf(&b, "\nVence (resolución): %s.", c.Resolution.Due.Format("2006-01-02 15:04 MST"))
	}
	return b.String()
}

func trunc(s string, n int) string {
	r := []rune(s)
	if len(r) > n {
		return string(r[:n]) + "…"
	}
	return s
}

// Service holds the rules.
type Service struct {
	Store sdoc.Store
	Now   func() time.Time
	Audit func(ctx context.Context, org, actor, action, id string, d map[string]any)
	// Notify tells the people who must know (a warning, a breach, a handover); may be nil.
	Notify func(ctx context.Context, org, office, kind string, c Case)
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

// ---- policy and calendar ----

// SetPolicy stores the SLA policy of a department.
func (s *Service) SetPolicy(ctx context.Context, org, actor string, p Policy) (Policy, error) {
	for _, pr := range Priorities {
		t, ok := p.Targets[pr]
		if !ok {
			continue
		}
		if t.FirstResponseMin <= 0 || t.ResolutionMin < t.FirstResponseMin || t.ResolutionMin > 60*24*60 {
			return p, sdoc.Invalid("sla_target", "Las metas de SLA de la prioridad «"+pr+"» no tienen sentido: la resolución debe ser mayor que la primera respuesta.")
		}
	}
	for k := range p.Targets {
		if !slices.Contains(Priorities, k) {
			return p, sdoc.Invalid("sla_priority", "La prioridad «"+k+"» no existe (usa low, normal, high o urgent).")
		}
	}
	if p.WarnMin < 0 {
		return p, sdoc.Invalid("sla_warn", "El aviso previo no puede ser negativo.")
	}
	if err := sdoc.PutJSON(ctx, s.Store, org, KindSLA, p.OfficeID, p.OfficeID, p, s.now()); err != nil {
		return p, err
	}
	s.audit(ctx, org, actor, "cases.sla_policy_set", p.OfficeID, nil)
	return p, nil
}

// PolicyOf returns the policy of a department (the default when none).
func (s *Service) PolicyOf(ctx context.Context, org, office string) Policy {
	p, err := sdoc.GetJSON[Policy](ctx, s.Store, org, KindSLA, office)
	if err != nil || len(p.Targets) == 0 {
		return DefaultPolicy(office)
	}
	if len(p.PauseOn) == 0 {
		p.PauseOn = []string{Pending, OnHold}
	}
	if p.WarnMin == 0 {
		p.WarnMin = 120
	}
	return p
}

// SetCalendar stores a calendar of a department (id "default" is the one the policy uses unless it names another).
func (s *Service) SetCalendar(ctx context.Context, org, office, actor string, c Calendar) (Calendar, error) {
	if c.ID == "" {
		c.ID = "default"
	}
	if err := c.Validate(); err != nil {
		return c, sdoc.Invalid("calendar_invalid", "El calendario no es válido: "+err.Error()+".")
	}
	if err := sdoc.PutJSON(ctx, s.Store, org, KindCalendar, office+"/"+c.ID, office, c, s.now()); err != nil {
		return c, err
	}
	s.audit(ctx, org, actor, "cases.calendar_set", office+"/"+c.ID, map[string]any{"holidays": len(c.Holidays)})
	return c, nil
}

// CalendarOf returns the calendar a department uses.
func (s *Service) CalendarOf(ctx context.Context, org, office, id string) Calendar {
	if id == "" {
		id = "default"
	}
	if c, err := sdoc.GetJSON[Calendar](ctx, s.Store, org, KindCalendar, office+"/"+id); err == nil {
		return c
	}
	y := s.now().Year()
	return DefaultCalendar(y-1, y, y+1)
}

// ---- cases ----

// OpenInput opens a case.
type OpenInput struct {
	Channel    string `json:"channel"`
	Customer   string `json:"customer"`
	ContactRef string `json:"contact_ref"`
	Subject    string `json:"subject"`
	Category   string `json:"category"`
	Priority   string `json:"priority"`
	Message    string `json:"message"`
	ExternalID string `json:"external_id"`
}

func (s *Service) number(ctx context.Context, org string, now time.Time) string {
	type seq struct{ N int }
	id := fmt.Sprint(now.Year())
	cur, _ := sdoc.GetJSON[seq](ctx, s.Store, org, KindSeq, id)
	cur.N++
	_ = sdoc.PutJSON(ctx, s.Store, org, KindSeq, id, "", cur, now)
	return fmt.Sprintf("C-%s-%06d", id, cur.N)
}

// Open creates a case and starts its clocks. A customer with a contractual SLA gets the priority of the contract if it is higher.
func (s *Service) Open(ctx context.Context, org, office, actor string, in OpenInput) (Case, error) {
	if strings.TrimSpace(in.Subject) == "" && strings.TrimSpace(in.Message) == "" {
		return Case{}, sdoc.Invalid("case_empty", "Escribe el asunto del caso.")
	}
	now := s.now()
	pol := s.PolicyOf(ctx, org, office)
	pr := strings.ToLower(in.Priority)
	if !slices.Contains(Priorities, pr) {
		pr = "normal"
	}
	for cust, forced := range pol.Contractual {
		if strings.EqualFold(cust, in.Customer) && slices.Index(Priorities, forced) > slices.Index(Priorities, pr) {
			pr = forced
		}
	}
	if in.Channel == "" {
		in.Channel = "portal"
	}
	subject := strings.TrimSpace(in.Subject)
	if subject == "" {
		subject = trunc(in.Message, 80)
	}
	c := Case{ID: uuid.NewString(), Number: s.number(ctx, org, now), OfficeID: office, Channel: in.Channel, Customer: in.Customer, ContactRef: in.ContactRef,
		Subject: subject, Category: in.Category, Priority: pr, Status: New, ExternalID: in.ExternalID, CreatedAt: now, UpdatedAt: now}
	if in.Message != "" {
		c.Messages = append(c.Messages, Message{At: now, From: "customer", Text: in.Message})
	}
	cal := s.CalendarOf(ctx, org, office, pol.CalendarID)
	t := pol.Targets[pr]
	if t.FirstResponseMin == 0 {
		t = DefaultPolicy(office).Targets[pr]
	}
	c.First.Due = cal.AddBusiness(now, time.Duration(t.FirstResponseMin)*time.Minute)
	c.Resolution.Due = cal.AddBusiness(now, time.Duration(t.ResolutionMin)*time.Minute)
	if in.Message != "" && WantsHuman(in.Message) {
		s.handoff(&c, "customer", "El cliente pidió hablar con una persona.", now)
	}
	if err := s.save(ctx, org, c); err != nil {
		return c, err
	}
	s.audit(ctx, org, actor, "case.opened", c.ID, map[string]any{"office_id": office, "channel": c.Channel, "priority": pr})
	if c.NeedsPerson && s.Notify != nil {
		s.Notify(ctx, org, office, "handoff", c)
	}
	return c, nil
}

func (s *Service) save(ctx context.Context, org string, c Case) error {
	c.UpdatedAt = s.now()
	return sdoc.PutJSON(ctx, s.Store, org, KindCase, c.ID, c.OfficeID, c, c.UpdatedAt)
}

// Get returns a case of the department (not found for any other department's).
func (s *Service) Get(ctx context.Context, org, office, id string) (Case, error) {
	c, err := sdoc.GetJSON[Case](ctx, s.Store, org, KindCase, id)
	if err != nil || c.OfficeID != office {
		return Case{}, sdoc.NotFound("Ese caso")
	}
	return c, nil
}

// List returns the cases of a department, newest first; status "" = all, "active" = not solved or closed.
func (s *Service) List(ctx context.Context, org, office, status string) ([]Case, error) {
	all, err := sdoc.ListJSON[Case](ctx, s.Store, org, KindCase)
	if err != nil {
		return nil, err
	}
	var out []Case
	for _, c := range all {
		if c.OfficeID != office {
			continue
		}
		if status == "active" && (c.Status == Solved || c.Status == Closed) || status != "" && status != "active" && c.Status != status {
			continue
		}
		out = append(out, c)
	}
	sort.SliceStable(out, func(i, j int) bool { return out[i].CreatedAt.After(out[j].CreatedAt) })
	return out, nil
}

func (s *Service) handoff(c *Case, by, reason string, now time.Time) {
	c.NeedsPerson, c.Status = true, HandedTo
	c.Handoff = &Handoff{At: now, By: by, Reason: reason, Summary: c.Summary()}
	c.Messages = append(c.Messages, Message{At: now, From: "system", Text: "Caso pasado a una persona. " + reason})
}

// Say adds a message. A customer message that asks for a person hands the case over; an agent message gets the
// «Hablar con una persona» line and, if it is the first answer, stops the first-response clock. The agent cannot answer a
// case that was handed to a person: only a person does.
func (s *Service) Say(ctx context.Context, org, office, id, actor, from, text string) (Case, error) {
	c, err := s.Get(ctx, org, office, id)
	if err != nil {
		return c, err
	}
	if c.Status == Closed {
		return c, sdoc.Conflict("case_closed", "El caso está cerrado; ábrelo de nuevo para responder.")
	}
	text = strings.TrimSpace(text)
	if text == "" {
		return c, sdoc.Invalid("case_message_empty", "El mensaje está vacío.")
	}
	now := s.now()
	switch from {
	case "customer":
		c.Messages = append(c.Messages, Message{At: now, From: "customer", By: actor, Text: text})
		if c.Status == Pending || c.Status == Solved {
			if c.Status == Solved {
				c.Reopened++
				c.SolvedAt = nil
				c.Resolution.DoneAt = nil
			}
			s.setStatus(ctx, org, &c, Open, now)
		}
		if WantsHuman(text) && !c.NeedsPerson {
			s.handoff(&c, "customer", "El cliente pidió hablar con una persona.", now)
			defer func() {
				if s.Notify != nil {
					s.Notify(ctx, org, office, "handoff", c)
				}
			}()
		}
	case "agent":
		if c.NeedsPerson {
			return c, sdoc.Forbidden("case_person_only", "Este caso lo pidió atender una persona: el agente ya no responde.")
		}
		if !strings.Contains(text, HumanFooter) {
			text += "\n\n" + HumanFooter
		}
		c.Messages = append(c.Messages, Message{At: now, From: "agent", By: actor, Text: text})
		s.firstResponse(&c, now)
	case "person":
		c.Messages = append(c.Messages, Message{At: now, From: "person", By: actor, Text: text})
		s.firstResponse(&c, now)
		if c.OwnerID == "" {
			c.OwnerID = actor
		}
		if c.Status == New || c.Status == HandedTo {
			s.setStatus(ctx, org, &c, Open, now)
		}
	default:
		return c, sdoc.Invalid("case_from", "El mensaje debe venir del cliente, del agente o de una persona.")
	}
	return c, s.save(ctx, org, c)
}

func (s *Service) firstResponse(c *Case, now time.Time) {
	if c.First.DoneAt == nil {
		c.First.DoneAt = &now
		if now.After(c.First.Due) {
			c.First.Breached = true
		}
	}
	if c.Status == New {
		c.Status = Open
	}
}

// setStatus moves the case and pauses or resumes the resolution clock on the department's business calendar.
func (s *Service) setStatus(ctx context.Context, org string, c *Case, to string, now time.Time) {
	pol := s.PolicyOf(ctx, org, c.OfficeID)
	cal := s.CalendarOf(ctx, org, c.OfficeID, pol.CalendarID)
	pauses := func(st string) bool { return slices.Contains(pol.PauseOn, st) }
	if c.Resolution.DoneAt == nil {
		switch {
		case pauses(to) && !c.Resolution.Paused:
			c.Resolution.Paused = true
			c.Resolution.Remaining = int64(cal.Elapsed(now, c.Resolution.Due))
		case !pauses(to) && c.Resolution.Paused:
			c.Resolution.Paused = false
			c.Resolution.Due = cal.AddBusiness(now, time.Duration(c.Resolution.Remaining))
			c.Resolution.Remaining, c.Resolution.Warned = 0, false
		}
	}
	c.Status = to
}

// SetStatus changes the status of a case (the person who works it).
func (s *Service) SetStatus(ctx context.Context, org, office, id, actor, to string) (Case, error) {
	c, err := s.Get(ctx, org, office, id)
	if err != nil {
		return c, err
	}
	if !slices.Contains([]string{Open, Pending, OnHold, Solved, Closed}, to) {
		return c, sdoc.Invalid("case_status", "Ese estado no existe.")
	}
	if c.Status == Closed && to != Open {
		return c, sdoc.Conflict("case_closed", "El caso está cerrado.")
	}
	now := s.now()
	if to == Solved && c.Resolution.DoneAt == nil {
		c.Resolution.DoneAt = &now
		c.SolvedAt = &now
		if !c.Resolution.Paused && now.After(c.Resolution.Due) {
			c.Resolution.Breached = true
		}
	}
	s.setStatus(ctx, org, &c, to, now)
	if err := s.save(ctx, org, c); err != nil {
		return c, err
	}
	s.audit(ctx, org, actor, "case.status", c.ID, map[string]any{"to": to})
	return c, nil
}

// Assign sets the owner.
func (s *Service) Assign(ctx context.Context, org, office, id, actor, owner string) (Case, error) {
	c, err := s.Get(ctx, org, office, id)
	if err != nil {
		return c, err
	}
	c.OwnerID = owner
	if c.Status == HandedTo {
		c.Status = Open
	}
	s.audit(ctx, org, actor, "case.assigned", c.ID, map[string]any{"owner": owner})
	return c, s.save(ctx, org, c)
}

// RequestPerson is «Hablar con una persona» from any channel or button: the case is handed over with a summary.
func (s *Service) RequestPerson(ctx context.Context, org, office, id, by, reason string) (Case, error) {
	c, err := s.Get(ctx, org, office, id)
	if err != nil {
		return c, err
	}
	if c.NeedsPerson {
		return c, nil
	}
	if reason == "" {
		reason = "Se pidió hablar con una persona."
	}
	s.handoff(&c, by, reason, s.now())
	if err := s.save(ctx, org, c); err != nil {
		return c, err
	}
	s.audit(ctx, org, by, "case.handed_to_person", c.ID, nil)
	if s.Notify != nil {
		s.Notify(ctx, org, office, "handoff", c)
	}
	return c, nil
}

// Alert is a case that needs attention for its clock.
type Alert struct {
	CaseID string    `json:"case_id"`
	Number string    `json:"number"`
	Clock  string    `json:"clock"` // first_response | resolution
	Kind   string    `json:"kind"`  // warning | breach
	Due    time.Time `json:"due"`
}

// Sweep looks at the running clocks of a department: flags warnings and breaches once and returns the new ones. A paused
// clock never warns or breaches.
func (s *Service) Sweep(ctx context.Context, org, office string) ([]Alert, error) {
	cs, err := s.List(ctx, org, office, "active")
	if err != nil {
		return nil, err
	}
	pol := s.PolicyOf(ctx, org, office)
	cal := s.CalendarOf(ctx, org, office, pol.CalendarID)
	now := s.now()
	var out []Alert
	check := func(c *Case, name string, k *Clock) bool {
		if k.DoneAt != nil || k.Paused || k.Due.IsZero() {
			return false
		}
		changed := false
		if now.After(k.Due) && !k.Breached {
			k.Breached, changed = true, true
			out = append(out, Alert{c.ID, c.Number, name, "breach", k.Due})
		} else if !now.After(k.Due) && !k.Warned && cal.Elapsed(now, k.Due) <= time.Duration(pol.WarnMin)*time.Minute {
			k.Warned, changed = true, true
			out = append(out, Alert{c.ID, c.Number, name, "warning", k.Due})
		}
		return changed
	}
	for _, c := range cs {
		a := check(&c, "first_response", &c.First)
		b := check(&c, "resolution", &c.Resolution)
		if a || b {
			if err := s.save(ctx, org, c); err != nil {
				return out, err
			}
			if s.Notify != nil {
				s.Notify(ctx, org, office, "sla", c)
			}
		}
	}
	return out, nil
}

// ImportCase opens a case from a row of a ticket export (already parsed). The clocks start at the ticket's own creation
// day only when it is still open; solved tickets come in as history with no clock.
func (s *Service) ImportCase(ctx context.Context, org, office, actor string, in OpenInput, solved bool) (Case, error) {
	c, err := s.Open(ctx, org, office, actor, in)
	if err != nil {
		return c, err
	}
	if solved {
		now := s.now()
		c.Status, c.SolvedAt = Solved, &now
		c.First.DoneAt, c.Resolution.DoneAt = &now, &now
		if err := s.save(ctx, org, c); err != nil {
			return c, err
		}
	}
	return c, nil
}

// SweepAll runs Sweep on every department of the organization that has cases (the scheduled job of the SLA alerts).
// A department that fails does not stop the others; the first error is returned after all were swept.
func (s *Service) SweepAll(ctx context.Context, org string) (int, error) {
	docs, err := s.Store.List(ctx, org, KindCase)
	if err != nil {
		return 0, err
	}
	seen := map[string]bool{}
	n := 0
	var first error
	for _, d := range docs {
		if seen[d.OfficeID] {
			continue
		}
		seen[d.OfficeID] = true
		al, err := s.Sweep(ctx, org, d.OfficeID)
		n += len(al)
		if err != nil && first == nil {
			first = err
		}
	}
	return n, first
}
