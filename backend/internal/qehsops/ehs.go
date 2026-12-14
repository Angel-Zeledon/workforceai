package qehsops

import (
	"context"
	"strings"
	"time"

	"aiworkforce/backend/internal/bizrec"
	"aiworkforce/backend/internal/offices"
)

// ---- incidents and near misses ----

// Incident types.
var incidentTypes = map[string]bool{"accident": true, "near_miss": true, "unsafe_condition": true, "environmental": true}

// Incident statuses.
const (
	IncReported      = "reported"
	IncInvestigating = "investigating"
	IncClosed        = "closed"
)

// Incident is a report of something that happened (or nearly) in a department. OfficeID is the Quality/EHS department that
// keeps the register; SiteOfficeID is the department where it happened, from which the person reported.
type Incident struct {
	bizrec.Meta
	SiteOfficeID   string     `json:"site_office_id"`
	Type           string     `json:"type"`
	OccurredOn     string     `json:"occurred_on"`
	OccurredTime   string     `json:"occurred_time,omitempty"`
	Location       string     `json:"location"`
	Description    string     `json:"description"`
	Injured        int        `json:"injured"`   // how many people; no names and no medical detail are kept here
	LostDays       int        `json:"lost_days"` // days of incapacity, filled by the investigation
	Photos         []string   `json:"photos,omitempty"`
	PhotoText      string     `json:"photo_text,omitempty"` // what the OCR read in the photo (a sign, a label, a lot number)
	ReportedBy     string     `json:"reported_by"`
	Cause          string     `json:"cause,omitempty"`
	Learned        string     `json:"learned,omitempty"`
	NCID           string     `json:"nc_id,omitempty"`
	ReviewLegal    bool       `json:"review_legal"` // injuries or lost days: the notices to an authority are for the advisor to confirm
	InvestigatedBy string     `json:"investigated_by,omitempty"`
	ClosedAt       *time.Time `json:"closed_at,omitempty"`
}

// IncidentInput is what the person reports, from the phone.
type IncidentInput struct {
	OfficeID     string   `json:"office_id"`      // the quality/EHS department that receives it
	SiteOfficeID string   `json:"site_office_id"` // the department of the person: where it happened
	Type         string   `json:"type"`
	OccurredOn   string   `json:"occurred_on"`
	OccurredTime string   `json:"occurred_time"`
	Location     string   `json:"location"`
	Description  string   `json:"description"`
	Injured      int      `json:"injured"`
	Photos       []string `json:"photos"`
	PhotoText    string   `json:"photo_text"`
}

func lostOrInjured(i Incident) bool { return i.Injured > 0 || i.LostDays > 0 }

// ReportIncident records a report. The person reports FROM their own department (they must belong to the site) and to a
// department that is Quality or EHS; the photos must be files they can read. Anyone of any department can report: that is
// the point; what they cannot do is write in a register that is not theirs or report on behalf of another department.
func (s *Service) ReportIncident(ctx context.Context, org string, a bizrec.Actor, in IncidentInput) (Incident, error) {
	var inc Incident
	v := s.View(ctx, org)
	m := v.Model()
	if a.ID == "" {
		return inc, bizrec.NotAllowed("ofi_other_office")
	}
	if in.SiteOfficeID == "" && m != nil {
		in.SiteOfficeID = ownOffice(m, a.ID, in.OfficeID) // from the tab nobody types where they are: it is their own department
	}
	if m != nil {
		eo, ok := m.Office(in.OfficeID)
		if !ok || eo.General {
			return inc, bizrec.Missing("ofi_not_found")
		}
		if !IsQualityName(eo.Name) {
			return inc, bizrec.BadInput("qe_not_ehs_office") // an incident report goes to Quality/EHS, not to any department
		}
		if _, ok := m.Office(in.SiteOfficeID); !ok || in.SiteOfficeID == "" {
			return inc, bizrec.Missing("ofi_not_found")
		}
	}
	if !v.Member(a, in.SiteOfficeID) {
		return inc, bizrec.NotAllowed("ofi_other_office") // reporting from a department that is not yours
	}
	if !incidentTypes[in.Type] {
		return inc, bizrec.BadInput("qe_bad_incident")
	}
	if _, ok := parseDay(in.OccurredOn); !ok {
		return inc, bizrec.BadInput("ofi_bad_date")
	}
	if d, _ := parseDay(in.OccurredOn); d.After(today(s.Clock()).AddDate(0, 0, 1)) {
		return inc, bizrec.BadInput("ofi_bad_date")
	}
	if in.Injured < 0 || in.Injured > 1000 || len(in.Photos) > 6 {
		return inc, bizrec.BadInput("qe_bad_incident")
	}
	var err error
	if inc.Location, err = s.Text(in.Location, 160, true); err != nil {
		return inc, err
	}
	if inc.Description, err = s.Text(in.Description, 2000, true); err != nil {
		return inc, err
	}
	if inc.PhotoText, err = s.Text(in.PhotoText, 1000, false); err != nil {
		return inc, err
	}
	if t := strings.TrimSpace(in.OccurredTime); t != "" {
		if _, err := time.Parse("15:04", t); err != nil {
			return inc, bizrec.BadInput("ofi_bad_date")
		}
		inc.OccurredTime = t
	}
	for _, p := range in.Photos {
		if s.CanAttach == nil || !s.CanAttach(ctx, org, a, p) {
			return inc, bizrec.BadInput("qe_attachment")
		}
	}
	inc.Meta = s.NewMeta(a, in.OfficeID, IncReported)
	inc.SiteOfficeID, inc.Type, inc.OccurredOn, inc.Injured, inc.Photos, inc.ReportedBy = in.SiteOfficeID, in.Type, in.OccurredOn, in.Injured, in.Photos, a.ID
	inc.ReviewLegal = lostOrInjured(inc)
	if err := s.Save(ctx, org, KindIncident, &inc); err != nil {
		return inc, err
	}
	s.Log(ctx, org, a, "quality.incident_reported", inc.ID, map[string]any{"office": inc.OfficeID, "site": inc.SiteOfficeID, "type": inc.Type, "injured": inc.Injured, "photos": len(inc.Photos)})
	return inc, nil
}

