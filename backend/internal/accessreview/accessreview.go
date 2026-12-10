// Package accessreview is the periodic certification of access (SOX / ISO 27001 «revisión de accesos»): a campaign takes
// a snapshot of who can reach what in a branch of the department tree (people and their roles, the agents shared with
// them, the connectors the agents hold) and asks the leader of each department to certify or revoke every line before a
// deadline. What nobody certified in time is revoked or sent up one level, as the campaign was configured. Compliance
// follows the progress and exports the evidence.
//
// Rules this package keeps:
//   - Nobody certifies their own access: the reviewer of a line is never its subject, whatever the tree says.
//   - Only the assigned reviewer decides a line (not compliance, not the direction): the one who runs the campaign does
//     not certify what they review.
//   - A revocation is executed when it is decided (the office row, the agent share or the connector grant goes) and the
//     evidence records who did it and when. A line that is already gone counts as done.
//   - Escalation never repeats a reviewer and never reaches the subject.
//   - Everything is scoped to one organization.
package accessreview

import (
	"context"
	"errors"
	"fmt"
	"slices"
	"strings"
	"sync"
	"time"

	"github.com/google/uuid"

	"aiworkforce/backend/internal/offices"
)

// Kinds of line.
const (
	KindMember    = "member"    // a person in a department, with their role there
	KindAgent     = "agent"     // an agent shared with a person
	KindConnector = "connector" // a connector an agent of the branch can use
)

// Kinds is the closed list.
var Kinds = []string{KindMember, KindAgent, KindConnector}

// What happens to a line nobody certified by its deadline.
const (
	OnExpireRevoke   = "revoke"
	OnExpireEscalate = "escalate"
)

// Status of a line.
const (
	StatusPending   = "pending"
	StatusCertified = "certified"
	StatusRevoked   = "revoked"
	StatusExpired   = "expired" // nobody decided and there was nobody left to escalate to (or compliance closed the campaign)
)

// Status of a campaign.
const (
	CampaignOpen   = "open"
	CampaignClosed = "closed"
)

const (
	maxLevels          = 4
	maxDeadlineDays    = 366
	defaultEscalateDay = 7
)

// Errors (the API maps them).
var (
	ErrInvalid   = errors.New("accessreview: invalid")
	ErrNotFound  = errors.New("accessreview: not found")
	ErrForbidden = errors.New("accessreview: forbidden")
	ErrDecided   = errors.New("accessreview: already decided")
)

// Campaign is one round of certification.
type Campaign struct {
	ID             string     `json:"id"`
	Name           string     `json:"name"`
	ScopeOffice    string     `json:"scope_office"` // "" = the whole company
	ScopeLabel     string     `json:"scope_label"`
	Kinds          []string   `json:"kinds"`
	Deadline       time.Time  `json:"deadline"`
	OnExpire       string     `json:"on_expire"`
	EscalationDays int        `json:"escalation_days"`
	RepeatDays     int        `json:"repeat_days"` // 0 = once; otherwise the next round opens when this one closes
	Status         string     `json:"status"`
	CreatedBy      string     `json:"created_by"`
	CreatedAt      time.Time  `json:"created_at"`
	ClosedAt       *time.Time `json:"closed_at,omitempty"`
	ClosedBy       string     `json:"closed_by,omitempty"`
	NextID         string     `json:"next_id,omitempty"`
}

// Item is one line to certify.
type Item struct {
	ID            string     `json:"id"`
	CampaignID    string     `json:"campaign_id"`
	Kind          string     `json:"kind"`
	OfficeID      string     `json:"office_id"`
	OfficeLabel   string     `json:"office_label"`
	SubjectID     string     `json:"subject_id"` // the person (member, agent share) or the agent (connector)
	SubjectLabel  string     `json:"subject_label"`
	AgentID       string     `json:"agent_id,omitempty"`
	AgentLabel    string     `json:"agent_label,omitempty"`
	ConnectionID  string     `json:"connection_id,omitempty"`
	Detail        string     `json:"detail"` // the role, the share level, or the capabilities
	ReviewerID    string     `json:"reviewer_id"`
	FirstReviewer string     `json:"first_reviewer"`
	Level         int        `json:"level"`
	DueAt         time.Time  `json:"due_at"`
	Status        string     `json:"status"`
	DecidedBy     string     `json:"decided_by,omitempty"`
	DecidedAt     *time.Time `json:"decided_at,omitempty"`
	Comment       string     `json:"comment,omitempty"`
	Auto          bool       `json:"auto"` // the deadline decided it, not a person
	Escalations   int        `json:"escalations"`
}

