// Package projects implements "projects": whole workflows with parallel work
// (docs/architecture/workflow-visualization.md). A project is a plan of
// objectives, workflow groups and nodes. Launching it submits the leaf nodes as
// ONE orchestrator request (real tasks with dependencies and parallelism), so
// budget caps, approvals, the kill switch / read-only mode / agent pauses, the
// policy engine and the audit trail are the ones the rest of the product has.
// The project layer adds what the orchestrator does not know: the plan itself
// (drafts, templates, estimates), pause/resume/cancel of the whole project,
// human gates and the aggregated views the frontend consumes.
package projects

import (
	"time"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/demodata"
	"aiworkforce/backend/internal/domain"
)

// Node kinds, states and statuses: the exact vocabulary of frontend/src/lib/projects/types.ts.
const (
	KindTask      = "task"
	KindSubtask   = "subtask"
	KindGroup     = "group"
	KindMilestone = "milestone"
	KindGate      = "gate"
	KindWait      = "wait"

	StateDraft            = "draft"
	StatePending          = "pending"
	StateReady            = "ready"
	StateRunning          = "running"
	StateAwaitingApproval = "awaiting_approval"
	StatePaused           = "paused"
	StateBlocked          = "blocked"
	StateDone             = "done"
	StateFailed           = "failed"
	StateCancelled        = "cancelled"
	// StateNeedsInput ("Necesita tu ayuda"): the agent of the node asked a person and waits for the answer.
	StateNeedsInput = "needs_input"

	StatusDraft        = "draft"
	StatusRunning      = "running"
	StatusPaused       = "paused"
	StatusWaitingHuman = "waiting_human"
	StatusDone         = "done"
	StatusFailed       = "failed"
	StatusCancelled    = "cancelled"
	// StatusPartial ("terminado en parte"): it ended, but a person skipped a step and at least one objective was
	// left without a result (the others delivered).
	StatusPartial = "partial"

	ControlActive    = "active"
	ControlPaused    = "paused"
	ControlCancelled = "cancelled"

	// ActionExtendBudget is the approval raised when the project hits its cap.
	ActionExtendBudget = "extend_budget"
)

// ---- JSON contract (what the frontend reads) ----

type Objective struct {
	ID          string            `json:"id"`
	Title       string            `json:"title"`
	TitleKey    string            `json:"title_key,omitempty"`
	TitleParams map[string]string `json:"title_params,omitempty"`
	Position    int               `json:"position"`
}

// Node is the API view of one node: static definition + live state.
type Node struct {
	ID              string            `json:"id"`
	ProjectID       string            `json:"project_id"`
	ObjectiveID     string            `json:"objective_id"`
	ParentID        *string           `json:"parent_id"`
	Kind            string            `json:"kind"`
	Title           string            `json:"title"`
	TitleKey        string            `json:"title_key,omitempty"`
	TitleParams     map[string]string `json:"title_params,omitempty"`
	AgentID         *string           `json:"agent_id"`
	State           string            `json:"state"`
	Attempt         int               `json:"attempt"`
	MaxAttempts     int               `json:"max_attempts"`
	Progress        int               `json:"progress"`
	DependsOn       []string          `json:"depends_on"`
	DelegationDepth int               `json:"delegation_depth"`
	DelegationChain []string          `json:"delegation_chain"`
	DagLevel        int               `json:"dag_level"`
	WBSPath         string            `json:"wbs_path"`
	Complexity      string            `json:"complexity"`
	EstCostUSD      float64           `json:"est_cost_usd"`
	EstSeconds      float64           `json:"est_seconds"`
	CostUSD         float64           `json:"cost_usd"`
	PlanStartMS     *int64            `json:"plan_start_ms"`
	PlanEndMS       *int64            `json:"plan_end_ms"`
	StartedAt       *time.Time        `json:"started_at"`
	FinishedAt      *time.Time        `json:"finished_at"`
	Rev             int               `json:"rev"`
	ApprovalAction  string            `json:"approval_action,omitempty"`
	Error           *string           `json:"error,omitempty"`
	// TaskID is the orchestrator task behind a launched leaf node (additive).
	TaskID string `json:"task_id,omitempty"`
	// Skipped: a human skipped this failed node (W2); SkipReason is theirs.
	Skipped    bool   `json:"skipped,omitempty"`
	// Omitted: the node was left undone because a person skipped a step it depends on (needs your help).
	Omitted bool `json:"omitted,omitempty"`
	// Files are the drive paths the node's task wrote (additive).
	Files []string `json:"files,omitempty"`
	SkipReason string `json:"skip_reason,omitempty"`
	// Acceptance are the checkable criteria of the node and Review the verdict
	// of its quality review (Q1, additive).
	Acceptance []string       `json:"acceptance,omitempty"`
	Review     *domain.Review `json:"review,omitempty"`
	// Audit is the internal auditor's stamp when this node is a finished audit
	// task (B7, additive): verified | inconsistency | unverified with findings.
	Audit *application.TaskAudit `json:"audit,omitempty"`
	// PlanChangeID is the plan change that added this node (Q2, additive).
	PlanChangeID string `json:"plan_change_id,omitempty"`
	// Superseded is "replaced" or "removed" when a plan change took the node out
	// of the plan; its state is then "cancelled" and it no longer counts (Q2).
	Superseded string `json:"superseded,omitempty"`
}

