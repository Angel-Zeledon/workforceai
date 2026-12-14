package grcops

import (
	"context"
	"time"

	"aiworkforce/backend/internal/bizrec"
)

// ---- internal audit plan and fieldwork ----

// Audit statuses, in order.
var auditFlow = []string{"planned", "fieldwork", "reporting", "closed"}

// FieldNote is a line of the fieldwork.
type FieldNote struct {
	At   time.Time `json:"at"`
	By   string    `json:"by"`
	Text string    `json:"text"`
}

// Audit is one engagement of the annual plan.
type Audit struct {
	bizrec.Meta
	Title         string      `json:"title"`
	AreaOfficeID  string      `json:"area_office_id"` // the department being audited
	Scope         string      `json:"scope,omitempty"`
	Year          int         `json:"year"`
	Quarter       int         `json:"quarter"`
	LeadAuditorID string      `json:"lead_auditor_id"`
	ControlIDs    []string    `json:"control_ids,omitempty"`
	Fieldwork     []FieldNote `json:"fieldwork,omitempty"`
	Findings      int         `json:"findings"` // filled when listing
}

// AuditInput plans an engagement.
type AuditInput struct {
	OfficeID      string   `json:"office_id"`
	Title         string   `json:"title"`
	AreaOfficeID  string   `json:"area_office_id"`
	Scope         string   `json:"scope"`
	Year          int      `json:"year"`
	Quarter       int      `json:"quarter"`
	LeadAuditorID string   `json:"lead_auditor_id"`
	ControlIDs    []string `json:"control_ids"`
}

// PlanAudit adds an engagement. The area audited must be a department other than the one that keeps the plan and none the
// lead auditor (nor the person planning it) belongs to: an auditor never audits their own department.
func (s *Service) PlanAudit(ctx context.Context, org string, a bizrec.Actor, in AuditInput) (Audit, error) {
	var au Audit
	v, err := s.RequireOffice(ctx, org, a, in.OfficeID)
	if err != nil {
		return au, err
	}
	if in.AreaOfficeID == "" {
		return au, bizrec.BadInput("grc_area_required")
	}
	if m := v.Model(); m != nil {
		if _, ok := m.Office(in.AreaOfficeID); !ok {
			return au, bizrec.Missing("ofi_not_found")
		}
	}
	if !independent(v, a, in.AreaOfficeID, in.OfficeID) || !independent(v, bizrec.Actor{ID: in.LeadAuditorID}, in.AreaOfficeID, in.OfficeID) {
		return au, bizrec.NotAllowed("grc_independence")
	}
	if !s.person(v, in.LeadAuditorID) {
		return au, bizrec.BadInput("grc_owner_required")
	}
	if in.Quarter < 1 || in.Quarter > 4 || in.Year < 2020 || in.Year > 2100 {
		return au, bizrec.BadInput("grc_bad_audit")
	}
	if au.Title, err = s.Text(in.Title, 160, true); err != nil {
		return au, err
	}
	if au.Scope, err = s.Text(in.Scope, 800, false); err != nil {
		return au, err
	}
	au.Meta = s.NewMeta(a, in.OfficeID, "planned")
	au.AreaOfficeID, au.Year, au.Quarter, au.LeadAuditorID, au.ControlIDs = in.AreaOfficeID, in.Year, in.Quarter, in.LeadAuditorID, in.ControlIDs
	if err := s.Save(ctx, org, KindAudit, &au); err != nil {
		return au, err
	}
	s.Log(ctx, org, a, "grc.audit_planned", au.ID, map[string]any{"office": au.OfficeID, "area": au.AreaOfficeID, "year": au.Year, "quarter": au.Quarter})
	return au, nil
}

func (s *Service) loadAudit(ctx context.Context, org string, a bizrec.Actor, id string) (Audit, bizrec.View, error) {
	au, v, err := bizrec.ReadTyped[Audit](ctx, s.Core, org, a, KindAudit, id)
	if err != nil {
		return au, v, err
	}
	if !v.Member(a, au.OfficeID) {
		return au, v, bizrec.NotAllowed("ofi_other_office")
	}
	if !independent(v, a, au.AreaOfficeID, au.OfficeID) {
		return au, v, bizrec.NotAllowed("grc_independence")
	}
	return au, v, nil
}

