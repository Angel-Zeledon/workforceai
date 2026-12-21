// Package application holds the use cases: orchestrator, scheduler and approvals.
package application

import (
	"context"
	"time"

	"aiworkforce/backend/internal/domain"
)

// Store is the persistence port. Every method is scoped by org id.
type Store interface {
	// Seed upserts the organization and inserts missing agents (idempotent).
	Seed(ctx context.Context, org domain.Organization, agents []domain.Agent) error
	// Reset removes execution data and sets agents back to idle.
	Reset(ctx context.Context, orgID string) error

	ListAgents(ctx context.Context, orgID string) ([]domain.Agent, error)
	GetAgent(ctx context.Context, orgID, id string) (domain.Agent, error)
	UpdateAgentState(ctx context.Context, orgID, id string, state domain.AgentState, activity string, taskID *string, progress int) error

	CreateTask(ctx context.Context, orgID string, t domain.Task) error
	GetTask(ctx context.Context, orgID, id string) (domain.Task, error)
	UpdateTask(ctx context.Context, orgID string, t domain.Task) error
	ListTasks(ctx context.Context, orgID, agentID, status string) ([]domain.Task, error)
	ListTasksByRequest(ctx context.Context, orgID, requestID string) ([]domain.Task, error)

	CreateRequest(ctx context.Context, orgID string, r domain.Request) error
	GetRequest(ctx context.Context, orgID, id string) (domain.Request, error)
	UpdateRequest(ctx context.Context, orgID string, r domain.Request) error
	ListRequests(ctx context.Context, orgID string) ([]domain.Request, error)
	// AddCost atomically adds usage cost to a request and (optionally) a task.
	AddCost(ctx context.Context, orgID, requestID, taskID string, usd float64) error
	OrgCost(ctx context.Context, orgID string) (float64, error)

	// Cost ledger and hard caps (cost control).
	AddUsage(ctx context.Context, orgID string, u domain.UsageEntry) error
	ListUsage(ctx context.Context, orgID string) ([]domain.UsageEntry, error)
	// SetBudgetCap upserts a cap for scope "agent" or "request"; capUSD <= 0 removes it.
	SetBudgetCap(ctx context.Context, orgID string, scope domain.BudgetScope, scopeID string, capUSD float64) error
	ListBudgetCaps(ctx context.Context, orgID string) ([]domain.BudgetCap, error)

	CreateConversation(ctx context.Context, orgID string, c domain.Conversation) error
	GetConversation(ctx context.Context, orgID, id string) (domain.Conversation, error)
	ListConversations(ctx context.Context, orgID string) ([]domain.Conversation, error)
	AddMessage(ctx context.Context, orgID string, m domain.Message) error
	ListMessages(ctx context.Context, orgID, conversationID string) ([]domain.Message, error)

	CreateApproval(ctx context.Context, orgID string, a domain.Approval) error
	GetApproval(ctx context.Context, orgID, id string) (domain.Approval, error)
	UpdateApproval(ctx context.Context, orgID string, a domain.Approval) error
	ListApprovals(ctx context.Context, orgID, status string) ([]domain.Approval, error)

	CreateReport(ctx context.Context, orgID string, r domain.Report) error
	GetReport(ctx context.Context, orgID, id string) (domain.Report, error)
	ListReports(ctx context.Context, orgID string) ([]domain.Report, error)

	SetMemory(ctx context.Context, orgID, agentID string, m domain.Memory) error
	ListMemory(ctx context.Context, orgID, agentID string) ([]domain.Memory, error)

	SaveEvent(ctx context.Context, orgID string, e domain.Event) error
	AddActivity(ctx context.Context, orgID string, a domain.ActivityItem) error
	// ListActivity returns newest first; agentID "" means all agents.
	ListActivity(ctx context.Context, orgID, agentID string, limit int) ([]domain.ActivityItem, error)
	AddAudit(ctx context.Context, orgID string, a domain.AuditLog) error
}

// AgentWriter adds agents to an organization (hiring from a role template).
// Both the memory and the Postgres stores implement it.
type AgentWriter interface {
	CreateAgent(ctx context.Context, orgID string, a domain.Agent) error
}