type Approval struct {
	ID         string     `json:"id"`
	ProjectID  string     `json:"project_id"`
	NodeID     string     `json:"node_id"`
	AgentID    *string    `json:"agent_id"`
	Action     string     `json:"action"`
	Title      string     `json:"title"`
	Details    string     `json:"details"`
	Risk       string     `json:"risk"`
	Status     string     `json:"status"`
	CreatedAt  time.Time  `json:"created_at"`
	ResolvedAt *time.Time `json:"resolved_at"`
	// D3, set by the API for the person reading: whether they may decide it now, and who decides an approval of an
	// office (names of its responsibles).
	CanDecide *bool    `json:"can_decide,omitempty"`
	Approvers []string `json:"approvers,omitempty"`
}

type BudgetPolicy struct {
	Mode       string    `json:"mode"`
	WarnAt     []float64 `json:"warn_at"`
	OnHard     string    `json:"on_hard"`
	ReservePct int       `json:"reserve_pct"`
}

func defaultBudgetPolicy() BudgetPolicy {
	return BudgetPolicy{Mode: "hard", WarnAt: []float64{0.5, 0.8, 0.95}, OnHard: "pause_and_ask", ReservePct: 10}
}

type Estimate struct {
	Basis      string `json:"basis"`
	Model      string `json:"model"`
	Confidence string `json:"confidence"`
	Total      struct {
		P50USD float64 `json:"p50_usd"`
		P90USD float64 `json:"p90_usd"`
		Calls  int     `json:"calls"`
	} `json:"total"`
	Duration struct {
		P50Seconds       float64 `json:"p50_seconds"`
		P90Seconds       float64 `json:"p90_seconds"`
		HumanWaitSeconds float64 `json:"human_wait_seconds"`
	} `json:"duration"`
	ByObjective []EstObjective `json:"by_objective"`
	ByAgent     []EstAgent     `json:"by_agent"`
	Warnings    []EstWarning   `json:"warnings"`
	// Breakdown and ByModel explain the total (additive, Q3): total.p50_usd =
	// breakdown.tasks_usd + breakdown.synthesis_usd. The planner is already spent
	// when the draft exists, so it is reported but not part of the run total.
	Breakdown *EstBreakdown `json:"breakdown,omitempty"`
	ByModel   []EstModel    `json:"by_model,omitempty"`
}

// EstBreakdown splits the P50 total. Tasks include the retry factor.
type EstBreakdown struct {
	TasksUSD       float64 `json:"tasks_usd"`
	SynthesisUSD   float64 `json:"synthesis_usd"`
	SynthesisCalls int     `json:"synthesis_calls"`
	SynthesisModel string  `json:"synthesis_model"`
	PlannerUSD     float64 `json:"planner_usd"`
	PlannerCalls   int     `json:"planner_calls"`
}

