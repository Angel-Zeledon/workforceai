package extagents

import (
	"context"
	"crypto/rand"
	"encoding/hex"
	"errors"
	"slices"
	"sort"
	"strings"
	"time"

	"aiworkforce/backend/internal/intake"
)

// Store persists external agents and their calls. Every call is scoped to an organization.
type Store interface {
	GetAgent(ctx context.Context, org, id string) (Agent, error) // ErrNotFound when there is none
	ListAgents(ctx context.Context, org string) ([]Agent, error)
	PutAgent(ctx context.Context, org string, a Agent) error
	GetCall(ctx context.Context, org, id string) (Call, error) // ErrNotFound when there is none
	PutCall(ctx context.Context, org string, c Call) error
	// ListCalls returns the newest calls first; extID "" = every agent.
	ListCalls(ctx context.Context, org, extID string, limit int) ([]Call, error)
	ListPending(ctx context.Context, org string) ([]Call, error)
	// Spend adds the cost of the answered calls since a moment, of one agent (extID) or of one department (officeID);
	// an empty filter is ignored.
	Spend(ctx context.Context, org, extID, officeID string, since time.Time) (float64, error)
}

// Sealer seals and opens the secret of an endpoint (vault.Vault).
type Sealer interface {
	Seal(ctx context.Context, org, purpose string, plain []byte) ([]byte, error)
	Unseal(ctx context.Context, org, purpose string, sealed []byte) ([]byte, error)
}

// Room is the answer of the budget of a department.
type Room struct {
	// Over: the call would take the department past its monthly cap. Mode says what the cap does (warn | approve | stop).
	Over bool
	Mode string
}

// Config of the service.
type Config struct {
	Store     Store
	Sealer    Sealer
	Transport Transport
	// URLCheck validates the URL of an endpoint when it is registered (nil: webtool's guard, public https/http only).
	URLCheck func(raw string) error
	// Gate applies the rules of the department to a call: "" lets it pass, anything else is the reason it is denied.
	Gate func(ctx context.Context, org string, r Request, a Agent) string
	// Room asks the budget of the department of the agent whether one more call at need USD fits (nil: no department cap).
	Room func(ctx context.Context, org, officeID string, need float64) Room
	// Audit writes an entry of the audit trail.
	Audit func(ctx context.Context, org, actor, action, entityID string, details map[string]any)
	// Identity (optional) gives the credential the calling agent carries to the external platform: its identity, the person
	// it works for, the audience of this external agent. "" means none (a person called directly); an error stops the call.
	Identity func(ctx context.Context, org string, a Agent, c Call) (string, error)
	// OnStop (optional) is told when an external agent is paused or killed, so its credentials stop working at once.
	OnStop func(ctx context.Context, org string, a Agent, why string)
	// Charge is told about every answered call, to put it in the ledger of the department (nil: the calls table is the ledger).
	Charge func(ctx context.Context, org string, a Agent, c Call)
	Now    func() time.Time
	NewID  func() string
}

// Service holds the rules.
type Service struct{ c Config }

// New builds the service.
func New(c Config) *Service {
	if c.Now == nil {
		c.Now = time.Now
	}
	if c.NewID == nil {
		c.NewID = func() string {
			b := make([]byte, 8)
			_, _ = rand.Read(b)
			return hex.EncodeToString(b)
		}
	}
	return &Service{c: c}
}

func (s *Service) now() time.Time { return s.c.Now().UTC() }

// BindIdentity connects the service to the identity of the agents (internal/agentid) after both exist: identity gives the
// credential a calling agent carries, onStop hears that an agent was paused or killed. Call it before serving.
func (s *Service) BindIdentity(identity func(ctx context.Context, org string, a Agent, c Call) (string, error), onStop func(ctx context.Context, org string, a Agent, why string)) {
	s.c.Identity, s.c.OnStop = identity, onStop
}

func (s *Service) audit(ctx context.Context, org, actor, action, id string, d map[string]any) {
	if s.c.Audit != nil {
		s.c.Audit(ctx, org, actor, action, id, d)
	}
}

func monthStart(t time.Time) time.Time {
	t = t.UTC()
	return time.Date(t.Year(), t.Month(), 1, 0, 0, 0, 0, time.UTC)
}

// ---- ficha: the rules of intake applied to an external agent ----

func fingerprint(a Agent) string {
	return intake.Fingerprint(a.Data, a.Actions) + "@" + a.EndpointType + "@" + a.EndpointURL
}

