package trust

import (
	"context"
	"crypto/rand"
	"encoding/hex"
	"fmt"
	"log/slog"
	"sort"
	"strings"
	"time"
	"unicode/utf8"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/domain"
)

// Shadow mode (the evidence of results before raising autonomy).
//
// For N tasks the agent works in rehearsal (the existing "Probar sin enviar": nothing external is executed) and
// PROPOSES what it would do on its own. A person who has not seen that proposal first says what they would do; their
// answer is locked; only then is the agent's proposal revealed and the person says whether they coincide. The share of
// coincidences is the evidence. It reuses the rehearsal switch, the rehearsed actions and the tasks that already
// exist: there is no new engine, only the comparison and its record.
//
// Rubber stamps do not count: an answer given sooner than Settings.HastySeconds after the task was opened is kept but
// flagged, and left out of the agreement.

// Statuses of a shadow case.
const (
	ShadowOpen     = "open"     // waiting for the person's own answer (the proposal stays hidden)
	ShadowAnswered = "answered" // answered and locked; the proposal is revealed, waiting for the comparison
	ShadowCompared = "compared" // the person said whether they coincide
)

// ShadowMode is the shadow-mode switch of one agent.
type ShadowMode struct {
	AgentID   string     `json:"agent_id"`
	Enabled   bool       `json:"enabled"`
	Target    int        `json:"target"`
	StartedBy string     `json:"started_by"`
	StartedAt time.Time  `json:"started_at"`
	StoppedAt *time.Time `json:"stopped_at,omitempty"`
}

// ShadowAction is one thing the agent would have done (and did not).
type ShadowAction struct {
	Tool       string            `json:"tool"`
	Action     string            `json:"action"`
	Recipients []string          `json:"recipients,omitempty"`
	Preview    map[string]string `json:"preview,omitempty"`
	Risk       string            `json:"risk,omitempty"`
}

// ShadowCase is one task of the comparison.
type ShadowCase struct {
	ID        string `json:"id"`
	AgentID   string `json:"agent_id"`
	SourceKey string `json:"source_key"` // the rehearsed task it comes from: a task enters once
	TaskID    string `json:"task_id,omitempty"`
	RequestID string `json:"request_id,omitempty"`
	// Prompt is what was asked: the only thing the person sees before answering.
	Prompt string `json:"prompt"`
	// Proposal is what the agent would have done. Hidden (omitted from every view) while the case is open.
	Proposal   []ShadowAction `json:"proposal,omitempty"`
	Summary    string         `json:"summary,omitempty"` // what the agent answered in words, hidden like the proposal
	Status     string         `json:"status"`
	OpenedAt   *time.Time     `json:"opened_at,omitempty"`
	Answer     string         `json:"answer,omitempty"`
	AnsweredBy string         `json:"answered_by,omitempty"`
	AnsweredAt *time.Time     `json:"answered_at,omitempty"`
	Hasty      bool           `json:"hasty"`
	Agreed     *bool          `json:"agreed,omitempty"`
	ComparedAt *time.Time     `json:"compared_at,omitempty"`
	CreatedAt  time.Time      `json:"created_at"`
}

// blind removes what a person must not see before answering.
func (c ShadowCase) blind() ShadowCase {
	if c.Status == ShadowOpen {
		c.Proposal, c.Summary = nil, ""
	}
	return c
}

// ShadowSeed is a task the agent worked on in rehearsal, as the source gives it.
type ShadowSeed struct {
	Key       string
	TaskID    string
	RequestID string
	Prompt    string
	Summary   string
	Actions   []ShadowAction
	At        time.Time
}

// ShadowStore persists the switch and the cases.
type ShadowStore interface {
	GetShadowMode(ctx context.Context, org, agentID string) (ShadowMode, bool, error)
	PutShadowMode(ctx context.Context, org string, m ShadowMode) error
	// AddShadowCase inserts a case; false when one with the same agent and source key already exists.
	AddShadowCase(ctx context.Context, org string, c ShadowCase) (bool, error)
	GetShadowCase(ctx context.Context, org, id string) (ShadowCase, error)
	// UpdateShadowCase replaces a case only while it is in status from (domain.ErrConflict otherwise).
	UpdateShadowCase(ctx context.Context, org string, c ShadowCase, from string) error
	// ListShadowCases returns an agent's cases, newest first.
	ListShadowCases(ctx context.Context, org, agentID string, limit int) ([]ShadowCase, error)
}