// Store is the persistence port (memory, or Postgres: migration 1231).
type Store interface {
	PutCampaign(ctx context.Context, org string, c Campaign) error
	GetCampaign(ctx context.Context, org, id string) (Campaign, error) // ErrNotFound
	ListCampaigns(ctx context.Context, org string) ([]Campaign, error) // newest first
	PutItems(ctx context.Context, org string, items []Item) error      // upsert
	GetItem(ctx context.Context, org, id string) (Item, error)         // ErrNotFound
	ListItems(ctx context.Context, org, campaign string) ([]Item, error)
	// DecideItem sets the outcome of a line only while it is still pending: false = somebody was first.
	DecideItem(ctx context.Context, org string, it Item) (bool, error)
	// ReviewerItems lists the lines of the organization assigned to a reviewer (any status), newest campaign first.
	ReviewerItems(ctx context.Context, org, reviewer string) ([]Item, error)
}

// Offices is what the reviews need of the offices (offices.Service implements it).
type Offices interface {
	Fresh(ctx context.Context, org string) (*offices.Model, error)
	RemoveMember(ctx context.Context, org string, v offices.Viewer, id, user string) (offices.Office, error)
	SetAgentAccess(ctx context.Context, org string, v offices.Viewer, agentID string, in offices.AccessInput) (offices.EffectiveAccess, error)
}

// Grant is a connector an agent can use.
type Grant struct {
	ConnectionID string
	Name         string
	Capabilities []string
}

// Connections is what the reviews need of the connectors.
type Connections interface {
	GrantsOf(ctx context.Context, org, agentID string) ([]Grant, error)
	Revoke(ctx context.Context, org, connectionID, agentID, actor string) error
}

// Service runs the campaigns.
type Service struct {
	Store       Store
	Offices     Offices
	Connections Connections // optional
	Audit       func(ctx context.Context, org, actor, action string, details map[string]any)
	Now         func() time.Time

	mu sync.Mutex
}

func (s *Service) now() time.Time {
	if s.Now != nil {
		return s.Now().UTC()
	}
	return time.Now().UTC()
}

func (s *Service) audit(ctx context.Context, org, actor, action string, d map[string]any) {
	if s.Audit != nil {
		s.Audit(ctx, org, actor, action, d)
	}
}

func system(actor string) offices.Viewer { return offices.Viewer{UserID: actor, Admin: true} }

// StartInput is what compliance (or the direction) asks for.
type StartInput struct {
	Name           string
	ScopeOffice    string // "" or "general" = the whole company
	Kinds          []string
	Deadline       time.Time
	OnExpire       string
	EscalationDays int
	RepeatDays     int
}

func clean(s string, max int) string {
	s = strings.TrimSpace(s)
	if r := []rune(s); len(r) > max {
		return string(r[:max])
	}
	return s
}

// Start opens a campaign: it freezes who has access to what in the branch and assigns every line to a reviewer.
func (s *Service) Start(ctx context.Context, org, actor string, in StartInput) (Campaign, error) {
	return s.start(ctx, org, actor, in, nil)
}