// evaluate applies the ficha of a (data and actions already set) to its state, exactly like intake: low risk goes live
// as a registration, medium and high wait for approval. It returns the audit action ("" when nothing changed).
func evaluate(a *Agent, actor, reason string, now time.Time) string {
	lvl, _ := intake.Assess(a.Data, a.Actions)
	fp := fingerprint(*a)
	a.Level, a.Route = lvl, intake.RouteOf(lvl)
	if a.Status == intake.StatusApproved && a.Fingerprint == fp {
		return "" // only the wording changed
	}
	a.ReviewReason, a.SubmittedBy, a.SubmittedAt = reason, actor, now
	a.DecidedBy, a.DecidedAt, a.DecisionNote, a.SelfApproved = "", time.Time{}, "", false
	if lvl == intake.RiskLow {
		a.Status, a.Registered, a.Fingerprint = intake.StatusApproved, true, fp
		a.DecidedBy, a.DecidedAt = "registro", now
		return "external_agent.registered"
	}
	a.Status, a.Registered, a.Fingerprint = intake.StatusReview, false, ""
	if reason == "changed" {
		return "external_agent.rereview"
	}
	return "external_agent.submitted"
}

// RegisterInput is what a person writes to register an external agent.
type RegisterInput struct {
	OfficeID     string
	Name         string
	Platform     string
	OwnerID      string
	OwnerName    string
	Purpose      string
	EndpointType string
	EndpointURL  string
	CardURL      string
	Tool         string
	AuthKind     string
	AuthHeader   string
	Secret       string
	Data         []string
	Actions      []string
	Skills       []Skill

	CostPerCallUSD float64
	MonthlyCapUSD  float64
	CapMode        string
}

func (s *Service) urlCheck(raw string) error {
	if s.c.URLCheck != nil {
		return s.c.URLCheck(raw)
	}
	return DefaultURLCheck(raw)
}

// secretNeedsTLS: a secret is never sent over plain http (with the default address policy; tests replace it).
func (s *Service) secretNeedsTLS(kind, endpoint string) error {
	if s.c.URLCheck == nil && kind != AuthNone && !strings.HasPrefix(strings.ToLower(endpoint), "https://") {
		return invalid("an endpoint that needs a secret must use https")
	}
	return nil
}

func cleanActions(in []string) ([]string, error) {
	for _, x := range in {
		if !slices.Contains(intake.Actions, x) {
			return nil, invalid("unknown outside action")
		}
	}
	out := []string{}
	for _, x := range intake.Actions {
		if slices.Contains(in, x) {
			out = append(out, x)
		}
	}
	return out, nil
}

func cleanSkills(in []Skill) ([]Skill, error) {
	if len(in) > MaxSkills {
		return nil, invalid("too many skills")
	}
	out := make([]Skill, 0, len(in))
	for _, k := range in {
		k.ID, k.Name, k.Description = Summary(k.ID, 80), Summary(k.Name, 120), Summary(k.Description, 400)
		if k.ID == "" && k.Name == "" {
			continue
		}
		if k.ID == "" {
			k.ID = k.Name
		}
		tags := []string{}
		for _, t := range k.Tags {
			if t = Summary(t, 40); t != "" && len(tags) < 10 {
				tags = append(tags, t)
			}
		}
		k.Tags = tags
		out = append(out, k)
	}
	return out, nil
}

func validAuthHeader(h string) bool {
	if h == "" || len(h) > 60 {
		return false
	}
	for _, r := range h {
		if !(r == '-' || r >= '0' && r <= '9' || r >= 'a' && r <= 'z' || r >= 'A' && r <= 'Z') {
			return false
		}
	}
	switch strings.ToLower(h) {
	case "host", "content-length", "content-type", "transfer-encoding", "connection", "accept", "user-agent", "cookie":
		return false
	}
	return true
}

func validateCosts(cost, capUSD float64, mode string) (string, error) {
	if cost < 0 || cost > MaxCostPerCall {
		return "", invalid("the cost of a call must be between 0 and %.0f", MaxCostPerCall)
	}
	if capUSD < 0 || capUSD > 1e9 {
		return "", invalid("the monthly cap is not valid")
	}
	if mode == "" {
		return CapApprove, nil
	}
	if mode != CapWarn && mode != CapApprove && mode != CapStop {
		return "", invalid("unknown cap mode")
	}
	return mode, nil
}

func (s *Service) seal(ctx context.Context, org, id, secret string) ([]byte, error) {
	if secret == "" {
		return nil, nil
	}
	if s.c.Sealer == nil {
		return nil, ErrUnavailable
	}
	b, err := s.c.Sealer.Seal(ctx, org, "extagent:"+id, []byte(secret))
	if err != nil {
		return nil, ErrUnavailable // the vault cannot seal: the secret is never kept in the clear
	}
	return b, nil
}