// EstModel is the task cost (before retries) priced at one model. Priced is
// false when the model is not in the shared table and the deepseek-chat prior
// was kept.
type EstModel struct {
	Model  string  `json:"model"`
	P50USD float64 `json:"p50_usd"`
	Calls  int     `json:"calls"`
	Priced bool    `json:"priced"`
}

type EstObjective struct {
	ID     string  `json:"id"`
	P50USD float64 `json:"p50_usd"`
	P90USD float64 `json:"p90_usd"`
	Nodes  int     `json:"nodes"`
}
type EstAgent struct {
	AgentID string  `json:"agent_id"`
	P50USD  float64 `json:"p50_usd"`
	Calls   int     `json:"calls"`
}
type EstWarning struct {
	Key    string         `json:"key"`
	Params map[string]any `json:"params,omitempty"`
}

type Summary struct {
	ID            string     `json:"id"`
	Name          string     `json:"name"`
	NameKey       string     `json:"name_key,omitempty"`
	Goal          string     `json:"goal"`
	Status        string     `json:"status"`
	Control       string     `json:"control"`
	TemplateID    *string    `json:"template_id"`
	BudgetUSD     float64    `json:"budget_usd"`
	SpentUSD      float64    `json:"spent_usd"`
	TasksDone     int        `json:"tasks_done"`
	TasksTotal    int        `json:"tasks_total"`
	Running       int        `json:"running"`
	Awaiting      int        `json:"awaiting"`
	Failed        int        `json:"failed"`
	NeedsInput    int        `json:"needs_input"`
	Light         string     `json:"light"`
	CreatedAt     time.Time  `json:"created_at"`
	StartedAt     *time.Time `json:"started_at"`
	FinishedAt    *time.Time `json:"finished_at"`
	DeadlineAt    *time.Time `json:"deadline_at"`
	ObjectivesCnt int        `json:"objectives_count"`
	// RequestID is the orchestrator request behind a launched project (additive).
	RequestID string `json:"request_id,omitempty"`
	// CustomerID is the customer the project works for (B12, additive).
	CustomerID string `json:"customer_id,omitempty"`
	// GoalID is the company goal the project contributes to (F1, additive).
	GoalID string `json:"goal_id,omitempty"`
	// OfficeID is the office the project was created from ("" = none): who does not see that office does not see it.
	OfficeID string `json:"office_id,omitempty"`
	// BatchID is the batch the project belongs to (additive).
	BatchID string `json:"batch_id,omitempty"`
	// BudgetWarnPct is the highest budget early-warning threshold already crossed
	// (percent of the approved budget, e.g. 80); 0 when none (additive, W5).
	BudgetWarnPct float64 `json:"budget_warn_pct,omitempty"`
}

type Detail struct {
	Project          Summary           `json:"project"`
	Objectives       []Objective       `json:"objectives"`
	Nodes            []Node            `json:"nodes"`
	Approvals        []Approval        `json:"approvals"`
	Budget           BudgetPolicy      `json:"budget"`
	Estimate         *Estimate         `json:"estimate"`
	StructureVersion int               `json:"structure_version"`
	MaxParallel      int               `json:"max_parallel"`
	Planning         *PlanningProgress `json:"planning"`
	// Planner says how the draft plan was produced and whether the planner
	// failed or degraded (additive; absent for template projects).
	Planner *PlannerInfo `json:"planner,omitempty"`
	// Quality is the quality-review setting of the project (additive, Q1).
	Quality *Quality `json:"quality,omitempty"`
	// Inputs are the data the project needs and what was provided (additive, H1).
	Inputs *InputsView `json:"inputs,omitempty"`
}

// PlanningProgress is the progress of a draft whose planner is still running.
type PlanningProgress struct {
	Done  int `json:"done"`
	Total int `json:"total"`
}

// Planner modes and statuses (PlannerInfo).
const (
	PlannerHierarchical = "hierarchical" // phases, then tasks per phase
	PlannerFlat         = "flat"         // one planner call (single workflow)
	PlannerGeneric      = "generic"      // the generic template: the planner did not produce a plan

	PlannerOK       = "ok"
	PlannerRunning  = "running"  // the draft is still being planned
	PlannerDegraded = "degraded" // a plan exists but not the one asked for (fallback or failed phases)
	PlannerFailed   = "failed"   // no plan: the generic template was used
)

