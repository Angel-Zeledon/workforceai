package grcops

import (
	"context"
	"sort"
	"strings"
	"time"

	"aiworkforce/backend/internal/bizrec"
)

func sortBy[T any](l []T, less func(a, b T) bool) {
	sort.SliceStable(l, func(i, j int) bool { return less(l[i], l[j]) })
}

// independent: may the actor audit or test something of this area? Not when they belong to it (or lead its branch), and
// never when the area is the department the work is kept in: an auditor does not audit their own department.
func independent(v bizrec.View, a bizrec.Actor, area, ownOffice string) bool {
	if area == "" {
		return true
	}
	if area == ownOffice {
		return false
	}
	return !v.Member(a, area)
}

// ---- controls ----

var frequencies = map[string]int{"monthly": 31, "quarterly": 92, "semiannual": 184, "annual": 366}

// Control is a control of the library.
type Control struct {
	bizrec.Meta
	Code         string   `json:"code"`
	Name         string   `json:"name"`
	Objective    string   `json:"objective,omitempty"`
	OwnerID      string   `json:"owner_id"`
	AreaOfficeID string   `json:"area_office_id,omitempty"` // the department that operates the control (the one it is tested in)
	Frequency    string   `json:"frequency"`
	Type         string   `json:"type"` // preventive | detective
	Key          bool     `json:"key"`
	RiskIDs      []string `json:"risk_ids,omitempty"`
	// filled when listing
	LastTest    *Test `json:"last_test,omitempty"`
	TestOverdue bool  `json:"test_overdue"`
}

// ControlInput creates or changes a control.
type ControlInput struct {
	OfficeID     string   `json:"office_id"`
	Code         string   `json:"code"`
	Name         string   `json:"name"`
	Objective    string   `json:"objective"`
	OwnerID      string   `json:"owner_id"`
	AreaOfficeID string   `json:"area_office_id"`
	Frequency    string   `json:"frequency"`
	Type         string   `json:"type"`
	Key          bool     `json:"key"`
	RiskIDs      []string `json:"risk_ids"`
}

// SaveControl creates (id "") or changes a control.
func (s *Service) SaveControl(ctx context.Context, org string, a bizrec.Actor, id string, in ControlInput) (Control, error) {
	var c Control
	var v bizrec.View
	var err error
	if id == "" {
		if v, err = s.RequireOffice(ctx, org, a, in.OfficeID); err != nil {
			return c, err
		}
		c.Meta = s.NewMeta(a, in.OfficeID, "active")
	} else {
		if c, v, err = bizrec.ReadTyped[Control](ctx, s.Core, org, a, KindControl, id); err != nil {
			return c, err
		}
		if !v.Member(a, c.OfficeID) {
			return c, bizrec.NotAllowed("ofi_other_office")
		}
	}
	if c.Code, err = s.Text(in.Code, 30, true); err != nil {
		return c, err
	}
	if c.Name, err = s.Text(in.Name, 160, true); err != nil {
		return c, err
	}
	if c.Objective, err = s.Text(in.Objective, 500, false); err != nil {
		return c, err
	}
	if _, ok := frequencies[in.Frequency]; !ok || (in.Type != "preventive" && in.Type != "detective") {
		return c, bizrec.BadInput("grc_bad_control")
	}
	if !s.person(v, in.OwnerID) {
		return c, bizrec.BadInput("grc_owner_required")
	}
	if in.AreaOfficeID != "" {
		if m := v.Model(); m != nil {
			if _, ok := m.Office(in.AreaOfficeID); !ok {
				return c, bizrec.Missing("ofi_not_found")
			}
		}
	}
	c.OwnerID, c.AreaOfficeID, c.Frequency, c.Type, c.Key, c.RiskIDs = in.OwnerID, in.AreaOfficeID, in.Frequency, in.Type, in.Key, in.RiskIDs
	if err := s.Save(ctx, org, KindControl, &c); err != nil {
		return c, err
	}
	s.Log(ctx, org, a, "grc.control_saved", c.ID, map[string]any{"office": c.OfficeID, "key": c.Key, "frequency": c.Frequency})
	return c, nil
}

// Controls lists the controls with their last test and whether the next one is overdue.
func (s *Service) Controls(ctx context.Context, org string, a bizrec.Actor, office string) ([]Control, error) {
	all, _, err := bizrec.ListTyped[Control](ctx, s.Core, org, a, KindControl)
	if err != nil {
		return nil, err
	}
	tests, _, err := bizrec.ListTyped[Test](ctx, s.Core, org, a, KindTest)
	if err != nil {
		return nil, err
	}
	last := map[string]Test{}
	for _, t := range tests { // newest first
		if _, ok := last[t.ParentID]; !ok {
			last[t.ParentID] = t
		}
	}
	now := s.Clock()
	out := make([]Control, 0, len(all))
	for _, c := range all {
		if office != "" && c.OfficeID != office {
			continue
		}
		if t, ok := last[c.ID]; ok {
			t := t
			c.LastTest = &t
			c.TestOverdue = now.Sub(t.CreatedAt) > time.Duration(frequencies[c.Frequency])*24*time.Hour
		} else if c.Status == "active" {
			c.TestOverdue = now.Sub(c.CreatedAt) > time.Duration(frequencies[c.Frequency])*24*time.Hour
		}
		out = append(out, c)
	}
	return out, nil
}