// AdvanceAudit moves the engagement to the next stage (planned, fieldwork, reporting, closed).
func (s *Service) AdvanceAudit(ctx context.Context, org string, a bizrec.Actor, id string) (Audit, error) {
	au, _, err := s.loadAudit(ctx, org, a, id)
	if err != nil {
		return au, err
	}
	i := -1
	for k, st := range auditFlow {
		if st == au.Status {
			i = k
		}
	}
	if i < 0 || i == len(auditFlow)-1 {
		return au, bizrec.Clash("ofi_bad_state")
	}
	au.Status = auditFlow[i+1]
	if err := s.Save(ctx, org, KindAudit, &au); err != nil {
		return au, err
	}
	s.Log(ctx, org, a, "grc.audit_advanced", au.ID, map[string]any{"status": au.Status})
	return au, nil
}

// AddFieldwork writes a line of the fieldwork (only while the engagement is in fieldwork).
func (s *Service) AddFieldwork(ctx context.Context, org string, a bizrec.Actor, id, text string) (Audit, error) {
	au, _, err := s.loadAudit(ctx, org, a, id)
	if err != nil {
		return au, err
	}
	if au.Status != "fieldwork" {
		return au, bizrec.Clash("ofi_bad_state")
	}
	t, err := s.Text(text, 1000, true)
	if err != nil {
		return au, err
	}
	if len(au.Fieldwork) >= 200 {
		return au, bizrec.BadInput("ofi_too_many")
	}
	au.Fieldwork = append(au.Fieldwork, FieldNote{At: s.Clock(), By: a.ID, Text: t})
	if err := s.Save(ctx, org, KindAudit, &au); err != nil {
		return au, err
	}
	s.Log(ctx, org, a, "grc.audit_fieldwork", au.ID, map[string]any{"lines": len(au.Fieldwork)})
	return au, nil
}

// Audits lists the plan with the number of findings of each engagement.
func (s *Service) Audits(ctx context.Context, org string, a bizrec.Actor, office string) ([]Audit, error) {
	all, _, err := bizrec.ListTyped[Audit](ctx, s.Core, org, a, KindAudit)
	if err != nil {
		return nil, err
	}
	fs, _, err := bizrec.ListTyped[Finding](ctx, s.Core, org, a, KindFinding)
	if err != nil {
		return nil, err
	}
	n := map[string]int{}
	for _, f := range fs {
		n[f.AuditID]++
	}
	out := make([]Audit, 0, len(all))
	for _, au := range all {
		if office == "" || au.OfficeID == office {
			au.Findings = n[au.ID]
			out = append(out, au)
		}
	}
	sortBy(out, func(x, y Audit) bool { return x.Year*10+x.Quarter > y.Year*10+y.Quarter })
	return out, nil
}

// ---- findings and action plans ----

// Finding statuses.
const (
	FindOpen         = "open"         // raised, no plan yet
	FindPlanAgreed   = "plan_agreed"  // actions with owner and date
	FindInProgress   = "in_progress"  // some actions done
	FindVerification = "verification" // all done, waiting for the auditor to verify
	FindClosed       = "closed"
	FindRiskAccepted = "risk_accepted" // the leader accepted the risk instead of acting
)

// Action is one step of an action plan.
type Action struct {
	ID      string     `json:"id"`
	Text    string     `json:"text"`
	OwnerID string     `json:"owner_id"`
	Due     string     `json:"due"`
	DoneAt  *time.Time `json:"done_at,omitempty"`
	DoneBy  string     `json:"done_by,omitempty"`
	Note    string     `json:"note,omitempty"`
	Overdue bool       `json:"overdue,omitempty"` // filled when listing
}

// Followup is a dated note of the follow-up.
type Followup struct {
	At   time.Time `json:"at"`
	By   string    `json:"by"`
	Note string    `json:"note"`
}

// Finding is something an audit or a test found, followed until it is closed.
type Finding struct {
	bizrec.Meta
	AuditID      string     `json:"audit_id,omitempty"`
	TestID       string     `json:"test_id,omitempty"`
	AreaOfficeID string     `json:"area_office_id"`
	Title        string     `json:"title"`
	Condition    string     `json:"condition,omitempty"` // what was found
	Criteria     string     `json:"criteria,omitempty"`  // what it should be
	Cause        string     `json:"cause,omitempty"`
	Effect       string     `json:"effect,omitempty"`
	Severity     string     `json:"severity"` // low | medium | high
	OwnerID      string     `json:"owner_id"` // the person of the audited area who answers for it
	Actions      []Action   `json:"actions,omitempty"`
	Followups    []Followup `json:"followups,omitempty"`
	ClosedBy     string     `json:"closed_by,omitempty"`
	CloseNote    string     `json:"close_note,omitempty"`
	AcceptedBy   string     `json:"accepted_by,omitempty"`
	Overdue      int        `json:"overdue_actions"` // filled when listing
}

