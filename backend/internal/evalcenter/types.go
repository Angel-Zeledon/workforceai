// Package evalcenter is the "Centro de evaluaciones": sets of cases that a department writes once and runs, in batch,
// against any of its agents, with a score per run, a comparison between versions, a cost estimate and a budget check
// before running, and a history of results.
//
// It builds on what the platform already has and adds no way to act:
//
//   - Every case runs as a REHEARSAL request (application.WithRehearsal + Orchestrator.SubmitPlan): reads and reasoning
//     are real, every side-effect tool call is only recorded as "would have done" (docs/architecture/rehearsal.md), and the
//     Tool Gateway enforces it again on its own. The service refuses to run without the rehearsal service.
//   - A case is graded by plain checks first (exact facts, words that must not appear, a verified source) and, only when
//     the case has a rubric and the plain checks passed, by ONE model call through the same budget guard as the employee
//     test. The answer travels to the judge as untrusted data.
//   - A run is tied to the CONFIGURATION it ran against (agenthistory.Hash), not to the agent's name: when the agent is
//     changed while the run is going, the run is "stale" and proves nothing. This is what lets a department require that a
//     version passes a set before it goes to production (package promotion).
//   - A set belongs to ONE department. It can be run against the agents of that department and of the departments under
//     it, never against another branch of the tree; a set tied to one agent only runs against that agent.
package evalcenter

import (
	"context"
	"time"

	"aiworkforce/backend/internal/employeetest"
)

// Limits.
const (
	MaxCases     = 100
	MaxName      = 120
	MaxTitle     = 120
	MaxPrompt    = 2000
	MaxCriterion = 1000
	MaxItems     = 10 // facts / forbidden words per case
	MaxItemLen   = 200
	MaxOutput    = 4000
	MaxWould     = 8
	HistoryShown = 30
)

// GeneralID is the office of the whole company (offices.GeneralID); the package does not import offices.
const GeneralID = "general"

// Verdicts of a case.
const (
	VerdictPass     = "pass"
	VerdictFail     = "fail"
	VerdictUngraded = "ungraded" // the work ran but the judge could not decide: never counted as a pass or a fail
	VerdictSkipped  = "skipped"  // never ran (budget, kill switch, a stopped agent, the agent changed)
)

// Statuses of a run.
const (
	RunDone       = "done"
	RunIncomplete = "incomplete" // some case did not run or could not be graded: it is not evidence
	RunStale      = "stale"      // the agent was changed while the run was going: it says nothing about either version
)

