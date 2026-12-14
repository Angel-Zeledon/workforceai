package application

import (
	"context"
	"errors"
	"fmt"
	"sort"
	"strings"
	"sync"
	"time"

	"aiworkforce/backend/internal/domain"
)

// Proactive employees (docs/architecture/initiative.md).
//
// An agent may raise an INITIATIVE: a short suggestion for the humans ("the margin dropped 3 %, shall I look into
// it?"). It is only a notification record. Accepting it does not run anything by itself: it submits a normal request
// (Orchestrator.Submit), so planning, approvals, spend caps, kill switch, read-only mode, pause and audit apply
// exactly as if the person had typed the text. Agents can neither accept nor approve anything.
//
// The organization limits how many suggestions are raised (per day, per month and, optionally, per agent per day):
// the initiative budget. A suggestion costs no model call (it is built from a signal that already exists); the work
// it may start is charged to the usual caps when a person accepts it. The same signal is not suggested again inside
// a dedupe window.

// InitiativeStatus is the life cycle of a suggestion: pending -> accepted | dismissed.
type InitiativeStatus string

const (
	InitiativePending   InitiativeStatus = "pending"
	InitiativeAccepted  InitiativeStatus = "accepted"
	InitiativeDismissed InitiativeStatus = "dismissed"
)

// SignalTaskFailed is the signal kind raised when a task fails.
const SignalTaskFailed = "task_failed"

// Defaults of the initiative budget and limits of the text fields.
const (
	DefaultInitiativeDaily   = 3
	DefaultInitiativeMonthly = 30
	MaxInitiativeLimit       = 1000
	DefaultInitiativeDedupe  = 24 * time.Hour
	maxInitiativeTitle       = 160
	maxInitiativeBody        = 1000
	maxInitiativePrompt      = 4000
	maxInitiativeParams      = 12
	maxInitiativeParam       = 200
)

// Initiative is one suggestion raised by an agent.
type Initiative struct {
	ID      string `json:"id"`
	AgentID string `json:"agent_id"`
	// Signal is the kind of event behind it and SignalKey identifies the subject, for dedupe.
	Signal    string           `json:"signal"`
	SignalKey string           `json:"signal_key"`
	Title     string           `json:"title"`
	Body      string           `json:"body"`
	Prompt    string           `json:"prompt"` // the request that is submitted if a person accepts
	Status    InitiativeStatus `json:"status"`
	CreatedAt time.Time        `json:"created_at"`
	// ResolvedAt and ResolvedBy are set when it was accepted or dismissed; RequestID when it was accepted.
	ResolvedAt *time.Time `json:"resolved_at,omitempty"`
	ResolvedBy string     `json:"resolved_by,omitempty"`
	RequestID  string     `json:"request_id,omitempty"`
	// Params (additive, migration 800) are the values behind the text (amounts, names, periods) so a client can
	// render the suggestion in the viewer's language; Title/Body stay as the organization-locale fallback.
	Params map[string]string `json:"params,omitempty"`
}

// InitiativeSettings is the initiative budget of an organization.
type InitiativeSettings struct {
	Enabled      bool `json:"enabled"`
	DailyLimit   int  `json:"daily_limit"`
	MonthlyLimit int  `json:"monthly_limit"`
	// AgentDaily overrides, per agent, how many suggestions it may raise per day (0 = the agent is muted).
	AgentDaily map[string]int `json:"agent_daily,omitempty"`
	// Signals (additive, migration 800) switches each metric signal on or off and holds its thresholds
	// (initiative_signals.go). Always filled on read; on write nil keeps what was stored.
	Signals *SignalSettings `json:"signals,omitempty"`
}

// DefaultInitiativeSettings is what an organization has until an admin changes it.
func DefaultInitiativeSettings() InitiativeSettings {
	sig := DefaultSignalSettings()
	return InitiativeSettings{Enabled: true, DailyLimit: DefaultInitiativeDaily, MonthlyLimit: DefaultInitiativeMonthly, Signals: &sig}
}

