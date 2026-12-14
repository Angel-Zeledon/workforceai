// Package qehsops is the work of Calidad y Seguridad e Higiene (docs/auditoria-negocio/2026-12-14-completitud-por-
// departamento.md, Q1 to Q6): non-conformities and corrective actions (CAPA) with root cause and a check that they worked,
// incident and near-miss reports from the people of any department, inspections with their checklists, controlled documents
// (SOPs) with a validity date, the competence of the people for their position, and the indicators of quality and safety.
//
// Like the rest of the product it prepares and checks; a person decides. The legal content of the area (NOM-035 and the
// other STPS norms, ISO 9001 and 45001, the notices to an authority after an accident) is never stated here as fact: the
// screens say «revisa con tu asesor». Every record belongs to one department (bizrec.Guard); the people of other departments
// reach only what the rules give them: they report incidents FROM their own department, they see the steps they owe and the
// documents that apply to them, never the register of the quality department.
package qehsops

import (
	"context"
	"sort"
	"strings"
	"time"

	"aiworkforce/backend/internal/bizrec"
)

// Kinds of record.
const (
	KindNC          = "qe_nc"
	KindIncident    = "qe_incident"
	KindChecklist   = "qe_checklist"
	KindInspection  = "qe_inspection"
	KindDoc         = "qe_doc"
	KindRequirement = "qe_requirement"
	KindCompetence  = "qe_competence"
	KindHours       = "qe_hours"
)

// Service holds the rules over one record store.
type Service struct {
	bizrec.Core
	// CanAttach says whether the actor may read a file of the drive (a photo of an incident); nil = no attachments at all.
	CanAttach func(ctx context.Context, org string, a bizrec.Actor, path string) bool
	// VerifyAfterDays is the wait before the effectiveness of a corrective action is checked (default 30).
	VerifyAfterDays int
}

// New builds the service.
func New(core bizrec.Core) *Service { return &Service{Core: core, VerifyAfterDays: 30} }

const day = "2006-01-02"

func parseDay(s string) (time.Time, bool) {
	t, err := time.Parse(day, strings.TrimSpace(s))
	return t, err == nil
}

func today(now time.Time) time.Time {
	return time.Date(now.Year(), now.Month(), now.Day(), 0, 0, 0, 0, time.UTC)
}

func sortBy[T any](l []T, less func(a, b T) bool) {
	sort.SliceStable(l, func(i, j int) bool { return less(l[i], l[j]) })
}

func (s *Service) person(v bizrec.View, id string) bool {
	if id == "" {
		return false
	}
	if m := v.Model(); m != nil {
		_, ok := m.Person(id)
		return ok
	}
	return true
}

// IsQualityName says whether the name of a department reads as Quality, Safety and Hygiene (the incident register lives there).
func IsQualityName(name string) bool {
	n := bizrec.Fold(name)
	for _, w := range []string{"calidad", "seguridad", "higiene", "ehs", "hse", "sst", "quality", "safety", "qualidade", "seguranca", "salud ocupacional"} {
		if strings.Contains(n, w) {
			return true
		}
	}
	return false
}

// ---- non-conformities and CAPA ----

// NC statuses.
const (
	NCOpen         = "open"         // raised, containment done, no root cause yet
	NCAnalysis     = "analysis"     // root cause written
	NCActions      = "actions"      // corrective plan with owners and dates
	NCVerification = "verification" // all actions done: waiting for the effectiveness check
	NCClosed       = "closed"
)

// Sources of a non-conformity.
var ncSources = map[string]bool{"audit": true, "inspection": true, "customer": true, "incident": true, "process": true, "supplier": true}

// RootCause is the analysis.
type RootCause struct {
	Method string `json:"method"` // 5whys | ishikawa | other
	Text   string `json:"text"`
}

// Action is one corrective step.
type Action struct {
	ID      string     `json:"id"`
	Text    string     `json:"text"`
	OwnerID string     `json:"owner_id"`
	Due     string     `json:"due"`
	DoneAt  *time.Time `json:"done_at,omitempty"`
	DoneBy  string     `json:"done_by,omitempty"`
	Note    string     `json:"note,omitempty"`
	Overdue bool       `json:"overdue,omitempty"`
}