func (s *Service) start(ctx context.Context, org, actor string, in StartInput, prev *Campaign) (Campaign, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	now := s.now()
	name := clean(in.Name, 120)
	if name == "" {
		return Campaign{}, fmt.Errorf("%w: a name is required", ErrInvalid)
	}
	if !in.Deadline.After(now) || in.Deadline.After(now.AddDate(0, 0, maxDeadlineDays)) {
		return Campaign{}, fmt.Errorf("%w: the deadline must be in the future, within a year", ErrInvalid)
	}
	if in.OnExpire == "" {
		in.OnExpire = OnExpireEscalate
	}
	if in.OnExpire != OnExpireRevoke && in.OnExpire != OnExpireEscalate {
		return Campaign{}, fmt.Errorf("%w: on_expire must be revoke or escalate", ErrInvalid)
	}
	if in.EscalationDays <= 0 {
		in.EscalationDays = defaultEscalateDay
	}
	if in.EscalationDays > 90 || in.RepeatDays < 0 || in.RepeatDays > 730 {
		return Campaign{}, fmt.Errorf("%w: escalation or repeat out of range", ErrInvalid)
	}
	kinds := in.Kinds
	if len(kinds) == 0 {
		kinds = slices.Clone(Kinds)
	}
	for _, k := range kinds {
		if !slices.Contains(Kinds, k) {
			return Campaign{}, fmt.Errorf("%w: unknown kind", ErrInvalid)
		}
	}
	kinds = dedup(kinds)
	m, err := s.Offices.Fresh(ctx, org)
	if err != nil {
		return Campaign{}, err
	}
	scope := in.ScopeOffice
	if scope == offices.GeneralID {
		scope = ""
	}
	label := "Toda la empresa"
	if scope != "" {
		o, ok := m.Office(scope)
		if !ok {
			return Campaign{}, fmt.Errorf("%w: unknown department", ErrInvalid)
		}
		label = o.Path
	}
	c := Campaign{ID: uuid.NewString(), Name: name, ScopeOffice: scope, ScopeLabel: label, Kinds: kinds, Deadline: in.Deadline.UTC(),
		OnExpire: in.OnExpire, EscalationDays: in.EscalationDays, RepeatDays: in.RepeatDays, Status: CampaignOpen, CreatedBy: actor, CreatedAt: now}
	items, err := s.snapshot(ctx, org, m, c)
	if err != nil {
		return Campaign{}, err
	}
	if err := s.Store.PutCampaign(ctx, org, c); err != nil {
		return Campaign{}, err
	}
	if len(items) > 0 {
		if err := s.Store.PutItems(ctx, org, items); err != nil {
			return Campaign{}, err
		}
	}
	s.audit(ctx, org, actor, "access_review.started", map[string]any{"campaign": c.ID, "name": c.Name, "scope": label, "kinds": kinds,
		"deadline": c.Deadline, "on_expire": c.OnExpire, "lines": len(items)})
	if prev != nil {
		prev.NextID = c.ID
		_ = s.Store.PutCampaign(ctx, org, *prev)
	}
	if len(items) == 0 {
		return s.closeLocked(ctx, org, "system", c, false) // nothing to review: it closes at once and does not repeat
	}
	return c, nil
}

func dedup(in []string) []string {
	var out []string
	for _, k := range Kinds { // keeps the canonical order
		if slices.Contains(in, k) {
			out = append(out, k)
		}
	}
	return out
}

// candidates are the people who may review a line of an office, in the order they are asked: the leaders of the
// department itself, then the leaders above it up the tree, then the direction. The subject is never one of them.
func candidates(m *offices.Model, office, subject string) []string {
	var out []string
	add := func(ids ...string) {
		for _, id := range ids {
			if id != "" && id != subject && !slices.Contains(out, id) {
				if _, ok := m.Person(id); ok {
					out = append(out, id)
				}
			}
		}
	}
	if office != offices.GeneralID {
		add(m.ExplicitLeads(office)...)
		add(m.LeadsAbove(office)...)
	}
	if g, ok := m.Office(offices.GeneralID); ok {
		add(g.Leads...)
	}
	return out
}