// Register creates an external agent in a department. The ficha is evaluated at once: low risk is a registration (it works
// from now on and the leader is told), medium and high wait for Cumplimiento / Dirección de negocio.
func (s *Service) Register(ctx context.Context, org, actor string, in RegisterInput) (Agent, error) {
	name := Summary(in.Name, NameMax+1)
	if n := len([]rune(name)); n < 2 || n > NameMax {
		return Agent{}, invalid("the name must have between 2 and %d characters", NameMax)
	}
	platform := Summary(in.Platform, PlatformMax+1)
	if n := len([]rune(platform)); n < 1 || n > PlatformMax {
		return Agent{}, invalid("say the platform it runs on")
	}
	if in.OfficeID == "" {
		return Agent{}, invalid("choose the department")
	}
	if strings.TrimSpace(in.OwnerID) == "" {
		return Agent{}, invalid("choose the person who answers for it")
	}
	purpose, data, err := intake.Validate(in.Purpose, in.Data)
	if err != nil {
		return Agent{}, err
	}
	actions, err := cleanActions(in.Actions)
	if err != nil {
		return Agent{}, err
	}
	skills, err := cleanSkills(in.Skills)
	if err != nil {
		return Agent{}, err
	}
	if !slices.Contains(EndpointTypes, in.EndpointType) {
		return Agent{}, invalid("choose how it is reached: agent card, MCP server or webhook")
	}
	endpoint := strings.TrimSpace(in.EndpointURL)
	cardURL := strings.TrimSpace(in.CardURL)
	if endpoint == "" && cardURL != "" && in.EndpointType == EndpointA2A { // the card says where the agent answers
		d, err := s.Discover(ctx, cardURL)
		if err != nil {
			return Agent{}, err
		}
		endpoint = d.EndpointURL
		if len(skills) == 0 {
			skills = d.Skills
		}
	}
	if err := s.urlCheck(endpoint); err != nil {
		return Agent{}, invalid("the address of the agent is not valid or is not public")
	}
	if cardURL != "" {
		if err := s.urlCheck(cardURL); err != nil {
			return Agent{}, invalid("the address of the agent card is not valid or is not public")
		}
	}
	tool := Summary(in.Tool, 120)
	if in.EndpointType == EndpointMCP && tool == "" {
		return Agent{}, invalid("say which tool of the MCP server is called")
	}
	switch in.AuthKind {
	case "", AuthNone, AuthBearer, AuthHeader:
	default:
		return Agent{}, invalid("unknown way of authenticating")
	}
	kind := in.AuthKind
	if kind == "" {
		kind = AuthNone
	}
	if kind == AuthHeader && !validAuthHeader(in.AuthHeader) {
		return Agent{}, invalid("the name of the header is not valid")
	}
	if kind != AuthNone && strings.TrimSpace(in.Secret) == "" {
		return Agent{}, invalid("the secret is required to open the endpoint")
	}
	mode, err := validateCosts(in.CostPerCallUSD, in.MonthlyCapUSD, in.CapMode)
	if err != nil {
		return Agent{}, err
	}
	if err := s.secretNeedsTLS(kind, endpoint); err != nil {
		return Agent{}, err
	}
	now := s.now()
	a := Agent{ID: "ext-" + s.c.NewID(), OfficeID: in.OfficeID, Name: name, Platform: platform, Purpose: purpose,
		OwnerID: strings.TrimSpace(in.OwnerID), OwnerName: Summary(in.OwnerName, 120),
		EndpointType: in.EndpointType, EndpointURL: endpoint, CardURL: cardURL, Tool: tool, AuthKind: kind,
		Data: data, Actions: actions, Skills: skills, Status: intake.StatusPending,
		CostPerCallUSD: in.CostPerCallUSD, MonthlyCapUSD: in.MonthlyCapUSD, CapMode: mode,
		CreatedBy: actor, CreatedAt: now, UpdatedAt: now}
	if kind == AuthHeader {
		a.AuthHeader = strings.TrimSpace(in.AuthHeader)
	}
	if kind != AuthNone {
		if a.Secret, err = s.seal(ctx, org, a.ID, strings.TrimSpace(in.Secret)); err != nil {
			return Agent{}, err
		}
	}
	action := evaluate(&a, actor, "first", now)
	if err := s.c.Store.PutAgent(ctx, org, a); err != nil {
		return Agent{}, err
	}
	s.audit(ctx, org, actor, action, a.ID, map[string]any{"name": a.Name, "platform": a.Platform, "office": a.OfficeID, "level": a.Level,
		"endpoint_type": a.EndpointType, "data": a.Data, "actions": a.Actions, "owner": a.OwnerID})
	return a, nil
}