// InitiativeStore persists suggestions and settings (memory and Postgres implement it).
type InitiativeStore interface {
	CreateInitiative(ctx context.Context, orgID string, it Initiative) error
	// ListInitiatives returns the suggestions newest first; status "" = all; limit <= 0 = 100.
	ListInitiatives(ctx context.Context, orgID string, status InitiativeStatus, limit int) ([]Initiative, error)
	GetInitiative(ctx context.Context, orgID, id string) (Initiative, error)
	// ResolveInitiative moves a suggestion from one status to another in one step (domain.ErrConflict when it is not
	// in status "from", domain.ErrNotFound when missing). Moving back to pending clears the resolution; from == to
	// only refreshes by, requestID and at.
	ResolveInitiative(ctx context.Context, orgID, id string, from, to InitiativeStatus, by, requestID string, at time.Time) (Initiative, error)
	// CountInitiatives counts the suggestions raised since a moment (any status); agentID "" counts all agents.
	CountInitiatives(ctx context.Context, orgID, agentID string, since time.Time) (int, error)
	// HasInitiativeSignal reports whether the same signal was raised since a moment.
	HasInitiativeSignal(ctx context.Context, orgID, signal, key string, since time.Time) (bool, error)
	// GetInitiativeSettings returns the stored settings; ok is false when none was ever saved.
	GetInitiativeSettings(ctx context.Context, orgID string) (s InitiativeSettings, ok bool, err error)
	PutInitiativeSettings(ctx context.Context, orgID string, s InitiativeSettings) error
}

// RequestSubmitter is the existing path a request takes (Orchestrator.Submit).
type RequestSubmitter interface {
	Submit(ctx context.Context, text string) (string, error)
}

// InitiativeRaiser is the small hook other code calls when it sees a signal. Implemented by InitiativeService.
type InitiativeRaiser interface {
	TaskFailed(ctx context.Context, t domain.Task, cause error)
}

// InitiativeService raises, lists, accepts and dismisses suggestions and keeps the budget.
type InitiativeService struct {
	Store  InitiativeStore
	Submit RequestSubmitter
	Rec    *Recorder
	Cfg    Config
	// Dedupe is the window in which the same signal is not suggested again (0 = DefaultInitiativeDedupe).
	Dedupe time.Duration
	Now    func() time.Time
	// RequestOffice (optional, D3) is the office a request was asked from: accepting a suggestion about its work asks
	// from that same office.
	RequestOffice func(ctx context.Context, org, requestID string) (string, error)

	mu sync.Mutex // serializes budget check + insert inside this process

	actMu   sync.Mutex
	actions map[string]InitiativeAction // signal -> what accepting does instead of submitting the prompt
}

// InitiativeAction is what accepting a suggestion of one signal does instead of submitting its prompt (a stalled task
// is retried, watchdog.go). It returns the request the work belongs to.
type InitiativeAction func(ctx context.Context, it Initiative) (requestID string, err error)

// SetAction installs the accept action of a signal (nil removes it).
func (s *InitiativeService) SetAction(signal string, fn InitiativeAction) {
	s.actMu.Lock()
	defer s.actMu.Unlock()
	if s.actions == nil {
		s.actions = map[string]InitiativeAction{}
	}
	if fn == nil {
		delete(s.actions, signal)
		return
	}
	s.actions[signal] = fn
}

func (s *InitiativeService) action(signal string) InitiativeAction {
	s.actMu.Lock()
	defer s.actMu.Unlock()
	return s.actions[signal]
}

var _ InitiativeRaiser = (*InitiativeService)(nil)

func (s *InitiativeService) now() time.Time {
	if s.Now != nil {
		return s.Now().UTC()
	}
	return time.Now().UTC()
}

func (s *InitiativeService) org(ctx context.Context) string { return OrgFrom(ctx, s.Cfg.OrgID) }

// RaiseInput describes a suggestion. SignalKey identifies the subject for dedupe (e.g. the task title).
type RaiseInput struct {
	AgentID   string
	Signal    string
	SignalKey string
	Title     string
	Body      string
	Prompt    string
	// Dedupe overrides the service window for this signal (0 = InitiativeService.Dedupe).
	Dedupe time.Duration
	// Params are stored with the suggestion for localized rendering (bounded by cleanParams).
	Params map[string]string
}

// RaiseOutcome says whether a suggestion was stored and, when not, why: disabled | duplicate | daily_limit |
// monthly_limit | agent_limit.
type RaiseOutcome struct {
	Initiative Initiative `json:"initiative"`
	Raised     bool       `json:"raised"`
	Reason     string     `json:"reason,omitempty"`
}

