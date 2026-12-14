package opsit

import (
	"context"
	"errors"
	"strings"
	"time"

	"aiworkforce/backend/internal/erpprofiles"
)

// Hand-off of a ticket from our chat to the company's ITSM (change 8 of the audit). The employee describes the problem in
// their own words; the Ventanilla de TI helps; when it does not solve it, the platform writes the ticket COMPLETELY (summary,
// what was tried, category, priority, service) and prepares the call to the ITSM tool. The ITSM remains the system of record.
//
// What this package never does here: it never calls the ITSM. It prepares a proposed call; the call itself is an agent
// action through the connection (mcp.act), which always asks a person, and the profile guarantees that the tool that
// creates a ticket is a write (never markable as read-only). A record of the hand-off keeps what was proposed, who confirmed
// it and the reference the ITSM gave back.

// ITSMSender creates the ticket in the company's ITSM through the connection gateway, once the person confirmed the text (their
// confirmation is the approval of this exact call). It answers ErrITSMManual when the connection is not there, not active, not
// allowed to write or the tool is out of its grant: the person then records the number by hand, as before.
type ITSMSender interface {
	Send(ctx context.Context, org string, a Actor, h Handoff) (ref string, err error)
}

// ErrITSMManual: the ticket cannot be created from here; the manual flow («record the number») applies. Reason is a code the
// screen renders: not_connected, no_write, tool_not_allowed, blocked.
type ErrITSMManual struct{ Reason string }

func (e *ErrITSMManual) Error() string { return "itsm manual: " + e.Reason }

// Statuses of a hand-off.
const (
	HandoffDraft     = "draft"     // prepared; the person reads it
	HandoffConfirmed = "confirmed" // the person confirmed the text: the proposed call may go to the approval card
	HandoffSent      = "sent"      // the ITSM took it (the reference is recorded)
	HandoffDiscarded = "discarded"
)

// LiveTool is a tool the company's MCP server lists (what the profile reads).
type LiveTool struct {
	Name        string `json:"name"`
	Description string `json:"description"`
}

// ProposedCall is the call to the ITSM, ready for the approval card. It is a proposal: nothing has been sent.
type ProposedCall struct {
	Tool             string         `json:"tool"`
	Arguments        map[string]any `json:"arguments"`
	RequiresApproval bool           `json:"requires_approval"` // always true: it is an mcp.act
}

// Handoff is the record.
type Handoff struct {
	ID           string        `json:"id"`
	TicketID     string        `json:"ticket_id,omitempty"` // our own ticket, when there is one
	Profile      string        `json:"profile"`
	ConnectionID string        `json:"connection_id"`
	By           string        `json:"by"`
	Title        string        `json:"title"`
	Description  string        `json:"description"`
	Category     string        `json:"category"`
	Priority     string        `json:"priority"` // p1..p4
	Service      string        `json:"service,omitempty"`
	Call         *ProposedCall `json:"call"`
	Status       string        `json:"status"`
	ITSMRef      string        `json:"itsm_ref,omitempty"`
	SentBy       string        `json:"sent_by,omitempty"`     // "platform": created through the gateway; "person": the number was typed in
	SendReason   string        `json:"send_reason,omitempty"` // why the platform did not create it (a code), when it did not
	ConfirmedAt  *time.Time    `json:"confirmed_at,omitempty"`
	CreatedAt    time.Time     `json:"created_at"`
}

// HandoffInput is what the screen sends.
type HandoffInput struct {
	Profile      string     `json:"profile"`
	ConnectionID string     `json:"connection_id"`
	Tools        []LiveTool `json:"tools"` // the tools the connection discovered
	TicketID     string     `json:"ticket_id"`
	Title        string     `json:"title"`
	Summary      string     `json:"summary"` // the summary of the conversation (written by the platform from the chat, reviewed by the person)
	Tried        []string   `json:"tried"`
	Category     string     `json:"category"`
	Impact       int        `json:"impact"`
	Urgency      int        `json:"urgency"`
	Service      string     `json:"service"`
}

// nativePriority maps our p1..p4 to what each ITSM calls it.
func nativePriority(profile, p string) any {
	switch profile {
	case "servicenow": // 1 critical, 2 high, 3 moderate, 4 low
		return map[string]int{"p1": 1, "p2": 2, "p3": 3, "p4": 4}[p]
	case "freshservice": // 4 urgent .. 1 low
		return map[string]int{"p1": 4, "p2": 3, "p3": 2, "p4": 1}[p]
	}
	return map[string]string{"p1": "Highest", "p2": "High", "p3": "Medium", "p4": "Low"}[p] // Jira Service Management
}

// findTool picks, among the tools the server lists, the one the profile reads as `toolID`.
func findTool(profile string, tools []LiveTool, toolID string) (LiveTool, bool) {
	for _, t := range tools {
		if r := erpprofiles.Classify(profile, t.Name, t.Description); r.ToolID == toolID {
			return t, true
		}
	}
	return LiveTool{}, false
}

