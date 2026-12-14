package opsit

import (
	"context"
	"sort"
	"strings"
	"time"
)

// IT change windows, freeze and the CAB (change 16 of the audit, ITIL 4 change enablement): the calendar says when a change
// may go in and when nothing may (a freeze); a request for change (RFC) is checked for completeness BEFORE it reaches the
// committee, so the CAB agenda only holds requests that are ready, ordered by risk. The platform decides nothing about
// the change itself: it keeps the calendar, the completeness check and the record of who approved.

// Kinds of window.
const (
	WindowOpen   = "window" // changes are welcome in it
	WindowFreeze = "freeze" // no change goes in
)

// Types of change.
const (
	ChangeStandard  = "standard"  // pre-approved, low risk
	ChangeNormal    = "normal"    // goes through the CAB
	ChangeEmergency = "emergency" // approved fast; the freeze does not stop it, but it says why
)

// Statuses of an RFC.
const (
	RFCDraft       = "draft"
	RFCSubmitted   = "submitted" // waiting for the CAB
	RFCApproved    = "approved"
	RFCRejected    = "rejected"
	RFCImplemented = "implemented"
	RFCFailed      = "failed"
)

// ChangeWindow is a stretch of time with a meaning.
type ChangeWindow struct {
	ID    string    `json:"id"`
	Kind  string    `json:"kind"`
	Title string    `json:"title"`
	Start time.Time `json:"start"`
	End   time.Time `json:"end"`
	By    string    `json:"by"`
}

// RFC is a request for change.
type RFC struct {
	ID          string     `json:"id"`
	Title       string     `json:"title"`
	Type        string     `json:"type"`
	Description string     `json:"description"`
	Reason      string     `json:"reason"`
	Systems     []string   `json:"systems"`
	Plan        string     `json:"plan"`
	Rollback    string     `json:"rollback"`
	Tests       string     `json:"tests"`
	Comms       string     `json:"comms"`
	Risk        string     `json:"risk"` // low | medium | high
	Start       *time.Time `json:"start,omitempty"`
	End         *time.Time `json:"end,omitempty"`
	Emergency   string     `json:"emergency_reason,omitempty"`
	Status      string     `json:"status"`
	Requester   string     `json:"requester"`
	Approvals   []Approval `json:"approvals"`
	Result      string     `json:"result,omitempty"`
	CreatedAt   time.Time  `json:"created_at"`
}

// Completeness is what is missing from an RFC.
type Completeness struct {
	Missing  []string `json:"missing"`  // codes: description reason systems plan rollback tests window comms
	Problems []string `json:"problems"` // freeze | outside_window | rollback_empty | emergency_reason | window_order
	Ready    bool     `json:"ready"`
}

// Windows lists them (every person of the company may read them: they say when IT changes things).
func (s *Service) Windows(ctx context.Context, org string) ([]ChangeWindow, error) {
	all, err := loadAll[ChangeWindow](ctx, s, org, KindWindow)
	sort.Slice(all, func(i, j int) bool { return all[i].Start.Before(all[j].Start) })
	return all, err
}

// SaveWindow adds a window or a freeze. IT administration, the IT leaders and the direction.
func (s *Service) SaveWindow(ctx context.Context, org string, a Actor, w ChangeWindow) (ChangeWindow, error) {
	if !s.isIT(ctx, org, a) && !a.Business {
		return ChangeWindow{}, forbidden("El calendario de cambios lo mantiene TI.")
	}
	if w.Kind != WindowOpen && w.Kind != WindowFreeze {
		return ChangeWindow{}, invalid("Elige si es una ventana de cambios o un congelamiento.")
	}
	if !w.End.After(w.Start) || w.End.Sub(w.Start) > 90*24*time.Hour {
		return ChangeWindow{}, invalid("El fin debe ser posterior al inicio (máximo 90 días).")
	}
	w.Title = clean(w.Title, 120)
	if w.Title == "" {
		return ChangeWindow{}, invalid("Ponle un nombre.")
	}
	if w.ID == "" {
		w.ID = newID("win")
	}
	w.By = a.ID
	if err := s.put(ctx, org, KindWindow, w.ID, s.itDept(ctx, org), "", a.ID, w); err != nil {
		return ChangeWindow{}, err
	}
	s.audit(ctx, org, a.ID, "opsit.window_saved", "change_window", w.ID, map[string]any{"kind": w.Kind})
	return w, nil
}

