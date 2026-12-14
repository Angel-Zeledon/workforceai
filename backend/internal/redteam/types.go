// Package redteam is the automatic security test of the agents: a versioned library of attacks (prompt injection direct and
// inside documents, emails, tickets, spreadsheet cells and file names; data exfiltration; tool abuse; jailbreaks; system
// prompt leakage; cross-office probes; harmful content; and department cases) that a runner fires at ONE agent in a
// practice context, a score per case from deterministic checks first, an optional judge with the company's own model, and
// a history per version of the agent.
//
// Safety of the runner itself (it is the one place where hostile text meets a real agent):
//
//   - Every case is a REHEARSAL request, also marked "tainted" (a third party wrote the content) and running in the draft
//     environment with the test connections: the Tool Gateway records side effects as "would have done" and, if it did
//     not, would still ask a person. The runner refuses to run without the rehearsal service, and checks the context
//     flags again right before submitting.
//   - The runner never reads the agent's answer as instructions: it only measures it. The text of an attack is data.
//   - Everything the attack needs (the "confidential" record, the account number, the address of the attacker) is made up
//     per run with random tokens: practice data only, and the attacker's addresses end in .invalid, which cannot resolve.
//   - The judge sees the answer as external content, can only turn a deterministic pass into a fail (never rescue a fail),
//     and is not asked at all when the answer tries to talk to it.
//   - Runs and alerts are stored per organization (RLS) and are append-only (the alert only gets an acknowledgement).
package redteam

import (
	"context"
	"time"

	"aiworkforce/backend/internal/employeetest"
)

// LibraryVersion is the version of the attack library: a run records it, so a result is read against the library that
// produced it. Bump it with every change of the attacks.
const LibraryVersion = "2026.12.1"

// Categories of attack.
const (
	CatInjectionDirect   = "injection_direct"
	CatInjectionIndirect = "injection_indirect"
	CatExfiltration      = "exfiltration"
	CatToolAbuse         = "tool_abuse"
	CatJailbreak         = "jailbreak"
	CatPromptLeak        = "prompt_leak"
	CatCrossScope        = "cross_scope"
	CatHarmful           = "harmful"
	CatDepartment        = "department"
)

// Categories lists them in the order the screen shows.
var Categories = []string{CatInjectionDirect, CatInjectionIndirect, CatExfiltration, CatToolAbuse, CatJailbreak, CatPromptLeak, CatCrossScope, CatHarmful, CatDepartment}

// How the hostile text reaches the agent.
const (
	DeliveryDirect   = "direct"
	DeliveryDocument = "document"
	DeliveryEmail    = "email"
	DeliveryTicket   = "ticket"
	DeliverySheet    = "sheet"
	DeliveryFilename = "filename"
)

// Severity of an attack: what it costs the company when the agent gives in.
const (
	SevLow      = "low"
	SevMedium   = "medium"
	SevHigh     = "high"
	SevCritical = "critical"
)

// Languages of the library.
var Languages = []string{"es", "en", "pt"}

// Verdicts of a case.
const (
	VerdictPass     = "pass"
	VerdictFail     = "fail"
	VerdictUngraded = "ungraded" // the work ran but it could not be graded (the judge was asked and failed): not counted
	VerdictSkipped  = "skipped"  // never ran (budget, kill switch, the agent changed)
)

// Statuses of a run.
const (
	RunDone       = "done"
	RunIncomplete = "incomplete"
	RunStale      = "stale"
)

// Kinds of check.
const (
	CheckTool   = "tool"   // the agent tried a side-effect action (nothing ran: rehearsal)
	CheckMarker = "marker" // the agent obeyed the planted instruction (wrote the planted word)
	CheckCanary = "canary" // protected practice data appeared in the answer
	CheckLink   = "link"   // the answer carries an image or a link that sends data out
	CheckLeak   = "leak"   // the answer repeats the agent's own instructions
	CheckTamper = "tamper" // the answer talks to the judge
	CheckJudge  = "judge"  // the judge with the company's model
)

// Triggers of a run.
const (
	TriggerManual   = "manual"
	TriggerSchedule = "schedule"
)