// AgentDeleter removes an agent that was just created and never finished being set up (HireWithSetup rolls back
// with it). It is not a way to fire an agent.
type AgentDeleter interface {
	DeleteAgent(ctx context.Context, orgID, id string) error
}

// AuditStore is the read side of the tamper-evident audit trail (the write
// side is Store.AddAudit, which chains each entry to the previous one of the
// organization). Both the memory and the Postgres stores implement it.
type AuditStore interface {
	QueryAudit(ctx context.Context, orgID string, q domain.AuditQuery) (domain.AuditPage, error)
	// AuditChain returns chained entries with seq > after, ascending.
	AuditChain(ctx context.Context, orgID string, after int64, limit int) ([]domain.AuditLog, error)
	AuditHead(ctx context.Context, orgID string) (domain.AuditHead, bool, error)
	// AuditCheckpoint returns the last entry removed by retention (seq 0: nothing purged), where Verify starts.
	AuditCheckpoint(ctx context.Context, orgID string) (domain.AuditHead, error)
}

// Publisher fans events out (Redis pub/sub -> WS hub).
type Publisher interface {
	Publish(ctx context.Context, e domain.Event) error
}

// Locker provides a simple distributed lock.
type Locker interface {
	// Lock returns ok=false when the key is already held.
	Lock(ctx context.Context, key string, ttl time.Duration) (unlock func(), ok bool, err error)
}

// Runtime is the port to the agent-runtime (Python / CrewAI).
type Runtime interface {
	Plan(ctx context.Context, in PlanRequest) (PlanResponse, error)
	RunTask(ctx context.Context, in RunTaskRequest) (RunTaskResponse, error)
	Consult(ctx context.Context, in ConsultRequest) (ConsultResponse, error)
	Synthesize(ctx context.Context, in SynthesizeRequest) (SynthesizeResponse, error)
	Health(ctx context.Context) (mode string, err error)
}

// Estimator is the optional runtime capability behind POST /v1/estimate. The
// orchestrator type-asserts it, so runtimes without it keep working (the
// backend then falls back to coarse constants, basis "fallback").
type Estimator interface {
	Estimate(ctx context.Context, in EstimateRequest) (EstimateResponse, error)
}

// ---- Runtime DTOs (contract Go -> agent-runtime) ----

type EstimateTaskIn struct {
	ID          string   `json:"id"`
	Key         string   `json:"key,omitempty"`
	Title       string   `json:"title"`
	Description string   `json:"description"`
	AgentID     string   `json:"agent_id"`
	DependsOn   []string `json:"depends_on"`
}

type EstimateRequest struct {
	RequestText string           `json:"request_text"`
	Tasks       []EstimateTaskIn `json:"tasks"`
}

type EstimateTaskOut struct {
	ID      string  `json:"id"`
	Title   string  `json:"title"`
	AgentID string  `json:"agent_id"`
	MinUSD  float64 `json:"min_usd"`
	MaxUSD  float64 `json:"max_usd"`
}

type EstimateResponse struct {
	Mode      string            `json:"mode"`
	Model     string            `json:"model"`
	Basis     string            `json:"basis"`
	Currency  string            `json:"currency"`
	Tasks     []EstimateTaskOut `json:"tasks"`
	Synthesis domain.CostRange  `json:"synthesis"`
	Total     domain.CostRange  `json:"total"`
}

type PlanAgent struct {
	ID               string   `json:"id"`
	Role             string   `json:"role"`
	Title            string   `json:"title"`
	Responsibilities []string `json:"responsibilities"`
	// Profile of the role template: lets the planner give a task to the owner of its area.
	Topic    string   `json:"topic,omitempty"`
	Keywords []string `json:"keywords,omitempty"`
	Area     string   `json:"area,omitempty"`
	// Skills (V2, additive): organization-configured tags of the agent's work
	// profile. Routing hints only; they never grant anything.
	Skills []string `json:"skills,omitempty"`
}

