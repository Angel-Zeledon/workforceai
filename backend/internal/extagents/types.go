// Package extagents is the registry of EXTERNAL agents: the agents a corporation built on other platforms (Copilot
// Studio, Agentforce, Bedrock, Vertex, in-house) that must also pass through us (owner decision 2026-12-07: «todos sus
// agentes pasan por nosotros»). An external agent is registered in a department with an owner, a purpose, the data it
// touches and the outside actions it takes, and it is governed like one of ours:
//
//   - risk and approval reuse the ficha of internal/intake: low risk is a registration the leader of the department
//     looks at, medium and high wait for Cumplimiento / Dirección de negocio (never the person who registered it,
//     unless nobody else could approve);
//   - every call goes through us (Service.Call): kill switch and pause, the rules of the department (the Gate), the
//     budget (a cost per call the administrator sets, so the cost can be charged back to the department), the approval of
//     calls with an effect outside, and an audit record with a summary of what went in and what came out;
//   - the secret that opens the endpoint is sealed (vault.Seal) and never leaves the server.
//
// What comes back from an external agent is untrusted data: callers hand it to our agents delimited, never as
// instructions.
package extagents

import (
	"errors"
	"fmt"
	"slices"
	"strings"
	"time"
	"unicode"

	"aiworkforce/backend/internal/intake"
)

// Kinds of endpoint.
const (
	EndpointA2A     = "a2a"     // an A2A agent (the JSON-RPC endpoint announced by its agent card)
	EndpointMCP     = "mcp"     // an MCP server (a tool of it is called)
	EndpointWebhook = "webhook" // an HTTP endpoint that takes {input} and answers text or JSON
)

// EndpointTypes in the order the screen shows them.
var EndpointTypes = []string{EndpointA2A, EndpointMCP, EndpointWebhook}

// Kinds of authentication of the endpoint.
const (
	AuthNone   = "none"
	AuthBearer = "bearer" // Authorization: Bearer <secret>
	AuthHeader = "header" // <AuthHeader>: <secret>
)

// Modes of a cap: the owner decision 2026-12-07 (at 100 % the service is not cut by default).
const (
	CapWarn    = "warn"
	CapApprove = "approve"
	CapStop    = "stop"
)

// Statuses of a call.
const (
	CallOK       = "ok"
	CallFailed   = "failed"   // the external platform did not answer well
	CallDenied   = "denied"   // our rules stopped it (Reason says which)
	CallPending  = "pending"  // waiting for a person (effect outside, or an amount over a cap)
	CallRejected = "rejected" // a person said no
)

// Reasons of a denial or a hold, as stable codes; the screens write them in words.
const (
	ReasonKilled       = "killed"
	ReasonPaused       = "paused"
	ReasonNotApproved  = "not_approved"
	ReasonRule         = "department_rule"
	ReasonBudgetStop   = "budget_stop"
	ReasonBudgetExcess = "budget_excess"
	ReasonEffect       = "outside_effect"
	ReasonNoSecret     = "no_secret"
	ReasonUnreachable  = "unreachable"
	ReasonBadAnswer    = "bad_answer"
	ReasonRevoked      = "revoked"
	ReasonInputTooLong = "input_too_long"
	ReasonSkillUnknown = "skill_unknown"
	// ReasonIdentity: the calling agent could not get its identity credential (it is paused, retired or revoked), so the
	// call was not sent.
	ReasonIdentity = "agent_identity"
)

// Limits.
const (
	NameMax        = 80
	PlatformMax    = 60
	MaxInput       = 8000
	MaxOutput      = 8000
	SummaryMax     = 300
	MaxCostPerCall = 1000.0
	MaxSkills      = 50
)

// Errors. Kind wraps ErrInvalid / ErrNotFound / ErrForbidden so the API can pick the status.
var (
	// They are the errors of intake (the ficha is the same), so one function of the API maps all of them.
	ErrInvalid     = intake.ErrInvalid
	ErrNotFound    = intake.ErrNotFound
	ErrForbidden   = intake.ErrForbidden
	ErrUnavailable = errors.New("unavailable")
	// ErrSelfApproval: the person who registered the agent (or asked for the call) cannot approve it.
	ErrSelfApproval = fmt.Errorf("%w: nobody approves their own request", ErrForbidden)
)

func invalid(format string, a ...any) error {
	return fmt.Errorf("%w: %s", ErrInvalid, fmt.Sprintf(format, a...))
}

// Skill is something an external agent says it can do (from its agent card or typed by the person).
type Skill struct {
	ID          string   `json:"id"`
	Name        string   `json:"name"`
	Description string   `json:"description"`
	Tags        []string `json:"tags"`
}