func (s *Service) snapshot(ctx context.Context, org string, m *offices.Model, c Campaign) ([]Item, error) {
	inScope := map[string]bool{}
	var scoped []string
	if c.ScopeOffice == "" {
		for _, o := range m.Offices() {
			inScope[o.ID] = true
			scoped = append(scoped, o.ID)
		}
	} else {
		scoped = append([]string{c.ScopeOffice}, m.Descendants(c.ScopeOffice)...)
		for _, id := range scoped {
			inScope[id] = true
		}
	}
	var items []Item
	mk := func(kind, office, subject, subjectLabel string) Item {
		o, _ := m.Office(office)
		cands := candidates(m, office, subjectIfPerson(kind, subject))
		rev := ""
		if len(cands) > 0 {
			rev = cands[0]
		}
		return Item{ID: uuid.NewString(), CampaignID: c.ID, Kind: kind, OfficeID: office, OfficeLabel: o.Path, SubjectID: subject, SubjectLabel: subjectLabel,
			ReviewerID: rev, FirstReviewer: rev, DueAt: c.Deadline, Status: StatusPending}
	}
	if slices.Contains(c.Kinds, KindMember) {
		for _, id := range scoped {
			o, ok := m.Office(id)
			if !ok || o.General {
				continue // everybody is a member of General: nothing to certify there
			}
			leads := m.ExplicitLeads(id)
			for _, u := range o.Members {
				p, ok := m.Person(u)
				if !ok {
					continue
				}
				it := mk(KindMember, id, u, p.Name)
				it.Detail = offices.RoleMember
				if slices.Contains(leads, u) {
					it.Detail = offices.RoleLead
				}
				items = append(items, it)
			}
		}
	}
	for _, ag := range m.Agents() {
		ea := m.Agent(ag.ID)
		if !inScope[ea.OfficeID] {
			continue
		}
		if slices.Contains(c.Kinds, KindAgent) {
			for _, sh := range ea.Shares {
				p, ok := m.Person(sh.UserID)
				if !ok {
					continue
				}
				it := mk(KindAgent, ea.OfficeID, sh.UserID, p.Name)
				it.AgentID, it.AgentLabel, it.Detail = ag.ID, ag.Name, sh.Level
				items = append(items, it)
			}
		}
		if slices.Contains(c.Kinds, KindConnector) && s.Connections != nil {
			gs, err := s.Connections.GrantsOf(ctx, org, ag.ID)
			if err != nil {
				return nil, err
			}
			for _, g := range gs {
				it := mk(KindConnector, ea.OfficeID, ag.ID, ag.Name)
				it.AgentID, it.AgentLabel, it.ConnectionID = ag.ID, ag.Name, g.ConnectionID
				it.Detail = strings.TrimSpace(g.Name + " · " + strings.Join(g.Capabilities, ", "))
				items = append(items, it)
			}
		}
	}
	return items, nil
}

// subjectIfPerson is the person a line gives access to (a connector line has none: the agent is not a person).
func subjectIfPerson(kind, subject string) string {
	if kind == KindConnector {
		return ""
	}
	return subject
}

// ---- deciding ----

// Decision values.
const (
	Certify = "certify"
	Revoke  = "revoke"
)

// Decide records the reviewer's answer for one line. A revocation is carried out before the answer is stored.
func (s *Service) Decide(ctx context.Context, org, actor, itemID, decision, comment string) (Item, error) {
	if decision != Certify && decision != Revoke {
		return Item{}, fmt.Errorf("%w: decision must be certify or revoke", ErrInvalid)
	}
	comment = clean(comment, 500)
	s.mu.Lock()
	defer s.mu.Unlock()
	it, err := s.Store.GetItem(ctx, org, itemID)
	if err != nil {
		return Item{}, err
	}
	if it.Status != StatusPending {
		return it, ErrDecided
	}
	if it.ReviewerID == "" || it.ReviewerID != actor {
		return Item{}, ErrForbidden
	}
	if subjectIfPerson(it.Kind, it.SubjectID) == actor {
		return Item{}, ErrForbidden // nobody certifies their own access, even if the line was assigned to them by mistake
	}
	c, err := s.Store.GetCampaign(ctx, org, it.CampaignID)
	if err != nil {
		return Item{}, err
	}
	if c.Status != CampaignOpen {
		return Item{}, ErrDecided
	}
	now := s.now()
	if decision == Revoke {
		if err := s.execute(ctx, org, actor, it); err != nil {
			return Item{}, err
		}
		it.Status = StatusRevoked
	} else {
		it.Status = StatusCertified
	}
	it.DecidedBy, it.DecidedAt, it.Comment = actor, &now, comment
	ok, err := s.Store.DecideItem(ctx, org, it)
	if err != nil {
		return Item{}, err
	}
	if !ok {
		return Item{}, ErrDecided
	}
	s.audit(ctx, org, actor, "access_review.decided", itemDetails(it, map[string]any{"decision": decision, "comment": comment}))
	s.closeIfDone(ctx, org, c)
	return it, nil
}