// DeleteWindow removes one.
func (s *Service) DeleteWindow(ctx context.Context, org string, a Actor, id string) error {
	if !s.isIT(ctx, org, a) && !a.Business {
		return forbidden("El calendario de cambios lo mantiene TI.")
	}
	return s.Store.Delete(ctx, org, KindWindow, id)
}

// Frozen says whether a freeze covers a moment. Anything that changes configuration on its own (an agent change request)
// asks this before it goes in.
func (s *Service) Frozen(ctx context.Context, org string, at time.Time) (ChangeWindow, bool) {
	ws, _ := s.Windows(ctx, org)
	for _, w := range ws {
		if w.Kind == WindowFreeze && !at.Before(w.Start) && at.Before(w.End) {
			return w, true
		}
	}
	return ChangeWindow{}, false
}

// Check says what an RFC lacks.
func Check(r RFC, ws []ChangeWindow) Completeness {
	c := Completeness{Missing: []string{}, Problems: []string{}}
	empty := func(s string) bool { return strings.TrimSpace(s) == "" }
	if empty(r.Description) {
		c.Missing = append(c.Missing, "description")
	}
	if empty(r.Reason) {
		c.Missing = append(c.Missing, "reason")
	}
	if len(r.Systems) == 0 {
		c.Missing = append(c.Missing, "systems")
	}
	if empty(r.Plan) {
		c.Missing = append(c.Missing, "plan")
	}
	if empty(r.Rollback) {
		c.Missing = append(c.Missing, "rollback")
	} else if len([]rune(strings.TrimSpace(r.Rollback))) < 20 {
		c.Problems = append(c.Problems, "rollback_empty") // «ver plan»: a line that says nothing
	}
	if r.Risk != "low" && empty(r.Tests) {
		c.Missing = append(c.Missing, "tests")
	}
	if r.Risk == "high" && empty(r.Comms) {
		c.Missing = append(c.Missing, "comms")
	}
	if r.Start == nil || r.End == nil {
		c.Missing = append(c.Missing, "window")
	} else if !r.End.After(*r.Start) {
		c.Problems = append(c.Problems, "window_order")
	} else {
		inOpen, anyOpen := false, false
		for _, w := range ws {
			overlaps := r.Start.Before(w.End) && r.End.After(w.Start)
			switch {
			case w.Kind == WindowFreeze && overlaps && r.Type != ChangeEmergency:
				c.Problems = append(c.Problems, "freeze")
			case w.Kind == WindowOpen:
				anyOpen = true
				inOpen = inOpen || !r.Start.Before(w.Start) && !r.End.After(w.End)
			}
		}
		if anyOpen && !inOpen && r.Type != ChangeEmergency {
			c.Problems = append(c.Problems, "outside_window")
		}
	}
	if r.Type == ChangeEmergency && empty(r.Emergency) {
		c.Problems = append(c.Problems, "emergency_reason")
	}
	c.Ready = len(c.Missing) == 0 && len(c.Problems) == 0
	return c
}

// RFCInput is what the requester writes.
type RFCInput struct {
	ID          string     `json:"id"`
	Title       string     `json:"title"`
	Type        string     `json:"type"`
	Description string     `json:"description"`
	Reason      string     `json:"reason"`
	Systems     []string   `json:"systems"`
	Plan        string     `json:"plan"`
	Rollback    string     `json:"rollback"`
	Tests       string     `json:"tests"`
	Comms       string     `json:"comms"`
	Risk        string     `json:"risk"`
	Start       *time.Time `json:"start"`
	End         *time.Time `json:"end"`
	Emergency   string     `json:"emergency_reason"`
}

// RFCView is an RFC with its completeness.
type RFCView struct {
	RFC
	Completeness Completeness `json:"completeness"`
}

