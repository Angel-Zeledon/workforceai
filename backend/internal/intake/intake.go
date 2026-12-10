// Package intake is the "ficha del agente": the record a corporation needs about an agent that does real work (design:
// docs/auditoria-negocio/modelo-de-trabajo.md, errors 4 and 5). Putting an agent to work is a change of system with
// risk, so it has a purpose, someone who answers for it (the responsible, kept by internal/offices), the data it uses,
// the systems and outside actions it reaches (derived from its connections, never typed), and a level of risk computed
// from those.
//
// Low risk is a REGISTRATION, not an approval (decision 2026-12-08): the agent goes live as soon as its ficha is
// complete, the leader of its department is told and may send it back (then the agent works only in test). The ficha of
// a new agent is pre-filled from its template (purpose and data categories), so most agents are low from minute one.
// Medium and high risk (the agent can send, change records, pay or sign outside) need the approval of Cumplimiento or
// Dirección de negocio, and never of the person who hired it; until then the agent works only in test (the hold of
// application.RehearsalService). A custom agent without template stays in test until somebody writes its ficha. Agents
// that existed before the ficha keep working and only get a notice. A change in the data categories or in the outside
// actions of an agent re-evaluates the ficha (a new registration or a new review).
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

	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/roles"
)

// Data categories an agent may use.
const (
	DataPersonalEmployees = "personal_employees"
	DataPersonalCustomers = "personal_customers"
	DataFinancial         = "financial"
	DataConfidential      = "confidential"
	DataPublic            = "public"
	// DataPeopleDecisions: the agent prepares decisions about specific people (employment or selection, credit,
	// performance, discipline). Always high risk, and at run time the decision is a person's (application/peopledecision.go).
	DataPeopleDecisions = "people_decisions"
)

// DataCategories lists the categories in the order screens show them.
var DataCategories = []string{DataPersonalEmployees, DataPersonalCustomers, DataFinancial, DataConfidential, DataPeopleDecisions, DataPublic}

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
	// StatusPending: nobody wrote the ficha (a custom agent without template). A new agent in this state works only in test.
	StatusPending = "pending"
	// StatusReview: medium or high risk, waiting for Cumplimiento / Dirección de negocio (also after a change).
	StatusReview = "review"
	// StatusReturned: sent back with a note (by the approver, or by the leader who looked at a registration); the person
	// corrects it and sends it again.
	StatusReturned = "returned"
	// StatusApproved: the agent may do real work: approved by a person, or registered (low risk, Card.Registered).
	StatusApproved = "approved"
)

// Routes: who decides.
const (
	RouteLeader    = "leader"    // low risk: the leader of the agent's department looks at the registration
	RouteDirection = "direction" // medium and high: Cumplimiento / Dirección de negocio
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
	ReasonPeopleDecide  = "decides_about_people"
	ReasonPersonalOut   = "personal_with_outside"
	ReasonSensitiveOut  = "sensitive_with_send"
	ReasonLowOnly       = "low_only_public"
	ReasonLowInside     = "low_inside"
)

// Limits.
const (
	PurposeMin = 10
	// MinSelfApprovalNote is the shortest reason of whoever approves the ficha of their own agent.
	MinSelfApprovalNote = 10
	PurposeMax = 600
)

// Errors. Kind wraps ErrInvalid / ErrNotFound / ErrForbidden so the API can pick the status.
var (
	ErrInvalid   = errors.New("invalid")
	ErrNotFound  = errors.New("not found")
	ErrForbidden = errors.New("forbidden")
	// ErrSelfApproval: the person who hired the agent (or wrote its ficha) cannot approve it.
	ErrSelfApproval = fmt.Errorf("%w: the person who hired the agent cannot approve its ficha", ErrForbidden)
)

func invalid(format string, a ...any) error { return fmt.Errorf("%w: %s", ErrInvalid, fmt.Sprintf(format, a...)) }

