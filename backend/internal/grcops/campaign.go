package grcops

import (
	"context"
	"time"

	"aiworkforce/backend/internal/bizrec"
)

// Policy attestation campaigns: the department publishes a version of a policy to some people, each one attests that they
// read it and will follow it, and the department sees who is missing. A person attests for themselves only.

// Attestation is one person's confirmation.
type Attestation struct {
	PersonID string    `json:"person_id"`
	At       time.Time `json:"at"`
}

// Campaign is a round of attestations.
type Campaign struct {
	bizrec.Meta
	Title        string        `json:"title"`
	PolicyRef    string        `json:"policy_ref,omitempty"` // the file of the drive or the document title
	Version      string        `json:"version"`
	Audience     []string      `json:"audience"` // person ids
	Due          string        `json:"due"`
	Attestations []Attestation `json:"attestations"`
	// filled when listing
	Pending []string `json:"pending,omitempty"`
	Done    int      `json:"done"`
	Overdue bool     `json:"overdue"`
}

func (c *Campaign) derive(now time.Time) {
	got := map[string]bool{}
	for _, x := range c.Attestations {
		got[x.PersonID] = true
	}
	c.Pending, c.Done = nil, 0
	for _, p := range c.Audience {
		if got[p] {
			c.Done++
		} else {
			c.Pending = append(c.Pending, p)
		}
	}
	if d, ok := parseDay(c.Due); ok && c.Status == "active" {
		c.Overdue = len(c.Pending) > 0 && d.Before(today(now))
	}
}

// CampaignInput opens a campaign.
type CampaignInput struct {
	OfficeID  string   `json:"office_id"`
	Title     string   `json:"title"`
	PolicyRef string   `json:"policy_ref"`
	Version   string   `json:"version"`
	Audience  []string `json:"audience"`
	Due       string   `json:"due"`
}

const maxAudience = 5000

// OpenCampaign starts a round. Every person of the audience has to exist in the organization.
func (s *Service) OpenCampaign(ctx context.Context, org string, a bizrec.Actor, in CampaignInput) (Campaign, error) {
	var c Campaign
	v, err := s.RequireOffice(ctx, org, a, in.OfficeID)
	if err != nil {
		return c, err
	}
	if c.Title, err = s.Text(in.Title, 160, true); err != nil {
		return c, err
	}
	if c.PolicyRef, err = s.Text(in.PolicyRef, 300, false); err != nil {
		return c, err
	}
	if c.Version, err = s.Text(in.Version, 30, true); err != nil {
		return c, err
	}
	if d, ok := parseDay(in.Due); !ok || d.Before(today(s.Clock())) {
		return c, bizrec.BadInput("grc_review_date")
	}
	if len(in.Audience) == 0 || len(in.Audience) > maxAudience {
		return c, bizrec.BadInput("grc_audience_required")
	}
	seen := map[string]bool{}
	for _, p := range in.Audience {
		if seen[p] || !s.person(v, p) {
			return c, bizrec.BadInput("grc_audience_required")
		}
		seen[p] = true
	}
	c.Meta = s.NewMeta(a, in.OfficeID, "active")
	c.Audience, c.Due = in.Audience, in.Due
	if err := s.Save(ctx, org, KindCampaign, &c); err != nil {
		return c, err
	}
	s.Log(ctx, org, a, "grc.campaign_opened", c.ID, map[string]any{"office": c.OfficeID, "audience": len(c.Audience), "version": c.Version})
	c.derive(s.Clock())
	return c, nil
}

// Attest is the confirmation of the person asking: nobody attests for another. The campaign is read directly (the person
// does not need to read the department's records), but only when they are in its audience.
func (s *Service) Attest(ctx context.Context, org string, a bizrec.Actor, id string) (Campaign, error) {
	var c Campaign
	r, err := s.Store.Get(ctx, org, id)
	if err != nil || r.Kind != KindCampaign {
		return c, bizrec.Missing("ofi_not_found")
	}
	c = bizrec.FromRecord[Campaign](r)
	in := false
	for _, p := range c.Audience {
		if p == a.ID && a.ID != "" {
			in = true
		}
	}
	if !in {
		return c, bizrec.Missing("ofi_not_found")
	}
	if c.Status != "active" {
		return c, bizrec.Clash("ofi_bad_state")
	}
	for _, x := range c.Attestations {
		if x.PersonID == a.ID {
			return c, bizrec.Clash("grc_already_attested")
		}
	}
	c.Attestations = append(c.Attestations, Attestation{PersonID: a.ID, At: s.Clock()})
	if err := s.Save(ctx, org, KindCampaign, &c); err != nil {
		return c, err
	}
	s.Log(ctx, org, a, "grc.policy_attested", c.ID, map[string]any{"version": c.Version})
	c.derive(s.Clock())
	return c, nil
}