func itemDetails(it Item, extra map[string]any) map[string]any {
	d := map[string]any{"campaign": it.CampaignID, "item": it.ID, "kind": it.Kind, "office": it.OfficeID, "subject": it.SubjectID,
		"agent": it.AgentID, "detail": it.Detail, "status": it.Status}
	for k, v := range extra {
		d[k] = v
	}
	return d
}

// execute takes the access away. A line that is already gone is done.
func (s *Service) execute(ctx context.Context, org, actor string, it Item) error {
	v := system(actor)
	switch it.Kind {
	case KindMember:
		_, err := s.Offices.RemoveMember(ctx, org, v, it.OfficeID, it.SubjectID)
		if err != nil && !isMissing(err) {
			return err
		}
		return nil
	case KindAgent:
		m, err := s.Offices.Fresh(ctx, org)
		if err != nil {
			return err
		}
		ea := m.Agent(it.AgentID)
		keep := []offices.Share{}
		for _, sh := range ea.Shares {
			if _, here := m.Person(sh.UserID); here && sh.UserID != it.SubjectID {
				keep = append(keep, sh)
			}
		}
		if len(keep) == len(ea.Shares) {
			return nil
		}
		_, err = s.Offices.SetAgentAccess(ctx, org, v, it.AgentID, offices.AccessInput{Shares: keep})
		return err
	case KindConnector:
		if s.Connections == nil {
			return fmt.Errorf("%w: connectors are not available", ErrInvalid)
		}
		err := s.Connections.Revoke(ctx, org, it.ConnectionID, it.AgentID, actor)
		if err != nil && !isMissing(err) {
			return err
		}
		return nil
	}
	return ErrInvalid
}

func isMissing(err error) bool {
	return err != nil && (strings.Contains(strings.ToLower(err.Error()), "not found") || errors.Is(err, ErrNotFound))
}

// Reassign gives a pending line to another reviewer (compliance, when a leader is away for good).
func (s *Service) Reassign(ctx context.Context, org, actor, itemID, reviewer string) (Item, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	it, err := s.Store.GetItem(ctx, org, itemID)
	if err != nil {
		return Item{}, err
	}
	if it.Status != StatusPending {
		return it, ErrDecided
	}
	m, err := s.Offices.Fresh(ctx, org)
	if err != nil {
		return Item{}, err
	}
	if _, ok := m.Person(reviewer); !ok || reviewer == subjectIfPerson(it.Kind, it.SubjectID) {
		return Item{}, fmt.Errorf("%w: the reviewer must be a person of the company other than the subject", ErrInvalid)
	}
	from := it.ReviewerID
	it.ReviewerID = reviewer
	if err := s.Store.PutItems(ctx, org, []Item{it}); err != nil {
		return Item{}, err
	}
	s.audit(ctx, org, actor, "access_review.reassigned", itemDetails(it, map[string]any{"from": from, "to": reviewer}))
	return it, nil
}

// ---- deadlines ----

// SweepReport says what a sweep did.
type SweepReport struct{ Escalated, Revoked, Expired, Closed int }