// ownOffice is the department of a person: the one they belong to (not the company-wide General), preferring the one that
// is not the register that receives the report when they belong to several. "" when they belong to none.
func ownOffice(m *offices.Model, user, receiving string) string {
	first := ""
	for _, id := range m.OfficesOf(user) {
		if o, ok := m.Office(id); !ok || o.General {
			continue
		}
		if id != receiving {
			return id
		}
		first = id
	}
	return first
}

// readsIncident: the department that keeps the register, the person who reported and the leaders of the site.
func readsIncident(v bizrec.View, a bizrec.Actor, i Incident) bool {
	return v.CanRead(a, bizrec.Record{OfficeID: i.OfficeID}) || (a.ID != "" && a.ID == i.ReportedBy) || v.Lead(a, i.SiteOfficeID)
}

// Incidents lists what the actor may read: the register for the quality department, the own reports for anybody.
func (s *Service) Incidents(ctx context.Context, org string, a bizrec.Actor, office string) ([]Incident, error) {
	rs, err := s.Store.List(ctx, org, KindIncident)
	if err != nil {
		return nil, err
	}
	v := s.View(ctx, org)
	out := []Incident{}
	for _, r := range rs {
		i := bizrec.FromRecord[Incident](r)
		if (office == "" || i.OfficeID == office) && readsIncident(v, a, i) {
			out = append(out, i)
		}
	}
	return out, nil
}

// InvestigateIncident writes the investigation (the quality department): cause, what was learned and the days lost.
func (s *Service) InvestigateIncident(ctx context.Context, org string, a bizrec.Actor, id, cause, learned string, lostDays int) (Incident, error) {
	inc, v, err := bizrec.ReadTyped[Incident](ctx, s.Core, org, a, KindIncident, id)
	if err != nil {
		return inc, err
	}
	if !v.Member(a, inc.OfficeID) {
		return inc, bizrec.Missing("ofi_not_found")
	}
	if inc.Status == IncClosed {
		return inc, bizrec.Clash("ofi_bad_state")
	}
	if lostDays < 0 || lostDays > 3650 {
		return inc, bizrec.BadInput("qe_bad_incident")
	}
	if inc.Cause, err = s.Text(cause, 1500, true); err != nil {
		return inc, err
	}
	if inc.Learned, err = s.Text(learned, 1000, false); err != nil {
		return inc, err
	}
	inc.LostDays, inc.Status, inc.InvestigatedBy = lostDays, IncInvestigating, a.ID
	inc.ReviewLegal = lostOrInjured(inc)
	if err := s.Save(ctx, org, KindIncident, &inc); err != nil {
		return inc, err
	}
	s.Log(ctx, org, a, "quality.incident_investigated", inc.ID, map[string]any{"lost_days": lostDays})
	return inc, nil
}

// CloseIncident closes an investigated incident. Somebody else than the person who investigated it closes it.
func (s *Service) CloseIncident(ctx context.Context, org string, a bizrec.Actor, id string) (Incident, error) {
	inc, v, err := bizrec.ReadTyped[Incident](ctx, s.Core, org, a, KindIncident, id)
	if err != nil {
		return inc, err
	}
	if !v.Member(a, inc.OfficeID) {
		return inc, bizrec.Missing("ofi_not_found")
	}
	if inc.Status != IncInvestigating {
		return inc, bizrec.Clash("qe_not_ready_to_close")
	}
	if a.ID == inc.InvestigatedBy && !v.Lead(a, inc.OfficeID) {
		return inc, bizrec.NotAllowed("qe_sod")
	}
	now := s.Clock()
	inc.Status, inc.ClosedAt = IncClosed, &now
	if err := s.Save(ctx, org, KindIncident, &inc); err != nil {
		return inc, err
	}
	s.Log(ctx, org, a, "quality.incident_closed", inc.ID, nil)
	return inc, nil
}

