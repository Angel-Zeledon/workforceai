// Package intake is the "ficha del agente": the record a corporation needs before an agent does real work (design:
// docs/auditoria-negocio/modelo-de-trabajo.md, errors 4 and 5). Putting an agent to work is a change of system with
// risk, so it needs a purpose, someone who answers for it (the responsible, kept by internal/offices), the data it
// uses, the systems and outside actions it reaches (derived from its connections, never typed), and a level of risk
// computed from those. Low risk is approved by the leader of the department; medium and high by the direction. Until it
// is approved a NEW agent works only in test (the rehearsal hook of application.RehearsalService); agents that existed
// before the ficha keep working and only get a notice. A change in the data categories or in the outside actions of an
// approved agent sends it to review again.
package intake

import (
	"context"
	"errors"
	"fmt"
	"slices"
	"sort"
	"strings"
	"sync"
	"time"
)

// Data categories an agent may use.
const (
	DataPersonalEmployees = "personal_employees"
	DataPersonalCustomers = "personal_customers"
	DataFinancial         = "financial"
	DataConfidential      = "confidential"
	DataPublic            = "public"
)

// DataCategories lists the categories in the order screens show them.
var DataCategories = []string{DataPersonalEmployees, DataPersonalCustomers, DataFinancial, DataConfidential, DataPublic}

// Outside actions (effects outside the platform), derived from the side effects of the connections.
const (
	ActionSend          = "send"
	ActionPay           = "pay"
	ActionSign          = "sign"
	ActionChangeRecords = "change_records"
)

// Actions lists the outside actions from the most serious.
var Actions = []string{ActionPay, ActionSign, ActionSend, ActionChangeRecords}

// Levels of risk.
const (
	RiskLow    = "low"
	RiskMedium = "medium"
	RiskHigh   = "high"
)

// Statuses of a ficha.
const (
	// StatusPending: the ficha was not filled in (a new agent from a path without the step, or an agent that existed before).
	StatusPending = "pending"
	// StatusReview: filled in and waiting for whoever approves (also after a change that needs a new review).
	StatusReview = "review"
	// StatusReturned: the approver sent it back with a note; the person corrects it and sends it again.
	StatusReturned = "returned"
	// StatusApproved: approved; the agent may do real work.
	StatusApproved = "approved"
)

// Routes: who approves.
const (
	RouteLeader    = "leader"    // the leader of the agent's department (or the direction)
	RouteDirection = "direction" // the direction (owner and administrators)
)

// Reasons of the level, as stable codes; the screens write them in words.
const (
	ReasonActionPay     = "action_pay"
	ReasonActionSign    = "action_sign"
	ReasonActionSend    = "action_send"
	ReasonActionChange  = "action_change_records"
	ReasonDataPersonal  = "data_personal"
	ReasonDataFinancial = "data_financial"
	ReasonDataSecret    = "data_confidential"
	ReasonPersonalOut   = "personal_with_outside"
	ReasonSensitiveOut  = "sensitive_with_send"
	ReasonLowOnly       = "low_only_public"
)

// Limits.
const (
	PurposeMin = 10
	PurposeMax = 600
)

// Errors. Kind wraps ErrInvalid / ErrNotFound / ErrForbidden so the API can pick the status.
var (
	ErrInvalid   = errors.New("invalid")
	ErrNotFound  = errors.New("not found")
	ErrForbidden = errors.New("forbidden")
)

func invalid(format string, a ...any) error {
	return fmt.Errorf("%w: %s", ErrInvalid, fmt.Sprintf(format, a...))
}