// Sweep applies the deadline to every open campaign of the organization: a line past its due date is revoked or sent up
// one level (never to a reviewer who already had it, nor to its subject). A campaign with nothing pending closes.
func (s *Service) Sweep(ctx context.Context, org string) (SweepReport, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	var rep SweepReport
	cs, err := s.Store.ListCampaigns(ctx, org)
	if err != nil {
		return rep, err
	}
	now := s.now()
	var m *offices.Model
	for _, c := range cs {
		if c.Status != CampaignOpen {
			continue
		}
		items, err := s.Store.ListItems(ctx, org, c.ID)
		if err != nil {
			return rep, err
		}
		var changed []Item
		for _, it := range items {
			if it.Status != StatusPending || it.DueAt.After(now) {
				continue
			}
			if c.OnExpire == OnExpireRevoke {
				if err := s.execute(ctx, org, "system", it); err != nil {
					s.audit(ctx, org, "system", "access_review.auto_failed", itemDetails(it, nil))
					continue // stays pending and is tried again at the next sweep
				}
				it.Status, it.DecidedBy, it.DecidedAt, it.Auto = StatusRevoked, "system", &now, true
				it.Comment = "no certificada a tiempo"
				if ok, err := s.Store.DecideItem(ctx, org, it); err != nil || !ok {
					continue
				}
				rep.Revoked++
				s.audit(ctx, org, "system", "access_review.auto_revoked", itemDetails(it, nil))
				continue
			}
			if m == nil {
				if m, err = s.Offices.Fresh(ctx, org); err != nil {
					return rep, err
				}
			}
			next := s.nextReviewer(m, it)
			if next == "" || it.Escalations+1 >= maxLevels {
				it.Status, it.DecidedBy, it.DecidedAt, it.Auto = StatusExpired, "system", &now, true
				it.Comment = "sin certificar: nadie más a quien escalar"
				if ok, err := s.Store.DecideItem(ctx, org, it); err != nil || !ok {
					continue
				}
				rep.Expired++
				s.audit(ctx, org, "system", "access_review.expired", itemDetails(it, nil))
				continue
			}
			from := it.ReviewerID
			it.ReviewerID, it.Escalations, it.Level = next, it.Escalations+1, it.Level+1
			it.DueAt = now.AddDate(0, 0, c.EscalationDays)
			changed = append(changed, it)
			rep.Escalated++
			s.audit(ctx, org, "system", "access_review.escalated", itemDetails(it, map[string]any{"from": from, "to": next}))
		}
		if len(changed) > 0 {
			if err := s.Store.PutItems(ctx, org, changed); err != nil {
				return rep, err
			}
		}
		if s.closeIfDone(ctx, org, c) {
			rep.Closed++
		}
	}
	return rep, nil
}

// nextReviewer is the first candidate for the line's office who has not reviewed it yet and is not its subject.
func (s *Service) nextReviewer(m *offices.Model, it Item) string {
	cands := candidates(m, it.OfficeID, subjectIfPerson(it.Kind, it.SubjectID))
	from := slices.Index(cands, it.ReviewerID) + 1 // up the list; a reviewer who is gone: from the start, never to the one who just failed
	for _, c := range cands[from:] {
		if c != it.ReviewerID && (from > 0 || c != it.FirstReviewer) {
			return c
		}
	}
	return ""
}

// Close ends a campaign by hand: whatever is still pending is left as expired (not certified).
func (s *Service) Close(ctx context.Context, org, actor, id string) (Campaign, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	c, err := s.Store.GetCampaign(ctx, org, id)
	if err != nil {
		return Campaign{}, err
	}
	if c.Status != CampaignOpen {
		return c, nil
	}
	items, err := s.Store.ListItems(ctx, org, id)
	if err != nil {
		return Campaign{}, err
	}
	now := s.now()
	for _, it := range items {
		if it.Status != StatusPending {
			continue
		}
		it.Status, it.DecidedBy, it.DecidedAt, it.Auto, it.Comment = StatusExpired, actor, &now, true, "campaña cerrada sin certificar"
		_, _ = s.Store.DecideItem(ctx, org, it)
	}
	return s.closeLocked(ctx, org, actor, c, true)
}

func (s *Service) closeIfDone(ctx context.Context, org string, c Campaign) bool {
	items, err := s.Store.ListItems(ctx, org, c.ID)
	if err != nil {
		return false
	}
	for _, it := range items {
		if it.Status == StatusPending {
			return false
		}
	}
	cur, err := s.Store.GetCampaign(ctx, org, c.ID)
	if err != nil || cur.Status != CampaignOpen {
		return false
	}
	_, err = s.closeLocked(ctx, org, "system", cur, true)
	return err == nil
}

