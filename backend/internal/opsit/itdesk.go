package opsit

import (
	"context"
	"sort"
	"time"
)

// The «Ventanilla de TI» (change 5 of the audit): any person of the company asks IT for something in their own words; the
// department's desk (internal/desk) answers from the published documents, and when that does not solve it the person turns
// it into a ticket that is already written (summary, what they tried, priority). A ticket carries an SLA that the lead
// of IT sets, a clock that stops while IT waits for the asker, and a record of who did what.

// Statuses of a ticket.
const (
	TicketOpen       = "open"
	TicketInProgress = "in_progress"
	TicketWaiting    = "waiting_requester" // the SLA clock is stopped
	TicketResolved   = "resolved"
	TicketClosed     = "closed"
)

// SLA is the target of one priority, in minutes.
type SLA struct {
	RespondMin int `json:"respond_min"`
	ResolveMin int `json:"resolve_min"`
}

// DeskSettings is what the lead of IT decides.
type DeskSettings struct {
	// ITDept is the department that is IT: its members work the tickets and the access requests.
	ITDept    string         `json:"it_dept"`
	SLA       map[string]SLA `json:"sla"` // p1..p4
	UpdatedBy string         `json:"updated_by,omitempty"`
	UpdatedAt time.Time      `json:"updated_at"`
}

// DefaultSLA is what a company starts with (the lead of IT changes it).
var DefaultSLA = map[string]SLA{
	"p1": {15, 4 * 60},
	"p2": {60, 8 * 60},
	"p3": {4 * 60, 24 * 60},
	"p4": {8 * 60, 72 * 60},
}

const settingsID = "settings"

// DeskSettings reads the settings (defaults filled in).
func (s *Service) DeskSettings(ctx context.Context, org string) (DeskSettings, error) {
	st, _, err := load[DeskSettings](ctx, s, org, KindDeskSettings, settingsID)
	if st.SLA == nil {
		st.SLA = map[string]SLA{}
	}
	for p, d := range DefaultSLA {
		if v, ok := st.SLA[p]; !ok || v.RespondMin <= 0 || v.ResolveMin <= 0 {
			st.SLA[p] = d
		}
	}
	return st, err
}

// SaveDeskSettings changes them: IT administration or the direction.
func (s *Service) SaveDeskSettings(ctx context.Context, org string, a Actor, in DeskSettings) (DeskSettings, error) {
	if !a.Platform && !a.Business && !s.isIT(ctx, org, a) {
		return DeskSettings{}, forbidden("Esto lo configura TI o la dirección.")
	}
	cur, _ := s.DeskSettings(ctx, org)
	if in.ITDept != "" && cur.ITDept != "" && in.ITDept != cur.ITDept && !a.Platform && !a.Business {
		return DeskSettings{}, forbidden("Cambiar cuál es el departamento de TI lo decide la administración de la plataforma.")
	}
	st := DeskSettings{ITDept: in.ITDept, SLA: map[string]SLA{}}
	if st.ITDept == "" {
		st.ITDept = cur.ITDept
	}
	for _, p := range []string{"p1", "p2", "p3", "p4"} {
		v := in.SLA[p]
		if v.RespondMin <= 0 && v.ResolveMin <= 0 {
			v = cur.SLA[p]
		}
		if v.RespondMin <= 0 || v.ResolveMin <= 0 || v.ResolveMin < v.RespondMin || v.ResolveMin > 60*24*60 {
			return DeskSettings{}, invalid("El plazo de %s no es válido: la respuesta va antes de la solución.", p)
		}
		st.SLA[p] = v
	}
	st.UpdatedBy, st.UpdatedAt = a.ID, s.now()
	if err := s.put(ctx, org, KindDeskSettings, settingsID, "", "", a.ID, st); err != nil {
		return DeskSettings{}, err
	}
	s.audit(ctx, org, a.ID, "opsit.desk_settings_saved", "desk", settingsID, map[string]any{"it_dept": st.ITDept})
	return st, nil
}

// Note is one line of a ticket.
type Note struct {
	By       string    `json:"by"`
	Text     string    `json:"text"`
	At       time.Time `json:"at"`
	Internal bool      `json:"internal,omitempty"` // only IT reads it
}

