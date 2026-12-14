package qehsops

import (
	"context"
	"time"

	"aiworkforce/backend/internal/bizrec"
)

// ---- controlled documents (SOPs) ----

// Document statuses.
const (
	DocDraft    = "draft"
	DocApproved = "approved"
	DocObsolete = "obsolete"
)

// Validity of a document today.
const (
	ValidCurrent  = "current"
	ValidExpired  = "expired"
	ValidNotYet   = "not_yet"
	ValidObsolete = "obsolete"
	ValidDraft    = "draft"
)

// Doc is a controlled document: a procedure or work instruction with an owner, a version and a validity.
type Doc struct {
	bizrec.Meta
	Code          string     `json:"code"`
	Title         string     `json:"title"`
	OwnerID       string     `json:"owner_id"`
	Version       string     `json:"version"`
	FileRef       string     `json:"file_ref,omitempty"` // the file of the drive
	EffectiveFrom string     `json:"effective_from"`
	ValidUntil    string     `json:"valid_until"`          // the review date: after it the document is not current
	AppliesTo     []string   `json:"applies_to,omitempty"` // departments whose people read it besides the quality department
	Supersedes    string     `json:"supersedes,omitempty"`
	ApprovedBy    string     `json:"approved_by,omitempty"`
	ApprovedAt    *time.Time `json:"approved_at,omitempty"`
	Validity      string     `json:"validity"` // filled when listing
}

// validityOf says whether the document may be cited on a date.
func (d Doc) validityOf(now time.Time) string {
	switch d.Status {
	case DocDraft:
		return ValidDraft
	case DocObsolete:
		return ValidObsolete
	}
	t := today(now)
	if f, ok := parseDay(d.EffectiveFrom); ok && t.Before(f) {
		return ValidNotYet
	}
	if u, ok := parseDay(d.ValidUntil); ok && t.After(u) {
		return ValidExpired
	}
	return ValidCurrent
}

// DocInput creates a document (a draft) or a new version of one.
type DocInput struct {
	OfficeID      string   `json:"office_id"`
	Code          string   `json:"code"`
	Title         string   `json:"title"`
	OwnerID       string   `json:"owner_id"`
	Version       string   `json:"version"`
	FileRef       string   `json:"file_ref"`
	EffectiveFrom string   `json:"effective_from"`
	ValidUntil    string   `json:"valid_until"`
	AppliesTo     []string `json:"applies_to"`
	Supersedes    string   `json:"supersedes"`
}

// SaveDoc creates a draft of a document.
func (s *Service) SaveDoc(ctx context.Context, org string, a bizrec.Actor, in DocInput) (Doc, error) {
	var d Doc
	v, err := s.RequireOffice(ctx, org, a, in.OfficeID)
	if err != nil {
		return d, err
	}
	if d.Code, err = s.Text(in.Code, 40, true); err != nil {
		return d, err
	}
	if d.Title, err = s.Text(in.Title, 200, true); err != nil {
		return d, err
	}
	if d.Version, err = s.Text(in.Version, 20, true); err != nil {
		return d, err
	}
	if d.FileRef, err = s.Text(in.FileRef, 300, false); err != nil {
		return d, err
	}
	f, ok1 := parseDay(in.EffectiveFrom)
	u, ok2 := parseDay(in.ValidUntil)
	if !ok1 || !ok2 || !u.After(f) {
		return d, bizrec.BadInput("qe_bad_validity")
	}
	if !s.person(v, in.OwnerID) {
		return d, bizrec.BadInput("qe_owner_required")
	}
	if m := v.Model(); m != nil {
		for _, o := range in.AppliesTo {
			if _, ok := m.Office(o); !ok {
				return d, bizrec.Missing("ofi_not_found")
			}
		}
	}
	if in.Supersedes != "" {
		old, _, err := bizrec.ReadTyped[Doc](ctx, s.Core, org, a, KindDoc, in.Supersedes)
		if err != nil || old.OfficeID != in.OfficeID || old.Code != d.Code {
			return d, bizrec.Missing("ofi_not_found")
		}
	}
	d.Meta = s.NewMeta(a, in.OfficeID, DocDraft)
	d.OwnerID, d.FileRef, d.EffectiveFrom, d.ValidUntil, d.AppliesTo, d.Supersedes = in.OwnerID, in.FileRef, in.EffectiveFrom, in.ValidUntil, in.AppliesTo, in.Supersedes
	if err := s.Save(ctx, org, KindDoc, &d); err != nil {
		return d, err
	}
	s.Log(ctx, org, a, "quality.doc_drafted", d.ID, map[string]any{"office": d.OfficeID, "code": d.Code, "version": d.Version})
	d.Validity = d.validityOf(s.Clock())
	return d, nil
}