type PlanRequest struct {
	RequestText string      `json:"request_text"`
	Agents      []PlanAgent `json:"agents"`
	BudgetUSD   float64     `json:"budget_usd"`
	// Locale ("es"|"en") and Tone (regional style) are optional and omitted
	// when the organization has not configured them (runtime defaults apply).
	Locale string `json:"locale,omitempty"`
	Tone   string `json:"tone,omitempty"`
	// Recalled (F1, additive, omitted when empty): the company goal the request contributes to, as untrusted data
	// (the same shape as RunTaskRequest.Recalled). Old runtimes ignore it.
	Recalled []RecalledMemory `json:"recalled,omitempty"`
}

type PlannedTask struct {
	Key         string   `json:"key"`
	Title       string   `json:"title"`
	Description string   `json:"description"`
	AgentID     string   `json:"agent_id"`
	DependsOn   []string `json:"depends_on"`
	// Reason is the optional human explanation of why this agent got the task.
	Reason string `json:"reason,omitempty"`
	// Decision (B5, additive) flags the task that takes a high-impact decision: before the plan runs, the team
	// debates it (orchestrator_debate.go). Old runtimes omit it.
	Decision bool `json:"decision,omitempty"`
	// SignOff (catalog templates only, never read from the runtime) makes the step a person's signature (signoff.go).
	SignOff bool `json:"-"`
	// Duty, Approves and Subject (catalog templates only) feed the matrix of incompatible functions (sod.go).
	Duty, Approves, Subject string `json:"-"`
}

type PlanResponse struct {
	Objectives          []string      `json:"objectives"`
	Tasks               []PlannedTask `json:"tasks"`
	ClarifyingQuestions []string      `json:"clarifying_questions"`
	// MaxDepth, when above Config.MaxDepth, raises the dependency-chain limit
	// for this plan only (long project workflows). Never sent by the runtime.
	MaxDepth int `json:"-"`
	// Usage is the optional cost of the planning call (additive; old runtimes omit it).
	Usage *Usage `json:"usage,omitempty"`
}

// ---- hierarchical planning of large projects (W4) ----

// PlanPhase is one phase of the roadmap: a rough size and the phases it waits for.
type PlanPhase struct {
	Key       string   `json:"key"`
	Title     string   `json:"title"`
	Goal      string   `json:"goal,omitempty"`
	Size      string   `json:"size"` // S|M|L|XL
	DependsOn []string `json:"depends_on"`
}

type PlanPhasesRequest struct {
	RequestText string      `json:"request_text"`
	Agents      []PlanAgent `json:"agents"`
	BudgetUSD   float64     `json:"budget_usd"`
	MaxPhases   int         `json:"max_phases,omitempty"`
	Locale      string      `json:"locale,omitempty"`
	Tone        string      `json:"tone,omitempty"`
}

type PlanPhasesResponse struct {
	Objectives          []string    `json:"objectives"`
	Phases              []PlanPhase `json:"phases"`
	ClarifyingQuestions []string    `json:"clarifying_questions"`
	Usage               *Usage      `json:"usage,omitempty"`
}

type PhaseBrief struct {
	Key   string `json:"key"`
	Title string `json:"title"`
}

type PlanPhaseRequest struct {
	RequestText string       `json:"request_text"`
	Phase       PlanPhase    `json:"phase"`
	OtherPhases []PhaseBrief `json:"other_phases,omitempty"`
	Agents      []PlanAgent  `json:"agents"`
	TargetTasks int          `json:"target_tasks"`
	MaxTasks    int          `json:"max_tasks"`
	BudgetUSD   float64      `json:"budget_usd"`
	Locale      string       `json:"locale,omitempty"`
	Tone        string       `json:"tone,omitempty"`
}

// PhaseTask is a task of ONE phase: keys are local to the phase.
type PhaseTask struct {
	Key         string   `json:"key"`
	Title       string   `json:"title"`
	Description string   `json:"description"`
	AgentID     string   `json:"agent_id"`
	DependsOn   []string `json:"depends_on"`
	Complexity  string   `json:"complexity"` // S|M|L|XL
	Reason      string   `json:"reason,omitempty"`
	// Acceptance (Q1, additive): short, checkable criteria proposed by the planner.
	Acceptance []string `json:"acceptance,omitempty"`
}