// Ticket is one request to IT.
type Ticket struct {
	ID            string     `json:"id"`
	Requester     string     `json:"requester"`
	RequesterName string     `json:"requester_name"`
	Title         string     `json:"title"`
	Description   string     `json:"description"`
	Category      string     `json:"category"`
	Impact        int        `json:"impact"`  // 1 high .. 3 low
	Urgency       int        `json:"urgency"` // 1 high .. 3 low
	Priority      string     `json:"priority"`
	Status        string     `json:"status"`
	Assignee      string     `json:"assignee,omitempty"`
	Source        string     `json:"source"`              // desk | chat | handoff | manual
	SelfHelp      []string   `json:"self_help,omitempty"` // what the person already tried (from the desk answer)
	Notes         []Note     `json:"notes"`
	CreatedAt     time.Time  `json:"created_at"`
	FirstReplyAt  *time.Time `json:"first_reply_at,omitempty"`
	ResolvedAt    *time.Time `json:"resolved_at,omitempty"`
	WaitingSince  *time.Time `json:"waiting_since,omitempty"`
	PausedMin     int        `json:"paused_min"` // minutes the clock was stopped
	Warned        bool       `json:"warned,omitempty"`
	ITSMRef       string     `json:"itsm_ref,omitempty"` // the id in the company's ITSM when it was handed over
}

// SLAView is the clock of a ticket as the screen draws it.
type SLAView struct {
	RespondDue      time.Time `json:"respond_due"`
	ResolveDue      time.Time `json:"resolve_due"`
	RespondBreached bool      `json:"respond_breached"`
	ResolveBreached bool      `json:"resolve_breached"`
	MinutesLeft     int       `json:"minutes_left"` // to the next deadline (negative = late)
	Stopped         bool      `json:"stopped"`
}

// PriorityOf maps impact and urgency (1 high .. 3 low) to p1..p4.
func PriorityOf(impact, urgency int) string {
	clamp := func(v int) int {
		if v < 1 {
			return 2
		}
		if v > 3 {
			return 3
		}
		return v
	}
	switch clamp(impact) + clamp(urgency) {
	case 2:
		return "p1"
	case 3:
		return "p2"
	case 4:
		return "p3"
	}
	return "p4"
}

// Clock computes the SLA of a ticket at a moment.
func Clock(t Ticket, st DeskSettings, now time.Time) SLAView {
	sla := st.SLA[t.Priority]
	if sla.RespondMin == 0 {
		sla = DefaultSLA[t.Priority]
	}
	paused := time.Duration(t.PausedMin) * time.Minute
	if t.WaitingSince != nil {
		paused += now.Sub(*t.WaitingSince)
	}
	v := SLAView{RespondDue: t.CreatedAt.Add(time.Duration(sla.RespondMin)*time.Minute + paused), ResolveDue: t.CreatedAt.Add(time.Duration(sla.ResolveMin)*time.Minute + paused), Stopped: t.WaitingSince != nil}
	end := now
	if t.ResolvedAt != nil {
		end = *t.ResolvedAt
	}
	rEnd := end
	if t.FirstReplyAt != nil {
		rEnd = *t.FirstReplyAt
	}
	v.RespondBreached = rEnd.After(v.RespondDue)
	v.ResolveBreached = end.After(v.ResolveDue)
	next := v.ResolveDue
	if t.FirstReplyAt == nil {
		next = v.RespondDue
	}
	v.MinutesLeft = int(next.Sub(now).Minutes())
	return v
}

// TicketInput is what a person writes.
type TicketInput struct {
	Title       string   `json:"title"`
	Description string   `json:"description"`
	Category    string   `json:"category"`
	Impact      int      `json:"impact"`
	Urgency     int      `json:"urgency"`
	SelfHelp    []string `json:"self_help"`
	Source      string   `json:"source"`
}