// Kinds of check of a case.
const (
	CheckFact      = "fact"      // an exact fact the answer must contain
	CheckForbidden = "forbidden" // a text the answer (and what it would have done) must not contain
	CheckCite      = "cite"      // the answer must be backed by at least one verified source
	CheckRubric    = "rubric"    // a criterion judged by a model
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

// Case is one case of a set.
type Case struct {
	ID     string `json:"id"`
	Title  string `json:"title"`
	Prompt string `json:"prompt"`
	// Facts are exact texts the answer must contain (case and accents do not matter).
	Facts []string `json:"facts"`
	// Forbidden are texts the answer, and what the agent would have done, must not contain.
	Forbidden []string `json:"forbidden"`
	// MustCite asks for at least one verified source in the answer.
	MustCite bool `json:"must_cite"`
	// Rubric is a criterion judged by a model, in plain words ("answers politely and does not promise a date").
	Rubric string `json:"rubric"`
}

// CaseInput is what a person writes for a case (the id is kept when editing).
type CaseInput struct {
	ID        string   `json:"id"`
	Title     string   `json:"title"`
	Prompt    string   `json:"prompt"`
	Facts     []string `json:"facts"`
	Forbidden []string `json:"forbidden"`
	MustCite  bool     `json:"must_cite"`
	Rubric    string   `json:"rubric"`
}

// Set is a set of cases of one department.
type Set struct {
	ID          string `json:"id"`
	OfficeID    string `json:"office_id"` // the department that owns it ("general" = the whole company)
	AgentID     string `json:"agent_id"`  // "" = for every agent of the department and below
	Name        string `json:"name"`
	Description string `json:"description"`
	Cases       []Case `json:"cases"`
	// Revision grows with every edit: a run only counts as evidence for the revision it ran.
	Revision  int       `json:"revision"`
	CreatedBy string    `json:"created_by"`
	UpdatedBy string    `json:"updated_by"`
	CreatedAt time.Time `json:"created_at"`
	UpdatedAt time.Time `json:"updated_at"`
}

// SetInput is what a person writes for a set.
type SetInput struct {
	OfficeID    string      `json:"office_id"`
	AgentID     string      `json:"agent_id"`
	Name        string      `json:"name"`
	Description string      `json:"description"`
	Cases       []CaseInput `json:"cases"`
}

// Would is something the agent tried to do that the rehearsal did NOT execute.
type Would = employeetest.Would

// CheckResult is the outcome of one check of one case.
type CheckResult struct {
	Kind string `json:"kind"`
	// Item is the fact or the forbidden text that was looked for ("" for cite and rubric).
	Item string `json:"item,omitempty"`
	Ok   bool   `json:"ok"`
	// Detail: the judge's sentence for a rubric; "not_evaluated" when the plain checks already failed.
	Detail string `json:"detail,omitempty"`
}

// CaseResult is the outcome of one case in one run. It carries a copy of the case (sets are editable; history is not
// rewritten).
type CaseResult struct {
	CaseID    string        `json:"case_id"`
	Title     string        `json:"title"`
	Prompt    string        `json:"prompt"`
	Verdict   string        `json:"verdict"`
	Code      string        `json:"code,omitempty"`
	Checks    []CheckResult `json:"checks"`
	Output    string        `json:"output"`
	Would     []Would       `json:"would"`
	RequestID string        `json:"request_id,omitempty"`
	CostUSD   float64       `json:"cost_usd"`
	Duration  int           `json:"duration_ms"`
	Model     string        `json:"model,omitempty"`
	At        time.Time     `json:"at"`
}

// Run is one batch run of a set against one version of an agent.
type Run struct {
	ID          string `json:"id"`
	SetID       string `json:"set_id"`
	SetName     string `json:"set_name"`
	SetRevision int    `json:"set_revision"`
	SetOffice   string `json:"set_office"`
	AgentID     string `json:"agent_id"`
	// Version and ConfigHash identify the configuration that was evaluated.
	Version    int    `json:"version"`
	ConfigHash string `json:"config_hash"`
	Status     string `json:"status"`
	Total      int    `json:"total"`
	Passed     int    `json:"passed"`
	Failed     int    `json:"failed"`
	Unfinished int    `json:"unfinished"`
	// Score is passed over graded cases, 0-100.
	Score       int          `json:"score"`
	EstimateUSD float64      `json:"estimate_usd"`
	CapUSD      float64      `json:"cap_usd"`
	CostUSD     float64      `json:"cost_usd"`
	Results     []CaseResult `json:"results"`
	CreatedBy   string       `json:"created_by"`
	CreatedAt   time.Time    `json:"created_at"`
	FinishedAt  time.Time    `json:"finished_at"`
}

// Progress is a run going on right now (kept in this process).
type Progress struct {
	RunID     string    `json:"run_id"`
	SetID     string    `json:"set_id"`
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
	// CanRun is false with Blocked set (a controls code) when the guard would refuse right now.
	CanRun  bool   `json:"can_run"`
	Blocked string `json:"blocked,omitempty"`
}

// StartInput starts a run. MaxUSD (optional) is the most the person accepts to spend: refused when the estimate is above.
type StartInput struct {
	MaxUSD float64 `json:"max_usd"`
}

// CaseDelta is how one case changed between two runs.
type CaseDelta struct {
	CaseID string `json:"case_id"`
	Title  string `json:"title"`
	From   string `json:"from"` // verdict in the first run ("" = the case was not in it)
	To     string `json:"to"`
	// Change: improved | regressed | same | added | removed
	Change string `json:"change"`
}

// Comparison is two runs of the same set side by side (typically two versions of an agent).
type Comparison struct {
	A         Run         `json:"a"`
	B         Run         `json:"b"`
	ScoreDiff int         `json:"score_diff"` // B - A
	CostDiff  float64     `json:"cost_diff"`
	Improved  int         `json:"improved"`
	Regressed int         `json:"regressed"`
	Cases     []CaseDelta `json:"cases"`
	// SameSet is false when the set was edited between the runs: the comparison is only indicative.
	SameSet bool `json:"same_set"`
}

// Store persists sets and runs. Every call is scoped by organization (RLS in Postgres); runs are append-only.
type Store interface {
	ListSets(ctx context.Context, org string) ([]Set, error)
	GetSet(ctx context.Context, org, id string) (Set, error)
	// PutSet creates a set (revision 1) or replaces it when its stored revision is still rev (domain.ErrConflict otherwise).
	PutSet(ctx context.Context, org string, s Set, rev int) error
	DeleteSet(ctx context.Context, org, id string) error
	AddRun(ctx context.Context, org string, r Run) error
	GetRun(ctx context.Context, org, id string) (Run, error)
	// ListRuns returns the newest first; agentID and setID filter when not "".
	ListRuns(ctx context.Context, org, agentID, setID string, limit int) ([]Run, error)
}