// Card is the stored part of a ficha (what a person wrote and what was decided).
type Card struct {
	AgentID string   `json:"agent_id"`
	Purpose string   `json:"purpose"`
	Data    []string `json:"data"`
	Status  string   `json:"status"`
	// Legacy: the agent existed before the ficha. While it is true the agent keeps working whatever the status says.
	Legacy bool `json:"legacy"`
	// Fingerprint is what was approved: the data categories and the outside actions at that moment.
	Fingerprint string `json:"-"`
	// Level and Route at the last send to review (the view recomputes them from the current data).
	Level        string    `json:"level"`
	Route        string    `json:"route"`
	CreatedBy    string    `json:"created_by"`
	SubmittedBy  string    `json:"submitted_by"`
	SubmittedAt  time.Time `json:"submitted_at"`
	DecidedBy    string    `json:"decided_by"`
	DecidedAt    time.Time `json:"decided_at"`
	DecisionNote string    `json:"decision_note"`
	// ReviewReason says why the ficha is in review: first | changed.
	ReviewReason string    `json:"review_reason"`
	CreatedAt    time.Time `json:"created_at"`
	UpdatedAt    time.Time `json:"updated_at"`
}

// System is a connection the agent holds, as the ficha lists it.
type System struct {
	ConnectionID string   `json:"connection_id"`
	Label        string   `json:"label"`
	Provider     string   `json:"provider"`
	Actions      []string `json:"actions"` // the outside actions that connection allows this agent
}

// Derived is what the platform knows about the agent without asking anybody: its systems and outside actions.
type Derived struct {
	Systems []System `json:"systems"`
	Actions []string `json:"actions"`
}

// View is a ficha as a screen or the export reads it.
type View struct {
	Card
	Systems []System `json:"systems"`
	Actions []string `json:"actions"`
	// Level and Reasons are recomputed from the current data and actions.
	Level   string   `json:"level"`
	Reasons []string `json:"reasons"`
	Route   string   `json:"route"`
	// Held: the agent works only in test right now.
	Held bool `json:"held"`
	// Exists: a ficha was ever opened for the agent (false: an agent from before the ficha, "ficha pendiente").
	Exists bool `json:"exists"`
}

// Store persists the fichas of an organization.
type Store interface {
	Get(ctx context.Context, org, agentID string) (Card, error) // ErrNotFound when there is none
	List(ctx context.Context, org string) ([]Card, error)
	Put(ctx context.Context, org string, c Card) error
}

// Config of the service.
type Config struct {
	Store Store
	OrgID string
	// Derive reads the systems and outside actions of an agent from its connections (nil: none).
	Derive func(ctx context.Context, org, agentID string) (Derived, error)
	// Audit writes an entry of the audit trail.
	Audit func(ctx context.Context, org, actor, action, agentID string, details map[string]any)
	Now   func() time.Time
}

// Service holds the rules.
type Service struct{ c Config }

// New builds the service.
func New(c Config) *Service {
	if c.Now == nil {
		c.Now = time.Now
	}
	return &Service{c: c}
}

func (s *Service) org(o string) string {
	if o != "" {
		return o
	}
	return s.c.OrgID
}

func (s *Service) audit(ctx context.Context, org, actor, action, agent string, d map[string]any) {
	if s.c.Audit != nil {
		s.c.Audit(ctx, org, actor, action, agent, d)
	}
}

// ---- pure rules ----

// Assess computes the level of risk from the data categories and the outside actions, with the reasons as codes.
//
//	high:   it pays or signs; or it touches personal data and acts outside (sends, changes records);
//	        or it handles financial or confidential data and sends outside
//	medium: it acts outside, or it handles personal, financial or confidential data
//	low:    only public data (or none) and no effect outside the platform
func Assess(data, actions []string) (level string, reasons []string) {
	has := func(list []string, v string) bool { return slices.Contains(list, v) }
	personal := has(data, DataPersonalEmployees) || has(data, DataPersonalCustomers)
	money := has(data, DataFinancial)
	secret := has(data, DataConfidential)
	pay, sign, send, change := has(actions, ActionPay), has(actions, ActionSign), has(actions, ActionSend), has(actions, ActionChangeRecords)
	outside := pay || sign || send || change

	if pay {
		reasons = append(reasons, ReasonActionPay)
	}
	if sign {
		reasons = append(reasons, ReasonActionSign)
	}
	if send {
		reasons = append(reasons, ReasonActionSend)
	}
	if change {
		reasons = append(reasons, ReasonActionChange)
	}
	if personal {
		reasons = append(reasons, ReasonDataPersonal)
	}
	if money {
		reasons = append(reasons, ReasonDataFinancial)
	}
	if secret {
		reasons = append(reasons, ReasonDataSecret)
	}
	switch {
	case pay || sign:
		return RiskHigh, reasons
	case personal && outside:
		return RiskHigh, append(reasons, ReasonPersonalOut)
	case (money || secret) && send:
		return RiskHigh, append(reasons, ReasonSensitiveOut)
	case outside || personal || money || secret:
		return RiskMedium, reasons
	}
	return RiskLow, []string{ReasonLowOnly}
}