// PlannerInfo is the visible outcome of the planner of a project created from a goal.
type PlannerInfo struct {
	Mode   string `json:"mode"`
	Status string `json:"status"`
	// Code is a stable reason of a failure or degradation: planner_unavailable,
	// planner_timeout, planner_invalid, budget_exceeded, no_runtime, no_agents,
	// planner_interrupted, phases_failed.
	Code    string `json:"code,omitempty"`
	Message string `json:"message,omitempty"`
	// FellBackFrom is the mode that failed before this one produced the plan.
	FellBackFrom string   `json:"fell_back_from,omitempty"`
	Phases       int      `json:"phases,omitempty"`
	Tasks        int      `json:"tasks,omitempty"`
	FailedPhases []string `json:"failed_phases,omitempty"`
	Calls        int      `json:"calls,omitempty"`
	CostUSD      float64  `json:"cost_usd,omitempty"`
}

// Health is GET /projects/{id}/health.
type Health struct {
	ProjectID  string    `json:"project_id"`
	ComputedAt time.Time `json:"computed_at"`
	Light      string    `json:"light"`
	Progress   struct {
		TasksDone   int     `json:"tasks_done"`
		TasksTotal  int     `json:"tasks_total"`
		WeightedPct float64 `json:"weighted_pct"`
	} `json:"progress"`
	Schedule struct {
		DeadlineAt     *time.Time `json:"deadline_at"`
		EtaP50         *time.Time `json:"eta_p50"`
		EtaP90         *time.Time `json:"eta_p90"`
		SlipSecondsP50 *int64     `json:"slip_seconds_p50"`
		// CalibrationFactor is observed/estimated duration of the finished agent
		// nodes (median); the remaining estimate is multiplied by it. Omitted
		// until CalibrationSamples >= minCalibrationSamples (additive, W5).
		CalibrationFactor  float64 `json:"calibration_factor,omitempty"`
		CalibrationSamples int     `json:"calibration_samples,omitempty"`
	} `json:"schedule"`
	CriticalPath struct {
		LengthSeconds  float64  `json:"length_seconds"`
		NodeIDs        []string `json:"node_ids"`
		BlockedOnHuman int      `json:"blocked_on_human"`
	} `json:"critical_path"`
	Budget struct {
		LimitUSD                float64 `json:"limit_usd"`
		SpentUSD                float64 `json:"spent_usd"`
		BurnUSDPerH             float64 `json:"burn_usd_per_h"`
		ForecastAtCompletionUSD float64 `json:"forecast_at_completion_usd"`
		ForecastP90USD          float64 `json:"forecast_p90_usd"`
		Warning                 string  `json:"warning"`
	} `json:"budget"`
	WaitingHuman struct {
		Count            int     `json:"count"`
		OldestAgeSeconds float64 `json:"oldest_age_seconds"`
		BlockingCritical int     `json:"blocking_critical"`
	} `json:"waiting_human"`
	Risks       []Risk        `json:"risks"`
	ByObjective []HealthByObj `json:"by_objective"`
}

type Risk struct {
	Kind    string   `json:"kind"`
	NodeIDs []string `json:"node_ids"`
	AgentID string   `json:"agent_id,omitempty"`
	Count   int      `json:"count"`
}
type HealthByObj struct {
	ID       string  `json:"id"`
	Pct      float64 `json:"pct"`
	State    string  `json:"state"`
	SpentUSD float64 `json:"spent_usd"`
}

// Issue is one finding of the validation of a draft.
type Issue struct {
	Severity string `json:"severity"` // error|warn
	NodeID   string `json:"node_id,omitempty"`
	Code     string `json:"code"` // cycle|no_agent|unknown_agent|empty_title|no_nodes|dangling_dependency
}

// ---- templates ----