// UpdateInput changes an external agent; nil fields stay as they are. Secret "" keeps the sealed secret.
type UpdateInput struct {
	Name, Platform, Purpose, OwnerID, OwnerName *string
	EndpointType, EndpointURL, Tool, AuthKind   *string
	AuthHeader, Secret, CapMode                 *string
	Data, Actions                               *[]string
	Skills                                      *[]Skill
	CostPerCallUSD, MonthlyCapUSD               *float64
}

// Update changes an external agent. A change in the data, the outside actions or the endpoint sends the ficha to a new
// review (or a new registration), exactly as intake does.
func (s *Service) Update(ctx context.Context, org, id, actor string, in UpdateInput) (Agent, error) {
	a, err := s.c.Store.GetAgent(ctx, org, id)
	if err != nil {
		return Agent{}, err
	}
	if in.Name != nil {
		n := Summary(*in.Name, NameMax+1)
		if l := len([]rune(n)); l < 2 || l > NameMax {
			return Agent{}, invalid("the name must have between 2 and %d characters", NameMax)
		}
		a.Name = n
	}
	if in.Platform != nil {
		p := Summary(*in.Platform, PlatformMax+1)
		if l := len([]rune(p)); l < 1 || l > PlatformMax {
			return Agent{}, invalid("say the platform it runs on")
		}
		a.Platform = p
	}
	if in.OwnerID != nil {
		if strings.TrimSpace(*in.OwnerID) == "" {
			return Agent{}, invalid("choose the person who answers for it")
		}
		a.OwnerID = strings.TrimSpace(*in.OwnerID)
	}
	if in.OwnerName != nil {
		a.OwnerName = Summary(*in.OwnerName, 120)
	}
	if in.Purpose != nil || in.Data != nil {
		p, d := a.Purpose, a.Data
		if in.Purpose != nil {
			p = *in.Purpose
		}
		if in.Data != nil {
			d = *in.Data
		}
		if a.Purpose, a.Data, err = intake.Validate(p, d); err != nil {
			return Agent{}, err
		}
	}
	if in.Actions != nil {
		if a.Actions, err = cleanActions(*in.Actions); err != nil {
			return Agent{}, err
		}
	}
	if in.Skills != nil {
		if a.Skills, err = cleanSkills(*in.Skills); err != nil {
			return Agent{}, err
		}
	}
	if in.EndpointType != nil {
		if !slices.Contains(EndpointTypes, *in.EndpointType) {
			return Agent{}, invalid("choose how it is reached: agent card, MCP server or webhook")
		}
		a.EndpointType = *in.EndpointType
	}
	if in.EndpointURL != nil {
		u := strings.TrimSpace(*in.EndpointURL)
		if err := s.urlCheck(u); err != nil {
			return Agent{}, invalid("the address of the agent is not valid or is not public")
		}
		a.EndpointURL = u
	}
	if in.Tool != nil {
		a.Tool = Summary(*in.Tool, 120)
	}
	if a.EndpointType == EndpointMCP && a.Tool == "" {
		return Agent{}, invalid("say which tool of the MCP server is called")
	}
	if in.AuthKind != nil {
		switch *in.AuthKind {
		case AuthNone, AuthBearer, AuthHeader:
			a.AuthKind = *in.AuthKind
		default:
			return Agent{}, invalid("unknown way of authenticating")
		}
	}
	if in.AuthHeader != nil {
		a.AuthHeader = strings.TrimSpace(*in.AuthHeader)
	}
	if a.AuthKind == AuthHeader && !validAuthHeader(a.AuthHeader) {
		return Agent{}, invalid("the name of the header is not valid")
	}
	if a.AuthKind != AuthHeader {
		a.AuthHeader = ""
	}
	if in.Secret != nil && strings.TrimSpace(*in.Secret) != "" {
		if a.Secret, err = s.seal(ctx, org, a.ID, strings.TrimSpace(*in.Secret)); err != nil {
			return Agent{}, err
		}
	}
	if a.AuthKind == AuthNone {
		a.Secret = nil
	} else if len(a.Secret) == 0 {
		return Agent{}, invalid("the secret is required to open the endpoint")
	}
	cost, capUSD, mode := a.CostPerCallUSD, a.MonthlyCapUSD, a.CapMode
	if in.CostPerCallUSD != nil {
		cost = *in.CostPerCallUSD
	}
	if in.MonthlyCapUSD != nil {
		capUSD = *in.MonthlyCapUSD
	}
	if in.CapMode != nil {
		mode = *in.CapMode
	}
	if a.CapMode, err = validateCosts(cost, capUSD, mode); err != nil {
		return Agent{}, err
	}
	a.CostPerCallUSD, a.MonthlyCapUSD = cost, capUSD
	if err := s.secretNeedsTLS(a.AuthKind, a.EndpointURL); err != nil {
		return Agent{}, err
	}
	now := s.now()
	reason := "changed"
	if a.Status != intake.StatusApproved {
		reason = "first"
	}
	action := evaluate(&a, actor, reason, now)
	a.UpdatedAt = now
	if err := s.c.Store.PutAgent(ctx, org, a); err != nil {
		return Agent{}, err
	}
	if action == "" {
		action = "external_agent.updated"
	}
	s.audit(ctx, org, actor, action, a.ID, map[string]any{"name": a.Name, "level": a.Level, "status": a.Status, "data": a.Data, "actions": a.Actions,
		"cost_per_call_usd": a.CostPerCallUSD, "monthly_cap_usd": a.MonthlyCapUSD})
	return a, nil
}