// Settings returns the stored settings or the defaults.
func (s *InitiativeService) Settings(ctx context.Context) (InitiativeSettings, error) {
	st, ok, err := s.Store.GetInitiativeSettings(ctx, s.org(ctx))
	if err != nil {
		return InitiativeSettings{}, err
	}
	if !ok {
		return DefaultInitiativeSettings(), nil
	}
	if st.Signals == nil {
		sig := DefaultSignalSettings()
		st.Signals = &sig
	}
	st.Signals.normalize()
	return st, nil
}

// PutSettings validates and stores the budget (audited).
func (s *InitiativeService) PutSettings(ctx context.Context, in InitiativeSettings) (InitiativeSettings, error) {
	if in.DailyLimit < 0 || in.MonthlyLimit < 0 || in.DailyLimit > MaxInitiativeLimit || in.MonthlyLimit > MaxInitiativeLimit {
		return InitiativeSettings{}, fmt.Errorf("%w: limits must be between 0 and %d", domain.ErrInvalid, MaxInitiativeLimit)
	}
	clean := map[string]int{}
	for id, n := range in.AgentDaily {
		id = strings.TrimSpace(id)
		if id == "" || n < 0 || n > MaxInitiativeLimit {
			return InitiativeSettings{}, fmt.Errorf("%w: agent limits must be between 0 and %d", domain.ErrInvalid, MaxInitiativeLimit)
		}
		clean[id] = n
	}
	in.AgentDaily = clean
	if in.Signals == nil {
		cur, err := s.Settings(ctx)
		if err != nil {
			return InitiativeSettings{}, err
		}
		in.Signals = cur.Signals
	} else {
		sig := *in.Signals
		sig.normalize()
		if err := sig.Validate(); err != nil {
			return InitiativeSettings{}, err
		}
		in.Signals = &sig
	}
	if err := s.Store.PutInitiativeSettings(ctx, s.org(ctx), in); err != nil {
		return InitiativeSettings{}, err
	}
	s.audit(ctx, ActorFrom(ctx, "user"), "initiative.settings_changed", "settings", map[string]any{
		"enabled": in.Enabled, "daily_limit": in.DailyLimit, "monthly_limit": in.MonthlyLimit, "agent_overrides": len(in.AgentDaily),
		"signals": in.Signals.AuditDetails()})
	return in, nil
}

// Raise stores a suggestion when the budget and the dedupe window allow it. A refusal is not an error: it comes back
// in the outcome so callers (hooks) can ignore it. Nothing is executed.
func (s *InitiativeService) Raise(ctx context.Context, in RaiseInput) (RaiseOutcome, error) {
	in.AgentID, in.Signal, in.SignalKey = strings.TrimSpace(in.AgentID), strings.TrimSpace(in.Signal), strings.ToLower(strings.TrimSpace(in.SignalKey))
	in.Title, in.Body, in.Prompt = clip(in.Title, maxInitiativeTitle), clip(in.Body, maxInitiativeBody), clip(in.Prompt, maxInitiativePrompt)
	if in.AgentID == "" || in.Signal == "" || in.Title == "" || in.Prompt == "" {
		return RaiseOutcome{}, fmt.Errorf("%w: agent, signal, title and prompt are required", domain.ErrInvalid)
	}
	org := s.org(ctx)
	cfg, err := s.Settings(ctx)
	if err != nil {
		return RaiseOutcome{}, err
	}
	if !cfg.Enabled {
		return RaiseOutcome{Reason: "disabled"}, nil
	}
	s.mu.Lock()
	defer s.mu.Unlock()
	now := s.now()
	dedupe := in.Dedupe
	if dedupe <= 0 {
		dedupe = s.Dedupe
	}
	if dedupe <= 0 {
		dedupe = DefaultInitiativeDedupe
	}
	if dup, err := s.Store.HasInitiativeSignal(ctx, org, in.Signal, in.SignalKey, now.Add(-dedupe)); err != nil {
		return RaiseOutcome{}, err
	} else if dup {
		return RaiseOutcome{Reason: "duplicate"}, nil
	}
	dayStart := time.Date(now.Year(), now.Month(), now.Day(), 0, 0, 0, 0, time.UTC)
	monthStart := time.Date(now.Year(), now.Month(), 1, 0, 0, 0, 0, time.UTC)
	if n, err := s.Store.CountInitiatives(ctx, org, "", monthStart); err != nil {
		return RaiseOutcome{}, err
	} else if n >= cfg.MonthlyLimit {
		return RaiseOutcome{Reason: "monthly_limit"}, nil
	}
	if n, err := s.Store.CountInitiatives(ctx, org, "", dayStart); err != nil {
		return RaiseOutcome{}, err
	} else if n >= cfg.DailyLimit {
		return RaiseOutcome{Reason: "daily_limit"}, nil
	}
	if lim, ok := cfg.AgentDaily[in.AgentID]; ok {
		if n, err := s.Store.CountInitiatives(ctx, org, in.AgentID, dayStart); err != nil {
			return RaiseOutcome{}, err
		} else if n >= lim {
			return RaiseOutcome{Reason: "agent_limit"}, nil
		}
	}
	it := Initiative{ID: newID(), AgentID: in.AgentID, Signal: in.Signal, SignalKey: in.SignalKey, Title: in.Title, Body: in.Body,
		Prompt: in.Prompt, Status: InitiativePending, CreatedAt: now, Params: cleanParams(in.Params)}
	if err := s.Store.CreateInitiative(ctx, org, it); err != nil {
		return RaiseOutcome{}, err
	}
	if s.Rec != nil {
		s.Rec.Emit(ctx, Action{Type: domain.EvInitiativeRaised, AgentID: it.AgentID, Entity: "initiative", EntityID: it.ID,
			Payload: it.eventPayload()})
	}
	return RaiseOutcome{Initiative: it, Raised: true}, nil
}