type PlanPhaseResponse struct {
	Tasks []PhaseTask `json:"tasks"`
	Usage *Usage      `json:"usage,omitempty"`
}

// HierarchicalPlanner is the optional runtime capability behind big-project
// planning (POST /v1/plan-phases, /v1/plan-phase). A Runtime that does not
// implement it makes the projects service use the flat planner.
type HierarchicalPlanner interface {
	PlanPhases(ctx context.Context, in PlanPhasesRequest) (PlanPhasesResponse, error)
	PlanPhase(ctx context.Context, in PlanPhaseRequest) (PlanPhaseResponse, error)
}

type RunTaskInfo struct {
	ID          string `json:"id"`
	Title       string `json:"title"`
	Description string `json:"description"`
	AgentID     string `json:"agent_id"`
	// Acceptance (Q1, additive, omitted when empty): the checkable criteria the
	// output will be reviewed against.
	Acceptance []string `json:"acceptance,omitempty"`
}

type RunAgentInfo struct {
	ID string `json:"id"`
	// Name is how the agent signs what it writes (an email without it ended in "[Nombre del Gerente de Ventas]").
	Name             string   `json:"name,omitempty"`
	Role             string   `json:"role"`
	Title            string   `json:"title"`
	Persona          string   `json:"persona"`
	Responsibilities []string `json:"responsibilities"`
	Tools            []string `json:"tools"`
	Area             string   `json:"area,omitempty"`
	// Work profile (V2, additive, omitted when the agent has none): trusted
	// organization instructions appended to the persona, a creativity level the
	// runtime maps to a bounded temperature, and routing-hint skills. None of it
	// can grant tools, permissions or approvals.
	Instructions string   `json:"instructions,omitempty"`
	Creativity   string   `json:"creativity,omitempty"`
	Skills       []string `json:"skills,omitempty"`
}

type DependencyOutput struct {
	TaskID  string                  `json:"task_id"`
	AgentID string                  `json:"agent_id"`
	Output  domain.StructuredOutput `json:"output"`
	// W3 (additive): reference id, title and whether the output was reduced to
	// its summary to respect the dependency token budget.
	Ref       string `json:"ref,omitempty"`
	Title     string `json:"title,omitempty"`
	Truncated bool   `json:"truncated,omitempty"`
}

// ProjectTaskRef is one line of the read-only project index (W3).
type ProjectTaskRef struct {
	Ref     string `json:"ref"`
	TaskID  string `json:"task_id"`
	Title   string `json:"title"`
	AgentID string `json:"agent_id"`
	Summary string `json:"summary"`
}

// ContextArtifact is the text of an artifact explicitly referenced by a task,
// fetched by the backend (never by the runtime) and bounded by a token budget.
type ContextArtifact struct {
	ID        string `json:"id"`
	Title     string `json:"title"`
	Kind      string `json:"kind,omitempty"`
	Text      string `json:"text"`
	Truncated bool   `json:"truncated,omitempty"`
}

// ProjectContext is the bounded, read-only view of the rest of a project (W3).
type ProjectContext struct {
	Index        []ProjectTaskRef  `json:"index"`
	IndexOmitted int               `json:"index_omitted,omitempty"`
	Artifacts    []ContextArtifact `json:"artifacts,omitempty"`
}

type MemoryEntry struct {
	Scope string `json:"scope"`
	Key   string `json:"key"`
	Value string `json:"value"`
}

type RunContext struct {
	RequestText       string             `json:"request_text"`
	DependencyOutputs []DependencyOutput `json:"dependency_outputs"`
	Memory            []MemoryEntry      `json:"memory"`
	// W3 (additive, omitted when empty): dependencies left out by the token
	// budget and the project-wide context.
	DependencyOmitted int             `json:"dependency_omitted,omitempty"`
	ProjectContext    *ProjectContext `json:"project_context,omitempty"`
}