// closeLocked closes a campaign (the caller holds s.mu) and, when it repeats, opens the next round.
func (s *Service) closeLocked(ctx context.Context, org, actor string, c Campaign, repeat bool) (Campaign, error) {
	now := s.now()
	c.Status, c.ClosedAt, c.ClosedBy = CampaignClosed, &now, actor
	if err := s.Store.PutCampaign(ctx, org, c); err != nil {
		return c, err
	}
	s.audit(ctx, org, actor, "access_review.closed", map[string]any{"campaign": c.ID, "name": c.Name})
	if repeat && c.RepeatDays > 0 && c.NextID == "" {
		// the next round opens by itself with the same shape and a deadline as far from now as this one was from its start
		span := c.Deadline.Sub(c.CreatedAt)
		if span < 24*time.Hour {
			span = 24 * time.Hour
		}
		in := StartInput{Name: c.Name, ScopeOffice: c.ScopeOffice, Kinds: c.Kinds, Deadline: now.Add(span), OnExpire: c.OnExpire,
			EscalationDays: c.EscalationDays, RepeatDays: c.RepeatDays}
		prev := c
		s.mu.Unlock() // start takes the lock itself
		next, err := s.start(ctx, org, "system", in, &prev)
		s.mu.Lock()
		if err == nil {
			c.NextID = next.ID
		}
	}
	return c, nil
}

// ---- reading ----

// Progress counts the lines of a campaign.
type Progress struct {
	Total     int `json:"total"`
	Pending   int `json:"pending"`
	Certified int `json:"certified"`
	Revoked   int `json:"revoked"`
	Expired   int `json:"expired"`
	Escalated int `json:"escalated"` // lines that went up at least once
	Overdue   int `json:"overdue"`
}

// Done is the share of lines with an answer (0..1).
func (p Progress) Done() float64 {
	if p.Total == 0 {
		return 1
	}
	return float64(p.Total-p.Pending) / float64(p.Total)
}

// ReviewerProgress is the progress of one reviewer.
type ReviewerProgress struct {
	ReviewerID string `json:"reviewer_id"`
	Name       string `json:"name"`
	Progress
}

// Detail is a campaign with its progress.
type Detail struct {
	Campaign
	Progress
	Reviewers []ReviewerProgress `json:"reviewers"`
}

func tally(items []Item, now time.Time) Progress {
	var p Progress
	for _, it := range items {
		p.Total++
		switch it.Status {
		case StatusPending:
			p.Pending++
			if it.DueAt.Before(now) {
				p.Overdue++
			}
		case StatusCertified:
			p.Certified++
		case StatusRevoked:
			p.Revoked++
		case StatusExpired:
			p.Expired++
		}
		if it.Escalations > 0 {
			p.Escalated++
		}
	}
	return p
}

// Campaigns lists the campaigns with their progress (the caller decides who may see which: see ForReviewer).
func (s *Service) Campaigns(ctx context.Context, org string) ([]Detail, error) {
	cs, err := s.Store.ListCampaigns(ctx, org)
	if err != nil {
		return nil, err
	}
	out := make([]Detail, 0, len(cs))
	for _, c := range cs {
		d, err := s.Detail(ctx, org, c.ID)
		if err != nil {
			return nil, err
		}
		out = append(out, d)
	}
	return out, nil
}

// Detail returns one campaign with its progress, overall and per reviewer (the reviewer that has it now).
func (s *Service) Detail(ctx context.Context, org, id string) (Detail, error) {
	c, err := s.Store.GetCampaign(ctx, org, id)
	if err != nil {
		return Detail{}, err
	}
	items, err := s.Store.ListItems(ctx, org, id)
	if err != nil {
		return Detail{}, err
	}
	now := s.now()
	d := Detail{Campaign: c, Progress: tally(items, now), Reviewers: []ReviewerProgress{}}
	by := map[string][]Item{}
	var order []string
	for _, it := range items {
		who := it.ReviewerID
		if it.Status != StatusPending && it.DecidedBy != "" && !it.Auto {
			who = it.DecidedBy
		}
		if _, ok := by[who]; !ok {
			order = append(order, who)
		}
		by[who] = append(by[who], it)
	}
	m, _ := s.Offices.Fresh(ctx, org)
	for _, who := range order {
		rp := ReviewerProgress{ReviewerID: who, Progress: tally(by[who], now)}
		if m != nil {
			if p, ok := m.Person(who); ok {
				rp.Name = p.Name
			}
		}
		d.Reviewers = append(d.Reviewers, rp)
	}
	slices.SortFunc(d.Reviewers, func(a, b ReviewerProgress) int { return b.Pending - a.Pending })
	return d, nil
}