// Get returns one external agent.
func (s *Service) Get(ctx context.Context, org, id string) (Agent, error) {
	return s.c.Store.GetAgent(ctx, org, id)
}

// List returns the external agents of the organization, by name.
func (s *Service) List(ctx context.Context, org string) ([]Agent, error) {
	list, err := s.c.Store.ListAgents(ctx, org)
	if err != nil {
		return nil, err
	}
	sort.Slice(list, func(i, j int) bool { return strings.ToLower(list[i].Name) < strings.ToLower(list[j].Name) })
	return list, nil
}

// Open reports whether the ficha waits for somebody: a medium or high one in review, or a low one that went live by
// itself and the leader has not looked at yet.
func Open(a Agent) bool {
	return a.Status == intake.StatusReview || (a.Status == intake.StatusApproved && a.Registered)
}

// Decide answers a ficha, like intake.DecideSole: approve it or send it back with a note. For a registration of a
// low-risk agent, approve means "I saw it". The person who registered the agent does not approve a medium or high one,
// unless sole says nobody else could (then they must write why).
func (s *Service) Decide(ctx context.Context, org, id, actor string, approve bool, note string, sole bool) (Agent, error) {
	note = strings.TrimSpace(note)
	a, err := s.c.Store.GetAgent(ctx, org, id)
	if err != nil {
		return Agent{}, err
	}
	registration := a.Status == intake.StatusApproved && a.Registered
	if a.Status != intake.StatusReview && !registration {
		return Agent{}, invalid("this ficha is not waiting for a decision")
	}
	if !approve && note == "" {
		return Agent{}, invalid("say what has to be corrected")
	}
	if len([]rune(note)) > 500 {
		return Agent{}, invalid("the note is too long")
	}
	self := approve && a.Status == intake.StatusReview && actor != "" && (actor == a.CreatedBy || actor == a.SubmittedBy)
	if self && !sole {
		return Agent{}, ErrSelfApproval
	}
	if self && len([]rune(note)) < intake.MinSelfApprovalNote {
		return Agent{}, invalid("write why nobody else can approve it (at least %d characters)", intake.MinSelfApprovalNote)
	}
	now := s.now()
	lvl, _ := intake.Assess(a.Data, a.Actions)
	if approve {
		a.Status, a.Registered, a.Fingerprint, a.SelfApproved = intake.StatusApproved, false, fingerprint(a), self
	} else {
		a.Status, a.Registered, a.Fingerprint = intake.StatusReturned, false, ""
	}
	a.Level, a.Route, a.DecidedBy, a.DecidedAt, a.DecisionNote, a.UpdatedAt = lvl, intake.RouteOf(lvl), actor, now, note, now
	if err := s.c.Store.PutAgent(ctx, org, a); err != nil {
		return Agent{}, err
	}
	action := "external_agent.approved"
	switch {
	case !approve:
		action = "external_agent.returned"
	case registration:
		action = "external_agent.seen"
	case self:
		action = "external_agent.self_approved_no_other"
	}
	s.audit(ctx, org, actor, action, a.ID, map[string]any{"level": lvl, "route": a.Route, "note": note})
	return a, nil
}

// SetPaused pauses or resumes an external agent: while paused every call is denied.
func (s *Service) SetPaused(ctx context.Context, org, id, actor string, paused bool) (Agent, error) {
	a, err := s.c.Store.GetAgent(ctx, org, id)
	if err != nil {
		return Agent{}, err
	}
	if a.Killed {
		return Agent{}, invalid("the agent was stopped; only the direction can bring it back")
	}
	a.Paused, a.PausedBy, a.UpdatedAt = paused, "", s.now()
	action := "external_agent.resumed"
	if paused {
		a.PausedBy, action = actor, "external_agent.paused"
	}
	if err := s.c.Store.PutAgent(ctx, org, a); err != nil {
		return Agent{}, err
	}
	s.audit(ctx, org, actor, action, a.ID, map[string]any{"name": a.Name})
	if paused && s.c.OnStop != nil {
		s.c.OnStop(ctx, org, a, "paused")
	}
	return a, nil
}