// PrepareHandoff writes the ticket and prepares the call. It sends nothing. The person who asks may hand over their own
// conversation; IT may hand over any ticket.
func (s *Service) PrepareHandoff(ctx context.Context, org string, a Actor, in HandoffInput) (Handoff, error) {
	if !erpprofiles.IsITSM(in.Profile) {
		return Handoff{}, invalid("Ese sistema de tickets no está soportado todavía: ServiceNow, Jira Service Management o Freshservice.")
	}
	prof, _ := erpprofiles.Get(in.Profile)
	title := clean(in.Title, 160)
	if title == "" {
		return Handoff{}, invalid("Falta el título del ticket.")
	}
	summary := clean(in.Summary, 4000)
	if summary == "" {
		return Handoff{}, invalid("Falta el resumen de la conversación.")
	}
	// the text leaves the company for a third-party system: personal HR, medical or identity data never goes
	if why := OutOfScope(title + "\n" + summary + "\n" + strings.Join(in.Tried, "\n")); why != "" {
		return Handoff{}, invalid("El resumen trae datos de personas (nómina, médicos o de identidad). Quítalos antes de pasarlo al sistema de TI.")
	}
	if in.TicketID != "" {
		t, err := s.ticketFor(ctx, org, a, in.TicketID)
		if err != nil {
			return Handoff{}, err
		}
		_ = t
	}
	tool, ok := findTool(in.Profile, in.Tools, "ticket.create")
	if !ok {
		return Handoff{}, invalid("El servidor de TI de la empresa no ofrece una herramienta para crear tickets. Pide a quien lo administra que la active.")
	}
	// it must be a write: it is carried out as an action that a person approves, never as a read
	if r := erpprofiles.Classify(in.Profile, tool.Name, tool.Description); r.Kind != erpprofiles.Write {
		return Handoff{}, invalid("Esa herramienta no está marcada como una escritura; no se puede usar para crear tickets.")
	}
	prio := PriorityOf(in.Impact, in.Urgency)
	var b strings.Builder
	b.WriteString(summary)
	if len(in.Tried) > 0 {
		b.WriteString("\n\nYa se intentó:\n")
		for _, t := range in.Tried {
			if t = clean(t, 300); t != "" {
				b.WriteString("- " + t + "\n")
			}
		}
	}
	b.WriteString("\n\nCreado desde el chat de la empresa por " + a.Name + ". Resumen de la conversación revisado por la persona.")
	h := Handoff{ID: newID("ho"), TicketID: in.TicketID, Profile: in.Profile, ConnectionID: in.ConnectionID, By: a.ID, Title: title, Description: b.String(),
		Category: clean(in.Category, 60), Priority: prio, Service: clean(in.Service, 100), Status: HandoffDraft, CreatedAt: s.now()}
	args := map[string]any{}
	set := func(canon string, v any) {
		if native, ok := prof.NativeField(canon); ok && v != nil && v != "" {
			name := strings.TrimSpace(strings.SplitN(strings.SplitN(native, " (", 2)[0], " / ", 2)[0])
			args[name] = v
		}
	}
	set("short_description", h.Title)
	set("description", h.Description)
	set("requester", a.Name)
	set("category", h.Category)
	set("priority", nativePriority(in.Profile, prio))
	set("service", h.Service)
	h.Call = &ProposedCall{Tool: tool.Name, Arguments: args, RequiresApproval: true}
	if err := s.put(ctx, org, KindHandoff, h.ID, s.itDept(ctx, org), a.ID, a.ID, h); err != nil {
		return Handoff{}, err
	}
	s.audit(ctx, org, a.ID, "opsit.handoff_prepared", "handoff", h.ID, map[string]any{"profile": in.Profile, "priority": prio})
	return h, nil
}

func (s *Service) handoffFor(ctx context.Context, org string, a Actor, id string) (Handoff, error) {
	h, ok, err := load[Handoff](ctx, s, org, KindHandoff, id)
	if err != nil {
		return h, err
	}
	if !ok || !(h.By == a.ID || s.isIT(ctx, org, a)) {
		return Handoff{}, notFound()
	}
	return h, nil
}

// ConfirmHandoff is the person reading the text and saying it is right (they may have edited the title and the text). The
// proposed call is rebuilt from the confirmed text; it still goes through the approval card.
func (s *Service) ConfirmHandoff(ctx context.Context, org string, a Actor, id, title, description string) (Handoff, error) {
	h, err := s.handoffFor(ctx, org, a, id)
	if err != nil {
		return h, err
	}
	if h.By != a.ID {
		return h, forbidden("Solo quien lo preparó lo confirma.")
	}
	if h.Status != HandoffDraft {
		return h, invalid("Este traspaso ya no es un borrador.")
	}
	if t := clean(title, 160); t != "" {
		h.Title = t
	}
	if d := clean(description, 6000); d != "" {
		h.Description = d
	}
	if why := OutOfScope(h.Title + "\n" + h.Description); why != "" {
		return h, invalid("El texto trae datos de personas (nómina, médicos o de identidad). Quítalos antes de pasarlo al sistema de TI.")
	}
	if prof, ok := erpprofiles.Get(h.Profile); ok && h.Call != nil {
		if n, ok := prof.NativeField("short_description"); ok {
			h.Call.Arguments[strings.TrimSpace(strings.SplitN(strings.SplitN(n, " (", 2)[0], " / ", 2)[0])] = h.Title
		}
		if n, ok := prof.NativeField("description"); ok {
			h.Call.Arguments[strings.TrimSpace(strings.SplitN(strings.SplitN(n, " (", 2)[0], " / ", 2)[0])] = h.Description
		}
	}
	now := s.now()
	h.Status, h.ConfirmedAt = HandoffConfirmed, &now
	if err := s.put(ctx, org, KindHandoff, h.ID, s.itDept(ctx, org), h.By, a.ID, h); err != nil {
		return h, err
	}
	s.audit(ctx, org, a.ID, "opsit.handoff_confirmed", "handoff", h.ID, map[string]any{"profile": h.Profile})
	return h, nil
}