// Effectiveness is the check, after a while, that the corrective actions worked.
type Effectiveness struct {
	VerifyAfter string     `json:"verify_after"` // YYYY-MM-DD: not before
	VerifiedBy  string     `json:"verified_by,omitempty"`
	VerifiedAt  *time.Time `json:"verified_at,omitempty"`
	Result      string     `json:"result,omitempty"` // effective | not_effective
	Note        string     `json:"note,omitempty"`
}

// NC is a non-conformity.
type NC struct {
	bizrec.Meta
	Title         string         `json:"title"`
	Source        string         `json:"source"`
	Description   string         `json:"description"`
	Severity      string         `json:"severity"` // minor | major | critical
	DetectedOn    string         `json:"detected_on"`
	OwnerID       string         `json:"owner_id"`
	Containment   string         `json:"containment,omitempty"` // what was done at once to limit the damage
	RootCause     *RootCause     `json:"root_cause,omitempty"`
	Actions       []Action       `json:"actions,omitempty"`
	PastActions   []Action       `json:"past_actions,omitempty"` // those of a plan that did not work
	Effectiveness *Effectiveness `json:"effectiveness,omitempty"`
	Reopened      int            `json:"reopened,omitempty"`
	FromRecord    string         `json:"from_record,omitempty"` // the incident or inspection it comes from
	ClosedAt      *time.Time     `json:"closed_at,omitempty"`
	Overdue       int            `json:"overdue_actions"` // filled when listing
}

// NCInput raises a non-conformity.
type NCInput struct {
	OfficeID    string `json:"office_id"`
	Title       string `json:"title"`
	Source      string `json:"source"`
	Description string `json:"description"`
	Severity    string `json:"severity"`
	DetectedOn  string `json:"detected_on"`
	OwnerID     string `json:"owner_id"`
	Containment string `json:"containment"`
	FromRecord  string `json:"from_record"`
}

func (s *Service) newNC(v bizrec.View, a bizrec.Actor, in NCInput) (NC, error) {
	var n NC
	var err error
	if n.Title, err = s.Text(in.Title, 160, true); err != nil {
		return n, err
	}
	if n.Description, err = s.Text(in.Description, 1500, true); err != nil {
		return n, err
	}
	if n.Containment, err = s.Text(in.Containment, 600, false); err != nil {
		return n, err
	}
	if !ncSources[in.Source] || (in.Severity != "minor" && in.Severity != "major" && in.Severity != "critical") {
		return n, bizrec.BadInput("qe_bad_nc")
	}
	if _, ok := parseDay(in.DetectedOn); !ok {
		return n, bizrec.BadInput("ofi_bad_date")
	}
	if !s.person(v, in.OwnerID) {
		return n, bizrec.BadInput("qe_owner_required")
	}
	n.Meta = s.NewMeta(a, in.OfficeID, NCOpen)
	n.Source, n.Severity, n.DetectedOn, n.OwnerID, n.FromRecord = in.Source, in.Severity, in.DetectedOn, in.OwnerID, in.FromRecord
	return n, nil
}

// RaiseNC opens a non-conformity in the department.
func (s *Service) RaiseNC(ctx context.Context, org string, a bizrec.Actor, in NCInput) (NC, error) {
	v, err := s.RequireOffice(ctx, org, a, in.OfficeID)
	if err != nil {
		return NC{}, err
	}
	n, err := s.newNC(v, a, in)
	if err != nil {
		return n, err
	}
	if err := s.Save(ctx, org, KindNC, &n); err != nil {
		return n, err
	}
	s.Log(ctx, org, a, "quality.nc_raised", n.ID, map[string]any{"office": n.OfficeID, "severity": n.Severity, "source": n.Source})
	return n, nil
}

func (s *Service) loadNC(ctx context.Context, org string, a bizrec.Actor, id string) (NC, bizrec.View, error) {
	n, v, err := bizrec.ReadTyped[NC](ctx, s.Core, org, a, KindNC, id)
	if err != nil {
		return n, v, err
	}
	if !v.Member(a, n.OfficeID) {
		return n, v, bizrec.NotAllowed("ofi_other_office")
	}
	return n, v, nil
}

