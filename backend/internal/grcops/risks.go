// Package grcops is the work of Cumplimiento, Riesgos y Auditoría interna (docs/auditoria-negocio/
// 2026-12-14-completitud-por-departamento.md, C1 to C3): the register of risks with their owner, treatment and review,
// the library of controls with their tests (sample, evidence, result, deficiency), the internal audit plan with its
// fieldwork, findings and action plans followed to the end, and the campaigns where each person attests a policy.
//
// Like the rest of the product it prepares and checks; a person decides. Two rules are the point of the department and are
// enforced here, not in the screen: an auditor never audits the department they belong to (independence), and nobody
// verifies or closes what they did or what they own (segregation). Every record belongs to one department (bizrec.Guard):
// another department does not read the register, does not use it and does not find it. The people who OWE an action or an
// attestation see only that line, never the file of the audit.
package grcops

import (
	"context"
	"strings"
	"time"

	"aiworkforce/backend/internal/bizrec"
)

// Kinds of record.
const (
	KindRisk     = "grc_risk"
	KindControl  = "grc_control"
	KindTest     = "grc_test"
	KindAudit    = "grc_audit"
	KindFinding  = "grc_finding"
	KindCampaign = "grc_campaign"
)

// Service holds the rules over one record store.
type Service struct{ bizrec.Core }

// New builds the service.
func New(core bizrec.Core) *Service { return &Service{Core: core} }

const day = "2006-01-02"

func parseDay(s string) (time.Time, bool) {
	t, err := time.Parse(day, strings.TrimSpace(s))
	return t, err == nil
}

func today(now time.Time) time.Time {
	return time.Date(now.Year(), now.Month(), now.Day(), 0, 0, 0, 0, time.UTC)
}

// ---- risks ----

// Risk categories.
var riskCategories = map[string]bool{"operational": true, "security": true, "ai": true, "compliance": true, "financial": true, "legal": true, "reputational": true}

// Treatments.
var treatments = map[string]bool{"mitigate": true, "accept": true, "transfer": true, "avoid": true}

// Rating is likelihood by impact, both 1 to 5.
type Rating struct {
	Likelihood int `json:"likelihood"`
	Impact     int `json:"impact"`
}

// Score is likelihood times impact (1 to 25).
func (r Rating) Score() int { return r.Likelihood * r.Impact }

func (r Rating) valid() bool {
	return r.Likelihood >= 1 && r.Likelihood <= 5 && r.Impact >= 1 && r.Impact <= 5
}

// Level of a score: low up to 4, medium up to 9, high up to 16, critical above.
func Level(score int) string {
	switch {
	case score <= 4:
		return "low"
	case score <= 9:
		return "medium"
	case score <= 16:
		return "high"
	}
	return "critical"
}

// Risk is one entry of the register.
type Risk struct {
	bizrec.Meta
	Title         string   `json:"title"`
	Description   string   `json:"description,omitempty"`
	Category      string   `json:"category"`
	OwnerID       string   `json:"owner_id"`
	Inherent      Rating   `json:"inherent"`
	Residual      Rating   `json:"residual"`
	Treatment     string   `json:"treatment"`
	Justification string   `json:"justification,omitempty"` // why the residual risk is not lower, or why it is accepted
	ControlIDs    []string `json:"control_ids,omitempty"`
	ReviewBy      string   `json:"review_by"` // YYYY-MM-DD: the next review
	AcceptedBy    string   `json:"accepted_by,omitempty"`
	// filled when listing
	InherentScore int    `json:"inherent_score"`
	ResidualScore int    `json:"residual_score"`
	InherentLevel string `json:"inherent_level"`
	ResidualLevel string `json:"residual_level"`
	ReviewOverdue bool   `json:"review_overdue"`
	NoControl     bool   `json:"no_control,omitempty"` // a high residual risk treated by mitigation with no control linked
}

func (r *Risk) derive(now time.Time) {
	r.InherentScore, r.ResidualScore = r.Inherent.Score(), r.Residual.Score()
	r.InherentLevel, r.ResidualLevel = Level(r.InherentScore), Level(r.ResidualScore)
	if d, ok := parseDay(r.ReviewBy); ok && r.Status != "closed" {
		r.ReviewOverdue = d.Before(today(now))
	}
	r.NoControl = r.Status == "open" && r.Treatment == "mitigate" && r.ResidualScore > 9 && len(r.ControlIDs) == 0
}