// OpenTicket creates a ticket. Anybody in the company may ask IT.
func (s *Service) OpenTicket(ctx context.Context, org string, a Actor, in TicketInput) (Ticket, error) {
	title := clean(in.Title, 160)
	if title == "" {
		return Ticket{}, invalid("Cuéntanos qué pasa en una frase.")
	}
	src := in.Source
	if src != "chat" && src != "handoff" && src != "manual" {
		src = "desk"
	}
	t := Ticket{ID: newID("tk"), Requester: a.ID, RequesterName: a.Name, Title: title, Description: clean(in.Description, 4000), Category: clean(in.Category, 60),
		Impact: in.Impact, Urgency: in.Urgency, Status: TicketOpen, Source: src, Notes: []Note{}, CreatedAt: s.now()}
	if t.Impact == 0 {
		t.Impact = 2
	}
	if t.Urgency == 0 {
		t.Urgency = 2
	}
	t.Priority = PriorityOf(t.Impact, t.Urgency)
	for _, h := range in.SelfHelp {
		if h = clean(h, 300); h != "" && len(t.SelfHelp) < 10 {
			t.SelfHelp = append(t.SelfHelp, h)
		}
	}
	if err := s.put(ctx, org, KindTicket, t.ID, s.itDept(ctx, org), t.Requester, a.ID, t); err != nil {
		return Ticket{}, err
	}
	s.audit(ctx, org, a.ID, "opsit.ticket_opened", "ticket", t.ID, map[string]any{"priority": t.Priority, "source": t.Source})
	s.notify(ctx, org, Notice{To: s.itPeople(ctx, org), Title: "Ticket nuevo " + t.Priority, Body: t.Title, URL: "/departamento?tab=it"})
	return t, nil
}

func (s *Service) ticketFor(ctx context.Context, org string, a Actor, id string) (Ticket, error) {
	t, ok, err := load[Ticket](ctx, s, org, KindTicket, id)
	if err != nil {
		return t, err
	}
	if !ok || !(t.Requester == a.ID || s.isIT(ctx, org, a) || a.Business) {
		return Ticket{}, notFound()
	}
	return t, nil
}

func (s *Service) saveTicket(ctx context.Context, org, by string, t Ticket) error {
	return s.put(ctx, org, KindTicket, t.ID, s.itDept(ctx, org), t.Requester, by, t)
}

// TicketView is a ticket with its clock and what the person may do.
type TicketView struct {
	Ticket
	SLA     SLAView `json:"sla"`
	Mine    bool    `json:"mine"`
	Working bool    `json:"working"` // the viewer works tickets (IT)
}

func (s *Service) view(t Ticket, st DeskSettings, a Actor, it bool) TicketView {
	if !it { // the asker never reads the internal notes of IT
		notes := []Note{}
		for _, n := range t.Notes {
			if !n.Internal {
				notes = append(notes, n)
			}
		}
		t.Notes = notes
	}
	return TicketView{Ticket: t, SLA: Clock(t, st, s.now()), Mine: t.Requester == a.ID, Working: it}
}

// Tickets lists the tickets the person may see: their own, or all of them for IT and the direction.
func (s *Service) Tickets(ctx context.Context, org string, a Actor, status string) ([]TicketView, error) {
	st, _ := s.DeskSettings(ctx, org)
	it := s.isIT(ctx, org, a) || a.Business
	var all []Ticket
	var err error
	if it {
		all, err = loadAll[Ticket](ctx, s, org, KindTicket)
	} else {
		all, err = loadRef[Ticket](ctx, s, org, KindTicket, a.ID)
	}
	if err != nil {
		return nil, err
	}
	out := []TicketView{}
	for i := len(all) - 1; i >= 0; i-- {
		if status == "" || all[i].Status == status || status == "active" && all[i].Status != TicketClosed && all[i].Status != TicketResolved {
			out = append(out, s.view(all[i], st, a, it))
		}
	}
	sort.SliceStable(out, func(i, j int) bool { return out[i].SLA.MinutesLeft < out[j].SLA.MinutesLeft && status == "active" })
	return out, nil
}

// TicketGet reads one.
func (s *Service) TicketGet(ctx context.Context, org string, a Actor, id string) (TicketView, error) {
	t, err := s.ticketFor(ctx, org, a, id)
	if err != nil {
		return TicketView{}, err
	}
	st, _ := s.DeskSettings(ctx, org)
	return s.view(t, st, a, s.isIT(ctx, org, a) || a.Business), nil
}