// Card is the stored part of a ficha (what a person wrote and what was decided).
type Card struct {
	AgentID string   `json:"agent_id"`
	Purpose string   `json:"purpose"`
	Data    []string `json:"data"`
	Status  string   `json:"status"`
	// Registered: a low-risk ficha that went live by itself and the leader of the department has not looked at yet. The
	// leader may acknowledge it or send it back (it is then held).
	Registered bool `json:"registered"`
	// SelfApproved: approved by the person who hired the agent because nobody else could (DecisionNote says why).
	SelfApproved bool `json:"self_approved"`
	// Legacy: the agent existed before the ficha. While it is true the agent keeps working whatever the status says.
	Legacy bool `json:"legacy"`
	// Fingerprint is what was approved or registered: the data categories and the outside actions at that moment.
	Fingerprint string `json:"-"`
	// Level and Route at the last evaluation (the view recomputes them from the current data).
	Level string `json:"level"`
	Route string `json:"route"`
	// CreatedBy is who hired the agent (or first wrote its ficha); SubmittedBy who wrote the ficha last. Neither can approve it.
	CreatedBy    string    `json:"created_by"`
	SubmittedBy  string    `json:"submitted_by"`
	SubmittedAt  time.Time `json:"submitted_at"`
	DecidedBy    string    `json:"decided_by"`
	DecidedAt    time.Time `json:"decided_at"`
	DecisionNote string    `json:"decision_note"`
	// ReviewReason says why the ficha was evaluated: first | changed.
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
//	medium: it acts outside (sends or changes records) without the combinations above
//	low:    it has no effect outside the platform, whatever data it reads: it only prepares work inside
func Assess(data, actions []string) (level string, reasons []string) {
	has := func(list []string, v string) bool { return slices.Contains(list, v) }
	personal := has(data, DataPersonalEmployees) || has(data, DataPersonalCustomers)
	money := has(data, DataFinancial)
	secret := has(data, DataConfidential)
	decides := has(data, DataPeopleDecisions)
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
	if decides {
		reasons = append(reasons, ReasonPeopleDecide)
	}
	switch {
	case decides:
		return RiskHigh, reasons // AI Act annex III / RGPD art. 22: decisions about people are high risk whatever else it does
	case pay || sign:
		return RiskHigh, reasons
	case personal && outside:
		return RiskHigh, append(reasons, ReasonPersonalOut)
	case (money || secret) && send:
		return RiskHigh, append(reasons, ReasonSensitiveOut)
	case outside:
		return RiskMedium, reasons
	case personal || money || secret:
		return RiskLow, append(reasons, ReasonLowInside)
	}
	return RiskLow, []string{ReasonLowOnly}
}

// RouteOf says who decides a level: the leader of the department looks at a low registration, Cumplimiento / Dirección
// de negocio approve medium and high.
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

// TemplateDefaults gives the purpose and the data categories an agent of a role template starts with: the purpose is the
// description of the template (or its responsibilities), the data come from the sensitive data the template declares
// (nothing sensitive: public). ok is false for an agent without template (a custom one): nobody can guess its ficha.
func TemplateDefaults(a domain.Agent) (purpose string, data []string, ok bool) {
	t, found := roles.Get(a.Role)
	if !found {
		return "", nil, false
	}
	purpose = strings.TrimSpace(a.Description)
	if len([]rune(purpose)) < PurposeMin {
		purpose = strings.TrimSpace(strings.Join(a.Responsibilities, "; "))
	}
	if r := []rune(purpose); len(r) > PurposeMax {
		purpose = string(r[:PurposeMax])
	}
	if len([]rune(purpose)) < PurposeMin {
		return "", nil, false
	}
	var d []string
	for _, x := range t.SensitiveData {
		switch strings.ToLower(x) {
		case "financial":
			d = append(d, DataFinancial)
		case "pii", "personal", "personal_data":
			if a.Role == "hr" {
				d = append(d, DataPersonalEmployees)
			} else {
				d = append(d, DataPersonalCustomers)
			}
		default: // legal privilege, health, secrets...
			d = append(d, DataConfidential)
		}
	}
	if a.Role == "hr" {
		d = append(d, DataPersonalEmployees)
	}
	if len(d) == 0 {
		d = []string{DataPublic}
	}
	return purpose, CleanData(d), true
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

// evaluate applies the ficha written in c (purpose and data already set) to its state: low risk goes live as a
// registration, medium and high wait for approval. quiet registers without a notice for the leader (agents the platform
// itself creates). It returns the audit action to write ("" when nothing changed).
func (s *Service) evaluate(c *Card, d Derived, actor, reason string, quiet bool, now time.Time) string {
	lvl, _ := Assess(c.Data, d.Actions)
	fp := Fingerprint(c.Data, d.Actions)
	c.Level, c.Route = lvl, RouteOf(lvl)
	if c.Status == StatusApproved && c.Fingerprint == fp {
		return "" // only the wording changed
	}
	c.ReviewReason, c.SubmittedBy, c.SubmittedAt = reason, actor, now
	c.DecidedBy, c.DecidedAt, c.DecisionNote, c.SelfApproved = "", time.Time{}, "", false
	if lvl == RiskLow {
		c.Status, c.Registered, c.Legacy, c.Fingerprint = StatusApproved, !quiet, false, fp
		c.DecidedBy, c.DecidedAt = "registro", now
		return "agent.intake_registered"
	}
	c.Status, c.Registered, c.Fingerprint = StatusReview, false, ""
	if reason == "changed" {
		return "agent.intake_rereview"
	}
	return "agent.intake_saved"
}

// Open creates the ficha of a NEW agent. With defaults (purpose and data of its template) the ficha is evaluated at
// once: a low-risk agent works from the first minute and the leader gets a registration notice (unless quiet); without
// them (a custom agent) the ficha stays empty and the agent works only in test until somebody writes it. Idempotent.
func (s *Service) Open(ctx context.Context, org, agentID, actor string, purpose string, data []string, quiet bool) error {
	org = s.org(org)
	if _, err := s.c.Store.Get(ctx, org, agentID); err == nil {
		return nil
	} else if !errors.Is(err, ErrNotFound) {
		return err
	}
	now := s.c.Now().UTC()
	c := Card{AgentID: agentID, Data: []string{}, Status: StatusPending, CreatedBy: actor, CreatedAt: now, UpdatedAt: now}
	action := "agent.intake_opened"
	if p, d, err := Validate(purpose, data); err == nil {
		c.Purpose, c.Data = p, d
		action = s.evaluate(&c, s.derive(ctx, org, agentID), actor, "first", quiet, now)
	}
	if err := s.c.Store.Put(ctx, org, c); err != nil {
		return err
	}
	s.audit(ctx, org, actor, action, agentID, map[string]any{"level": c.Level, "data": c.Data, "held": held(c), "prefilled": purpose != ""})
	return nil
}

// OpenFor opens the ficha of an agent hired from a template with the defaults of the template.
func (s *Service) OpenFor(ctx context.Context, org string, a domain.Agent, actor string, quiet bool) error {
	p, d, _ := TemplateDefaults(a)
	return s.Open(ctx, org, a.ID, actor, p, d, quiet)
}

// Prefill gives an agent that exists and has no ficha (the starter agents of a new company) the ficha of its template,
// registered without a notice: they work as they did. Agents without a template and agents that have one are left alone.
func (s *Service) Prefill(ctx context.Context, org string, a domain.Agent) error {
	if _, _, ok := TemplateDefaults(a); !ok {
		return nil
	}
	return s.OpenFor(ctx, org, a, "system", true)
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

// Recheck re-evaluates an approved agent whose data categories or outside actions changed since (a new connection that
// can send, say). Without a ficha or when nothing changed it does nothing.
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
	now := s.c.Now().UTC()
	action := s.evaluate(&c, d, actor, "changed", false, now)
	c.UpdatedAt = now
	if err := s.c.Store.Put(ctx, org, c); err != nil {
		return c, err
	}
	s.audit(ctx, org, actor, action, c.AgentID, map[string]any{"level": c.Level, "actions": d.Actions, "data": c.Data})
	return c, nil
}

// Save writes the purpose and the data categories and evaluates them: low risk goes live (the leader is told), medium
// and high wait for approval. A rewritten purpose alone does not change the state of an approved ficha. An agent from
// before the ficha keeps working while its first ficha is in review.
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
	reason := "changed"
	if c.Status != StatusApproved {
		reason = "first"
	}
	c.Purpose, c.Data = purpose, data
	d := s.derive(ctx, org, agentID)
	action := s.evaluate(&c, d, actor, reason, false, now)
	c.UpdatedAt = now
	if err := s.c.Store.Put(ctx, org, c); err != nil {
		return View{}, err
	}
	if action == "" {
		action = "agent.intake_saved"
	}
	s.audit(ctx, org, actor, action, agentID, map[string]any{"level": c.Level, "data": data, "status": c.Status, "review_reason": reason})
	return s.viewOf(ctx, org, c, true), nil
}

// Decide answers a ficha. For one in review (medium and high): approve it or send it back with a note; the person who
// hired the agent or wrote the ficha never approves it. For a registration of a low-risk agent (it already works):
// approve = "I saw it" (clears the notice), not approve = send it back with a note (the agent goes back to test only).
// The API checks who may decide each level.
func (s *Service) Decide(ctx context.Context, org, agentID, actor string, approve bool, note string) (View, error) {
	return s.DecideSole(ctx, org, agentID, actor, approve, note, false)
}

// DecideSole is Decide for a caller that knows nobody else could approve this ficha (no other person with Cumplimiento
// or Dirección de negocio): then the person who hired the agent may approve it with a written reason (at least
// MinSelfApprovalNote characters), recorded as a self-approval. As soon as a second eligible person exists the caller
// passes sole=false and the normal rule applies.
func (s *Service) DecideSole(ctx context.Context, org, agentID, actor string, approve bool, note string, sole bool) (View, error) {
	org = s.org(org)
	note = strings.TrimSpace(note)
	c, err := s.c.Store.Get(ctx, org, agentID)
	if err != nil {
		return View{}, err
	}
	registration := c.Status == StatusApproved && c.Registered
	if c.Status != StatusReview && !registration {
		return View{}, invalid("this ficha is not waiting for a decision")
	}
	if !approve && note == "" {
		return View{}, invalid("say what has to be corrected")
	}
	if len([]rune(note)) > 500 {
		return View{}, invalid("the note is too long")
	}
	self := approve && c.Status == StatusReview && actor != "" && (actor == c.CreatedBy || actor == c.SubmittedBy)
	if self && !sole {
		return View{}, ErrSelfApproval
	}
	if self && len([]rune(note)) < MinSelfApprovalNote {
		return View{}, invalid("write why nobody else can approve it (at least %d characters)", MinSelfApprovalNote)
	}
	d := s.derive(ctx, org, agentID)
	now := s.c.Now().UTC()
	lvl, _ := Assess(c.Data, d.Actions)
	switch {
	case approve:
		c.Status, c.Registered, c.Legacy, c.Fingerprint = StatusApproved, false, false, Fingerprint(c.Data, d.Actions)
		c.SelfApproved = self
	default:
		c.Status, c.Registered, c.Fingerprint = StatusReturned, false, ""
	}
	c.Level, c.Route, c.DecidedBy, c.DecidedAt, c.DecisionNote, c.UpdatedAt = lvl, RouteOf(lvl), actor, now, note, now
	if err := s.c.Store.Put(ctx, org, c); err != nil {
		return View{}, err
	}
	action := "agent.intake_approved"
	switch {
	case !approve:
		action = "agent.intake_returned"
	case registration:
		action = "agent.intake_seen"
	case self:
		action = "intake.self_approved_no_other"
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

// DecidesAboutPeople says whether the ficha of the agent declares the category «decisiones sobre personas». It reads the
// stored card (no re-evaluation, no derivation: it runs on every task). An agent without ficha does not declare it; an
// unreadable store answers true (fails closed: the signature of a person costs little, a missed one costs a lot).
func (s *Service) DecidesAboutPeople(ctx context.Context, org, agentID string) bool {
	if s == nil || s.c.Store == nil || agentID == "" {
		return false
	}
	c, err := s.c.Store.Get(ctx, s.org(org), agentID)
	if errors.Is(err, ErrNotFound) {
		return false
	}
	if err != nil {
		return true
	}
	return slices.Contains(c.Data, DataPeopleDecisions)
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