// Agent is an external agent as it is stored. Secret is the sealed secret of the endpoint; it never leaves the server.
type Agent struct {
	ID       string `json:"id"`
	OfficeID string `json:"office_id"`
	Name     string `json:"name"`
	Platform string `json:"platform"`
	Purpose  string `json:"purpose"`
	// OwnerID is the person who answers for the agent (a user id); OwnerName is how the screens call them.
	OwnerID   string `json:"owner_id"`
	OwnerName string `json:"owner_name"`

	EndpointType string `json:"endpoint_type"`
	EndpointURL  string `json:"endpoint_url"`
	CardURL      string `json:"card_url"` // the A2A agent card it was imported from ("" when typed)
	// Tool is the MCP tool called (EndpointMCP) or the default skill (EndpointA2A / EndpointWebhook).
	Tool       string `json:"tool"`
	AuthKind   string `json:"auth_kind"`
	AuthHeader string `json:"auth_header"`
	Secret     []byte `json:"-"`

	Data    []string `json:"data"`
	Actions []string `json:"actions"`
	Skills  []Skill  `json:"skills"`

	// The ficha, evaluated with the rules of internal/intake.
	Status       string `json:"status"` // pending | review | returned | approved (the statuses of intake)
	Level        string `json:"level"`
	Route        string `json:"route"`
	Registered   bool   `json:"registered"` // low risk, live, and the leader has not looked at it yet
	SelfApproved bool   `json:"self_approved"`
	Fingerprint  string `json:"-"`
	ReviewReason string `json:"review_reason"`

	// Money: what one call costs the department (set by the administrator), the monthly cap of this agent (0 = none) and
	// what the cap does when it is reached.
	CostPerCallUSD float64 `json:"cost_per_call_usd"`
	MonthlyCapUSD  float64 `json:"monthly_cap_usd"`
	CapMode        string  `json:"cap_mode"`

	// Kill switch and pause.
	Paused   bool      `json:"paused"`
	PausedBy string    `json:"paused_by"`
	Killed   bool      `json:"killed"`
	KilledBy string    `json:"killed_by"`
	KilledAt time.Time `json:"killed_at"`

	CreatedBy    string    `json:"created_by"`
	SubmittedBy  string    `json:"submitted_by"`
	SubmittedAt  time.Time `json:"submitted_at"`
	DecidedBy    string    `json:"decided_by"`
	DecidedAt    time.Time `json:"decided_at"`
	DecisionNote string    `json:"decision_note"`
	CreatedAt    time.Time `json:"created_at"`
	UpdatedAt    time.Time `json:"updated_at"`
}

// Working reports whether calls may reach the agent: approved (or registered) and neither paused nor killed.
func (a Agent) Working() bool { return a.Status == "approved" && !a.Paused && !a.Killed }

// Effect reports whether the agent acts outside (sends, pays, signs, changes records): each of its calls asks a person.
func (a Agent) Effect() bool { return len(a.Actions) > 0 }

// Call is one call through us to an external agent: the record of chargeback and of the audit trail.
type Call struct {
	ID       string `json:"id"`
	ExtID    string `json:"ext_id"`
	OfficeID string `json:"office_id"`
	// Caller is who asked: a person (user id) or one of our agents (agent id); CallerKind says which ("person" | "agent").
	Caller     string `json:"caller"`
	CallerKind string `json:"caller_kind"`
	// OnBehalfOf is the person an agent works for ("" when a person called directly).
	OnBehalfOf string `json:"on_behalf_of"`
	// CallerOffice is the department the caller worked from (the rules of the department are checked again on approval).
	CallerOffice string  `json:"caller_office"`
	Skill        string  `json:"skill"`
	Input        string  `json:"input"`  // summary
	Output       string  `json:"output"` // summary
	Status       string  `json:"status"`
	Reason       string  `json:"reason"`   // the codes that held or denied it, comma separated
	CostUSD      float64 `json:"cost_usd"` // what it was charged to the department (0 unless it was answered)
	Effect       bool    `json:"effect"`
	LatencyMS    int64   `json:"latency_ms"`
	// Payload is the full input kept only while the call waits for a person.
	Payload      string    `json:"-"`
	DecidedBy    string    `json:"decided_by"`
	DecisionNote string    `json:"decision_note"`
	CreatedAt    time.Time `json:"created_at"`
	FinishedAt   time.Time `json:"finished_at"`
}

// Reasons returns the codes of a call.
func (c Call) Reasons() []string {
	if c.Reason == "" {
		return []string{}
	}
	return strings.Split(c.Reason, ",")
}

// Request is what a caller asks for.
type Request struct {
	ExtID string
	Skill string
	Input string
	// Caller and CallerKind: who asks (a person or one of our agents). OnBehalfOf: the person an agent works for.
	Caller     string
	CallerKind string
	OnBehalfOf string
	// CallerOffice is the department of the caller (the office of the agent, or the one the person works from).
	CallerOffice string
}

// Result is what a call answers.
type Result struct {
	Status  string   `json:"status"`
	CallID  string   `json:"call_id"`
	Output  string   `json:"output"`
	Reasons []string `json:"reasons"`
	CostUSD float64  `json:"cost_usd"`
}

// CleanText drops control characters (keeps newlines and tabs) and trims the text.
func CleanText(s string) string {
	return strings.TrimSpace(strings.Map(func(r rune) rune {
		if r == '\n' || r == '\t' {
			return r
		}
		if unicode.IsControl(r) {
			return -1
		}
		return r
	}, s))
}

// Summary shortens a text for the audit trail and the screens.
func Summary(s string, n int) string {
	s = strings.Join(strings.Fields(CleanText(s)), " ")
	if r := []rune(s); len(r) > n {
		return string(r[:n]) + "…"
	}
	return s
}

func addReason(list []string, r string) []string {
	if slices.Contains(list, r) {
		return list
	}
	return append(list, r)
}
