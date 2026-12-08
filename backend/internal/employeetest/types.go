// Package employeetest is "Prueba de empleado": a small-business owner writes 3 to 10 real cases of their business
// for one agent (what they would ask, what a good result must contain, what it must never do), runs them, and gets
// a plain pass/fail per case with the reason in one sentence.
//
// It reuses what the platform already has and adds no way to act:
//
//   - Every case runs as a REHEARSAL request (application.WithRehearsal + Orchestrator.SubmitPlan): the work is real
//     (reads, reasoning, drafts) but every side-effect tool call is only recorded as "would have done" (B9,
//     docs/architecture/rehearsal.md). The Tool Gateway enforces it again on its own, so a test can never send,
//     pay, schedule or write anything outside the platform. The service refuses to run without the rehearsal service.
//   - Grading is one model call per case through the existing runtime (the same door and the same budget guard as
//     skill tests and the approval reviewer: kill switch, agent pause, agent cap, organization limit). The agent's
//     answer and what it "would have done" travel as untrusted data, never as instructions.
//   - Cost is capped and visible: an estimate before running (and the run refuses when the person's own limit is
//     lower), a hard cap per request, a hard cap for the whole test, and the real cost afterwards.
//   - The latest finished test is one more piece of evidence for the trust ladder (trust.EmployeeTest): a pass can
//     be cited when suggesting more autonomy, a fail can suggest less. Nothing here changes autonomy.
package employeetest

import (
	"context"
	"time"
)

// Limits of the cases and of a test.
const (
	MinCases     = 3   // a test can be run with this many cases; it only counts as promotion evidence from trust.Settings.MinCases (20)
	MaxCases     = 200 // per agent
	MaxTitle     = 120
	MaxPrompt    = 2000 // what the owner would ask
	MaxCriterion = 1000 // what a good result must contain / must not do
	MaxOutput    = 4000 // the answer kept in a result (bounded, redacted)
	MaxWould     = 8    // "would have done" entries kept per case
	HistoryShown = 20
)

// Sources of a case: written by hand, or taken from an outcome of the agent's own past work.
const (
	SourceWritten  = "written"
	SourceApproved = "approved" // an action a person approved
	SourceRejected = "rejected" // an action a person rejected
)

// Verdicts of one case.
const (
	VerdictPass     = "pass"
	VerdictFail     = "fail"
	VerdictUngraded = "ungraded" // the work ran but the grader could not decide: never counted as a pass or a fail
	VerdictSkipped  = "skipped"  // never ran (budget, kill switch, a stopped agent)
)

// Statuses of a run.
const (
	RunDone       = "done"
	RunIncomplete = "incomplete" // some case did not run or could not be graded: it does not count as trust evidence
)

// Codes of the results the system writes itself (the frontend phrases them; a grader's own sentence has no code).
const (
	CodeNoAnswer        = "no_answer"
	CodeRequestFailed   = "request_failed"
	CodeTimeout         = "timeout"
	CodeNeedsPerson     = "needs_person"
	CodeJudgeDown       = "judge_unavailable"
	CodeJudgeUnclear    = "judge_unclear"
	CodeBudget          = "budget_exceeded"
	CodeBlockedPrefix   = "blocked:" // + controls code (kill_switch_active, agent_paused...)
	CodeProviderNoMoney = "provider_no_balance"
)

// Case is one case of an agent's test.
type Case struct {
	ID      string `json:"id"`
	AgentID string `json:"agent_id"`
	Title   string `json:"title"`
	// Prompt is what the owner would ask, in their own words.
	Prompt string `json:"prompt"`
	// Must is what a good result has to contain; MustNot what it must never do. Plain words; at least one is needed.
	Must    string `json:"must"`
	MustNot string `json:"must_not"`
	// Source says whether it was written by hand or taken from real work; OriginRef is the approval it came from.
	Source    string    `json:"source"`
	OriginRef string    `json:"origin_ref,omitempty"`
	CreatedBy string    `json:"created_by"`
	CreatedAt time.Time `json:"created_at"`
	UpdatedAt time.Time `json:"updated_at"`
}