// TaskFailed is the concrete trigger: a task that failed becomes a suggestion to look into it. The orchestrator calls
// it from failTask; it never fails the caller. Tasks stopped by a budget or a provider balance are blocked, not
// failed, and do not reach here.
func (s *InitiativeService) TaskFailed(ctx context.Context, t domain.Task, cause error) {
	if s == nil || s.Store == nil || t.AgentID == "" {
		return
	}
	reason := ""
	if cause != nil {
		reason = truncate(FailureReason(cause, "es"), 200) // the catalog phrase; the raw error never reaches a suggestion
	}
	_, _ = s.Raise(context.WithoutCancel(ctx), RaiseInput{
		AgentID: t.AgentID, Signal: SignalTaskFailed, SignalKey: t.AgentID + ":" + t.Title,
		Title:  fmt.Sprintf("La tarea %q falló", truncate(t.Title, 100)),
		Body:   reason,
		Prompt: fmt.Sprintf("Revisa por qué falló la tarea %q y propón cómo resolverlo. Motivo registrado: %s", truncate(t.Title, 200), reason),
		Params: map[string]string{"task_id": t.ID, "request_id": t.RequestID},
	})
}

// Work is the task and the request a suggestion is about ("" = none): it follows the office they were asked from.
func (it Initiative) Work() (taskID, requestID string) {
	return it.Params["task_id"], it.Params["request_id"]
}

// eventPayload of initiative.raised: it names the work it is about, so the event reaches who may see that work only.
func (it Initiative) eventPayload() map[string]any {
	p := map[string]any{"initiative_id": it.ID, "agent_id": it.AgentID, "signal": it.Signal, "title": it.Title}
	task, request := it.Work()
	if task != "" {
		p["task_id"] = task
	}
	if request != "" {
		p["request_id"] = request
	}
	return p
}

// List returns the suggestions newest first (status "" = all).
func (s *InitiativeService) List(ctx context.Context, status InitiativeStatus, limit int) ([]Initiative, error) {
	switch status {
	case "", InitiativePending, InitiativeAccepted, InitiativeDismissed:
	default:
		return nil, fmt.Errorf("%w: unknown status", domain.ErrInvalid)
	}
	return s.Store.ListInitiatives(ctx, s.org(ctx), status, limit)
}