// RiskInput creates or changes a risk.
type RiskInput struct {
	OfficeID      string   `json:"office_id"`
	Title         string   `json:"title"`
	Description   string   `json:"description"`
	Category      string   `json:"category"`
	OwnerID       string   `json:"owner_id"`
	Inherent      Rating   `json:"inherent"`
	Residual      Rating   `json:"residual"`
	Treatment     string   `json:"treatment"`
	Justification string   `json:"justification"`
	ControlIDs    []string `json:"control_ids"`
	ReviewBy      string   `json:"review_by"`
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

func (s *Service) fillRisk(v bizrec.View, r *Risk, in RiskInput) error {
	var err error
	if r.Title, err = s.Text(in.Title, 160, true); err != nil {
		return err
	}
	if r.Description, err = s.Text(in.Description, 1000, false); err != nil {
		return err
	}
	if r.Justification, err = s.Text(in.Justification, 500, false); err != nil {
		return err
	}
	if !riskCategories[in.Category] || !treatments[in.Treatment] {
		return bizrec.BadInput("grc_bad_risk")
	}
	if !in.Inherent.valid() || !in.Residual.valid() {
		return bizrec.BadInput("grc_bad_rating")
	}
	if !s.person(v, in.OwnerID) {
		return bizrec.BadInput("grc_owner_required")
	}
	if d, ok := parseDay(in.ReviewBy); !ok || d.Before(today(s.Clock())) {
		return bizrec.BadInput("grc_review_date")
	}
	if in.Residual.Score() > in.Inherent.Score() && r.Justification == "" {
		return bizrec.BadInput("grc_residual_above_inherent") // a control that makes the risk worse needs an explanation
	}
	if len(in.ControlIDs) > 40 {
		return bizrec.BadInput("ofi_too_many")
	}
	r.Category, r.OwnerID, r.Inherent, r.Residual, r.Treatment, r.ReviewBy, r.ControlIDs = in.Category, in.OwnerID, in.Inherent, in.Residual, in.Treatment, in.ReviewBy, in.ControlIDs
	return nil
}

// SaveRisk creates (id "") or changes a risk of the department.
func (s *Service) SaveRisk(ctx context.Context, org string, a bizrec.Actor, id string, in RiskInput) (Risk, error) {
	var r Risk
	var v bizrec.View
	var err error
	if id == "" {
		if v, err = s.RequireOffice(ctx, org, a, in.OfficeID); err != nil {
			return r, err
		}
		r.Meta = s.NewMeta(a, in.OfficeID, "open")
	} else {
		if r, v, err = bizrec.ReadTyped[Risk](ctx, s.Core, org, a, KindRisk, id); err != nil {
			return r, err
		}
		if !v.Member(a, r.OfficeID) {
			return r, bizrec.NotAllowed("ofi_other_office")
		}
		if r.Status == "closed" {
			return r, bizrec.Clash("ofi_bad_state")
		}
	}
	if err := s.fillRisk(v, &r, in); err != nil {
		return r, err
	}
	// the controls linked are the department's own
	for _, cid := range r.ControlIDs {
		c, _, err := bizrec.ReadTyped[Control](ctx, s.Core, org, a, KindControl, cid)
		if err != nil || c.OfficeID != r.OfficeID {
			return r, bizrec.Missing("ofi_not_found")
		}
	}
	if r.Status == "accepted" { // a change after the acceptance needs a new acceptance
		r.Status, r.AcceptedBy = "open", ""
	}
	if err := s.Save(ctx, org, KindRisk, &r); err != nil {
		return r, err
	}
	s.Log(ctx, org, a, "grc.risk_saved", r.ID, map[string]any{"office": r.OfficeID, "inherent": r.Inherent.Score(), "residual": r.Residual.Score(), "treatment": r.Treatment})
	r.derive(s.Clock())
	return r, nil
}

// AcceptRisk records the acceptance of a residual risk: the leader does it and never for a risk they own.
func (s *Service) AcceptRisk(ctx context.Context, org string, a bizrec.Actor, id string) (Risk, error) {
	r, v, err := bizrec.ReadTyped[Risk](ctx, s.Core, org, a, KindRisk, id)
	if err != nil {
		return r, err
	}
	if !v.Lead(a, r.OfficeID) {
		return r, bizrec.NotAllowed("ofi_leader_only")
	}
	if a.ID == r.OwnerID || a.ID == r.CreatedBy {
		return r, bizrec.NotAllowed("grc_sod")
	}
	if r.Status != "open" || r.Justification == "" {
		return r, bizrec.Clash("grc_accept_needs_reason")
	}
	r.Status, r.AcceptedBy, r.Treatment = "accepted", a.ID, "accept"
	if err := s.Save(ctx, org, KindRisk, &r); err != nil {
		return r, err
	}
	s.Log(ctx, org, a, "grc.risk_accepted", r.ID, map[string]any{"residual": r.Residual.Score()})
	r.derive(s.Clock())
	return r, nil
}

// CloseRisk closes a risk that no longer applies (the leader).
func (s *Service) CloseRisk(ctx context.Context, org string, a bizrec.Actor, id string) (Risk, error) {
	r, v, err := bizrec.ReadTyped[Risk](ctx, s.Core, org, a, KindRisk, id)
	if err != nil {
		return r, err
	}
	if !v.Lead(a, r.OfficeID) {
		return r, bizrec.NotAllowed("ofi_leader_only")
	}
	r.Status = "closed"
	if err := s.Save(ctx, org, KindRisk, &r); err != nil {
		return r, err
	}
	s.Log(ctx, org, a, "grc.risk_closed", r.ID, nil)
	return r, nil
}

// Risks lists the risks of the departments the actor belongs to, with the scores worked out. Highest residual first.
func (s *Service) Risks(ctx context.Context, org string, a bizrec.Actor, office string) ([]Risk, error) {
	all, _, err := bizrec.ListTyped[Risk](ctx, s.Core, org, a, KindRisk)
	if err != nil {
		return nil, err
	}
	now := s.Clock()
	out := make([]Risk, 0, len(all))
	for _, r := range all {
		if office != "" && r.OfficeID != office {
			continue
		}
		r.derive(now)
		out = append(out, r)
	}
	sortBy(out, func(x, y Risk) bool { return x.ResidualScore > y.ResidualScore })
	return out, nil
}