// FindingInput raises a finding.
type FindingInput struct {
	AuditID   string `json:"audit_id"`
	TestID    string `json:"test_id"`
	Title     string `json:"title"`
	Condition string `json:"condition"`
	Criteria  string `json:"criteria"`
	Cause     string `json:"cause"`
	Effect    string `json:"effect"`
	Severity  string `json:"severity"`
	OwnerID   string `json:"owner_id"`
}

// RaiseFinding records a finding of an engagement or of a deficient test. The auditor is independent of the area.
func (s *Service) RaiseFinding(ctx context.Context, org string, a bizrec.Actor, in FindingInput) (Finding, error) {
	var f Finding
	var office, area string
	var v bizrec.View
	switch {
	case in.AuditID != "":
		au, vv, err := s.loadAudit(ctx, org, a, in.AuditID)
		if err != nil {
			return f, err
		}
		if au.Status != "fieldwork" && au.Status != "reporting" {
			return f, bizrec.Clash("ofi_bad_state")
		}
		office, area, v = au.OfficeID, au.AreaOfficeID, vv
	case in.TestID != "":
		t, vv, err := bizrec.ReadTyped[Test](ctx, s.Core, org, a, KindTest, in.TestID)
		if err != nil {
			return f, err
		}
		c, _, err := bizrec.ReadTyped[Control](ctx, s.Core, org, a, KindControl, t.ParentID)
		if err != nil || t.Result != ResultDeficient || t.Deficiency == nil || t.Deficiency.FindingID != "" {
			return f, bizrec.Clash("grc_test_no_finding")
		}
		if !vv.Member(a, t.OfficeID) {
			return f, bizrec.NotAllowed("ofi_other_office")
		}
		if !independent(vv, a, c.AreaOfficeID, c.OfficeID) {
			return f, bizrec.NotAllowed("grc_independence")
		}
		office, area, v = t.OfficeID, c.AreaOfficeID, vv
	default:
		return f, bizrec.BadInput("grc_audit_required")
	}
	var err error
	if f.Title, err = s.Text(in.Title, 160, true); err != nil {
		return f, err
	}
	for _, p := range []struct {
		dst *string
		src string
	}{{&f.Condition, in.Condition}, {&f.Criteria, in.Criteria}, {&f.Cause, in.Cause}, {&f.Effect, in.Effect}} {
		if *p.dst, err = s.Text(p.src, 800, false); err != nil {
			return f, err
		}
	}
	if in.Severity != "low" && in.Severity != "medium" && in.Severity != "high" {
		return f, bizrec.BadInput("grc_bad_finding")
	}
	if !s.person(v, in.OwnerID) {
		return f, bizrec.BadInput("grc_owner_required")
	}
	f.Meta = s.NewMeta(a, office, FindOpen)
	f.ParentID, f.AuditID, f.TestID, f.AreaOfficeID, f.Severity, f.OwnerID = in.AuditID+in.TestID, in.AuditID, in.TestID, area, in.Severity, in.OwnerID
	if err := s.Save(ctx, org, KindFinding, &f); err != nil {
		return f, err
	}
	if in.TestID != "" { // link the deficiency to its finding
		t, _, _ := bizrec.ReadTyped[Test](ctx, s.Core, org, a, KindTest, in.TestID)
		if t.Deficiency != nil {
			t.Deficiency.FindingID = f.ID
			_ = s.Save(ctx, org, KindTest, &t)
		}
	}
	s.Log(ctx, org, a, "grc.finding_raised", f.ID, map[string]any{"office": f.OfficeID, "area": f.AreaOfficeID, "severity": f.Severity})
	return f, nil
}

func (s *Service) loadFinding(ctx context.Context, org string, a bizrec.Actor, id string) (Finding, bizrec.View, error) {
	f, v, err := bizrec.ReadTyped[Finding](ctx, s.Core, org, a, KindFinding, id)
	if err != nil {
		return f, v, err
	}
	if !v.Member(a, f.OfficeID) {
		return f, v, bizrec.NotAllowed("ofi_other_office")
	}
	return f, v, nil
}

// ActionInput is a step of the plan.
type ActionInput struct {
	Text    string `json:"text"`
	OwnerID string `json:"owner_id"`
	Due     string `json:"due"`
}

