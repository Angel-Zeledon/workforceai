// Package agentcatalog is "Catálogo de agentes de la empresa": a leader (or the direction) proposes publishing one
// agent of their department so other departments can use it, the direction reviews and approves it, and it only gets
// in when the agent's latest "Prueba de empleado" passed.
//
//   - Quality gate: the newest test of the agent must be finished, with every case graded, none failed and at least
//     employeetest.MinCases cases. It is checked when proposing and again when approving.
//   - Review: nobody approves their own proposal (domain.ErrForbidden, code self_approval).
//   - Staying published: a published entry remembers a fingerprint of the agent's configuration and the test that let
//     it in. When the configuration changes, or the newest test fails or goes missing, the entry shows as "in_review"
//     (computed on every read, so nothing can forget to update it) and cannot be used until a leader sends it again
//     and the direction approves it again.
//   - Using an entry hires a NEW agent of the same role in the asking department (the API does it through the normal
//     hiring path). Nothing of the source agent travels: no memory, no files, no conversations.
package agentcatalog

import (
	"context"
	"crypto/rand"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"slices"
	"strings"
	"sync"
	"time"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/employeetest"
)

// Statuses stored; StatusInReview is only ever computed.
const (
	StatusPending   = "pending"   // proposed, waiting for the direction
	StatusPublished = "published" // approved; in the catalog
	StatusRejected  = "rejected"  // the direction said no
	StatusWithdrawn = "withdrawn" // taken out of the catalog
	StatusInReview  = "in_review" // published, but the agent changed or its test no longer passes
)

// Codes of the refusals and of the review reasons (the frontend phrases them).
const (
	CodeTestMissing    = "test_missing"
	CodeTestIncomplete = "test_incomplete"
	CodeTestFailed     = "test_failed"
	CodeTestTooFew     = "test_too_few"
	CodeSelfApproval   = "self_approval"
	CodeAlreadyListed  = "already_listed"
	CodeNotPending     = "not_pending"
	CodeNotUsable      = "not_usable"
	CodeAgentGone      = "agent_gone"
	CodeConfigChanged  = "config_changed"
)

const (
	MaxSummary = 600
	MaxNote    = 500
	maxUses    = 200
)

// Error carries a stable code next to the domain kind.
type Error struct {
	Kind error
	Code string
	Msg  string
}

func (e *Error) Error() string { return e.Code + ": " + e.Msg }
func (e *Error) Unwrap() error { return e.Kind }

// CodeOf is the code of an error of this package, "" otherwise.
func CodeOf(err error) string {
	var e *Error
	if errors.As(err, &e) {
		return e.Code
	}
	return ""
}

func conflict(code, msg string) *Error  { return &Error{domain.ErrConflict, code, msg} }
func forbidden(code, msg string) *Error { return &Error{domain.ErrForbidden, code, msg} }

// Usage is one department that took the agent from the catalog.
type Usage struct {
	OfficeID string    `json:"office_id"`
	AgentID  string    `json:"agent_id"`
	By       string    `json:"by"`
	At       time.Time `json:"at"`
}

// Entry is one agent proposed to (or published in) the catalog.
type Entry struct {
	ID            string `json:"id"`
	SourceAgentID string `json:"source_agent_id"`
	SourceRole    string `json:"source_role"`
	Name          string `json:"name"`
	Title         string `json:"title"`
	// Summary is what the agent does, in the proposer's words (the agent's own description when left empty).
	Summary  string `json:"summary"`
	OfficeID string `json:"office_id"` // the department it comes from
	Status   string `json:"status"`
	// Fingerprint is the configuration that was reviewed; a different one puts the entry in review.
	Fingerprint string `json:"-"`
	// The test that let it in (or the one it was proposed with).
	TestRunID  string    `json:"test_run_id"`
	TestScore  int       `json:"test_score"`
	TestPassed int       `json:"test_passed"`
	TestTotal  int       `json:"test_total"`
	TestAt     time.Time `json:"test_at"`

	ProposedBy string    `json:"proposed_by"`
	ProposedAt time.Time `json:"proposed_at"`
	DecidedBy  string    `json:"decided_by"`
	DecidedAt  time.Time `json:"decided_at"`
	Note       string    `json:"note"`
	Uses       []Usage   `json:"uses"`
	UpdatedAt  time.Time `json:"updated_at"`
}

// View is an entry with what changes by itself: whether it is in review and why.
type View struct {
	Entry
	// Reasons explains an "in_review" entry: config_changed, test_failed, test_missing, test_incomplete, test_too_few, agent_gone.
	Reasons []string `json:"review_reasons"`
}