// ApproveDoc makes a draft the current version. Whoever wrote it does not approve it; the version it replaces becomes obsolete.
func (s *Service) ApproveDoc(ctx context.Context, org string, a bizrec.Actor, id string) (Doc, error) {
	d, v, err := bizrec.ReadTyped[Doc](ctx, s.Core, org, a, KindDoc, id)
	if err != nil {
		return d, err
	}
	if !v.Member(a, d.OfficeID) {
		return d, bizrec.NotAllowed("ofi_other_office")
	}
	if d.Status != DocDraft {
		return d, bizrec.Clash("ofi_bad_state")
	}
	if a.ID == d.CreatedBy || a.ID == d.OwnerID {
		return d, bizrec.NotAllowed("qe_sod")
	}
	now := s.Clock()
	d.Status, d.ApprovedBy, d.ApprovedAt = DocApproved, a.ID, &now
	if d.Supersedes != "" {
		if old, _, err := bizrec.ReadTyped[Doc](ctx, s.Core, org, a, KindDoc, d.Supersedes); err == nil {
			old.Status = DocObsolete
			if err := s.Save(ctx, org, KindDoc, &old); err != nil {
				return d, err
			}
		}
	}
	if err := s.Save(ctx, org, KindDoc, &d); err != nil {
		return d, err
	}
	s.Log(ctx, org, a, "quality.doc_approved", d.ID, map[string]any{"code": d.Code, "version": d.Version})
	d.Validity = d.validityOf(now)
	return d, nil
}

// readsDoc: the quality department, or a person of a department the document applies to (only while it is current).
func readsDoc(v bizrec.View, a bizrec.Actor, d Doc, now time.Time) bool {
	if v.Member(a, d.OfficeID) {
		return true
	}
	if d.validityOf(now) != ValidCurrent {
		return false
	}
	for _, o := range d.AppliesTo {
		if v.Member(a, o) {
			return true
		}
	}
	return false
}

// Docs lists the documents the actor may read, with their validity. Current ones first.
func (s *Service) Docs(ctx context.Context, org string, a bizrec.Actor, office string) ([]Doc, error) {
	rs, err := s.Store.List(ctx, org, KindDoc)
	if err != nil {
		return nil, err
	}
	v := s.View(ctx, org)
	now := s.Clock()
	out := []Doc{}
	for _, r := range rs {
		d := bizrec.FromRecord[Doc](r)
		if (office != "" && d.OfficeID != office) || !readsDoc(v, a, d, now) {
			continue
		}
		d.Validity = d.validityOf(now)
		out = append(out, d)
	}
	rank := map[string]int{ValidCurrent: 0, ValidNotYet: 1, ValidDraft: 2, ValidExpired: 3, ValidObsolete: 4}
	sortBy(out, func(x, y Doc) bool { return rank[x.Validity] < rank[y.Validity] })
	return out, nil
}

// Cite is the question «may I cite this document?»: it answers yes only for the current version. An expired, obsolete,
// draft or not-yet-effective document is refused with its reason, so nobody (nor any agent) quotes a procedure that no longer
// holds. The person must be able to read it.
func (s *Service) Cite(ctx context.Context, org string, a bizrec.Actor, id string) (Doc, error) {
	r, err := s.Store.Get(ctx, org, id)
	if err != nil || r.Kind != KindDoc {
		return Doc{}, bizrec.Missing("ofi_not_found")
	}
	d := bizrec.FromRecord[Doc](r)
	v := s.View(ctx, org)
	now := s.Clock()
	if !readsDoc(v, a, d, now) {
		return Doc{}, bizrec.Missing("ofi_not_found")
	}
	d.Validity = d.validityOf(now)
	if d.Validity != ValidCurrent {
		return d, bizrec.Clash("qe_doc_" + d.Validity)
	}
	return d, nil
}

// ---- training and competence ----