// TicketNote adds a line. The asker answers; IT answers (the first IT reply stops the response clock) or leaves an internal note.
func (s *Service) TicketNote(ctx context.Context, org string, a Actor, id, text string, internal bool) (TicketView, error) {
	t, err := s.ticketFor(ctx, org, a, id)
	if err != nil {
		return TicketView{}, err
	}
	it := s.isIT(ctx, org, a)
	text = clean(text, 2000)
	if text == "" {
		return TicketView{}, invalid("Escribe el mensaje.")
	}
	if internal && !it {
		return TicketView{}, forbidden("Las notas internas son de TI.")
	}
	now := s.now()
	t.Notes = append(t.Notes, Note{By: a.ID, Text: text, At: now, Internal: internal})
	if it && !internal && t.FirstReplyAt == nil {
		t.FirstReplyAt = &now
	}
	if !it && t.WaitingSince != nil { // the asker answered: the clock runs again
		t.PausedMin += int(now.Sub(*t.WaitingSince).Minutes())
		t.WaitingSince, t.Status = nil, TicketInProgress
	}
	if err := s.saveTicket(ctx, org, a.ID, t); err != nil {
		return TicketView{}, err
	}
	st, _ := s.DeskSettings(ctx, org)
	return s.view(t, st, a, it), nil
}

// TicketStatus moves a ticket (IT). Waiting for the asker stops the clock; resolving needs a note of what was done.
func (s *Service) TicketStatus(ctx context.Context, org string, a Actor, id, status, assignee string) (TicketView, error) {
	t, err := s.ticketFor(ctx, org, a, id)
	if err != nil {
		return TicketView{}, err
	}
	it := s.isIT(ctx, org, a)
	now := s.now()
	switch status {
	case TicketClosed:
		if !(it || t.Requester == a.ID) {
			return TicketView{}, forbidden("Lo cierra TI o quien lo pidió.")
		}
	case TicketOpen, TicketInProgress, TicketWaiting, TicketResolved:
		if !it {
			return TicketView{}, forbidden("Solo TI cambia el estado.")
		}
	case "":
	default:
		return TicketView{}, invalid("Estado desconocido.")
	}
	if status == TicketResolved && len(t.Notes) == 0 {
		return TicketView{}, invalid("Antes de resolver, deja una nota de lo que se hizo.")
	}
	if status != "" {
		if t.WaitingSince != nil && status != TicketWaiting {
			t.PausedMin += int(now.Sub(*t.WaitingSince).Minutes())
			t.WaitingSince = nil
		}
		if status == TicketWaiting && t.WaitingSince == nil {
			t.WaitingSince = &now
		}
		if (status == TicketResolved || status == TicketClosed) && t.ResolvedAt == nil {
			t.ResolvedAt = &now
		}
		if status == TicketOpen || status == TicketInProgress {
			t.ResolvedAt = nil
		}
		t.Status = status
	}
	if assignee != "" && it {
		t.Assignee = assignee
		if t.FirstReplyAt == nil && t.Status == TicketOpen {
			t.Status = TicketInProgress
		}
	}
	if err := s.saveTicket(ctx, org, a.ID, t); err != nil {
		return TicketView{}, err
	}
	s.audit(ctx, org, a.ID, "opsit.ticket_status", "ticket", t.ID, map[string]any{"status": t.Status})
	st, _ := s.DeskSettings(ctx, org)
	return s.view(t, st, a, it), nil
}

// Sweep warns IT of the tickets that are about to breach or already breached (once per ticket). It returns how many.
func (s *Service) Sweep(ctx context.Context, org string) (int, error) {
	st, _ := s.DeskSettings(ctx, org)
	all, err := loadAll[Ticket](ctx, s, org, KindTicket)
	if err != nil {
		return 0, err
	}
	n := 0
	for _, t := range all {
		if t.Warned || t.Status == TicketClosed || t.Status == TicketResolved {
			continue
		}
		c := Clock(t, st, s.now())
		if c.Stopped || (c.MinutesLeft > 15 && !c.RespondBreached && !c.ResolveBreached) {
			continue
		}
		t.Warned = true
		if err := s.saveTicket(ctx, org, "system", t); err != nil {
			return n, err
		}
		s.notify(ctx, org, Notice{To: s.itPeople(ctx, org), Title: "Ticket por vencer su SLA", Body: t.Title, URL: "/departamento?tab=it"})
		n++
	}
	return n, nil
}