// SetRootCause writes the analysis. Without it no plan can be agreed: acting before understanding is how the same defect returns.
func (s *Service) SetRootCause(ctx context.Context, org string, a bizrec.Actor, id string, rc RootCause) (NC, error) {
	n, _, err := s.loadNC(ctx, org, a, id)
	if err != nil {
		return n, err
	}
	if n.Status != NCOpen && n.Status != NCAnalysis {
		return n, bizrec.Clash("ofi_bad_state")
	}
	if rc.Method != "5whys" && rc.Method != "ishikawa" && rc.Method != "other" {
		return n, bizrec.BadInput("qe_bad_nc")
	}
	if rc.Text, err = s.Text(rc.Text, 1500, true); err != nil {
		return n, err
	}
	n.RootCause, n.Status = &rc, NCAnalysis
	if err := s.Save(ctx, org, KindNC, &n); err != nil {
		return n, err
	}
	s.Log(ctx, org, a, "quality.nc_root_cause", n.ID, map[string]any{"method": rc.Method})
	return n, nil
}

// ActionInput is a step of the plan.
type ActionInput struct {
	Text    string `json:"text"`
	OwnerID string `json:"owner_id"`
	Due     string `json:"due"`
}

// SetPlan agrees the corrective actions: each with an owner and a date.
func (s *Service) SetPlan(ctx context.Context, org string, a bizrec.Actor, id string, in []ActionInput) (NC, error) {
	n, v, err := s.loadNC(ctx, org, a, id)
	if err != nil {
		return n, err
	}
	if n.RootCause == nil {
		return n, bizrec.Clash("qe_root_cause_first")
	}
	if n.Status != NCAnalysis && n.Status != NCActions {
		return n, bizrec.Clash("ofi_bad_state")
	}
	if len(in) == 0 || len(in) > 20 {
		return n, bizrec.BadInput("qe_plan_required")
	}
	now := today(s.Clock())
	acts := make([]Action, 0, len(in))
	for _, x := range in {
		d, ok := parseDay(x.Due)
		if !ok || d.Before(now) || d.After(now.AddDate(3, 0, 0)) {
			return n, bizrec.BadInput("qe_action_date")
		}
		if !s.person(v, x.OwnerID) {
			return n, bizrec.BadInput("qe_owner_required")
		}
		txt, err := s.Text(x.Text, 500, true)
		if err != nil {
			return n, err
		}
		acts = append(acts, Action{ID: bizrec.NewID(), Text: txt, OwnerID: x.OwnerID, Due: x.Due})
	}
	n.Actions, n.Status = acts, NCActions
	if err := s.Save(ctx, org, KindNC, &n); err != nil {
		return n, err
	}
	s.Log(ctx, org, a, "quality.nc_plan", n.ID, map[string]any{"actions": len(acts)})
	return n, nil
}

// CompleteAction marks a step done: by its owner (from any department: they reach only this step) or by the leader.
func (s *Service) CompleteAction(ctx context.Context, org string, a bizrec.Actor, ncID, actionID, note string) (NC, error) {
	var n NC
	r, err := s.Store.Get(ctx, org, ncID)
	if err != nil || r.Kind != KindNC {
		return n, bizrec.Missing("ofi_not_found")
	}
	n = bizrec.FromRecord[NC](r)
	idx := -1
	for i, x := range n.Actions {
		if x.ID == actionID {
			idx = i
		}
	}
	if idx < 0 || (n.Actions[idx].OwnerID != a.ID && !s.View(ctx, org).Lead(a, n.OfficeID)) || a.ID == "" {
		return n, bizrec.Missing("ofi_not_found")
	}
	if n.Status != NCActions || n.Actions[idx].DoneAt != nil {
		return n, bizrec.Clash("ofi_bad_state")
	}
	txt, err := s.Text(note, 400, false)
	if err != nil {
		return n, err
	}
	now := s.Clock()
	n.Actions[idx].DoneAt, n.Actions[idx].DoneBy, n.Actions[idx].Note = &now, a.ID, txt
	pending := 0
	for _, x := range n.Actions {
		if x.DoneAt == nil {
			pending++
		}
	}
	if pending == 0 {
		n.Status = NCVerification
		after := s.VerifyAfterDays
		if after <= 0 {
			after = 30
		}
		n.Effectiveness = &Effectiveness{VerifyAfter: today(now).AddDate(0, 0, after).Format(day)}
	}
	if err := s.Save(ctx, org, KindNC, &n); err != nil {
		return n, err
	}
	s.Log(ctx, org, a, "quality.nc_action_done", n.ID, map[string]any{"action": actionID, "status": n.Status})
	return n, nil
}