// CloseCampaign ends a round (the leader).
func (s *Service) CloseCampaign(ctx context.Context, org string, a bizrec.Actor, id string) (Campaign, error) {
	c, v, err := bizrec.ReadTyped[Campaign](ctx, s.Core, org, a, KindCampaign, id)
	if err != nil {
		return c, err
	}
	if !v.Lead(a, c.OfficeID) {
		return c, bizrec.NotAllowed("ofi_leader_only")
	}
	c.Status = "closed"
	if err := s.Save(ctx, org, KindCampaign, &c); err != nil {
		return c, err
	}
	s.Log(ctx, org, a, "grc.campaign_closed", c.ID, map[string]any{"done": len(c.Attestations), "audience": len(c.Audience)})
	c.derive(s.Clock())
	return c, nil
}

// Campaigns lists the rounds of the department with who is missing.
func (s *Service) Campaigns(ctx context.Context, org string, a bizrec.Actor, office string) ([]Campaign, error) {
	all, _, err := bizrec.ListTyped[Campaign](ctx, s.Core, org, a, KindCampaign)
	if err != nil {
		return nil, err
	}
	now := s.Clock()
	out := make([]Campaign, 0, len(all))
	for _, c := range all {
		if office == "" || c.OfficeID == office {
			c.derive(now)
			out = append(out, c)
		}
	}
	return out, nil
}

// MyAttestation is a policy a person still has to attest.
type MyAttestation struct {
	CampaignID string `json:"campaign_id"`
	Title      string `json:"title"`
	PolicyRef  string `json:"policy_ref,omitempty"`
	Version    string `json:"version"`
	Due        string `json:"due"`
}

// MyAttestations lists the policies the actor has to attest, with nothing else of the department around them.
func (s *Service) MyAttestations(ctx context.Context, org string, a bizrec.Actor) ([]MyAttestation, error) {
	rs, err := s.Store.List(ctx, org, KindCampaign)
	if err != nil {
		return nil, err
	}
	out := []MyAttestation{}
	for _, r := range rs {
		c := bizrec.FromRecord[Campaign](r)
		if c.Status != "active" || a.ID == "" {
			continue
		}
		c.derive(s.Clock())
		for _, p := range c.Pending {
			if p == a.ID {
				out = append(out, MyAttestation{CampaignID: c.ID, Title: c.Title, PolicyRef: c.PolicyRef, Version: c.Version, Due: c.Due})
			}
		}
	}
	return out, nil
}

// Summary is the top of the screen.
type Summary struct {
	RisksOpen       int            `json:"risks_open"`
	RisksByLevel    map[string]int `json:"risks_by_level"` // residual
	ReviewsOverdue  int            `json:"reviews_overdue"`
	NoControl       int            `json:"risks_without_control"`
	Controls        int            `json:"controls"`
	TestsOverdue    int            `json:"tests_overdue"`
	TestsDeficient  int            `json:"controls_deficient"` // controls whose last test was deficient
	AuditsPlanned   int            `json:"audits_planned"`
	AuditsActive    int            `json:"audits_active"`
	FindingsOpen    int            `json:"findings_open"`
	ActionsOverdue  int            `json:"actions_overdue"`
	CampaignsActive int            `json:"campaigns_active"`
	AttestationPct  int            `json:"attestation_pct"` // of the people asked in the active campaigns
}

// Summary counts what the actor sees in the department.
func (s *Service) Summary(ctx context.Context, org string, a bizrec.Actor, office string) (Summary, error) {
	out := Summary{RisksByLevel: map[string]int{"low": 0, "medium": 0, "high": 0, "critical": 0}}
	rs, err := s.Risks(ctx, org, a, office)
	if err != nil {
		return out, err
	}
	for _, r := range rs {
		if r.Status == "closed" {
			continue
		}
		out.RisksOpen++
		out.RisksByLevel[r.ResidualLevel]++
		if r.ReviewOverdue {
			out.ReviewsOverdue++
		}
		if r.NoControl {
			out.NoControl++
		}
	}
	cs, err := s.Controls(ctx, org, a, office)
	if err != nil {
		return out, err
	}
	for _, c := range cs {
		if c.Status != "active" {
			continue
		}
		out.Controls++
		if c.TestOverdue {
			out.TestsOverdue++
		}
		if c.LastTest != nil && c.LastTest.Result == ResultDeficient {
			out.TestsDeficient++
		}
	}
	au, err := s.Audits(ctx, org, a, office)
	if err != nil {
		return out, err
	}
	for _, x := range au {
		switch x.Status {
		case "planned":
			out.AuditsPlanned++
		case "fieldwork", "reporting":
			out.AuditsActive++
		}
	}
	fs, err := s.Findings(ctx, org, a, office)
	if err != nil {
		return out, err
	}
	for _, f := range fs {
		if f.Status != FindClosed && f.Status != FindRiskAccepted {
			out.FindingsOpen++
		}
		out.ActionsOverdue += f.Overdue
	}
	cm, err := s.Campaigns(ctx, org, a, office)
	if err != nil {
		return out, err
	}
	asked, done := 0, 0
	for _, c := range cm {
		if c.Status == "active" {
			out.CampaignsActive++
			asked += len(c.Audience)
			done += c.Done
		}
	}
	if asked > 0 {
		out.AttestationPct = done * 100 / asked
	}
	return out, nil
}