// ShadowConfig wires the shadow service.
type ShadowConfig struct {
	Store    ShadowStore
	Settings func(ctx context.Context, org string) (Settings, error)
	// Source lists the tasks the agent rehearsed (newest last is not required).
	Source func(ctx context.Context, org, agentID string) ([]ShadowSeed, error)
	// Switch turns the agent's rehearsal on or off (shadow mode needs the agent to act without side effects).
	Switch func(ctx context.Context, org, agentID string, on bool, actor string) error
	Agent  func(ctx context.Context, org, agentID string) (domain.Agent, error)
	Rec    *application.Recorder
	OrgID  string
	Now    func() time.Time
	Log    *slog.Logger
}

// ShadowService runs shadow mode.
type ShadowService struct{ cfg ShadowConfig }

// NewShadow builds the service.
func NewShadow(cfg ShadowConfig) *ShadowService {
	if cfg.Log == nil {
		cfg.Log = slog.Default()
	}
	return &ShadowService{cfg: cfg}
}

func (s *ShadowService) org(ctx context.Context) string { return application.OrgFrom(ctx, s.cfg.OrgID) }

func (s *ShadowService) now() time.Time {
	if s.cfg.Now != nil {
		return s.cfg.Now().UTC()
	}
	return time.Now().UTC()
}

func (s *ShadowService) settings(ctx context.Context, org string) Settings {
	if s.cfg.Settings == nil {
		return DefaultSettings()
	}
	set, err := s.cfg.Settings(ctx, org)
	if err != nil {
		return DefaultSettings()
	}
	return set.Normalized()
}

func (s *ShadowService) audit(ctx context.Context, org, actor, action, agentID string, d map[string]any) {
	if s.cfg.Rec != nil {
		s.cfg.Rec.Audit(application.WithOrg(ctx, org), domain.AuditLog{Actor: actor, Action: action, Entity: "agent", EntityID: agentID, Details: d})
	}
}

func shadowID() string {
	b := make([]byte, 8)
	_, _ = rand.Read(b)
	return "tsc_" + hex.EncodeToString(b)
}

// person is the human behind ctx ("" for an agent or the system: they can never take part).
func person(ctx context.Context, agentID string) string {
	actor := application.ActorFrom(ctx, "")
	if isAgentPrincipal(actor, agentID) {
		return ""
	}
	return actor
}

// ShadowStatus is everything the agent's sheet needs.
type ShadowStatus struct {
	Mode     *ShadowMode    `json:"mode"`
	Evidence ShadowEvidence `json:"evidence"`
	Cases    []ShadowCase   `json:"cases"` // newest first; the proposal of an open one is hidden
	Settings Settings       `json:"settings"`
}

// Status returns the state of shadow mode for an agent.
func (s *ShadowService) Status(ctx context.Context, agentID string) (ShadowStatus, error) {
	org := s.org(ctx)
	if _, err := s.cfg.Agent(ctx, org, agentID); err != nil {
		return ShadowStatus{}, err
	}
	st := ShadowStatus{Cases: []ShadowCase{}, Settings: s.settings(ctx, org)}
	m, ok, err := s.cfg.Store.GetShadowMode(ctx, org, agentID)
	if err != nil {
		return st, err
	}
	if ok {
		st.Mode = &m
	}
	cs, err := s.cfg.Store.ListShadowCases(ctx, org, agentID, 200)
	if err != nil {
		return st, err
	}
	for _, c := range cs {
		st.Cases = append(st.Cases, c.blind())
	}
	if ok {
		st.Evidence = tally(cs, m.Target, time.Time{})
	}
	return st, nil
}

func tally(cs []ShadowCase, target int, since time.Time) ShadowEvidence {
	e := ShadowEvidence{Target: target}
	for _, c := range cs {
		switch {
		case c.Status != ShadowCompared:
			e.Open++
		case c.Hasty:
			e.Hasty++
		case c.ComparedAt != nil && c.ComparedAt.After(since):
			e.Done++
			if c.Agreed != nil && *c.Agreed {
				e.Agreed++
			}
		}
	}
	return e
}

// Evidence is what the ladder reads: the compared, deliberate cases since the agent reached its level.
func (s *ShadowService) Evidence(ctx context.Context, org, agentID string, since time.Time, _ Settings) (*ShadowEvidence, error) {
	m, ok, err := s.cfg.Store.GetShadowMode(ctx, org, agentID)
	if err != nil || !ok {
		return nil, err
	}
	cs, err := s.cfg.Store.ListShadowCases(ctx, org, agentID, 1000)
	if err != nil {
		return nil, err
	}
	e := tally(cs, m.Target, since)
	return &e, nil
}