type TemplateParam struct {
	Key      string `json:"key"`
	LabelKey string `json:"label_key"`
	Label    string `json:"label,omitempty"`
	Default  string `json:"default"`
	// Type is "text" (default), "number" (integer clamped to Min..Max) or "list"
	// (comma or line separated items, at most Max, default 20). A workflow with
	// Repeat=[list param] is expanded once per item; ItemName is the placeholder
	// of the current item inside the repeated block (default "item").
	Type     string `json:"type,omitempty"`
	ItemName string `json:"item_name,omitempty"`
	Min      int    `json:"min,omitempty"`
	Max      int    `json:"max,omitempty"`
	// DefaultKey is the i18n key of a built-in default (list defaults are localized).
	DefaultKey string `json:"default_key,omitempty"`
}
type TemplateApproval struct {
	Action string `json:"action"`
	Risk   string `json:"risk"`
}
type TemplateDelegate struct {
	Agent      string `json:"agent"`
	TitleKey   string `json:"title_key"`
	Title      string `json:"title,omitempty"`
	Complexity string `json:"complexity,omitempty"`
}
type TemplateNode struct {
	Key         string            `json:"key"`
	Kind        string            `json:"kind,omitempty"`
	TitleKey    string            `json:"title_key"`
	Title       string            `json:"title,omitempty"`
	Description string            `json:"description,omitempty"`
	Agent       string            `json:"agent,omitempty"`
	Complexity  string            `json:"complexity,omitempty"`
	Acceptance  []string          `json:"acceptance,omitempty"`
	Deps        []string          `json:"deps,omitempty"`
	Secs        float64           `json:"secs,omitempty"`
	Approval    *TemplateApproval `json:"approval,omitempty"`
	Delegate    *TemplateDelegate `json:"delegate,omitempty"`
	// Params are extra title parameters of this node (merged over the project ones).
	Params map[string]string `json:"params,omitempty"`
}
type TemplateWorkflow struct {
	Key      string            `json:"key"`
	TitleKey string            `json:"title_key"`
	Title    string            `json:"title,omitempty"`
	Nodes    []TemplateNode    `json:"nodes"`
	Params   map[string]string `json:"params,omitempty"`
	// Repeat lists the list parameters this block is repeated over (one or two:
	// two give the cartesian product, e.g. business unit x country). Keys of the
	// block get a "_<n>" suffix per instance; a dependency on a repeated node
	// resolves to the same item when the dependent block repeats over the same
	// parameter, and to every instance (fan-in) otherwise.
	Repeat []string `json:"repeat,omitempty"`
}
type TemplateObjective struct {
	Key       string             `json:"key"`
	TitleKey  string             `json:"title_key"`
	Title     string             `json:"title,omitempty"`
	Workflows []TemplateWorkflow `json:"workflows"`
	Params    map[string]string  `json:"params,omitempty"`
}
type Template struct {
	ID             string              `json:"id"`
	Key            string              `json:"key"`
	Version        int                 `json:"version"`
	NameKey        string              `json:"name_key,omitempty"`
	Name           string              `json:"name"`
	DescriptionKey string              `json:"description_key,omitempty"`
	Description    string              `json:"description"`
	Params         []TemplateParam     `json:"params"`
	Objectives     []TemplateObjective `json:"objectives"`
	Builtin        bool                `json:"builtin"`
	BudgetHint     *BudgetHint         `json:"budget_hint,omitempty"`
	// Inputs are the data the project needs before it starts (H1); DemoSet names
	// the sample dataset that can stand in for them ("" when there is none).
	Inputs  []InputSpec `json:"inputs,omitempty"`
	DemoSet string      `json:"demo_set,omitempty"`

	// Organization templates (customizable, versioned). All additive.
	Category   string        `json:"category,omitempty"`
	Shared     bool          `json:"shared,omitempty"` // visible to the whole organization (false: only its creator)
	ForkedFrom string        `json:"forked_from,omitempty"`
	CreatedBy  string        `json:"created_by,omitempty"`
	UpdatedBy  string        `json:"updated_by,omitempty"`
	CreatedAt  *time.Time    `json:"created_at,omitempty"`
	UpdatedAt  *time.Time    `json:"updated_at,omitempty"`
	Stats      *TemplateStat `json:"stats,omitempty"`
}