// AgreePlan sets the action plan (replacing it while no action is done). Every action has a person and a date that is not
// in the past: a plan without owners and dates is not a plan.
func (s *Service) AgreePlan(ctx context.Context, org string, a bizrec.Actor, id string, in []ActionInput) (Finding, error) {
	f, v, err := s.loadFinding(ctx, org, a, id)
	if err != nil {
		return f, err
	}
	if !independent(v, a, f.AreaOfficeID, f.OfficeID) {
		return f, bizrec.NotAllowed("grc_independence")
	}
	if f.Status != FindOpen && f.Status != FindPlanAgreed {
		return f, bizrec.Clash("ofi_bad_state")
	}
	if len(in) == 0 || len(in) > 20 {
		return f, bizrec.BadInput("grc_plan_required")
	}
	now := today(s.Clock())
	acts := make([]Action, 0, len(in))
	for _, x := range in {
		if !s.person(v, x.OwnerID) {
			return f, bizrec.BadInput("grc_owner_required")
		}
		d, ok := parseDay(x.Due)
		if !ok || d.Before(now) || d.After(now.AddDate(3, 0, 0)) {
			return f, bizrec.BadInput("grc_action_date")
		}
		txt, err := s.Text(x.Text, 500, true)
		if err != nil {
			return f, err
		}
		acts = append(acts, Action{ID: bizrec.NewID(), Text: txt, OwnerID: x.OwnerID, Due: x.Due})
	}
	f.Actions, f.Status = acts, FindPlanAgreed
	if err := s.Save(ctx, org, KindFinding, &f); err != nil {
		return f, err
	}
	s.Log(ctx, org, a, "grc.plan_agreed", f.ID, map[string]any{"actions": len(acts)})
	return f, nil
}

// CompleteAction marks a step done. Its owner does it (who may not even read the audit file: this is all they reach), or
// the leader of the department that keeps the finding.
func (s *Service) CompleteAction(ctx context.Context, org string, a bizrec.Actor, findingID, actionID, note string) (Finding, error) {
	var f Finding
	r, err := s.Store.Get(ctx, org, findingID)
	if err != nil || r.Kind != KindFinding {
		return f, bizrec.Missing("ofi_not_found")
	}
	f = bizrec.FromRecord[Finding](r)
	v := s.View(ctx, org)
	idx := -1
	for i, x := range f.Actions {
		if x.ID == actionID {
			idx = i
		}
	}
	if idx < 0 {
		return f, bizrec.Missing("ofi_not_found")
	}
	if f.Actions[idx].OwnerID != a.ID && !v.Lead(a, f.OfficeID) {
		return f, bizrec.Missing("ofi_not_found") // somebody else's action does not exist for them
	}
	if f.Status != FindPlanAgreed && f.Status != FindInProgress {
		return f, bizrec.Clash("ofi_bad_state")
	}
	if f.Actions[idx].DoneAt != nil {
		return f, bizrec.Clash("ofi_bad_state")
	}
	n, err := s.Text(note, 400, false)
	if err != nil {
		return f, err
	}
	now := s.Clock()
	f.Actions[idx].DoneAt, f.Actions[idx].DoneBy, f.Actions[idx].Note = &now, a.ID, n
	pending := 0
	for _, x := range f.Actions {
		if x.DoneAt == nil {
			pending++
		}
	}
	f.Status = FindInProgress
	if pending == 0 {
		f.Status = FindVerification
	}
	if err := s.Save(ctx, org, KindFinding, &f); err != nil {
		return f, err
	}
	s.Log(ctx, org, a, "grc.action_done", f.ID, map[string]any{"action": actionID, "status": f.Status})
	return f, nil
}

// AddFollowup writes a dated note of the follow-up (the auditors).
func (s *Service) AddFollowup(ctx context.Context, org string, a bizrec.Actor, id, note string) (Finding, error) {
	f, v, err := s.loadFinding(ctx, org, a, id)
	if err != nil {
		return f, err
	}
	if !independent(v, a, f.AreaOfficeID, f.OfficeID) {
		return f, bizrec.NotAllowed("grc_independence")
	}
	n, err := s.Text(note, 600, true)
	if err != nil {
		return f, err
	}
	if len(f.Followups) >= 100 {
		return f, bizrec.BadInput("ofi_too_many")
	}
	f.Followups = append(f.Followups, Followup{At: s.Clock(), By: a.ID, Note: n})
	if err := s.Save(ctx, org, KindFinding, &f); err != nil {
		return f, err
	}
	s.Log(ctx, org, a, "grc.followup", f.ID, nil)
	return f, nil
}