// Requirement is a course or certificate a position needs.
type Requirement struct {
	bizrec.Meta
	Position       string   `json:"position"`
	Course         string   `json:"course"`
	ValidityMonths int      `json:"validity_months"` // 0 = it does not expire
	PersonIDs      []string `json:"person_ids"`      // the people who hold the position
	Basis          string   `json:"basis,omitempty"` // the norm or procedure behind it: «revisa con tu asesor»
}

// RequirementInput defines a requirement.
type RequirementInput struct {
	OfficeID       string   `json:"office_id"`
	Position       string   `json:"position"`
	Course         string   `json:"course"`
	ValidityMonths int      `json:"validity_months"`
	PersonIDs      []string `json:"person_ids"`
	Basis          string   `json:"basis"`
}

// SaveRequirement defines what a position needs and who holds it. Only the leader does.
func (s *Service) SaveRequirement(ctx context.Context, org string, a bizrec.Actor, in RequirementInput) (Requirement, error) {
	var r Requirement
	v, err := s.RequireOffice(ctx, org, a, in.OfficeID)
	if err != nil {
		return r, err
	}
	if !v.Lead(a, in.OfficeID) {
		return r, bizrec.NotAllowed("ofi_leader_only")
	}
	if r.Position, err = s.Text(in.Position, 100, true); err != nil {
		return r, err
	}
	if r.Course, err = s.Text(in.Course, 160, true); err != nil {
		return r, err
	}
	if r.Basis, err = s.Text(in.Basis, 200, false); err != nil {
		return r, err
	}
	if in.ValidityMonths < 0 || in.ValidityMonths > 120 || len(in.PersonIDs) > 2000 {
		return r, bizrec.BadInput("qe_bad_requirement")
	}
	for _, p := range in.PersonIDs {
		if !s.person(v, p) {
			return r, bizrec.BadInput("qe_owner_required")
		}
	}
	r.Meta = s.NewMeta(a, in.OfficeID, "active")
	r.ValidityMonths, r.PersonIDs = in.ValidityMonths, in.PersonIDs
	if err := s.Save(ctx, org, KindRequirement, &r); err != nil {
		return r, err
	}
	s.Log(ctx, org, a, "quality.requirement_saved", r.ID, map[string]any{"office": r.OfficeID, "people": len(r.PersonIDs)})
	return r, nil
}

// Competence is a training record: a person completed a requirement on a date.
type Competence struct {
	bizrec.Meta
	PersonID    string `json:"person_id"`
	CompletedOn string `json:"completed_on"`
	ValidUntil  string `json:"valid_until,omitempty"`
	Evidence    string `json:"evidence,omitempty"` // the certificate in the drive
}

// RecordCompetence registers a completed course. Nobody registers their own: a person's competence is recorded by somebody
// else of the department.
func (s *Service) RecordCompetence(ctx context.Context, org string, a bizrec.Actor, requirementID, personID, completedOn, evidence string) (Competence, error) {
	var c Competence
	req, v, err := bizrec.ReadTyped[Requirement](ctx, s.Core, org, a, KindRequirement, requirementID)
	if err != nil {
		return c, err
	}
	if !v.Member(a, req.OfficeID) {
		return c, bizrec.NotAllowed("ofi_other_office")
	}
	if a.ID == personID {
		return c, bizrec.NotAllowed("qe_sod")
	}
	held := false
	for _, p := range req.PersonIDs {
		held = held || p == personID
	}
	if !held {
		return c, bizrec.BadInput("qe_bad_requirement")
	}
	d, ok := parseDay(completedOn)
	if !ok || d.After(today(s.Clock())) {
		return c, bizrec.BadInput("ofi_bad_date")
	}
	if c.Evidence, err = s.Text(evidence, 300, false); err != nil {
		return c, err
	}
	c.Meta = s.NewMeta(a, req.OfficeID, "recorded")
	c.ParentID, c.PersonID, c.CompletedOn = req.ID, personID, completedOn
	if req.ValidityMonths > 0 {
		c.ValidUntil = d.AddDate(0, req.ValidityMonths, 0).Format(day)
	}
	if err := s.Save(ctx, org, KindCompetence, &c); err != nil {
		return c, err
	}
	s.Log(ctx, org, a, "quality.competence_recorded", c.ID, map[string]any{"requirement": req.ID})
	return c, nil
}