// RouteOf says who approves a level: the leader of the department for low, the direction for medium and high.
func RouteOf(level string) string {
	if level == RiskLow {
		return RouteLeader
	}
	return RouteDirection
}

// ClassifyAction maps a "tool.action" or a capability name to an outside action ("" when it does not act outside).
// The most serious reading wins: pay, sign, send, change records.
func ClassifyAction(name string) string {
	n := strings.ToLower(name)
	has := func(words ...string) bool {
		for _, w := range words {
			if strings.Contains(n, w) {
				return true
			}
		}
		return false
	}
	switch {
	case has("pay", "transfer", "payout", "charge", "refund", "wire"):
		return ActionPay
	case has("sign", "esign", "signature"):
		return ActionSign
	case has("send", "post", "reply", "forward", "publish", "share", "invite", "notify", "message", "dm_", "comment", "tweet"):
		return ActionSend
	case has("write", "create", "update", "delete", "edit", "modify", "insert", "upsert", "set_", "archive", "move", "approve", "manage", "admin"):
		return ActionChangeRecords
	}
	return ""
}

// Fingerprint identifies what a review looks at: the sorted data categories and outside actions.
func Fingerprint(data, actions []string) string {
	d, a := slices.Clone(data), slices.Clone(actions)
	sort.Strings(d)
	sort.Strings(a)
	return strings.Join(d, ",") + "|" + strings.Join(a, ",")
}

// Validate checks what a person writes in the ficha and returns it cleaned.
func Validate(purpose string, data []string) (string, []string, error) {
	purpose = strings.TrimSpace(purpose)
	if n := len([]rune(purpose)); n < PurposeMin || n > PurposeMax {
		return "", nil, invalid("the purpose must have between %d and %d characters", PurposeMin, PurposeMax)
	}
	for _, d := range data {
		if !slices.Contains(DataCategories, d) {
			return "", nil, invalid("unknown data category")
		}
	}
	data = CleanData(data)
	if len(data) == 0 {
		return "", nil, invalid("choose at least one category of data (public if it uses none of the others)")
	}
	return purpose, data, nil
}

// CleanData keeps the known categories, once each, in the order of DataCategories.
func CleanData(in []string) []string {
	out := []string{}
	for _, c := range DataCategories {
		if slices.Contains(in, c) {
			out = append(out, c)
		}
	}
	return out
}

// ---- service ----

func (s *Service) derive(ctx context.Context, org, agentID string) Derived {
	d := Derived{Systems: []System{}, Actions: []string{}}
	if s.c.Derive == nil {
		return d
	}
	got, err := s.c.Derive(ctx, org, agentID)
	if err != nil {
		return d
	}
	if got.Systems != nil {
		d.Systems = got.Systems
	}
	if got.Actions != nil {
		d.Actions = got.Actions
	}
	return d
}

func held(c Card) bool { return c.Status != StatusApproved && !c.Legacy }

func (s *Service) viewOf(ctx context.Context, org string, c Card, exists bool) View {
	d := s.derive(ctx, org, c.AgentID)
	if c.Data == nil {
		c.Data = []string{}
	}
	lvl, reasons := Assess(c.Data, d.Actions)
	v := View{Card: c, Systems: d.Systems, Actions: d.Actions, Level: lvl, Reasons: reasons, Route: RouteOf(lvl), Exists: exists}
	v.Held = exists && held(c)
	return v
}