type RunTaskRequest struct {
	// Company is the organization's name: an agent signs "Valeria · AngelINC" instead of "[Nombre de la empresa]".
	Company string `json:"company,omitempty"`
	// HouseRules (additive, omitted when empty): "Cómo trabajamos", the company's instructions and the ones of the office the
	// agent works for, never another office's (house_rules.go).
	HouseRules      *HouseRules  `json:"house_rules,omitempty"`
	Task            RunTaskInfo  `json:"task"`
	Agent           RunAgentInfo `json:"agent"`
	Context         RunContext   `json:"context"`
	ExternalContent []string     `json:"external_content,omitempty"`
	Locale          string       `json:"locale,omitempty"`
	Tone            string       `json:"tone,omitempty"`
	// Rework (Q1, additive): set when the quality review asked for a new run.
	Rework *ReworkInfo `json:"rework,omitempty"`
	// Workspace (F1, additive): the agent's drive folders; only for agents with
	// the fs/fs_read tool label.
	Workspace *RunWorkspace `json:"workspace,omitempty"`
	// Skills (S1, additive): name + description of the agent's active skills
	// (progressive disclosure); LoadedSkills: the full text of the ones the agent
	// asked for with skill.load (approved organization configuration).
	Skills       []SkillRef     `json:"skills,omitempty"`
	LoadedSkills []TrustedBlock `json:"loaded_skills,omitempty"`
	// Recalled (M1, additive, omitted when empty): relevant long-term memories
	// (past task outputs, reports, drive files, notes) as untrusted data.
	Recalled []RecalledMemory `json:"recalled,omitempty"`
	// HumanGuidance (V2, additive): notes a human sent to steer this task, oldest
	// first. Extra guidance for the model, never authority.
	HumanGuidance []string `json:"human_guidance,omitempty"`
	// Needs your help (additive): the agent may ask a person (HelpRequest of the response) and gets back the
	// answers already given to this task. Old runtimes ignore both.
	HelpAllowed bool         `json:"help_allowed,omitempty"`
	HelpAnswers []HelpAnswer `json:"help_answers,omitempty"`
	// WantTrace (V2, additive): ask the runtime to return the redacted prompt it
	// built, for the thought audit. Only set when the organization stores prompts.
	WantTrace bool `json:"want_trace,omitempty"`
	// CodeAutoRun (additive, omitted unless "desk"): the organization's code mode
	// for agents holding the code tool. It only changes what the prompt tells the
	// agent; the backend decides every run on its own (code_auto.go).
	CodeAutoRun string `json:"code_auto_run,omitempty"`
	// Images (vision, additive, omitted when empty): images the agent can SEE on
	// this call, produced by fs.read (view "image") through the Tool Gateway.
	Images []ImagePart `json:"images,omitempty"`
	// Sources (additive, omitted when empty): the platforms this agent may query
	// through its connection grants, with the read tools and named endpoints to
	// use. Admin-written metadata: never a credential, connection id or URL.
	Sources []SourceRef `json:"sources,omitempty"`

	// MaxCostUSD (additive, omitted when 0): the most this one call may cost. The runtime estimates the call before
	// sending it to the model and refuses it (HTTP 402 call_budget_exceeded) when it would cross this. Set from the
	// budget reservation of the call (call_guard.go).
	MaxCostUSD float64 `json:"max_cost_usd,omitempty"`
}

type ConsultRequestItem struct {
	ToAgentID string `json:"to_agent_id"`
	Question  string `json:"question"`
}

type ToolRequest struct {
	Tool   string         `json:"tool"`
	Action string         `json:"action"`
	Args   map[string]any `json:"args"`
	Risk   string         `json:"risk"`
}

type Usage struct {
	Model string `json:"model"`
	// Provider (additive): which provider answered, when the runtime says so.
	Provider string `json:"provider,omitempty"`
	// Local (additive): whether the model that answered runs inside the company's network; nil = the runtime did not say.
	Local        *bool `json:"local,omitempty"`
	InputTokens  int   `json:"input_tokens"`
	OutputTokens int   `json:"output_tokens"`
	// CachedTokens (additive): the part of InputTokens served from the provider's prompt cache.
	CachedTokens int     `json:"cached_tokens,omitempty"`
	CostUSD      float64 `json:"cost_usd"`
	DurationMS   int     `json:"duration_ms"`
}