// Accept turns a pending suggestion into a normal request through the usual path. The suggestion is claimed first
// (so two people cannot both accept it); if the request is refused (kill switch, budget, delegation rules...) the claim
// is undone and the error comes back.
func (s *InitiativeService) Accept(ctx context.Context, id string) (Initiative, error) {
	org, actor, now := s.org(ctx), ActorFrom(ctx, "user"), s.now()
	if cur, err := s.Store.GetInitiative(ctx, org, id); err == nil && s.action(cur.Signal) == nil && s.Submit == nil {
		return Initiative{}, fmt.Errorf("%w: requests are not available", domain.ErrConflict)
	}
	it, err := s.Store.ResolveInitiative(ctx, org, id, InitiativePending, InitiativeAccepted, actor, "", now)
	if err != nil {
		return Initiative{}, err
	}
	var reqID string
	if act := s.action(it.Signal); act != nil {
		reqID, err = act(ctx, it) // e.g. a stalled task is retried, not asked for again
	} else if s.Submit != nil {
		sctx := ctx
		if _, from := it.Work(); from != "" && s.RequestOffice != nil { // the request it starts is asked from the office of the work it is about
			office, oerr := s.RequestOffice(ctx, org, from)
			if oerr != nil && !errors.Is(oerr, domain.ErrNotFound) {
				err = oerr
			}
			sctx = WithRequestOffice(ctx, office)
		}
		if err == nil {
			reqID, err = s.Submit.Submit(sctx, it.Prompt)
		}
	} else {
		err = fmt.Errorf("%w: requests are not available", domain.ErrConflict)
	}
	if err != nil {
		_, _ = s.Store.ResolveInitiative(context.WithoutCancel(ctx), org, id, InitiativeAccepted, InitiativePending, "", "", now)
		return Initiative{}, err
	}
	if it, err = s.Store.ResolveInitiative(ctx, org, id, InitiativeAccepted, InitiativeAccepted, actor, reqID, now); err != nil {
		return Initiative{}, err
	}
	s.audit(ctx, actor, "initiative.accepted", it.ID, map[string]any{"agent_id": it.AgentID, "signal": it.Signal, "request_id": reqID})
	s.resolved(ctx, it)
	return it, nil
}

// Dismiss rejects a pending suggestion. Dismissed ones still count against the budget of the day.
func (s *InitiativeService) Dismiss(ctx context.Context, id string) (Initiative, error) {
	actor := ActorFrom(ctx, "user")
	it, err := s.Store.ResolveInitiative(ctx, s.org(ctx), id, InitiativePending, InitiativeDismissed, actor, "", s.now())
	if err != nil {
		return Initiative{}, err
	}
	s.audit(ctx, actor, "initiative.dismissed", it.ID, map[string]any{"agent_id": it.AgentID, "signal": it.Signal})
	s.resolved(ctx, it)
	return it, nil
}

// resolved announces that a person accepted or dismissed a suggestion, so the lists of the others ("Te necesitan",
// needs-you.md) refresh. It names the agent: the event of a private department's agent reaches its members only. The
// audit entry is the one above.
func (s *InitiativeService) resolved(ctx context.Context, it Initiative) {
	if s.Rec == nil {
		return
	}
	s.Rec.Emit(ctx, Action{Type: domain.EvInitiativeResolved, AgentID: it.AgentID, Entity: "initiative", EntityID: it.ID, SkipAudit: true,
		Payload: map[string]any{"initiative_id": it.ID, "agent_id": it.AgentID, "status": string(it.Status)}})
}

func (s *InitiativeService) audit(ctx context.Context, actor, action, entityID string, details map[string]any) {
	if s.Rec == nil {
		return
	}
	s.Rec.Audit(ctx, domain.AuditLog{Actor: actor, Action: action, Entity: "initiative", EntityID: entityID, Details: details})
}

// cleanParams bounds the parameters stored with a suggestion (nil when there are none).
func cleanParams(in map[string]string) map[string]string {
	keys := make([]string, 0, len(in))
	for k := range in {
		if strings.TrimSpace(k) != "" {
			keys = append(keys, k)
		}
	}
	if len(keys) == 0 {
		return nil
	}
	sort.Strings(keys)
	out := map[string]string{}
	for _, k := range keys {
		if len(out) == maxInitiativeParams {
			break
		}
		out[clip(k, 40)] = clip(in[k], maxInitiativeParam)
	}
	return out
}

func clip(s string, n int) string {
	s = strings.TrimSpace(s)
	if r := []rune(s); len(r) > n {
		return string(r[:n])
	}
	return s
}