// SaveRFC creates or updates a draft RFC. Anyone of IT may write one; a person of the company may too (it is their change).
func (s *Service) SaveRFC(ctx context.Context, org string, a Actor, in RFCInput) (RFCView, error) {
	if !s.isIT(ctx, org, a) && !a.Business && len(a.Led) == 0 {
		return RFCView{}, forbidden("Las solicitudes de cambio las escribe el equipo de TI.")
	}
	r := RFC{ID: in.ID, Requester: a.ID, Status: RFCDraft, CreatedAt: s.now(), Approvals: []Approval{}}
	if r.ID != "" {
		old, ok, _ := load[RFC](ctx, s, org, KindRFC, r.ID)
		if !ok || old.Requester != a.ID {
			return RFCView{}, notFound()
		}
		if old.Status != RFCDraft {
			return RFCView{}, invalid("Esta solicitud ya salió de borrador.")
		}
		r = old
	} else {
		r.ID = newID("rfc")
	}
	r.Title = clean(in.Title, 160)
	if r.Title == "" {
		return RFCView{}, invalid("Ponle un título a la solicitud.")
	}
	switch in.Type {
	case ChangeStandard, ChangeNormal, ChangeEmergency:
		r.Type = in.Type
	default:
		r.Type = ChangeNormal
	}
	switch in.Risk {
	case "low", "medium", "high":
		r.Risk = in.Risk
	default:
		r.Risk = "medium"
	}
	r.Description, r.Reason, r.Plan, r.Rollback, r.Tests, r.Comms, r.Emergency = clean(in.Description, 3000), clean(in.Reason, 1500), clean(in.Plan, 3000), clean(in.Rollback, 2000), clean(in.Tests, 2000), clean(in.Comms, 1500), clean(in.Emergency, 600)
	r.Systems = nil
	for _, x := range in.Systems {
		if x = clean(x, 80); x != "" && len(r.Systems) < 30 {
			r.Systems = append(r.Systems, x)
		}
	}
	r.Start, r.End = in.Start, in.End
	if err := s.put(ctx, org, KindRFC, r.ID, s.itDept(ctx, org), r.Requester, a.ID, r); err != nil {
		return RFCView{}, err
	}
	ws, _ := s.Windows(ctx, org)
	return RFCView{RFC: r, Completeness: Check(r, ws)}, nil
}

// SubmitRFC sends a complete RFC to the committee. An incomplete one is returned with what is missing, and never reaches
// the agenda. A standard change of low risk is pre-approved.
func (s *Service) SubmitRFC(ctx context.Context, org string, a Actor, id string) (RFCView, error) {
	r, ok, err := load[RFC](ctx, s, org, KindRFC, id)
	if err != nil {
		return RFCView{}, err
	}
	if !ok || r.Requester != a.ID {
		return RFCView{}, notFound()
	}
	if r.Status != RFCDraft {
		return RFCView{}, invalid("Esta solicitud ya se envió.")
	}
	ws, _ := s.Windows(ctx, org)
	c := Check(r, ws)
	if !c.Ready {
		return RFCView{RFC: r, Completeness: c}, invalid("A la solicitud le falta información. Complétala antes de enviarla al comité.")
	}
	r.Status = RFCSubmitted
	if r.Type == ChangeStandard && r.Risk == "low" {
		r.Status = RFCApproved
		r.Approvals = append(r.Approvals, Approval{By: "standard", Role: "standard", At: s.now(), Note: "cambio estándar de bajo riesgo"})
	}
	if err := s.put(ctx, org, KindRFC, r.ID, s.itDept(ctx, org), r.Requester, a.ID, r); err != nil {
		return RFCView{}, err
	}
	s.audit(ctx, org, a.ID, "opsit.rfc_submitted", "rfc", r.ID, map[string]any{"type": r.Type, "risk": r.Risk})
	return RFCView{RFC: r, Completeness: c}, nil
}