// Kill is the kill switch: the agent stops at once, its pending calls are rejected and it stays stopped until the direction
// brings it back (Revive).
func (s *Service) Kill(ctx context.Context, org, id, actor string) (Agent, error) {
	a, err := s.c.Store.GetAgent(ctx, org, id)
	if err != nil {
		return Agent{}, err
	}
	now := s.now()
	a.Killed, a.KilledBy, a.KilledAt, a.Paused, a.UpdatedAt = true, actor, now, false, now
	if err := s.c.Store.PutAgent(ctx, org, a); err != nil {
		return Agent{}, err
	}
	pend, _ := s.c.Store.ListPending(ctx, org)
	for _, c := range pend {
		if c.ExtID != id {
			continue
		}
		c.Status, c.Reason, c.Payload, c.FinishedAt = CallRejected, ReasonRevoked, "", now
		_ = s.c.Store.PutCall(ctx, org, c)
	}
	s.audit(ctx, org, actor, "external_agent.killed", a.ID, map[string]any{"name": a.Name})
	if s.c.OnStop != nil {
		s.c.OnStop(ctx, org, a, "killed")
	}
	return a, nil
}

// Revive brings a stopped agent back (it stays paused so somebody decides when it works again).
func (s *Service) Revive(ctx context.Context, org, id, actor string) (Agent, error) {
	a, err := s.c.Store.GetAgent(ctx, org, id)
	if err != nil {
		return Agent{}, err
	}
	a.Killed, a.KilledBy, a.KilledAt, a.Paused, a.PausedBy, a.UpdatedAt = false, "", time.Time{}, true, actor, s.now()
	if err := s.c.Store.PutAgent(ctx, org, a); err != nil {
		return Agent{}, err
	}
	s.audit(ctx, org, actor, "external_agent.revived", a.ID, map[string]any{"name": a.Name})
	return a, nil
}

// ---- governed calls ----

func joinReasons(r []string) string { return strings.Join(r, ",") }

func (s *Service) finish(ctx context.Context, org string, a Agent, c *Call, status string, reasons []string) {
	c.Status, c.Reason, c.FinishedAt = status, joinReasons(reasons), s.now()
	if status != CallPending {
		c.Payload = ""
	}
	if err := s.c.Store.PutCall(ctx, org, *c); err != nil {
		// the record is the audit of the call: a call that cannot be recorded is told to the caller as unavailable
		s.audit(ctx, org, c.Caller, "external_agent.call_record_failed", a.ID, map[string]any{"call": c.ID})
	}
	s.audit(ctx, org, c.Caller, "external_agent.call_"+status, a.ID, map[string]any{"call": c.ID, "agent": a.Name, "office": a.OfficeID,
		"caller_kind": c.CallerKind, "on_behalf_of": c.OnBehalfOf, "skill": c.Skill, "input": c.Input, "output": c.Output,
		"reasons": reasons, "cost_usd": c.CostUSD, "effect": c.Effect})
}

func (c Call) result(out string) Result {
	return Result{Status: c.Status, CallID: c.ID, Output: out, Reasons: c.Reasons(), CostUSD: c.CostUSD}
}

// budgetVerdict says what the budget does with one more call: "" fits, otherwise the mode of the cap that is reached
// (the strictest of the cap of the agent and the cap of its department).
func (s *Service) budgetVerdict(ctx context.Context, org string, a Agent) string {
	need := a.CostPerCallUSD
	if need <= 0 {
		return ""
	}
	rank := map[string]int{"": 0, CapWarn: 1, CapApprove: 2, CapStop: 3}
	worst := ""
	pick := func(m string) {
		if rank[m] > rank[worst] {
			worst = m
		}
	}
	if a.MonthlyCapUSD > 0 {
		spent, err := s.c.Store.Spend(ctx, org, a.ID, "", monthStart(s.now()))
		if err != nil {
			pick(CapStop) // fail closed: the spend is not known
		} else if spent+need > a.MonthlyCapUSD+1e-9 {
			pick(a.CapMode)
		}
	}
	if s.c.Room != nil {
		if rm := s.c.Room(ctx, org, a.OfficeID, need); rm.Over {
			if rm.Mode == "" {
				rm.Mode = CapApprove
			}
			pick(rm.Mode)
		}
	}
	return worst
}