// ---- tests ----

// Test results.
const (
	ResultEffective = "effective"
	ResultDeficient = "deficient"
	ResultNotTested = "not_tested"
)

// Deficiency is what a test found wrong.
type Deficiency struct {
	Severity    string `json:"severity"` // minor | significant | material
	Description string `json:"description"`
	FindingID   string `json:"finding_id,omitempty"` // the finding raised from it
}

// Test is one test of a control: the sample, the evidence and the result.
type Test struct {
	bizrec.Meta
	Period      string      `json:"period"` // 2026-Q4
	TesterID    string      `json:"tester_id"`
	Population  int         `json:"population"`
	SampleSize  int         `json:"sample_size"`
	Exceptions  int         `json:"exceptions"`
	Evidence    []string    `json:"evidence,omitempty"` // files of the department's drive
	Result      string      `json:"result"`
	Deficiency  *Deficiency `json:"deficiency,omitempty"`
	Conclusion  string      `json:"conclusion,omitempty"`
	ControlName string      `json:"control_name,omitempty"`
}

// TestInput records a test.
type TestInput struct {
	ControlID  string      `json:"control_id"`
	Period     string      `json:"period"`
	Population int         `json:"population"`
	SampleSize int         `json:"sample_size"`
	Exceptions int         `json:"exceptions"`
	Evidence   []string    `json:"evidence"`
	Result     string      `json:"result"`
	Deficiency *Deficiency `json:"deficiency"`
	Conclusion string      `json:"conclusion"`
}

// RecordTest saves a test. The tester is the person asking and is never the owner of the control nor a member of the
// department that operates it (independence). A result has to agree with the sample: exceptions mean a deficiency; an
// effective result needs a sample and its evidence.
func (s *Service) RecordTest(ctx context.Context, org string, a bizrec.Actor, in TestInput) (Test, error) {
	var t Test
	c, v, err := bizrec.ReadTyped[Control](ctx, s.Core, org, a, KindControl, in.ControlID)
	if err != nil {
		return t, err
	}
	if !v.Member(a, c.OfficeID) {
		return t, bizrec.NotAllowed("ofi_other_office")
	}
	if a.ID == c.OwnerID {
		return t, bizrec.NotAllowed("grc_sod")
	}
	if !independent(v, a, c.AreaOfficeID, c.OfficeID) {
		return t, bizrec.NotAllowed("grc_independence")
	}
	if len(in.Period) < 6 || len(in.Period) > 12 {
		return t, bizrec.BadInput("grc_bad_test")
	}
	if in.Population < 0 || in.SampleSize < 0 || in.SampleSize > in.Population || in.Exceptions < 0 || in.Exceptions > in.SampleSize || len(in.Evidence) > 30 {
		return t, bizrec.BadInput("grc_bad_sample")
	}
	switch in.Result {
	case ResultEffective:
		if in.Exceptions > 0 {
			return t, bizrec.BadInput("grc_result_vs_sample")
		}
		if in.SampleSize == 0 || len(in.Evidence) == 0 {
			return t, bizrec.BadInput("grc_evidence_required")
		}
	case ResultDeficient:
		if in.Deficiency == nil || (in.Deficiency.Severity != "minor" && in.Deficiency.Severity != "significant" && in.Deficiency.Severity != "material") {
			return t, bizrec.BadInput("grc_deficiency_required")
		}
	case ResultNotTested:
	default:
		return t, bizrec.BadInput("grc_bad_test")
	}
	for _, e := range in.Evidence {
		if strings.TrimSpace(e) == "" || len(e) > 300 {
			return t, bizrec.BadInput("grc_bad_test")
		}
	}
	t.Meta = s.NewMeta(a, c.OfficeID, in.Result)
	t.ParentID, t.TesterID = c.ID, a.ID
	t.Period, t.Population, t.SampleSize, t.Exceptions, t.Evidence, t.Result, t.ControlName = in.Period, in.Population, in.SampleSize, in.Exceptions, in.Evidence, in.Result, c.Name
	if in.Deficiency != nil {
		d := *in.Deficiency
		if d.Description, err = s.Text(d.Description, 600, true); err != nil {
			return t, err
		}
		d.FindingID = ""
		t.Deficiency = &d
	}
	if t.Conclusion, err = s.Text(in.Conclusion, 600, false); err != nil {
		return t, err
	}
	if err := s.Save(ctx, org, KindTest, &t); err != nil {
		return t, err
	}
	s.Log(ctx, org, a, "grc.control_tested", t.ID, map[string]any{"control": c.ID, "result": t.Result, "sample": t.SampleSize, "exceptions": t.Exceptions})
	return t, nil
}

// Tests lists the tests of a control (or all of the department).
func (s *Service) Tests(ctx context.Context, org string, a bizrec.Actor, office, control string) ([]Test, error) {
	all, _, err := bizrec.ListTyped[Test](ctx, s.Core, org, a, KindTest)
	if err != nil {
		return nil, err
	}
	out := make([]Test, 0, len(all))
	for _, t := range all {
		if (office == "" || t.OfficeID == office) && (control == "" || t.ParentID == control) {
			out = append(out, t)
		}
	}
	return out, nil
}