// Open creates the empty ficha of a NEW agent: until it is filled in and approved the agent works only in test.
// Idempotent: an agent that already has one is left as it is.
func (s *Service) Open(ctx context.Context, org, agentID, actor string) error {
	org = s.org(org)
	if _, err := s.c.Store.Get(ctx, org, agentID); err == nil {
		return nil
	} else if !errors.Is(err, ErrNotFound) {
		return err
	}
	now := s.c.Now().UTC()
	c := Card{AgentID: agentID, Data: []string{}, Status: StatusPending, CreatedBy: actor, CreatedAt: now, UpdatedAt: now}
	if err := s.c.Store.Put(ctx, org, c); err != nil {
		return err
	}
	s.audit(ctx, org, actor, "agent.intake_opened", agentID, map[string]any{"held": true})
	return nil
}

// Get returns the ficha of an agent with what is derived and computed. An agent without one gets Exists=false and the
// status "pending" (it keeps working).
func (s *Service) Get(ctx context.Context, org, agentID string) (View, error) {
	org = s.org(org)
	c, err := s.c.Store.Get(ctx, org, agentID)
	if errors.Is(err, ErrNotFound) {
		return s.viewOf(ctx, org, Card{AgentID: agentID, Status: StatusPending, Legacy: true}, false), nil
	}
	if err != nil {
		return View{}, err
	}
	c, err = s.recheck(ctx, org, c, "")
	if err != nil {
		return View{}, err
	}
	return s.viewOf(ctx, org, c, true), nil
}

// Recheck sends an approved agent to review again when its data categories or outside actions changed since the
// approval (a new connection that can send, say). Without a ficha or when nothing changed it does nothing.
func (s *Service) Recheck(ctx context.Context, org, agentID string) error {
	org = s.org(org)
	c, err := s.c.Store.Get(ctx, org, agentID)
	if errors.Is(err, ErrNotFound) {
		return nil
	}
	if err != nil {
		return err
	}
	_, err = s.recheck(ctx, org, c, "")
	return err
}

func (s *Service) recheck(ctx context.Context, org string, c Card, actor string) (Card, error) {
	if c.Status != StatusApproved {
		return c, nil
	}
	d := s.derive(ctx, org, c.AgentID)
	if Fingerprint(c.Data, d.Actions) == c.Fingerprint {
		return c, nil
	}
	lvl, _ := Assess(c.Data, d.Actions)
	c.Status, c.ReviewReason, c.Level, c.Route = StatusReview, "changed", lvl, RouteOf(lvl)
	c.SubmittedAt, c.UpdatedAt = s.c.Now().UTC(), s.c.Now().UTC()
	if err := s.c.Store.Put(ctx, org, c); err != nil {
		return c, err
	}
	s.audit(ctx, org, actor, "agent.intake_rereview", c.AgentID, map[string]any{"level": lvl, "actions": d.Actions, "data": c.Data})
	return c, nil
}

// Save writes the purpose and the data categories. For a new agent it sends the ficha to review; for an approved one
// a change of the data categories sends it to review again (a rewritten purpose alone does not); an agent from before
// the ficha enters review and keeps working.
func (s *Service) Save(ctx context.Context, org, agentID, actor, purpose string, data []string) (View, error) {
	org = s.org(org)
	purpose, data, err := Validate(purpose, data)
	if err != nil {
		return View{}, err
	}
	now := s.c.Now().UTC()
	c, err := s.c.Store.Get(ctx, org, agentID)
	switch {
	case errors.Is(err, ErrNotFound):
		c = Card{AgentID: agentID, Status: StatusPending, Legacy: true, CreatedBy: actor, CreatedAt: now}
	case err != nil:
		return View{}, err
	}
	d := s.derive(ctx, org, agentID)
	lvl, _ := Assess(data, d.Actions)
	reason := ""
	switch {
	case c.Status == StatusApproved && Fingerprint(data, d.Actions) == c.Fingerprint:
		// only the wording changed: stays approved
	case c.Status == StatusApproved:
		c.Status, reason = StatusReview, "changed"
	default:
		c.Status, reason = StatusReview, "first"
	}
	c.Purpose, c.Data = purpose, data
	if reason != "" {
		c.ReviewReason, c.Level, c.Route, c.SubmittedBy, c.SubmittedAt = reason, lvl, RouteOf(lvl), actor, now
		c.DecidedBy, c.DecidedAt, c.DecisionNote = "", time.Time{}, ""
	}
	c.UpdatedAt = now
	if err := s.c.Store.Put(ctx, org, c); err != nil {
		return View{}, err
	}
	s.audit(ctx, org, actor, "agent.intake_saved", agentID, map[string]any{"level": lvl, "data": data, "status": c.Status, "review_reason": reason})
	return s.viewOf(ctx, org, c, true), nil
}