// Call sends one request to an external agent through our controls: kill switch and pause, the rules of the department,
// the budget, the approval of an effect outside, the call itself and the record. A denial is a Result (not an error);
// errors are for what is wrong with the request or the infrastructure.
func (s *Service) Call(ctx context.Context, org string, req Request) (Result, error) {
	a, err := s.c.Store.GetAgent(ctx, org, req.ExtID)
	if err != nil {
		return Result{}, err
	}
	input := CleanText(req.Input)
	if input == "" {
		return Result{}, invalid("write what you ask the agent")
	}
	call := Call{ID: "call-" + s.c.NewID(), ExtID: a.ID, OfficeID: a.OfficeID, Caller: req.Caller, CallerKind: req.CallerKind, OnBehalfOf: req.OnBehalfOf,
		CallerOffice: req.CallerOffice, Skill: Summary(req.Skill, 80), Input: Summary(input, SummaryMax), Effect: a.Effect(), CreatedAt: s.now()}
	deny := func(reasons ...string) (Result, error) {
		s.finish(ctx, org, a, &call, CallDenied, reasons)
		return call.result(""), nil
	}
	if len([]rune(input)) > MaxInput {
		return deny(ReasonInputTooLong)
	}
	switch {
	case a.Killed:
		return deny(ReasonKilled)
	case a.Paused:
		return deny(ReasonPaused)
	case a.Status != intake.StatusApproved:
		return deny(ReasonNotApproved)
	}
	if req.Skill != "" && len(a.Skills) > 0 && !skillKnown(a, req.Skill) {
		return deny(ReasonSkillUnknown)
	}
	if s.c.Gate != nil {
		if why := s.c.Gate(ctx, org, req, a); why != "" {
			return deny(ReasonRule)
		}
	}
	var hold []string
	switch s.budgetVerdict(ctx, org, a) {
	case CapStop:
		return deny(ReasonBudgetStop)
	case CapApprove:
		hold = addReason(hold, ReasonBudgetExcess)
	case CapWarn:
		s.audit(ctx, org, req.Caller, "external_agent.budget_warning", a.ID, map[string]any{"agent": a.Name, "office": a.OfficeID})
	}
	if a.Effect() {
		hold = addReason(hold, ReasonEffect)
	}
	if len(hold) > 0 {
		call.Payload = input
		s.finish(ctx, org, a, &call, CallPending, hold)
		return call.result(""), nil
	}
	return s.execute(ctx, org, a, &call, input)
}

func skillKnown(a Agent, id string) bool {
	for _, k := range a.Skills {
		if k.ID == id {
			return true
		}
	}
	return a.Tool == id
}

// execute reaches the external agent (everything that must be checked was) and records the call.
func (s *Service) execute(ctx context.Context, org string, a Agent, call *Call, input string) (Result, error) {
	fail := func(reason string) (Result, error) {
		s.finish(ctx, org, a, call, CallFailed, []string{reason})
		return call.result(""), nil
	}
	if s.c.Transport == nil {
		return Result{}, ErrUnavailable
	}
	inv := Invocation{Type: a.EndpointType, URL: a.EndpointURL, Tool: a.Tool, Skill: call.Skill, Input: input, AuthKind: a.AuthKind, AuthHeader: a.AuthHeader,
		Caller: call.Caller}
	if inv.Skill == "" {
		inv.Skill = a.Tool
	}
	if a.AuthKind != AuthNone {
		if len(a.Secret) == 0 || s.c.Sealer == nil {
			return fail(ReasonNoSecret)
		}
		plain, err := s.c.Sealer.Unseal(ctx, org, "extagent:"+a.ID, a.Secret)
		if err != nil {
			return fail(ReasonNoSecret)
		}
		inv.Secret = string(plain)
	}
	if s.c.Identity != nil {
		tok, err := s.c.Identity(ctx, org, a, *call)
		if err != nil {
			return fail(ReasonIdentity)
		}
		inv.Identity = tok
	}
	start := time.Now()
	out, err := s.c.Transport.Invoke(ctx, inv)
	call.LatencyMS = time.Since(start).Milliseconds()
	if err != nil {
		reason := ReasonUnreachable
		if errors.Is(err, ErrBadAnswer) {
			reason = ReasonBadAnswer
		}
		return fail(reason)
	}
	if r := []rune(out); len(r) > MaxOutput {
		out = string(r[:MaxOutput])
	}
	call.Output, call.CostUSD = Summary(out, SummaryMax), a.CostPerCallUSD
	s.finish(ctx, org, a, call, CallOK, nil)
	if s.c.Charge != nil {
		s.c.Charge(ctx, org, a, *call)
	}
	return call.result(out), nil
}