// NCFromIncident opens the non-conformity of an incident (the corrective action goes through the same CAPA).
func (s *Service) NCFromIncident(ctx context.Context, org string, a bizrec.Actor, id, ownerID string) (NC, error) {
	inc, v, err := bizrec.ReadTyped[Incident](ctx, s.Core, org, a, KindIncident, id)
	if err != nil {
		return NC{}, err
	}
	if !v.Member(a, inc.OfficeID) {
		return NC{}, bizrec.Missing("ofi_not_found")
	}
	if inc.NCID != "" {
		return NC{}, bizrec.Clash("qe_nc_exists")
	}
	sev := "minor"
	if lostOrInjured(inc) {
		sev = "major"
	}
	n, err := s.newNC(v, a, NCInput{OfficeID: inc.OfficeID, Title: inc.Location, Source: "incident", Description: inc.Description, Severity: sev, DetectedOn: inc.OccurredOn, OwnerID: ownerID, FromRecord: inc.ID})
	if err != nil {
		return n, err
	}
	if err := s.Save(ctx, org, KindNC, &n); err != nil {
		return n, err
	}
	inc.NCID = n.ID
	_ = s.Save(ctx, org, KindIncident, &inc)
	s.Log(ctx, org, a, "quality.nc_raised", n.ID, map[string]any{"office": n.OfficeID, "source": "incident", "incident": inc.ID})
	return n, nil
}

// ---- inspections ----

// ChecklistItem is a question of an inspection.
type ChecklistItem struct {
	ID       string `json:"id"`
	Text     string `json:"text"`
	Critical bool   `json:"critical,omitempty"`
}

// Checklist is a reusable list of questions.
type Checklist struct {
	bizrec.Meta
	Name  string          `json:"name"`
	Items []ChecklistItem `json:"items"`
}

// ChecklistInput creates a checklist.
type ChecklistInput struct {
	OfficeID string          `json:"office_id"`
	Name     string          `json:"name"`
	Items    []ChecklistItem `json:"items"`
}

// SaveChecklist creates a checklist of the department.
func (s *Service) SaveChecklist(ctx context.Context, org string, a bizrec.Actor, in ChecklistInput) (Checklist, error) {
	var c Checklist
	if _, err := s.RequireOffice(ctx, org, a, in.OfficeID); err != nil {
		return c, err
	}
	var err error
	if c.Name, err = s.Text(in.Name, 120, true); err != nil {
		return c, err
	}
	if len(in.Items) == 0 || len(in.Items) > 100 {
		return c, bizrec.BadInput("qe_bad_checklist")
	}
	for _, it := range in.Items {
		txt, err := s.Text(it.Text, 300, true)
		if err != nil {
			return c, err
		}
		c.Items = append(c.Items, ChecklistItem{ID: bizrec.NewID(), Text: txt, Critical: it.Critical})
	}
	c.Meta = s.NewMeta(a, in.OfficeID, "active")
	if err := s.Save(ctx, org, KindChecklist, &c); err != nil {
		return c, err
	}
	s.Log(ctx, org, a, "quality.checklist_saved", c.ID, map[string]any{"items": len(c.Items)})
	return c, nil
}

// Checklists lists the checklists of the department.
func (s *Service) Checklists(ctx context.Context, org string, a bizrec.Actor, office string) ([]Checklist, error) {
	all, _, err := bizrec.ListTyped[Checklist](ctx, s.Core, org, a, KindChecklist)
	if err != nil {
		return nil, err
	}
	out := make([]Checklist, 0, len(all))
	for _, c := range all {
		if office == "" || c.OfficeID == office {
			out = append(out, c)
		}
	}
	return out, nil
}

// Answer is the result of one item.
type Answer struct {
	ItemID string   `json:"item_id"`
	Result string   `json:"result"` // ok | fail | na
	Note   string   `json:"note,omitempty"`
	Photos []string `json:"photos,omitempty"`
}

// Inspection is one run of a checklist in a place.
type Inspection struct {
	bizrec.Meta
	ChecklistID  string   `json:"checklist_id"`
	Checklist    string   `json:"checklist"`
	SiteOfficeID string   `json:"site_office_id,omitempty"`
	Place        string   `json:"place"`
	Date         string   `json:"date"`
	InspectorID  string   `json:"inspector_id"`
	Answers      []Answer `json:"answers"`
	Failed       int      `json:"failed"`
	CriticalFail int      `json:"critical_failed"`
	Result       string   `json:"result"` // pass | fail
	NCIDs        []string `json:"nc_ids,omitempty"`
}