// Store persists entries. Every call is scoped by organization (RLS in Postgres).
type Store interface {
	List(ctx context.Context, org string) ([]Entry, error)
	Get(ctx context.Context, org, id string) (Entry, error)
	Put(ctx context.Context, org string, e Entry) error
}

// Config wires the service to the rest of the platform.
type Config struct {
	Store Store
	OrgID string
	// Agent reads the source agent.
	Agent func(ctx context.Context, org, id string) (domain.Agent, error)
	// Runs lists the tests of an agent, newest first.
	Runs func(ctx context.Context, agentID string, limit int) ([]employeetest.Run, error)
	// Audit writes one audit entry (entity "agent_catalog").
	Audit func(ctx context.Context, org, actor, action, id string, d map[string]any)
	Now   func() time.Time
}

// Service is the catalog.
type Service struct {
	cfg Config
	mu  sync.Mutex // writes of one process are serialized: two proposals of the same agent must not both pass
}

func New(cfg Config) *Service { return &Service{cfg: cfg} }

func (s *Service) now() time.Time {
	if s.cfg.Now != nil {
		return s.cfg.Now().UTC()
	}
	return time.Now().UTC()
}

func (s *Service) org(ctx context.Context) string { return application.OrgFrom(ctx, s.cfg.OrgID) }

func (s *Service) audit(ctx context.Context, org, actor, action string, e Entry, extra map[string]any) {
	if s.cfg.Audit == nil {
		return
	}
	d := map[string]any{"agent_id": e.SourceAgentID, "office_id": e.OfficeID, "status": e.Status, "test_score": e.TestScore}
	for k, v := range extra {
		d[k] = v
	}
	s.cfg.Audit(ctx, org, actor, action, e.ID, d)
}

// Fingerprint is the part of an agent that defines what it does: changing any of it changes what was tested.
func Fingerprint(a domain.Agent) string {
	tools, perms := slices.Clone(a.Tools), slices.Clone(a.Permissions)
	slices.Sort(tools)
	slices.Sort(perms)
	b, _ := json.Marshal([]any{a.Role, a.Title, a.Description, a.Persona, a.Responsibilities, tools, perms, a.Autonomy})
	h := sha256.Sum256(b)
	return hex.EncodeToString(h[:])
}

// Gate says whether the newest test of the agent lets it into the catalog; the run is the one judged.
func Gate(runs []employeetest.Run) (employeetest.Run, string) {
	if len(runs) == 0 {
		return employeetest.Run{}, CodeTestMissing
	}
	r := runs[0]
	switch {
	case r.Status != employeetest.RunDone || r.Unfinished > 0:
		return r, CodeTestIncomplete
	case r.Failed > 0:
		return r, CodeTestFailed
	case r.Passed < employeetest.MinCases:
		return r, CodeTestTooFew
	}
	return r, ""
}

var gateText = map[string]string{
	CodeTestMissing:    "the agent has no employee test yet: run it first",
	CodeTestIncomplete: "the agent's latest test did not finish: run it again",
	CodeTestFailed:     "the agent's latest test has failed cases: fix them and run it again",
	CodeTestTooFew:     fmt.Sprintf("the test needs at least %d passed cases", employeetest.MinCases),
}

func (s *Service) gate(ctx context.Context, agentID string) (employeetest.Run, error) {
	if s.cfg.Runs == nil {
		return employeetest.Run{}, conflict(CodeTestMissing, gateText[CodeTestMissing])
	}
	runs, err := s.cfg.Runs(ctx, agentID, 5)
	if err != nil {
		return employeetest.Run{}, err
	}
	r, code := Gate(runs)
	if code != "" {
		return r, conflict(code, gateText[code])
	}
	return r, nil
}

func clip(v string, n int) string {
	v = strings.TrimSpace(v)
	if r := []rune(v); len(r) > n {
		return string(r[:n])
	}
	return v
}

func newID() string {
	b := make([]byte, 8)
	_, _ = rand.Read(b)
	return "cat_" + hex.EncodeToString(b)
}

func stamp(e *Entry, run employeetest.Run) {
	e.TestRunID, e.TestScore, e.TestPassed, e.TestTotal, e.TestAt = run.ID, run.Score, run.Passed, run.Passed+run.Failed, run.FinishedAt
}