// VerifyEffectiveness is the check that the corrective actions worked. It is done after the wait, by somebody who did not
// own the non-conformity nor any of its actions. Effective closes it; not effective sends it back to the analysis (the plan
// that failed is kept).
func (s *Service) VerifyEffectiveness(ctx context.Context, org string, a bizrec.Actor, id string, effective bool, note string) (NC, error) {
	n, _, err := s.loadNC(ctx, org, a, id)
	if err != nil {
		return n, err
	}
	if n.Status != NCVerification || n.Effectiveness == nil {
		return n, bizrec.Clash("qe_not_ready_to_close")
	}
	if a.ID == n.OwnerID {
		return n, bizrec.NotAllowed("qe_sod")
	}
	for _, x := range n.Actions {
		if x.OwnerID == a.ID || x.DoneBy == a.ID {
			return n, bizrec.NotAllowed("qe_sod")
		}
	}
	if d, ok := parseDay(n.Effectiveness.VerifyAfter); ok && today(s.Clock()).Before(d) {
		return n, bizrec.Clash("qe_too_early")
	}
	txt, err := s.Text(note, 600, true)
	if err != nil {
		return n, err
	}
	now := s.Clock()
	n.Effectiveness.VerifiedBy, n.Effectiveness.VerifiedAt, n.Effectiveness.Note = a.ID, &now, txt
	if effective {
		n.Effectiveness.Result, n.Status, n.ClosedAt = "effective", NCClosed, &now
	} else {
		n.Effectiveness.Result = "not_effective"
		n.PastActions = append(n.PastActions, n.Actions...)
		n.Actions, n.Status, n.Reopened = nil, NCAnalysis, n.Reopened+1
	}
	if err := s.Save(ctx, org, KindNC, &n); err != nil {
		return n, err
	}
	s.Log(ctx, org, a, "quality.nc_verified", n.ID, map[string]any{"effective": effective, "status": n.Status})
	return n, nil
}

// NCs lists the non-conformities of the department with the overdue steps marked. Open ones first, newest first.
func (s *Service) NCs(ctx context.Context, org string, a bizrec.Actor, office string) ([]NC, error) {
	all, _, err := bizrec.ListTyped[NC](ctx, s.Core, org, a, KindNC)
	if err != nil {
		return nil, err
	}
	now := today(s.Clock())
	out := make([]NC, 0, len(all))
	for _, n := range all {
		if office != "" && n.OfficeID != office {
			continue
		}
		for i := range n.Actions {
			if d, ok := parseDay(n.Actions[i].Due); ok && n.Actions[i].DoneAt == nil && d.Before(now) && n.Status != NCClosed {
				n.Actions[i].Overdue = true
				n.Overdue++
			}
		}
		out = append(out, n)
	}
	sortBy(out, func(x, y NC) bool { return (x.Status != NCClosed) && (y.Status == NCClosed) })
	return out, nil
}

// MyAction is a corrective step somebody owes, with nothing of the register around it.
type MyAction struct {
	NCID     string `json:"nc_id"`
	Title    string `json:"title"`
	ActionID string `json:"action_id"`
	Text     string `json:"text"`
	Due      string `json:"due"`
	Overdue  bool   `json:"overdue"`
}

// MyActions lists the open steps the actor owes, wherever the non-conformity is kept.
func (s *Service) MyActions(ctx context.Context, org string, a bizrec.Actor) ([]MyAction, error) {
	rs, err := s.Store.List(ctx, org, KindNC)
	if err != nil {
		return nil, err
	}
	now := today(s.Clock())
	out := []MyAction{}
	for _, r := range rs {
		n := bizrec.FromRecord[NC](r)
		if n.Status != NCActions || a.ID == "" {
			continue
		}
		for _, x := range n.Actions {
			if x.OwnerID == a.ID && x.DoneAt == nil {
				d, _ := parseDay(x.Due)
				out = append(out, MyAction{NCID: n.ID, Title: n.Title, ActionID: x.ID, Text: x.Text, Due: x.Due, Overdue: d.Before(now)})
			}
		}
	}
	sortBy(out, func(x, y MyAction) bool { return x.Due < y.Due })
	return out, nil
}