// CloseFinding verifies and closes a finding whose actions are all done. Whoever verifies is independent of the area, owns
// none of its actions and is not the finding's owner: nobody closes what they did.
func (s *Service) CloseFinding(ctx context.Context, org string, a bizrec.Actor, id, note string) (Finding, error) {
	f, v, err := s.loadFinding(ctx, org, a, id)
	if err != nil {
		return f, err
	}
	if !independent(v, a, f.AreaOfficeID, f.OfficeID) {
		return f, bizrec.NotAllowed("grc_independence")
	}
	if f.Status != FindVerification {
		return f, bizrec.Clash("grc_not_ready_to_close")
	}
	if a.ID == f.OwnerID {
		return f, bizrec.NotAllowed("grc_sod")
	}
	for _, x := range f.Actions {
		if x.OwnerID == a.ID || x.DoneBy == a.ID {
			return f, bizrec.NotAllowed("grc_sod")
		}
	}
	if f.CloseNote, err = s.Text(note, 600, true); err != nil {
		return f, err
	}
	f.Status, f.ClosedBy = FindClosed, a.ID
	if err := s.Save(ctx, org, KindFinding, &f); err != nil {
		return f, err
	}
	s.Log(ctx, org, a, "grc.finding_closed", f.ID, map[string]any{"severity": f.Severity})
	return f, nil
}

// AcceptFindingRisk records that the leader accepts the risk instead of an action plan (a reason is required).
func (s *Service) AcceptFindingRisk(ctx context.Context, org string, a bizrec.Actor, id, reason string) (Finding, error) {
	f, v, err := s.loadFinding(ctx, org, a, id)
	if err != nil {
		return f, err
	}
	if !v.Lead(a, f.OfficeID) {
		return f, bizrec.NotAllowed("ofi_leader_only")
	}
	if a.ID == f.OwnerID || !independent(v, a, f.AreaOfficeID, f.OfficeID) {
		return f, bizrec.NotAllowed("grc_sod")
	}
	if f.Status == FindClosed || f.Status == FindRiskAccepted {
		return f, bizrec.Clash("ofi_bad_state")
	}
	if f.CloseNote, err = s.Text(reason, 600, true); err != nil {
		return f, err
	}
	f.Status, f.AcceptedBy = FindRiskAccepted, a.ID
	if err := s.Save(ctx, org, KindFinding, &f); err != nil {
		return f, err
	}
	s.Log(ctx, org, a, "grc.finding_risk_accepted", f.ID, map[string]any{"severity": f.Severity})
	return f, nil
}

// Findings lists the findings of the department with the overdue actions marked.
func (s *Service) Findings(ctx context.Context, org string, a bizrec.Actor, office string) ([]Finding, error) {
	all, _, err := bizrec.ListTyped[Finding](ctx, s.Core, org, a, KindFinding)
	if err != nil {
		return nil, err
	}
	now := today(s.Clock())
	out := make([]Finding, 0, len(all))
	for _, f := range all {
		if office != "" && f.OfficeID != office {
			continue
		}
		for i := range f.Actions {
			if d, ok := parseDay(f.Actions[i].Due); ok && f.Actions[i].DoneAt == nil && d.Before(now) && f.Status != FindClosed && f.Status != FindRiskAccepted {
				f.Actions[i].Overdue = true
				f.Overdue++
			}
		}
		out = append(out, f)
	}
	return out, nil
}

// MyAction is a step somebody owes, with nothing of the audit file around it.
type MyAction struct {
	FindingID string `json:"finding_id"`
	Title     string `json:"title"`
	ActionID  string `json:"action_id"`
	Text      string `json:"text"`
	Due       string `json:"due"`
	Overdue   bool   `json:"overdue"`
}

// MyActions lists the open steps the actor owes, wherever the finding is kept.
func (s *Service) MyActions(ctx context.Context, org string, a bizrec.Actor) ([]MyAction, error) {
	rs, err := s.Store.List(ctx, org, KindFinding)
	if err != nil {
		return nil, err
	}
	now := today(s.Clock())
	out := []MyAction{}
	for _, r := range rs {
		f := bizrec.FromRecord[Finding](r)
		if f.Status != FindPlanAgreed && f.Status != FindInProgress {
			continue
		}
		for _, x := range f.Actions {
			if x.OwnerID != a.ID || a.ID == "" || x.DoneAt != nil {
				continue
			}
			d, _ := parseDay(x.Due)
			out = append(out, MyAction{FindingID: f.ID, Title: f.Title, ActionID: x.ID, Text: x.Text, Due: x.Due, Overdue: d.Before(now)})
		}
	}
	sortBy(out, func(x, y MyAction) bool { return x.Due < y.Due })
	return out, nil
}