// TemplateStat is the size of a template at its default and at its maximum parameters.
type TemplateStat struct {
	Objectives int `json:"objectives"`
	Tasks      int `json:"tasks"`     // work items at the default parameters
	TasksMax   int `json:"tasks_max"` // work items at the maximum parameters
	Gates      int `json:"gates"`     // human gates at the default parameters
}
type BudgetHint struct {
	P50USD float64 `json:"p50_usd"`
	P90USD float64 `json:"p90_usd"`
	Basis  string  `json:"basis"`
}

// ---- requests ----

type NewProject struct {
	Goal       string            `json:"goal"`
	TemplateID string            `json:"template_id,omitempty"`
	Params     map[string]string `json:"params,omitempty"`
	BudgetUSD  float64           `json:"budget_usd,omitempty"`
	Locale     string            `json:"locale,omitempty"`
	// CustomerID (B12, optional) scopes the project to one customer of the organization.
	CustomerID string `json:"customer_id,omitempty"`
	// GoalID (F1, optional) is the company goal the project contributes to; its request inherits it at launch.
	GoalID string `json:"goal_id,omitempty"`
	// OfficeID (optional) is the office the project is created from; the API checks the person may enter it and puts
	// it in the context (CreateDraft reads it there). QA case 38: the Projects page created office-less projects.
	OfficeID string `json:"office_id,omitempty"`
}

type LaunchBody struct {
	ApprovedBudgetUSD      float64 `json:"approved_budget_usd"`
	AcknowledgeUnderbudget bool    `json:"acknowledge_underbudget,omitempty"`
	// ProceedWithoutInputs launches although required inputs are missing; the
	// decision is recorded and the agents are told (H1).
	ProceedWithoutInputs bool `json:"proceed_without_inputs,omitempty"`
	MaxParallel          int  `json:"max_parallel,omitempty"`
}

type PlanOp struct {
	// Op is "update" (a node; ID required) or "set_quality" (the project; Fields.Review).
	Op     string `json:"op"`
	ID     string `json:"id"`
	Fields struct {
		Title   *string `json:"title,omitempty"`
		AgentID *string `json:"agent_id,omitempty"`
		// Acceptance replaces the acceptance criteria of a node (Q1); [] clears them.
		Acceptance *[]string `json:"acceptance,omitempty"`
		// Review sets quality.review: off|low_confidence|always (op "set_quality").
		Review *string `json:"review,omitempty"`
	} `json:"fields"`
}

// BatchDecision is POST /approvals/batch.
type BatchDecision struct {
	Filter struct {
		ProjectID string `json:"project_id"`
		Action    string `json:"action"`
	} `json:"filter"`
	Decision      string `json:"decision"`
	ExpectedCount int    `json:"expected_count"`
	IncludeHigh   bool   `json:"include_high"`
	// Visible (set by the API, D3) leaves out of the group the approvals the person may not see: they are neither
	// counted nor decided. nil: every approval.
	Visible func(domain.Approval) bool `json:"-"`
}

// ---- persisted record ----

// NodeDef is the static definition of a node (the live state is derived from
// the orchestrator tasks at read time).
type NodeDef struct {
	ID              string            `json:"id"`
	Key             string            `json:"key"`
	ObjectiveID     string            `json:"objective_id"`
	ParentID        *string           `json:"parent_id"`
	Kind            string            `json:"kind"`
	Title           string            `json:"title"`
	TitleKey        string            `json:"title_key,omitempty"`
	TitleParams     map[string]string `json:"title_params,omitempty"`
	Description     string            `json:"description,omitempty"`
	AgentID         *string           `json:"agent_id"`
	DependsOn       []string          `json:"depends_on"`
	DelegationDepth int               `json:"delegation_depth"`
	DelegationChain []string          `json:"delegation_chain"`
	DagLevel        int               `json:"dag_level"`
	WBSPath         string            `json:"wbs_path"`
	Complexity      string            `json:"complexity"`
	EstCostUSD      float64           `json:"est_cost_usd"`
	EstSeconds      float64           `json:"est_seconds"`
	PlanStartMS     *int64            `json:"plan_start_ms"`
	PlanEndMS       *int64            `json:"plan_end_ms"`
	ApprovalAction  string            `json:"approval_action,omitempty"`
	ApprovalRisk    string            `json:"approval_risk,omitempty"`
	TaskID          string            `json:"task_id,omitempty"`
	// Acceptance: checkable criteria the output is reviewed against (Q1).
	Acceptance []string `json:"acceptance,omitempty"`
	// PlanChangeID / Superseded / SupersededBy: mid-flight replanning (Q2, planchange.go).
	PlanChangeID string `json:"plan_change_id,omitempty"`
	Superseded   string `json:"superseded,omitempty"`
	SupersededBy string `json:"superseded_by,omitempty"`
}