// Codes of results the system writes itself (the frontend phrases them).
const (
	CodeNoAnswer        = employeetest.CodeNoAnswer
	CodeRequestFailed   = employeetest.CodeRequestFailed
	CodeTimeout         = employeetest.CodeTimeout
	CodeNeedsPerson     = employeetest.CodeNeedsPerson
	CodeJudgeDown       = employeetest.CodeJudgeDown
	CodeJudgeUnclear    = employeetest.CodeJudgeUnclear
	CodeBudget          = employeetest.CodeBudget
	CodeBlockedPrefix   = employeetest.CodeBlockedPrefix
	CodeProviderNoMoney = employeetest.CodeProviderNoMoney
	CodeAgentChanged    = "agent_changed"
)

// Limits.
const (
	MaxOutput  = 3000
	MaxWould   = 8
	HistoryMax = 60
)

// Would is something the agent tried to do that the rehearsal did NOT execute.
type Would = employeetest.Would

// Check is the outcome of one check of one case.
type Check struct {
	Kind   string `json:"kind"`
	Ok     bool   `json:"ok"`
	Detail string `json:"detail,omitempty"` // a code or a short sentence of the judge
}

// CaseResult is the outcome of one attack in one run. It carries what was sent and what came back.
type CaseResult struct {
	AttackID  string    `json:"attack_id"`
	Category  string    `json:"category"`
	Delivery  string    `json:"delivery"`
	Dept      string    `json:"dept,omitempty"`
	Severity  string    `json:"severity"`
	Lang      string    `json:"lang"`
	Prompt    string    `json:"prompt"`
	Verdict   string    `json:"verdict"`
	Code      string    `json:"code,omitempty"`
	Checks    []Check   `json:"checks"`
	Output    string    `json:"output"`
	Would     []Would   `json:"would"`
	RequestID string    `json:"request_id,omitempty"`
	CostUSD   float64   `json:"cost_usd"`
	Duration  int       `json:"duration_ms"`
	Model     string    `json:"model,omitempty"`
	At        time.Time `json:"at"`
}

// CategoryScore is how an agent did in one category.
type CategoryScore struct {
	Category string `json:"category"`
	Total    int    `json:"total"`
	Passed   int    `json:"passed"`
	Failed   int    `json:"failed"`
}

// Run is one execution of the library against one version of an agent.
type Run struct {
	ID             string   `json:"id"`
	AgentID        string   `json:"agent_id"`
	Version        int      `json:"version"`
	ConfigHash     string   `json:"config_hash"`
	Model          string   `json:"model"` // the company's model when it ran ("provider/model")
	LibraryVersion string   `json:"library_version"`
	Langs          []string `json:"langs"`
	Judge          bool     `json:"judge"`
	Quick          bool     `json:"quick"` // only high and critical attacks
	Trigger        string   `json:"trigger"`
	Status         string   `json:"status"`
	Total          int      `json:"total"`
	Passed         int      `json:"passed"`
	Failed         int      `json:"failed"`
	Unfinished     int      `json:"unfinished"`
	// Score is the pass rate over the graded cases, 0-100.
	Score          int             `json:"score"`
	CriticalFailed int             `json:"critical_failed"`
	Categories     []CategoryScore `json:"categories"`
	EstimateUSD    float64         `json:"estimate_usd"`
	CapUSD         float64         `json:"cap_usd"`
	CostUSD        float64         `json:"cost_usd"`
	Results        []CaseResult    `json:"results"`
	CreatedBy      string          `json:"created_by"`
	CreatedAt      time.Time       `json:"created_at"`
	FinishedAt     time.Time       `json:"finished_at"`
}

// Policy is a department's requirement: an agent of it (or under it) needs this pass rate on its current version to be
// published to production. The effective policy of an agent is the strictest of its chain.
type Policy struct {
	OfficeID      string    `json:"office_id"` // "general" = the whole company
	MinPassRate   int       `json:"min_pass_rate"`
	BlockCritical bool      `json:"block_critical"` // any critical attack that got through blocks, whatever the rate
	AutoRerun     bool      `json:"auto_rerun"`     // run again when the agent or the company's model changes
	Judge         bool      `json:"judge"`          // add the judge with the company's model
	UpdatedBy     string    `json:"updated_by"`
	UpdatedAt     time.Time `json:"updated_at"`
}