// Matrix cell states.
const (
	CellValid    = "valid"
	CellExpiring = "expiring" // within 30 days
	CellExpired  = "expired"
	CellMissing  = "missing"
)

// Cell is one person against one requirement.
type Cell struct {
	RequirementID string `json:"requirement_id"`
	PersonID      string `json:"person_id"`
	State         string `json:"state"`
	ValidUntil    string `json:"valid_until,omitempty"`
}

// Matrix is the competence matrix of the department.
type Matrix struct {
	Requirements []Requirement `json:"requirements"`
	Cells        []Cell        `json:"cells"`
	Gaps         int           `json:"gaps"` // expired + missing
	Expiring     int           `json:"expiring"`
}

// Matrix works out who is up to date for every requirement of the department.
func (s *Service) Matrix(ctx context.Context, org string, a bizrec.Actor, office string) (Matrix, error) {
	m := Matrix{Requirements: []Requirement{}, Cells: []Cell{}}
	reqs, _, err := bizrec.ListTyped[Requirement](ctx, s.Core, org, a, KindRequirement)
	if err != nil {
		return m, err
	}
	recs, _, err := bizrec.ListTyped[Competence](ctx, s.Core, org, a, KindCompetence)
	if err != nil {
		return m, err
	}
	latest := map[string]Competence{} // requirement|person -> newest completion
	for _, c := range recs {
		k := c.ParentID + "|" + c.PersonID
		if old, ok := latest[k]; !ok || c.CompletedOn > old.CompletedOn {
			latest[k] = c
		}
	}
	now := today(s.Clock())
	for _, r := range reqs {
		if office != "" && r.OfficeID != office {
			continue
		}
		m.Requirements = append(m.Requirements, r)
		for _, p := range r.PersonIDs {
			cell := Cell{RequirementID: r.ID, PersonID: p, State: CellMissing}
			if c, ok := latest[r.ID+"|"+p]; ok {
				cell.State, cell.ValidUntil = CellValid, c.ValidUntil
				if u, ok := parseDay(c.ValidUntil); ok {
					switch {
					case u.Before(now):
						cell.State = CellExpired
					case u.Before(now.AddDate(0, 0, 30)):
						cell.State = CellExpiring
					}
				}
			}
			switch cell.State {
			case CellMissing, CellExpired:
				m.Gaps++
			case CellExpiring:
				m.Expiring++
			}
			m.Cells = append(m.Cells, cell)
		}
	}
	return m, nil
}

// ---- indicators ----

// Hours are the figures a period needs to turn counts into rates.
type Hours struct {
	bizrec.Meta
	Period      string `json:"period"` // YYYY-MM
	HoursWorked int64  `json:"hours_worked"`
	Units       int64  `json:"units"`
	Defective   int64  `json:"defective"`
}

// HoursInput records the figures of a month.
type HoursInput struct {
	OfficeID    string `json:"office_id"`
	Period      string `json:"period"`
	HoursWorked int64  `json:"hours_worked"`
	Units       int64  `json:"units"`
	Defective   int64  `json:"defective"`
}

// SaveHours records (or replaces) the figures of a month of the department.
func (s *Service) SaveHours(ctx context.Context, org string, a bizrec.Actor, in HoursInput) (Hours, error) {
	var h Hours
	if _, err := s.RequireOffice(ctx, org, a, in.OfficeID); err != nil {
		return h, err
	}
	if _, err := time.Parse("2006-01", in.Period); err != nil {
		return h, bizrec.BadInput("ofi_bad_date")
	}
	if in.HoursWorked < 0 || in.Units < 0 || in.Defective < 0 || in.Defective > in.Units {
		return h, bizrec.BadInput("qe_bad_hours")
	}
	all, _, err := bizrec.ListTyped[Hours](ctx, s.Core, org, a, KindHours)
	if err != nil {
		return h, err
	}
	h.Meta = s.NewMeta(a, in.OfficeID, "recorded")
	for _, x := range all {
		if x.OfficeID == in.OfficeID && x.Period == in.Period {
			h.Meta = x.Meta
		}
	}
	h.Period, h.HoursWorked, h.Units, h.Defective = in.Period, in.HoursWorked, in.Units, in.Defective
	if err := s.Save(ctx, org, KindHours, &h); err != nil {
		return h, err
	}
	s.Log(ctx, org, a, "quality.hours_saved", h.ID, map[string]any{"period": h.Period})
	return h, nil
}