// Decide approves a ficha in review or sends it back with a note. The API checks who may decide it (Route); the
// service refuses a ficha that is not waiting.
func (s *Service) Decide(ctx context.Context, org, agentID, actor string, approve bool, note string) (View, error) {
	org = s.org(org)
	note = strings.TrimSpace(note)
	c, err := s.c.Store.Get(ctx, org, agentID)
	if err != nil {
		return View{}, err
	}
	if c.Status != StatusReview {
		return View{}, invalid("this ficha is not waiting for a decision")
	}
	if !approve && note == "" {
		return View{}, invalid("say what has to be corrected")
	}
	if len([]rune(note)) > 500 {
		return View{}, invalid("the note is too long")
	}
	d := s.derive(ctx, org, agentID)
	now := s.c.Now().UTC()
	lvl, _ := Assess(c.Data, d.Actions)
	if approve {
		c.Status, c.Legacy, c.Fingerprint = StatusApproved, false, Fingerprint(c.Data, d.Actions)
	} else {
		c.Status = StatusReturned
	}
	c.Level, c.Route, c.DecidedBy, c.DecidedAt, c.DecisionNote, c.UpdatedAt = lvl, RouteOf(lvl), actor, now, note, now
	if err := s.c.Store.Put(ctx, org, c); err != nil {
		return View{}, err
	}
	action := "agent.intake_approved"
	if !approve {
		action = "agent.intake_returned"
	}
	s.audit(ctx, org, actor, action, agentID, map[string]any{"level": lvl, "route": RouteOf(lvl), "note": note})
	return s.viewOf(ctx, org, c, true), nil
}

// Held reports whether the agent may only work in test: it has a ficha that is not approved and is not from before the
// ficha. An unreadable store answers an error (callers fail closed).
func (s *Service) Held(ctx context.Context, org, agentID string) (bool, error) {
	if s == nil || s.c.Store == nil || agentID == "" {
		return false, nil
	}
	c, err := s.c.Store.Get(ctx, s.org(org), agentID)
	if errors.Is(err, ErrNotFound) {
		return false, nil
	}
	if err != nil {
		return true, err
	}
	return held(c), nil
}

// List returns the fichas of an organization with what is derived.
func (s *Service) List(ctx context.Context, org string) ([]View, error) {
	org = s.org(org)
	cards, err := s.c.Store.List(ctx, org)
	if err != nil {
		return nil, err
	}
	out := make([]View, 0, len(cards))
	for _, c := range cards {
		c, err = s.recheck(ctx, org, c, "")
		if err != nil {
			return nil, err
		}
		out = append(out, s.viewOf(ctx, org, c, true))
	}
	return out, nil
}

// ---- memory store (tests and the demo without Postgres) ----

// MemStore keeps the fichas in memory.
type MemStore struct {
	mu    sync.Mutex
	cards map[string]Card
}

// NewMemStore builds an empty MemStore.
func NewMemStore() *MemStore { return &MemStore{cards: map[string]Card{}} }

func (m *MemStore) Get(_ context.Context, org, agentID string) (Card, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	c, ok := m.cards[org+"/"+agentID]
	if !ok {
		return Card{}, ErrNotFound
	}
	c.Data = slices.Clone(c.Data)
	return c, nil
}

func (m *MemStore) List(_ context.Context, org string) ([]Card, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	out := []Card{}
	for k, c := range m.cards {
		if strings.HasPrefix(k, org+"/") {
			c.Data = slices.Clone(c.Data)
			out = append(out, c)
		}
	}
	sort.Slice(out, func(i, j int) bool { return out[i].AgentID < out[j].AgentID })
	return out, nil
}

func (m *MemStore) Put(_ context.Context, org string, c Card) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	c.Data = slices.Clone(c.Data)
	m.cards[org+"/"+c.AgentID] = c
	return nil
}