// InspectionInput records an inspection.
type InspectionInput struct {
	ChecklistID  string   `json:"checklist_id"`
	SiteOfficeID string   `json:"site_office_id"`
	Place        string   `json:"place"`
	Date         string   `json:"date"`
	Answers      []Answer `json:"answers"`
	RaiseNC      bool     `json:"raise_nc"`
	OwnerID      string   `json:"owner_id"` // who answers for the non-conformities raised
}

// RecordInspection saves an inspection: every question answered, the result worked out (a failed critical item fails it),
// and, when asked, one non-conformity per failed item.
func (s *Service) RecordInspection(ctx context.Context, org string, a bizrec.Actor, in InspectionInput) (Inspection, error) {
	var ins Inspection
	cl, v, err := bizrec.ReadTyped[Checklist](ctx, s.Core, org, a, KindChecklist, in.ChecklistID)
	if err != nil {
		return ins, err
	}
	if !v.Member(a, cl.OfficeID) {
		return ins, bizrec.NotAllowed("ofi_other_office")
	}
	if m := v.Model(); m != nil && in.SiteOfficeID != "" {
		if _, ok := m.Office(in.SiteOfficeID); !ok {
			return ins, bizrec.Missing("ofi_not_found")
		}
	}
	if _, ok := parseDay(in.Date); !ok {
		return ins, bizrec.BadInput("ofi_bad_date")
	}
	if ins.Place, err = s.Text(in.Place, 160, true); err != nil {
		return ins, err
	}
	byItem := map[string]ChecklistItem{}
	for _, it := range cl.Items {
		byItem[it.ID] = it
	}
	seen := map[string]bool{}
	for _, an := range in.Answers {
		it, ok := byItem[an.ItemID]
		if !ok || seen[an.ItemID] || (an.Result != "ok" && an.Result != "fail" && an.Result != "na") || len(an.Photos) > 4 {
			return ins, bizrec.BadInput("qe_bad_inspection")
		}
		seen[an.ItemID] = true
		if an.Note, err = s.Text(an.Note, 400, an.Result == "fail"); err != nil {
			return ins, err
		}
		for _, p := range an.Photos {
			if s.CanAttach == nil || !s.CanAttach(ctx, org, a, p) {
				return ins, bizrec.BadInput("qe_attachment")
			}
		}
		if an.Result == "fail" {
			ins.Failed++
			if it.Critical {
				ins.CriticalFail++
			}
		}
		ins.Answers = append(ins.Answers, an)
	}
	if len(seen) != len(cl.Items) {
		return ins, bizrec.BadInput("qe_inspection_incomplete")
	}
	ins.Result = "pass"
	if ins.CriticalFail > 0 || ins.Failed > 0 {
		ins.Result = "fail"
	}
	ins.Meta = s.NewMeta(a, cl.OfficeID, ins.Result)
	ins.ChecklistID, ins.Checklist, ins.SiteOfficeID, ins.Date, ins.InspectorID = cl.ID, cl.Name, in.SiteOfficeID, in.Date, a.ID
	if in.RaiseNC && ins.Failed > 0 {
		for _, an := range ins.Answers {
			if an.Result != "fail" {
				continue
			}
			sev := "minor"
			if byItem[an.ItemID].Critical {
				sev = "major"
			}
			n, err := s.newNC(v, a, NCInput{OfficeID: cl.OfficeID, Title: byItem[an.ItemID].Text, Source: "inspection", Description: an.Note, Severity: sev, DetectedOn: in.Date, OwnerID: in.OwnerID, FromRecord: ins.ID})
			if err != nil {
				return ins, err
			}
			if err := s.Save(ctx, org, KindNC, &n); err != nil {
				return ins, err
			}
			ins.NCIDs = append(ins.NCIDs, n.ID)
		}
	}
	if err := s.Save(ctx, org, KindInspection, &ins); err != nil {
		return ins, err
	}
	s.Log(ctx, org, a, "quality.inspection_recorded", ins.ID, map[string]any{"office": ins.OfficeID, "result": ins.Result, "failed": ins.Failed, "ncs": len(ins.NCIDs)})
	return ins, nil
}

// Inspections lists the inspections of the department, newest first.
func (s *Service) Inspections(ctx context.Context, org string, a bizrec.Actor, office string) ([]Inspection, error) {
	all, _, err := bizrec.ListTyped[Inspection](ctx, s.Core, org, a, KindInspection)
	if err != nil {
		return nil, err
	}
	out := make([]Inspection, 0, len(all))
	for _, i := range all {
		if office == "" || i.OfficeID == office {
			out = append(out, i)
		}
	}
	return out, nil
}