// Start turns shadow mode on for an agent: its rehearsal switch goes on (nothing it proposes is executed) until Stop
// or until the target is reached.
func (s *ShadowService) Start(ctx context.Context, agentID string, target int) (ShadowStatus, error) {
	org := s.org(ctx)
	actor := person(ctx, agentID)
	if actor == "" {
		return ShadowStatus{}, ErrHumansOnly
	}
	if _, err := s.cfg.Agent(ctx, org, agentID); err != nil {
		return ShadowStatus{}, err
	}
	set := s.settings(ctx, org)
	if target < set.ShadowTasks {
		target = set.ShadowTasks // an organization may ask for more evidence, never less
	}
	if target > MaxShadowTasks {
		return ShadowStatus{}, fmt.Errorf("%w: at most %d tasks", domain.ErrInvalid, MaxShadowTasks)
	}
	if s.cfg.Switch != nil {
		if err := s.cfg.Switch(ctx, org, agentID, true, actor); err != nil {
			return ShadowStatus{}, err
		}
	}
	m := ShadowMode{AgentID: agentID, Enabled: true, Target: target, StartedBy: actor, StartedAt: s.now()}
	if err := s.cfg.Store.PutShadowMode(ctx, org, m); err != nil {
		return ShadowStatus{}, err
	}
	s.audit(ctx, org, actor, "trust.shadow_started", agentID, map[string]any{"target": target})
	return s.Status(ctx, agentID)
}

// Stop turns shadow mode off and gives the agent its normal behaviour back.
func (s *ShadowService) Stop(ctx context.Context, agentID string) (ShadowStatus, error) {
	org := s.org(ctx)
	actor := person(ctx, agentID)
	if actor == "" {
		return ShadowStatus{}, ErrHumansOnly
	}
	m, ok, err := s.cfg.Store.GetShadowMode(ctx, org, agentID)
	if err != nil {
		return ShadowStatus{}, err
	}
	if ok && m.Enabled {
		t := s.now()
		m.Enabled, m.StoppedAt = false, &t
		if err := s.cfg.Store.PutShadowMode(ctx, org, m); err != nil {
			return ShadowStatus{}, err
		}
		if s.cfg.Switch != nil {
			if err := s.cfg.Switch(ctx, org, agentID, false, actor); err != nil {
				return ShadowStatus{}, err
			}
		}
		s.audit(ctx, org, actor, "trust.shadow_stopped", agentID, nil)
	}
	return s.Status(ctx, agentID)
}

// Pull turns the tasks the agent rehearsed since shadow mode started into cases (each task once), up to the target.
// It also ends shadow mode when the target is reached.
func (s *ShadowService) Pull(ctx context.Context, agentID string) (int, error) {
	org := s.org(ctx)
	if person(ctx, agentID) == "" {
		return 0, ErrHumansOnly
	}
	m, ok, err := s.cfg.Store.GetShadowMode(ctx, org, agentID)
	if err != nil {
		return 0, err
	}
	if !ok || !m.Enabled || s.cfg.Source == nil {
		return 0, nil
	}
	cs, err := s.cfg.Store.ListShadowCases(ctx, org, agentID, 1000)
	if err != nil {
		return 0, err
	}
	room := m.Target - len(cs)
	if room <= 0 {
		return 0, nil
	}
	seeds, err := s.cfg.Source(ctx, org, agentID)
	if err != nil {
		return 0, err
	}
	sort.SliceStable(seeds, func(i, j int) bool { return seeds[i].At.Before(seeds[j].At) })
	n := 0
	for _, sd := range seeds {
		if n >= room {
			break
		}
		if sd.At.Before(m.StartedAt) || strings.TrimSpace(sd.Prompt) == "" || (len(sd.Actions) == 0 && strings.TrimSpace(sd.Summary) == "") {
			continue
		}
		c := ShadowCase{ID: shadowID(), AgentID: agentID, SourceKey: sd.Key, TaskID: sd.TaskID, RequestID: sd.RequestID, Prompt: clip(sd.Prompt, 2000),
			Proposal: sd.Actions, Summary: clip(sd.Summary, 2000), Status: ShadowOpen, CreatedAt: s.now()}
		added, err := s.cfg.Store.AddShadowCase(ctx, org, c)
		if err != nil {
			return n, err
		}
		if added {
			n++
		}
	}
	return n, nil
}