// Propose lists an agent for review. officeID is the department the agent belongs to. The caller has already checked
// that the person may change this agent.
func (s *Service) Propose(ctx context.Context, actor, agentID, officeID, summary string) (Entry, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	org := s.org(ctx)
	a, err := s.cfg.Agent(ctx, org, agentID)
	if err != nil {
		return Entry{}, err
	}
	all, err := s.cfg.Store.List(ctx, org)
	if err != nil {
		return Entry{}, err
	}
	for _, e := range all {
		if e.SourceAgentID == agentID && (e.Status == StatusPending || e.Status == StatusPublished) {
			return Entry{}, conflict(CodeAlreadyListed, "this agent is already proposed or published")
		}
	}
	run, err := s.gate(ctx, agentID)
	if err != nil {
		return Entry{}, err
	}
	sum := clip(summary, MaxSummary)
	if sum == "" {
		sum = clip(a.Description, MaxSummary)
	}
	now := s.now()
	e := Entry{ID: newID(), SourceAgentID: agentID, SourceRole: a.Role, Name: a.Name, Title: a.Title, Summary: sum, OfficeID: officeID,
		Status: StatusPending, Fingerprint: Fingerprint(a), ProposedBy: actor, ProposedAt: now, UpdatedAt: now, Uses: []Usage{}}
	stamp(&e, run)
	if err := s.cfg.Store.Put(ctx, org, e); err != nil {
		return Entry{}, err
	}
	s.audit(ctx, org, actor, "agent_catalog.proposed", e, nil)
	return e, nil
}

// Resubmit sends a rejected, withdrawn or in-review entry back to the direction with the agent as it is now.
func (s *Service) Resubmit(ctx context.Context, actor, id, summary string) (Entry, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	org := s.org(ctx)
	e, err := s.cfg.Store.Get(ctx, org, id)
	if err != nil {
		return Entry{}, err
	}
	if e.Status == StatusPending {
		return Entry{}, conflict(CodeNotPending, "this proposal is already waiting for review")
	}
	a, err := s.cfg.Agent(ctx, org, e.SourceAgentID)
	if err != nil {
		return Entry{}, &Error{domain.ErrNotFound, CodeAgentGone, "the agent no longer exists"}
	}
	if e.Status == StatusPublished {
		if v := s.view(ctx, org, e); v.Status != StatusInReview {
			return Entry{}, conflict(CodeNotPending, "this agent is published and nothing changed")
		}
	}
	run, err := s.gate(ctx, e.SourceAgentID)
	if err != nil {
		return Entry{}, err
	}
	if v := clip(summary, MaxSummary); v != "" {
		e.Summary = v
	}
	e.Name, e.Title, e.SourceRole = a.Name, a.Title, a.Role
	e.Status, e.Fingerprint, e.ProposedBy, e.ProposedAt = StatusPending, Fingerprint(a), actor, s.now()
	e.DecidedBy, e.DecidedAt, e.Note, e.UpdatedAt = "", time.Time{}, "", e.ProposedAt
	stamp(&e, run)
	if err := s.cfg.Store.Put(ctx, org, e); err != nil {
		return Entry{}, err
	}
	s.audit(ctx, org, actor, "agent_catalog.resubmitted", e, nil)
	return e, nil
}

// Approve publishes a pending proposal. Nobody approves their own; the test is checked again.
func (s *Service) Approve(ctx context.Context, actor, id, note string) (Entry, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	org := s.org(ctx)
	e, err := s.cfg.Store.Get(ctx, org, id)
	if err != nil {
		return Entry{}, err
	}
	if e.Status != StatusPending {
		return Entry{}, conflict(CodeNotPending, "this proposal is not waiting for review")
	}
	if e.ProposedBy == actor {
		return Entry{}, forbidden(CodeSelfApproval, "somebody else must approve your proposal")
	}
	a, err := s.cfg.Agent(ctx, org, e.SourceAgentID)
	if err != nil {
		return Entry{}, &Error{domain.ErrNotFound, CodeAgentGone, "the agent no longer exists"}
	}
	run, err := s.gate(ctx, e.SourceAgentID)
	if err != nil {
		return Entry{}, err
	}
	now := s.now()
	e.Status, e.Fingerprint = StatusPublished, Fingerprint(a) // the direction approves the agent as it is today
	e.DecidedBy, e.DecidedAt, e.Note, e.UpdatedAt = actor, now, clip(note, MaxNote), now
	stamp(&e, run)
	if err := s.cfg.Store.Put(ctx, org, e); err != nil {
		return Entry{}, err
	}
	s.audit(ctx, org, actor, "agent_catalog.approved", e, map[string]any{"proposed_by": e.ProposedBy})
	return e, nil
}