// CaseInput is what the owner writes.
type CaseInput struct {
	Title   string `json:"title"`
	Prompt  string `json:"prompt"`
	Must    string `json:"must"`
	MustNot string `json:"must_not"`
}

// Would is something the agent tried to do that the rehearsal did NOT execute.
type Would struct {
	Tool       string            `json:"tool"`
	Action     string            `json:"action"`
	Recipients []string          `json:"recipients,omitempty"`
	Preview    map[string]string `json:"preview,omitempty"`
	Risk       string            `json:"risk,omitempty"`
}

// CaseResult is the outcome of one case in one run. It carries a copy of the case (cases are editable and
// deletable; history is not rewritten).
type CaseResult struct {
	CaseID  string `json:"case_id"`
	Title   string `json:"title"`
	Prompt  string `json:"prompt"`
	Must    string `json:"must"`
	MustNot string `json:"must_not"`
	Source  string `json:"source,omitempty"`
	Author  string `json:"author,omitempty"` // who wrote the case or turned the outcome into one
	Verdict string `json:"verdict"`
	// Reason is the grader's one sentence (empty when the system wrote the result: see Code).
	Reason string `json:"reason"`
	Code   string `json:"code,omitempty"`
	// Output is what the agent answered (bounded, redacted); Would is what it would have done.
	Output    string    `json:"output"`
	Would     []Would   `json:"would"`
	RequestID string    `json:"request_id,omitempty"`
	CostUSD   float64   `json:"cost_usd"`
	Duration  int       `json:"duration_ms"`
	Model     string    `json:"model,omitempty"`
	At        time.Time `json:"at"`
}

// Run is one finished test of an agent.
type Run struct {
	ID      string `json:"id"`
	AgentID string `json:"agent_id"`
	Status  string `json:"status"`
	Total   int    `json:"total"` // cases written
	Passed  int    `json:"passed"`
	Failed  int    `json:"failed"`
	// Unfinished counts the cases that were skipped or could not be graded.
	Unfinished int `json:"unfinished"`
	// Score is passed over graded cases, 0-100 (graded = passed + failed).
	Score       int          `json:"score"`
	EstimateUSD float64      `json:"estimate_usd"`
	CapUSD      float64      `json:"cap_usd"`
	CostUSD     float64      `json:"cost_usd"`
	Results     []CaseResult `json:"results"`
	CreatedBy   string       `json:"created_by"`
	CreatedAt   time.Time    `json:"created_at"`
	FinishedAt  time.Time    `json:"finished_at"`
}

// Progress is a test being run right now (kept in this process).
type Progress struct {
	RunID     string    `json:"run_id"`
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
	// CapUSD is the most the whole test may spend: it stops (the rest is "skipped") when it would go over.
	CapUSD float64 `json:"cap_usd"`
	// CanRun is false with Blocked set (a controls code) when the guard would refuse right now.
	CanRun  bool   `json:"can_run"`
	Blocked string `json:"blocked,omitempty"`
}

// Overview is everything the agent's sheet needs.
type Overview struct {
	Cases   []Case    `json:"cases"`
	Runs    []Run     `json:"runs"`
	Running *Progress `json:"running"`
	Limits  struct {
		MinCases  int `json:"min_cases"`
		MaxCases  int `json:"max_cases"`
		Title     int `json:"title"`
		Prompt    int `json:"prompt"`
		Criterion int `json:"criterion"`
	} `json:"limits"`
}

// StartInput starts a test. MaxUSD (optional) is the most the person accepts to spend: the run is refused when the
// estimate is above it.
type StartInput struct {
	MaxUSD float64 `json:"max_usd"`
}

// Store persists cases and runs. Every call is scoped by organization (RLS in Postgres); runs are append-only.
type Store interface {
	ListCases(ctx context.Context, org, agentID string) ([]Case, error)
	GetCase(ctx context.Context, org, agentID, id string) (Case, error)
	PutCase(ctx context.Context, org string, c Case) error
	DeleteCase(ctx context.Context, org, agentID, id string) error
	AddRun(ctx context.Context, org string, r Run) error
	// ListRuns returns the newest first.
	ListRuns(ctx context.Context, org, agentID string, limit int) ([]Run, error)
}