// Next returns the next case waiting for the person's own answer, WITHOUT the agent's proposal, and starts the clock
// of its reading time. nil when there is none.
func (s *ShadowService) Next(ctx context.Context, agentID string) (*ShadowCase, error) {
	org := s.org(ctx)
	if person(ctx, agentID) == "" {
		return nil, ErrHumansOnly
	}
	cs, err := s.cfg.Store.ListShadowCases(ctx, org, agentID, 1000)
	if err != nil {
		return nil, err
	}
	for i := len(cs) - 1; i >= 0; i-- { // oldest first
		c := cs[i]
		if c.Status != ShadowOpen {
			continue
		}
		if c.OpenedAt == nil {
			t := s.now()
			c.OpenedAt = &t
			if err := s.cfg.Store.UpdateShadowCase(ctx, org, c, ShadowOpen); err != nil {
				return nil, err
			}
		}
		b := c.blind()
		return &b, nil
	}
	return nil, nil
}

// MaxShadowAnswer bounds what a person writes.
const MaxShadowAnswer = 1000

// Answer records the person's own decision (locked from now on) and reveals the agent's proposal.
func (s *ShadowService) Answer(ctx context.Context, caseID, answer string) (ShadowCase, error) {
	org := s.org(ctx)
	c, err := s.cfg.Store.GetShadowCase(ctx, org, caseID)
	if err != nil {
		return ShadowCase{}, err
	}
	actor := person(ctx, c.AgentID)
	if actor == "" {
		return ShadowCase{}, ErrHumansOnly
	}
	answer = strings.TrimSpace(answer)
	switch {
	case c.Status != ShadowOpen:
		return ShadowCase{}, fmt.Errorf("%w: this task was already answered", domain.ErrConflict)
	case c.OpenedAt == nil:
		return ShadowCase{}, fmt.Errorf("%w: open the task before answering it", domain.ErrConflict)
	case utf8.RuneCountInString(answer) < 3 || utf8.RuneCountInString(answer) > MaxShadowAnswer:
		return ShadowCase{}, fmt.Errorf("%w: write what you would do (between 3 and %d characters)", domain.ErrInvalid, MaxShadowAnswer)
	}
	now := s.now()
	set := s.settings(ctx, org)
	c.Status, c.Answer, c.AnsweredBy, c.AnsweredAt = ShadowAnswered, answer, actor, &now
	c.Hasty = now.Sub(*c.OpenedAt) < time.Duration(set.HastySeconds)*time.Second
	if err := s.cfg.Store.UpdateShadowCase(ctx, org, c, ShadowOpen); err != nil {
		return ShadowCase{}, err
	}
	s.audit(ctx, org, actor, "trust.shadow_answered", c.AgentID, map[string]any{"case_id": c.ID, "hasty": c.Hasty})
	return c, nil
}

// Compare records whether the person's answer and the agent's proposal coincide. Only who answered may say it.
func (s *ShadowService) Compare(ctx context.Context, caseID string, agreed bool) (ShadowCase, error) {
	org := s.org(ctx)
	c, err := s.cfg.Store.GetShadowCase(ctx, org, caseID)
	if err != nil {
		return ShadowCase{}, err
	}
	actor := person(ctx, c.AgentID)
	switch {
	case actor == "":
		return ShadowCase{}, ErrHumansOnly
	case c.Status != ShadowAnswered:
		return ShadowCase{}, fmt.Errorf("%w: answer the task first", domain.ErrConflict)
	case !sameActor(actor, c.AnsweredBy):
		return ShadowCase{}, fmt.Errorf("%w: only who answered the task can compare it", domain.ErrForbidden)
	}
	now := s.now()
	c.Status, c.Agreed, c.ComparedAt = ShadowCompared, &agreed, &now
	if err := s.cfg.Store.UpdateShadowCase(ctx, org, c, ShadowAnswered); err != nil {
		return ShadowCase{}, err
	}
	s.audit(ctx, org, actor, "trust.shadow_compared", c.AgentID, map[string]any{"case_id": c.ID, "agreed": agreed, "hasty": c.Hasty})
	return c, nil
}

// Case returns one case; an open one has no proposal. It is the route's job to check the agent belongs to the person.
func (s *ShadowService) Case(ctx context.Context, caseID string) (ShadowCase, error) {
	c, err := s.cfg.Store.GetShadowCase(ctx, s.org(ctx), caseID)
	return c.blind(), err
}

// CaseAgent is the agent a case belongs to (for the routes that guard by agent).
func (s *ShadowService) CaseAgent(ctx context.Context, caseID string) (string, error) {
	c, err := s.cfg.Store.GetShadowCase(ctx, s.org(ctx), caseID)
	return c.AgentID, err
}