// MarkSent records the reference the ITSM gave back once the approved call ran. A hand-off that was never confirmed
// cannot be marked as sent.
func (s *Service) MarkSent(ctx context.Context, org string, a Actor, id, ref string) (Handoff, error) {
	h, err := s.handoffFor(ctx, org, a, id)
	if err != nil {
		return h, err
	}
	if !(h.Status == HandoffConfirmed || h.Status == HandoffSent && h.ITSMRef == "") {
		return h, invalid("Primero confirma el texto del ticket: lo que no se confirmó no se registra como enviado.")
	}
	ref = clean(ref, 80)
	if ref == "" {
		return h, invalid("Escribe el número que te dio el sistema de TI.")
	}
	h.Status, h.ITSMRef, h.SentBy, h.SendReason = HandoffSent, ref, "person", ""
	if err := s.put(ctx, org, KindHandoff, h.ID, s.itDept(ctx, org), h.By, a.ID, h); err != nil {
		return h, err
	}
	if h.TicketID != "" {
		if t, ok, _ := load[Ticket](ctx, s, org, KindTicket, h.TicketID); ok {
			t.ITSMRef = ref
			_ = s.saveTicket(ctx, org, a.ID, t)
		}
	}
	s.audit(ctx, org, a.ID, "opsit.handoff_sent", "handoff", h.ID, nil)
	return h, nil
}

// SendHandoff creates the ticket in the ITSM through the gateway after the person confirmed the text, and records the number it
// gave back. The confirmation (by the person who prepared it, never by IT on their behalf) is the approval of this exact call;
// the gateway still applies the connection's controls, the grant and the data rules. With no sender, no connection or no
// write permission the hand-off stays confirmed and the answer carries the reason, so the screen offers the manual flow.
// Idempotent: a hand-off already sent is returned as it is.
func (s *Service) SendHandoff(ctx context.Context, org string, a Actor, id string) (Handoff, error) {
	h, err := s.handoffFor(ctx, org, a, id)
	if err != nil {
		return h, err
	}
	if h.Status == HandoffSent {
		return h, nil
	}
	if h.By != a.ID {
		return h, forbidden("Solo quien lo preparó lo envía.")
	}
	if h.Status != HandoffConfirmed || h.Call == nil {
		return h, invalid("Primero confirma el texto del ticket: lo que no se confirmó no se envía.")
	}
	manual := func(reason string) (Handoff, error) {
		h.SendReason = reason
		if err := s.put(ctx, org, KindHandoff, h.ID, s.itDept(ctx, org), h.By, a.ID, h); err != nil {
			return h, err
		}
		s.audit(ctx, org, a.ID, "opsit.handoff_manual", "handoff", h.ID, map[string]any{"reason": reason})
		return h, nil
	}
	if s.ITSM == nil {
		return manual("not_connected")
	}
	ref, err := s.ITSM.Send(ctx, org, a, h)
	if err != nil {
		var m *ErrITSMManual
		if errors.As(err, &m) {
			return manual(m.Reason)
		}
		return manual("failed")
	}
	h.Status, h.ITSMRef, h.SentBy, h.SendReason = HandoffSent, clean(ref, 80), "platform", ""
	if err := s.put(ctx, org, KindHandoff, h.ID, s.itDept(ctx, org), h.By, a.ID, h); err != nil {
		return h, err
	}
	if h.TicketID != "" && h.ITSMRef != "" {
		if t, ok, _ := load[Ticket](ctx, s, org, KindTicket, h.TicketID); ok {
			t.ITSMRef = h.ITSMRef
			_ = s.saveTicket(ctx, org, a.ID, t)
		}
	}
	s.audit(ctx, org, a.ID, "opsit.handoff_sent", "handoff", h.ID, map[string]any{"by": "platform", "ref_known": h.ITSMRef != ""})
	return h, nil
}

// Handoffs lists the person's hand-offs (IT reads all).
func (s *Service) Handoffs(ctx context.Context, org string, a Actor) ([]Handoff, error) {
	all, err := loadAll[Handoff](ctx, s, org, KindHandoff)
	if err != nil {
		return nil, err
	}
	it := s.isIT(ctx, org, a)
	out := []Handoff{}
	for i := len(all) - 1; i >= 0; i-- {
		if it || all[i].By == a.ID {
			out = append(out, all[i])
		}
	}
	return out, nil
}