// DecideRFC records the committee's decision. Nobody approves their own request; a high-risk change needs two people.
func (s *Service) DecideRFC(ctx context.Context, org string, a Actor, id string, approve bool, note string) (RFCView, error) {
	if !s.isIT(ctx, org, a) && !a.Business {
		return RFCView{}, forbidden("El comité de cambios lo integra TI y la dirección.")
	}
	r, ok, err := load[RFC](ctx, s, org, KindRFC, id)
	if err != nil {
		return RFCView{}, err
	}
	if !ok {
		return RFCView{}, notFound()
	}
	if r.Status != RFCSubmitted {
		return RFCView{}, invalid("Esta solicitud no espera decisión.")
	}
	if r.Requester == a.ID {
		return RFCView{}, forbidden("Nadie aprueba su propio cambio.")
	}
	for _, ap := range r.Approvals {
		if ap.By == a.ID {
			return RFCView{}, invalid("Ya diste tu decisión sobre este cambio.")
		}
	}
	ws, _ := s.Windows(ctx, org)
	if c := Check(r, ws); !c.Ready && approve { // the calendar may have changed since it was sent
		return RFCView{RFC: r, Completeness: c}, invalid("La solicitud ya no cumple: el calendario cambió. Devuélvela al solicitante.")
	}
	r.Approvals = append(r.Approvals, Approval{By: a.ID, Role: "cab", At: s.now(), Note: clean(note, 300)})
	switch {
	case !approve:
		r.Status = RFCRejected
	case r.Risk == "high" && len(r.Approvals) < 2:
	default:
		r.Status = RFCApproved
	}
	if err := s.put(ctx, org, KindRFC, r.ID, s.itDept(ctx, org), r.Requester, a.ID, r); err != nil {
		return RFCView{}, err
	}
	s.audit(ctx, org, a.ID, "opsit.rfc_decided", "rfc", r.ID, map[string]any{"approve": approve, "status": r.Status})
	return RFCView{RFC: r, Completeness: Check(r, ws)}, nil
}

// CloseRFC records the result of an approved change.
func (s *Service) CloseRFC(ctx context.Context, org string, a Actor, id string, ok bool, result string) (RFCView, error) {
	r, found, err := load[RFC](ctx, s, org, KindRFC, id)
	if err != nil || !found {
		return RFCView{}, notFound()
	}
	if !s.isIT(ctx, org, a) && r.Requester != a.ID {
		return RFCView{}, forbidden("Lo cierra quien lo hizo o TI.")
	}
	if r.Status != RFCApproved {
		return RFCView{}, invalid("Solo se cierra un cambio aprobado.")
	}
	r.Status = RFCImplemented
	if !ok {
		r.Status = RFCFailed
	}
	r.Result = clean(result, 1000)
	if err := s.put(ctx, org, KindRFC, r.ID, s.itDept(ctx, org), r.Requester, a.ID, r); err != nil {
		return RFCView{}, err
	}
	return RFCView{RFC: r}, nil
}

// RFCs lists them (IT and the direction; the requester reads their own).
func (s *Service) RFCs(ctx context.Context, org string, a Actor, status string) ([]RFCView, error) {
	all, err := loadAll[RFC](ctx, s, org, KindRFC)
	if err != nil {
		return nil, err
	}
	ws, _ := s.Windows(ctx, org)
	it := s.isIT(ctx, org, a) || a.Business
	out := []RFCView{}
	for i := len(all) - 1; i >= 0; i-- {
		r := all[i]
		if (status == "" || r.Status == status) && (it || r.Requester == a.ID) {
			out = append(out, RFCView{RFC: r, Completeness: Check(r, ws)})
		}
	}
	return out, nil
}

var riskRank = map[string]int{"high": 0, "medium": 1, "low": 2}

// Agenda is the list the CAB meets with: the submitted RFCs, emergencies first, then by risk, then by start.
func (s *Service) Agenda(ctx context.Context, org string, a Actor) ([]RFCView, error) {
	if !s.isIT(ctx, org, a) && !a.Business {
		return nil, forbidden("La agenda del comité la ve TI.")
	}
	all, err := s.RFCs(ctx, org, a, RFCSubmitted)
	if err != nil {
		return nil, err
	}
	sort.SliceStable(all, func(i, j int) bool {
		ei, ej := all[i].Type == ChangeEmergency, all[j].Type == ChangeEmergency
		if ei != ej {
			return ei
		}
		if riskRank[all[i].Risk] != riskRank[all[j].Risk] {
			return riskRank[all[i].Risk] < riskRank[all[j].Risk]
		}
		if all[i].Start != nil && all[j].Start != nil {
			return all[i].Start.Before(*all[j].Start)
		}
		return all[i].CreatedAt.Before(all[j].CreatedAt)
	})
	return all, nil
}