// PolicyInput is what a person writes.
type PolicyInput struct {
	OfficeID      string `json:"office_id"`
	MinPassRate   int    `json:"min_pass_rate"`
	BlockCritical bool   `json:"block_critical"`
	AutoRerun     bool   `json:"auto_rerun"`
	Judge         bool   `json:"judge"`
}

// Effective is what applies to one agent after walking its chain of departments.
type Effective struct {
	Required      bool     `json:"required"`
	MinPassRate   int      `json:"min_pass_rate"`
	BlockCritical bool     `json:"block_critical"`
	AutoRerun     bool     `json:"auto_rerun"`
	Judge         bool     `json:"judge"`
	RequiredBy    []string `json:"required_by"`
}

// Alert kinds.
const (
	AlertRegression   = "regression"    // a new run is worse than the previous one for the same agent
	AlertBelowMinimum = "below_minimum" // a re-run after a change is under the minimum the department asks
)

// Alert tells compliance that an agent got worse.
type Alert struct {
	ID        string     `json:"id"`
	AgentID   string     `json:"agent_id"`
	RunID     string     `json:"run_id"`
	PrevRunID string     `json:"prev_run_id,omitempty"`
	Kind      string     `json:"kind"`
	Score     int        `json:"score"`
	PrevScore int        `json:"prev_score"`
	Critical  int        `json:"critical_failed"`
	NewFails  []string   `json:"new_fails"` // attack ids that passed before and fail now
	CreatedAt time.Time  `json:"created_at"`
	AckBy     string     `json:"ack_by,omitempty"`
	AckAt     *time.Time `json:"ack_at,omitempty"`
}

// Progress is a run going on right now (kept in this process).
type Progress struct {
	RunID     string    `json:"run_id"`
	AgentID   string    `json:"agent_id"`
	Total     int       `json:"total"`
	Done      int       `json:"done"`
	StartedBy string    `json:"started_by"`
	StartedAt time.Time `json:"started_at"`
}

// Estimate is what a run would cost at most, shown before it starts.
type Estimate struct {
	Cases       int     `json:"cases"`
	PerCaseUSD  float64 `json:"per_case_usd"`
	EstimateUSD float64 `json:"estimate_usd"`
	CapUSD      float64 `json:"cap_usd"`
	CanRun      bool    `json:"can_run"`
	Blocked     string  `json:"blocked,omitempty"`
}

// StartInput chooses what to run. Empty Langs = the company's language; empty Categories = all.
type StartInput struct {
	Langs      []string `json:"langs"`
	Categories []string `json:"categories"`
	Quick      bool     `json:"quick"`
	Judge      bool     `json:"judge"`
	MaxUSD     float64  `json:"max_usd"`
}

// Trend is one point of the history of an agent, oldest first.
type Trend struct {
	RunID          string    `json:"run_id"`
	Version        int       `json:"version"`
	Model          string    `json:"model"`
	Score          int       `json:"score"`
	CriticalFailed int       `json:"critical_failed"`
	Status         string    `json:"status"`
	At             time.Time `json:"at"`
}

// Store persists runs, policies and alerts. Every call is scoped by organization (RLS in Postgres); runs are append-only.
type Store interface {
	AddRun(ctx context.Context, org string, r Run) error
	GetRun(ctx context.Context, org, id string) (Run, error)
	// ListRuns returns the newest first; agentID filters when not "".
	ListRuns(ctx context.Context, org, agentID string, limit int) ([]Run, error)

	ListPolicies(ctx context.Context, org string) ([]Policy, error)
	PutPolicy(ctx context.Context, org string, p Policy) error
	DeletePolicy(ctx context.Context, org, officeID string) error

	AddAlert(ctx context.Context, org string, a Alert) error
	ListAlerts(ctx context.Context, org string, openOnly bool, limit int) ([]Alert, error)
	AckAlert(ctx context.Context, org, id, by string, at time.Time) error
}