// Reject closes a pending proposal.
func (s *Service) Reject(ctx context.Context, actor, id, note string) (Entry, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	org := s.org(ctx)
	e, err := s.cfg.Store.Get(ctx, org, id)
	if err != nil {
		return Entry{}, err
	}
	if e.Status != StatusPending {
		return Entry{}, conflict(CodeNotPending, "this proposal is not waiting for review")
	}
	now := s.now()
	e.Status, e.DecidedBy, e.DecidedAt, e.Note, e.UpdatedAt = StatusRejected, actor, now, clip(note, MaxNote), now
	if err := s.cfg.Store.Put(ctx, org, e); err != nil {
		return Entry{}, err
	}
	s.audit(ctx, org, actor, "agent_catalog.rejected", e, map[string]any{"proposed_by": e.ProposedBy})
	return e, nil
}

// Withdraw takes an entry out of the catalog (published, in review or still pending). Agents already hired from it stay.
func (s *Service) Withdraw(ctx context.Context, actor, id, note string) (Entry, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	org := s.org(ctx)
	e, err := s.cfg.Store.Get(ctx, org, id)
	if err != nil {
		return Entry{}, err
	}
	if e.Status != StatusPublished && e.Status != StatusPending {
		return Entry{}, conflict(CodeNotPending, "this agent is not in the catalog")
	}
	now := s.now()
	e.Status, e.DecidedBy, e.DecidedAt, e.Note, e.UpdatedAt = StatusWithdrawn, actor, now, clip(note, MaxNote), now
	if err := s.cfg.Store.Put(ctx, org, e); err != nil {
		return Entry{}, err
	}
	s.audit(ctx, org, actor, "agent_catalog.withdrawn", e, nil)
	return e, nil
}

// view computes the effective status of an entry.
func (s *Service) view(ctx context.Context, org string, e Entry) View {
	v := View{Entry: e, Reasons: []string{}}
	if v.Uses == nil {
		v.Uses = []Usage{}
	}
	if e.Status != StatusPublished {
		return v
	}
	a, err := s.cfg.Agent(ctx, org, e.SourceAgentID)
	if err != nil {
		v.Reasons = append(v.Reasons, CodeAgentGone)
	} else if Fingerprint(a) != e.Fingerprint {
		v.Reasons = append(v.Reasons, CodeConfigChanged)
	}
	if s.cfg.Runs != nil {
		if runs, err := s.cfg.Runs(ctx, e.SourceAgentID, 5); err == nil {
			if _, code := Gate(runs); code != "" {
				v.Reasons = append(v.Reasons, code)
			}
		}
	}
	if len(v.Reasons) > 0 {
		v.Status = StatusInReview
	}
	return v
}

// List returns every entry with its effective status, newest first.
func (s *Service) List(ctx context.Context) ([]View, error) {
	org := s.org(ctx)
	all, err := s.cfg.Store.List(ctx, org)
	if err != nil {
		return nil, err
	}
	out := make([]View, 0, len(all))
	for _, e := range all {
		out = append(out, s.view(ctx, org, e))
	}
	slices.SortFunc(out, func(a, b View) int { return b.UpdatedAt.Compare(a.UpdatedAt) })
	return out, nil
}

// Get returns one entry with its effective status.
func (s *Service) Get(ctx context.Context, id string) (View, error) {
	org := s.org(ctx)
	e, err := s.cfg.Store.Get(ctx, org, id)
	if err != nil {
		return View{}, err
	}
	return s.view(ctx, org, e), nil
}

// CheckUsable returns the entry when it can be used right now (published and not in review).
func (s *Service) CheckUsable(ctx context.Context, id string) (View, error) {
	v, err := s.Get(ctx, id)
	if err != nil {
		return v, err
	}
	if v.Status != StatusPublished {
		return v, conflict(CodeNotUsable, "this agent is not available in the catalog right now")
	}
	return v, nil
}

// RecordUse notes that a department took the agent.
func (s *Service) RecordUse(ctx context.Context, actor, id, officeID, newAgentID string) error {
	s.mu.Lock()
	defer s.mu.Unlock()
	org := s.org(ctx)
	e, err := s.cfg.Store.Get(ctx, org, id)
	if err != nil {
		return err
	}
	now := s.now()
	if len(e.Uses) < maxUses {
		e.Uses = append(e.Uses, Usage{OfficeID: officeID, AgentID: newAgentID, By: actor, At: now})
	}
	e.UpdatedAt = now
	if err := s.cfg.Store.Put(ctx, org, e); err != nil {
		return err
	}
	s.audit(ctx, org, actor, "agent_catalog.used", e, map[string]any{"into_office": officeID, "new_agent_id": newAgentID})
	return nil
}