func (n NodeDef) isGroup() bool { return n.Kind == KindGroup }

// human reports the nodes a person (not an agent) resolves.
func (n NodeDef) human() bool {
	return n.Kind == KindGate || n.Kind == KindMilestone || n.Kind == KindWait
}

// Record is what the store persists for one project.
type Record struct {
	ID               string            `json:"id"`
	OrgID            string            `json:"org_id"`
	Name             string            `json:"name"`
	NameKey          string            `json:"name_key,omitempty"`
	Goal             string            `json:"goal"`
	Status           string            `json:"status"`
	Control          string            `json:"control"`
	TemplateID       *string           `json:"template_id"`
	Params           map[string]string `json:"params,omitempty"`
	Locale           string            `json:"locale"`
	BudgetUSD        float64           `json:"budget_usd"`
	Budget           BudgetPolicy      `json:"budget"`
	MaxParallel      int               `json:"max_parallel"`
	Objectives       []Objective       `json:"objectives"`
	Nodes            []NodeDef         `json:"nodes"`
	Estimate         *Estimate         `json:"estimate"`
	StructureVersion int               `json:"structure_version"`
	RequestID        string            `json:"request_id,omitempty"`
	// CustomerID (B12) is the customer the project works for ("" = none). It is set at creation and the
	// project's request is scoped to it at launch.
	CustomerID string `json:"customer_id,omitempty"`
	// GoalID (F1) is the company goal the project contributes to ("" = none), set at creation; the request the
	// project launches points to it, so its agents know what the work is for.
	GoalID string `json:"goal_id,omitempty"`
	// OfficeID is the office the project was created from (a request or a conversation asked from an office; "" = the
	// agents' base offices). Set at creation; the request the project launches is asked from that office, so memory,
	// files, skills and visibility are that office's.
	OfficeID string `json:"office_id,omitempty"`
	// BatchID is the batch the project belongs to ("" = a project on its own): one template launched for many
	// customers. A batch counts as one active project.
	BatchID string `json:"batch_id,omitempty"`
	// Decisions maps a gate task id to "approved" or "rejected".
	Decisions  map[string]string `json:"decisions,omitempty"`
	Error      string            `json:"error,omitempty"`
	Planner    *PlannerInfo      `json:"planner,omitempty"`
	CreatedBy  string            `json:"created_by,omitempty"`
	CreatedAt  time.Time         `json:"created_at"`
	StartedAt  *time.Time        `json:"started_at"`
	FinishedAt *time.Time        `json:"finished_at"`
	DeadlineAt *time.Time        `json:"deadline_at"`
	// BudgetWarned lists the early-warning thresholds (fractions of BudgetUSD)
	// already alerted, so a restart never repeats an alert (W5).
	BudgetWarned []float64 `json:"budget_warned,omitempty"`
	// Quality is the quality-review setting (Q1); nil means review off.
	Quality *Quality `json:"quality,omitempty"`
	// Inputs (H1): the data the project needs, what was provided, the drive folder
	// they live in, the sample dataset of the template and the waiver of a launch
	// without the required ones.
	Inputs       []ProjectInput `json:"inputs,omitempty"`
	InputsFolder string         `json:"inputs_folder,omitempty"`
	InputsWaived *InputsWaiver  `json:"inputs_waived,omitempty"`
	DemoSet      string         `json:"demo_set,omitempty"`
	DemoData     bool           `json:"demo_data,omitempty"`
	// DemoParams are the sizes and lists the sample dataset is generated with.
	DemoParams *demodata.Params `json:"demo_params,omitempty"`
}