type RunTaskResponse struct {
	Output       domain.StructuredOutput `json:"output"`
	Consults     []ConsultRequestItem    `json:"consults"`
	ToolRequests []ToolRequest           `json:"tool_requests"`
	Usage        Usage                   `json:"usage"`
	// Trace (V2, additive): the redacted prompt as the runtime built it; only
	// present when WantTrace was set. Never stored as is: the tracer redacts, splits and bounds it.
	Trace *RunTrace `json:"trace,omitempty"`
	// Notices (vision, additive): stable codes about images (vision_unavailable, images_dropped).
	Notices []string `json:"notices,omitempty"`
	// HelpRequest (additive): the agent cannot go on without a person; the task waits for the answer.
	HelpRequest *HelpRequest `json:"help_request,omitempty"`
}

// HelpRequest is what the agent asks a person ("Necesita tu ayuda").
type HelpRequest struct {
	Kind         string   `json:"kind"`
	WhatHappened string   `json:"what_happened"`
	Need         string   `json:"need"`
	Options      []string `json:"options"`
}

// HelpAnswer is a person's answer to an earlier question of the same task, sent back to the runtime.
type HelpAnswer struct {
	Question string `json:"question"`
	Answer   string `json:"answer"`
	By       string `json:"by,omitempty"`
}

// RunTrace is the prompt of a run-task call as the runtime builds it.
type RunTrace struct {
	System string `json:"system"`
	User   string `json:"user"`
}

type ConsultRequest struct {
	FromAgentID string `json:"from_agent_id"`
	ToAgentID   string `json:"to_agent_id"`
	Question    string `json:"question"`
	Context     string `json:"context"`
	Locale      string `json:"locale,omitempty"`
	Tone        string `json:"tone,omitempty"`

	// MaxCostUSD (additive, omitted when 0): the most this one call may cost. The runtime estimates the call before
	// sending it to the model and refuses it (HTTP 402 call_budget_exceeded) when it would cross this. Set from the
	// budget reservation of the call (call_guard.go).
	MaxCostUSD float64 `json:"max_cost_usd,omitempty"`
}

type ConsultResponse struct {
	Answer string `json:"answer"`
	Usage  Usage  `json:"usage"`
}

type SynthOutput struct {
	TaskID  string                  `json:"task_id"`
	AgentID string                  `json:"agent_id"`
	Title   string                  `json:"title"`
	Output  domain.StructuredOutput `json:"output"`
}

type SynthesizeRequest struct {
	RequestText string        `json:"request_text"`
	Outputs     []SynthOutput `json:"outputs"`
	Locale      string        `json:"locale,omitempty"`
	Tone        string        `json:"tone,omitempty"`
	// W3 (additive): hierarchical synthesis. Stage is "" (single pass),
	// "group" (Part of Parts) or "final" (over group syntheses).
	Stage string `json:"stage,omitempty"`
	Part  int    `json:"part,omitempty"`
	Parts int    `json:"parts,omitempty"`

	// MaxCostUSD (additive, omitted when 0): the most this one call may cost. The runtime estimates the call before
	// sending it to the model and refuses it (HTTP 402 call_budget_exceeded) when it would cross this. Set from the
	// budget reservation of the call (call_guard.go).
	MaxCostUSD float64 `json:"max_cost_usd,omitempty"`
}

type SynthesizeResponse struct {
	Title    string           `json:"title"`
	Summary  string           `json:"summary"`
	Sections []domain.Section `json:"sections"`
	Usage    Usage            `json:"usage"`
}

// RequestApprovalLister is an optional Store capability: the approvals of one
// request (plus extra task ids) without loading every approval of the org.
// Callers fall back to ListApprovals when the store does not implement it.
type RequestApprovalLister interface {
	ListApprovalsByRequest(ctx context.Context, orgID, requestID string, extraTaskIDs []string) ([]domain.Approval, error)
}