// Indicators of the last twelve months.
type Indicators struct {
	From              string   `json:"from"`
	To                string   `json:"to"`
	HoursWorked       int64    `json:"hours_worked"`
	Accidents         int      `json:"accidents"`
	LostTime          int      `json:"lost_time_accidents"`
	LostDays          int      `json:"lost_days"`
	NearMisses        int      `json:"near_misses"`
	Frequency         *float64 `json:"frequency_rate,omitempty"` // lost-time accidents x 200,000 / hours worked (the convention to confirm with the advisor)
	Severity          *float64 `json:"severity_rate,omitempty"`  // lost days x 200,000 / hours worked
	PPM               *float64 `json:"ppm,omitempty"`            // defective x 1,000,000 / units
	NCOpen            int      `json:"nc_open"`
	NCOverdue         int      `json:"nc_overdue_actions"`
	NCClosedOnce      int      `json:"nc_closed"`
	DocsExpired       int      `json:"docs_expired"`
	DocsExpiring      int      `json:"docs_expiring"` // within 30 days
	TrainingGaps      int      `json:"training_gaps"`
	InspectionsFailed int      `json:"inspections_failed"`
}

// Indicators works the figures out from the records. A rate is left out (nil) when its denominator is missing: nothing is
// divided by an invented number.
func (s *Service) Indicators(ctx context.Context, org string, a bizrec.Actor, office string) (Indicators, error) {
	now := today(s.Clock())
	from := now.AddDate(-1, 0, 0)
	out := Indicators{From: from.Format(day), To: now.Format(day)}
	hs, _, err := bizrec.ListTyped[Hours](ctx, s.Core, org, a, KindHours)
	if err != nil {
		return out, err
	}
	var units, defective int64
	for _, h := range hs {
		if office != "" && h.OfficeID != office {
			continue
		}
		if t, err := time.Parse("2006-01", h.Period); err == nil && !t.Before(from.AddDate(0, -1, 0)) && !t.After(now) {
			out.HoursWorked += h.HoursWorked
			units += h.Units
			defective += h.Defective
		}
	}
	incs, err := s.Incidents(ctx, org, a, office)
	if err != nil {
		return out, err
	}
	for _, i := range incs {
		d, ok := parseDay(i.OccurredOn)
		if !ok || d.Before(from) || d.After(now) {
			continue
		}
		switch i.Type {
		case "accident":
			out.Accidents++
			if i.LostDays > 0 {
				out.LostTime++
				out.LostDays += i.LostDays
			}
		case "near_miss":
			out.NearMisses++
		}
	}
	if out.HoursWorked > 0 {
		f := float64(out.LostTime) * 200000 / float64(out.HoursWorked)
		sv := float64(out.LostDays) * 200000 / float64(out.HoursWorked)
		out.Frequency, out.Severity = &f, &sv
	}
	if units > 0 {
		p := float64(defective) * 1e6 / float64(units)
		out.PPM = &p
	}
	ncs, err := s.NCs(ctx, org, a, office)
	if err != nil {
		return out, err
	}
	for _, n := range ncs {
		if n.Status == NCClosed {
			out.NCClosedOnce++
			continue
		}
		out.NCOpen++
		out.NCOverdue += n.Overdue
	}
	docs, err := s.Docs(ctx, org, a, office)
	if err != nil {
		return out, err
	}
	for _, d := range docs {
		if d.Validity == ValidExpired {
			out.DocsExpired++
		}
		if u, ok := parseDay(d.ValidUntil); ok && d.Validity == ValidCurrent && u.Before(now.AddDate(0, 0, 30)) {
			out.DocsExpiring++
		}
	}
	mx, err := s.Matrix(ctx, org, a, office)
	if err != nil {
		return out, err
	}
	out.TrainingGaps = mx.Gaps
	ins, err := s.Inspections(ctx, org, a, office)
	if err != nil {
		return out, err
	}
	for _, i := range ins {
		if d, ok := parseDay(i.Date); ok && i.Result == "fail" && !d.Before(from) {
			out.InspectionsFailed++
		}
	}
	return out, nil
}