// Items lists the lines of a campaign; reviewer != "" keeps only the ones assigned to (or decided by) that person.
func (s *Service) Items(ctx context.Context, org, campaign, reviewer string) ([]Item, error) {
	if _, err := s.Store.GetCampaign(ctx, org, campaign); err != nil {
		return nil, err
	}
	all, err := s.Store.ListItems(ctx, org, campaign)
	if err != nil {
		return nil, err
	}
	if reviewer == "" {
		return all, nil
	}
	out := []Item{}
	for _, it := range all {
		if it.ReviewerID == reviewer || it.DecidedBy == reviewer || it.FirstReviewer == reviewer {
			out = append(out, it)
		}
	}
	return out, nil
}

// Mine are the lines waiting for the person, soonest deadline first, with their campaigns.
type Mine struct {
	Campaign Campaign `json:"campaign"`
	Items    []Item   `json:"items"`
}

// MineOf lists what a reviewer must decide, grouped by campaign.
func (s *Service) MineOf(ctx context.Context, org, user string) ([]Mine, error) {
	items, err := s.Store.ReviewerItems(ctx, org, user)
	if err != nil {
		return nil, err
	}
	byC := map[string][]Item{}
	var order []string
	for _, it := range items {
		if it.Status != StatusPending || it.ReviewerID != user {
			continue
		}
		if _, ok := byC[it.CampaignID]; !ok {
			order = append(order, it.CampaignID)
		}
		byC[it.CampaignID] = append(byC[it.CampaignID], it)
	}
	out := []Mine{}
	for _, id := range order {
		c, err := s.Store.GetCampaign(ctx, org, id)
		if err != nil || c.Status != CampaignOpen {
			continue
		}
		out = append(out, Mine{Campaign: c, Items: byC[id]})
	}
	slices.SortFunc(out, func(a, b Mine) int { return a.Campaign.Deadline.Compare(b.Campaign.Deadline) })
	return out, nil
}

// Campaign returns one campaign.
func (s *Service) Campaign(ctx context.Context, org, id string) (Campaign, error) {
	return s.Store.GetCampaign(ctx, org, id)
}

// Item returns one line.
func (s *Service) Item(ctx context.Context, org, id string) (Item, error) {
	return s.Store.GetItem(ctx, org, id)
}

// Evidence is the exported record of a campaign: every line, who answered and when.
type Evidence struct {
	Campaign Campaign          `json:"campaign"`
	Progress Progress          `json:"progress"`
	Items    []Item            `json:"items"`
	Names    map[string]string `json:"names"` // user id -> name, for the reviewers and subjects
}

// Export builds the evidence of a campaign (compliance). It writes an audit entry: who took the evidence out.
func (s *Service) Export(ctx context.Context, org, actor, id string) (Evidence, error) {
	d, err := s.Detail(ctx, org, id)
	if err != nil {
		return Evidence{}, err
	}
	items, err := s.Store.ListItems(ctx, org, id)
	if err != nil {
		return Evidence{}, err
	}
	names := map[string]string{}
	if m, err := s.Offices.Fresh(ctx, org); err == nil {
		for _, it := range items {
			for _, u := range []string{it.SubjectID, it.ReviewerID, it.FirstReviewer, it.DecidedBy} {
				if p, ok := m.Person(u); ok {
					names[u] = p.Name
				}
			}
		}
	}
	s.audit(ctx, org, actor, "access_review.exported", map[string]any{"campaign": id, "lines": len(items)})
	return Evidence{Campaign: d.Campaign, Progress: d.Progress, Items: items, Names: names}, nil
}