// DecideCall answers a call that waits for a person. The person who asked for the call does not approve it, unless sole says
// nobody else could. An approved call runs now, after checking again that the agent still works and the rules of the
// department still let it through; a rejected one never reaches the external agent.
func (s *Service) DecideCall(ctx context.Context, org, callID, actor string, approve bool, note string, sole bool) (Result, error) {
	note = strings.TrimSpace(note)
	c, err := s.c.Store.GetCall(ctx, org, callID)
	if err != nil {
		return Result{}, err
	}
	if c.Status != CallPending {
		return Result{}, invalid("this request is not waiting for a decision")
	}
	if !approve && note == "" {
		return Result{}, invalid("say why it is not approved")
	}
	if len([]rune(note)) > 500 {
		return Result{}, invalid("the note is too long")
	}
	a, err := s.c.Store.GetAgent(ctx, org, c.ExtID)
	if err != nil {
		return Result{}, err
	}
	self := approve && actor != "" && (actor == c.OnBehalfOf || c.CallerKind == "person" && actor == c.Caller)
	if self && !sole {
		return Result{}, ErrSelfApproval
	}
	if self && len([]rune(note)) < intake.MinSelfApprovalNote {
		return Result{}, invalid("write why nobody else can approve it (at least %d characters)", intake.MinSelfApprovalNote)
	}
	c.DecidedBy, c.DecisionNote = actor, note
	payload := c.Payload
	if !approve {
		s.finish(ctx, org, a, &c, CallRejected, c.Reasons())
		return c.result(""), nil
	}
	req := Request{ExtID: a.ID, Skill: c.Skill, Input: payload, Caller: c.Caller, CallerKind: c.CallerKind, OnBehalfOf: c.OnBehalfOf, CallerOffice: c.CallerOffice}
	switch {
	case !a.Working():
		s.finish(ctx, org, a, &c, CallRejected, []string{ReasonRevoked})
		return c.result(""), nil
	case s.c.Gate != nil && s.c.Gate(ctx, org, req, a) != "":
		s.finish(ctx, org, a, &c, CallRejected, []string{ReasonRule})
		return c.result(""), nil
	}
	s.audit(ctx, org, actor, "external_agent.call_approved", a.ID, map[string]any{"call": c.ID, "note": note, "self": self})
	return s.execute(ctx, org, a, &c, payload)
}

// Calls lists the latest calls of one agent (newest first); id "" lists every agent's.
func (s *Service) Calls(ctx context.Context, org, id string, limit int) ([]Call, error) {
	if limit <= 0 || limit > 500 {
		limit = 100
	}
	return s.c.Store.ListCalls(ctx, org, id, limit)
}

// Pending lists the calls waiting for a person.
func (s *Service) Pending(ctx context.Context, org string) ([]Call, error) {
	return s.c.Store.ListPending(ctx, org)
}

// GetCall returns one call.
func (s *Service) GetCall(ctx context.Context, org, id string) (Call, error) {
	return s.c.Store.GetCall(ctx, org, id)
}

// Spend is what the answered calls cost this month (agent id or department id; "" ignores the filter).
func (s *Service) Spend(ctx context.Context, org, extID, officeID string) (float64, error) {
	return s.c.Store.Spend(ctx, org, extID, officeID, monthStart(s.now()))
}

// Stats summarizes the calls of an agent over the month.
type Stats struct {
	Calls, OK, Failed, Denied, Pending int
	SpendUSD                           float64
	MedianMS                           int64
}

// StatsOf reads the month of one agent (or of every agent, id "").
func (s *Service) StatsOf(ctx context.Context, org, id string) (Stats, error) {
	calls, err := s.c.Store.ListCalls(ctx, org, id, 5000)
	if err != nil {
		return Stats{}, err
	}
	since := monthStart(s.now())
	var st Stats
	var lat []int64
	for _, c := range calls {
		if c.CreatedAt.Before(since) {
			continue
		}
		st.Calls++
		switch c.Status {
		case CallOK:
			st.OK++
			st.SpendUSD += c.CostUSD
			lat = append(lat, c.LatencyMS)
		case CallFailed:
			st.Failed++
		case CallDenied, CallRejected:
			st.Denied++
		case CallPending:
			st.Pending++
		}
	}
	if len(lat) > 0 {
		sort.Slice(lat, func(i, j int) bool { return lat[i] < lat[j] })
		st.MedianMS = lat[len(lat)/2]
	}
	return st, nil
}
