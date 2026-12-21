// Package domain holds the core entities and JSON contract of the backend.
package domain

import (
	"errors"
	"time"
)

// DemoOrgID is the fixed organization used in Phase 1 (no auth).
const DemoOrgID = "00000000-0000-0000-0000-000000000001"

var (
	ErrNotFound = errors.New("not found")
	ErrInvalid  = errors.New("invalid input")
	ErrConflict = errors.New("conflict")
	// ErrForbidden: the caller is authenticated but may not do this (HTTP 403).
	ErrForbidden = errors.New("forbidden")
)

type AgentState string

const (
	StateIdle             AgentState = "idle"
	StateThinking         AgentState = "thinking"
	StateWorking          AgentState = "working"
	StateWaiting          AgentState = "waiting"
	StateTalking          AgentState = "talking"
	StateReviewing        AgentState = "reviewing"
	StateBlocked          AgentState = "blocked"
	StateAwaitingApproval AgentState = "awaiting_approval"
	StateCompleted        AgentState = "completed"
	StateError            AgentState = "error"
	// StateRetired: the agent was retired («dado de baja»). The stores leave it out of ListAgents and GetAgent, never
	// overwrite this state, and only the retirement code (application.AgentRetirer) reads it back.
	StateRetired AgentState = "retired"
)

type Organization struct {
	ID        string
	Name      string
	Slug      string
	BudgetUSD float64
}

type AgentMetrics struct {
	TasksCompleted int     `json:"tasks_completed"`
	TasksPending   int     `json:"tasks_pending"`
	AvgSeconds     float64 `json:"avg_seconds"`
	CostUSD        float64 `json:"cost_usd"`
}

type Agent struct {
	ID            string       `json:"id"`
	Name          string       `json:"name"`
	Role          string       `json:"role"`
	Title         string       `json:"title"`
	Description   string       `json:"description"`
	State         AgentState   `json:"state"`
	Activity      string       `json:"activity"`
	CurrentTaskID *string      `json:"current_task_id"`
	Progress      int          `json:"progress"`
	Tools         []string     `json:"tools"`
	Permissions   []string     `json:"permissions"`
	Autonomy      string       `json:"autonomy"` // suggest|approve_each|rules|autonomous
	Metrics       AgentMetrics `json:"metrics"`
	// Department is a plain string tag (the department NAME, or null): the organization model
	// (internal/orgchart) keeps it in sync with the department the agent belongs to.
	Department *string `json:"department"`

	// Internal data sent to the runtime; not part of the public API.
	Persona          string   `json:"-"`
	Responsibilities []string `json:"-"`
}

type TaskStatus string

const (
	TaskPending          TaskStatus = "pending"
	TaskRunning          TaskStatus = "running"
	TaskBlocked          TaskStatus = "blocked"
	TaskAwaitingApproval TaskStatus = "awaiting_approval"
	TaskDone             TaskStatus = "done"
	TaskFailed           TaskStatus = "failed"
	// TaskNeedsInput ("Necesita tu ayuda"): the agent asked a person something it cannot get or decide alone and the
	// task waits for the answer without calling the model (docs/architecture/approvals-inbox.md, questions).
	TaskNeedsInput TaskStatus = "needs_input"
)

type StructuredOutput struct {
	Summary         string         `json:"summary"`
	Findings        []string       `json:"findings"`
	Metrics         map[string]any `json:"metrics"`
	Hypotheses      []string       `json:"hypotheses"`
	Evidence        []string       `json:"evidence"`
	Recommendations []string       `json:"recommendations"`
	Confidence      float64        `json:"confidence"`
	SuggestedTasks  []string       `json:"suggested_tasks"`
	// MemoryNotes (M1) are the short lessons/facts the agent wants to remember
	// for later work. Optional: old payloads and outputs without it stay valid.
	MemoryNotes []string `json:"memory_notes,omitempty"`
	// Review is the verdict of the quality review (Q1); omitted when the task
	// was not reviewed, so old payloads stay valid.
	Review *Review `json:"review,omitempty"`
	// Citations (B6, evidence chain) tie the figures of the output to where they
	// came from. The agent proposes value, label and ref; the backend checks every
	// ref against what the task really saw and fills kind, status and source
	// (docs/architecture/evidence-chain.md). Omitted when there are none.
	Citations []Citation `json:"citations,omitempty"`
	// Files are the drive paths the task wrote or moved (set by the backend when the task ends, never by the
	// runtime), so its project node can show what it produced. Omitted when it wrote nothing.
	Files []string `json:"files,omitempty"`
	// PeopleDecision is the human decision recorded on a recommendation about people (application/peopledecision.go).
	PeopleDecision *PeopleDecision `json:"people_decision,omitempty"`
	// ReviewedBy lists the people who reviewed or signed the deliverable.
	ReviewedBy []OutputReviewer `json:"reviewed_by,omitempty"`
	// Sources are what the task really read to produce the deliverable (files with version and hash, connector
	// queries, memories, previous tasks). Set by the backend from what the run saw, never taken from the runtime.
	Sources []OutputSource `json:"sources,omitempty"`
	// NoSources marks a deliverable of a financial nature that read nothing: it travels with a visible warning
	// («sin fuentes»). Set by the backend.
	NoSources bool `json:"no_sources,omitempty"`
	// Method is the analysis of a spreadsheet or table in plain words, step by step, as the agent declared it (the
	// backend bounds and masks it; the formulas it can verify are shown from the workbook itself).
	Method []string `json:"method,omitempty"`
	// Signals marks every figure of the deliverable as sourced, calculated or unsupported (set by the backend from
	// the checked citations, never taken from the runtime).
	Signals *ReviewSignals `json:"signals,omitempty"`
}

// Signal statuses of a figure.
const (
	SignalSourced     = "sourced"     // «con fuente»: a verified citation backs it
	SignalCalculated  = "calculated"  // «calculado»: the backend redid the arithmetic over figures the task saw
	SignalUnsupported = "unsupported" // «sin fuente — revísalo»: nothing backs it
)

// Signal is one figure of the deliverable and what backs it.
type Signal struct {
	Value  string `json:"value"`
	Label  string `json:"label,omitempty"`
	Status string `json:"status"`
	// Where the figure is written: summary | finding | metric | recommendation.
	Where string `json:"where,omitempty"`
	// Method: for a calculated figure, the formula as written ("(1000+2500)*0.13").
	Method string `json:"method,omitempty"`
	// Source: for a sourced figure, what backs it (title, place in the file).
	Source *CitationSource `json:"source,omitempty"`
	// Reason: for an unsupported figure that WAS cited, why the citation failed (not_seen, value_mismatch, location_mismatch...).
	Reason string `json:"reason,omitempty"`
}

// ReviewSignals is the review aid of a deliverable: how many of its figures stand on a source.
type ReviewSignals struct {
	Items       []Signal `json:"items"`
	Sourced     int      `json:"sourced"`
	Calculated  int      `json:"calculated"`
	Unsupported int      `json:"unsupported"`
	// Banner: at least one figure has nothing behind it; the deliverable shows a clear warning.
	Banner bool `json:"banner"`
}

// Kinds of OutputSource.
const (
	SourceKindFile    = "file"
	SourceKindConn    = "conn"
	SourceKindMemory  = "memory"
	SourceKindReport  = "report"
	SourceKindTask    = "task"
	SourceKindRequest = "request"
)

// OutputSource is one thing a deliverable was built from.
type OutputSource struct {
	Kind  string `json:"kind"`
	Title string `json:"title,omitempty"`
	Ref   string `json:"ref,omitempty"`
	// file: the exact version read and the hash of its content at that moment.
	FileID  string `json:"file_id,omitempty"`
	Path    string `json:"path,omitempty"`
	Version int    `json:"version,omitempty"`
	SHA256  string `json:"sha256,omitempty"`
	// conn: the platform, the tool, the query the agent made and how many items came back.
	Provider string     `json:"provider,omitempty"`
	Tool     string     `json:"tool,omitempty"`
	Query    string     `json:"query,omitempty"`
	Items    int        `json:"items,omitempty"`
	ReadAt   *time.Time `json:"read_at,omitempty"`
}

// PeopleDecision is who decided about people, with what reason and when.
type PeopleDecision struct {
	Approved bool      `json:"approved"`
	By       []string  `json:"by,omitempty"`
	Note     string    `json:"note"`
	At       time.Time `json:"at"`
}

// OutputReviewer is one person who reviewed or signed a deliverable.
type OutputReviewer struct {
	Kind string    `json:"kind"`
	By   []string  `json:"by,omitempty"`
	Note string    `json:"note,omitempty"`
	At   time.Time `json:"at"`
}

// AddReviewer records a reviewer on the output.
func (o *StructuredOutput) AddReviewer(r OutputReviewer) { o.ReviewedBy = append(o.ReviewedBy, r) }

// Citation statuses (B6). Only the backend sets them: whatever the runtime
// sends in status/source is discarded and recomputed.
const (
	CitationVerified   = "verified"
	CitationUnverified = "unverified"
)

// Citation is one figure of an output and its source.
type Citation struct {
	Value string `json:"value"`           // the figure as written ("$50,000", "24%")
	Label string `json:"label,omitempty"` // what the figure is ("real margin")
	// Ref is one of task:<id> | report:<id> | memory:<id> | file:<path or file id> |
	// cell:<artifact id>!<sheet>!<A1> | conn:<tool>:<item id>.
	Ref    string `json:"ref"`
	Kind   string `json:"kind,omitempty"`   // task|report|memory|file|cell|conn (from the ref)
	Status string `json:"status,omitempty"` // verified|unverified (set by the backend)
	// Reason says why a citation is unverified: malformed | unknown_kind |
	// not_seen | not_found | value_mismatch.
	Reason string `json:"reason,omitempty"`
	// ValueChecked: the backend found this exact figure in the source (always
	// true for a verified cell). False on a verified citation means the source
	// was really read but the figure itself could not be matched (derived figure,
	// or a source whose content the backend does not keep).
	ValueChecked bool            `json:"value_checked,omitempty"`
	Source       *CitationSource `json:"source,omitempty"` // only when verified
}

// CitationSource is what the backend resolved for a verified citation: enough
// to open it (task, artifact cell, drive file version) or to describe it
// (connector item metadata). It never carries third-party content beyond what
// the task already stored.
type CitationSource struct {
	TaskID     string `json:"task_id,omitempty"`
	Title      string `json:"title,omitempty"`
	AgentID    string `json:"agent_id,omitempty"`
	ArtifactID string `json:"artifact_id,omitempty"`
	Sheet      string `json:"sheet,omitempty"`
	Cell       string `json:"cell,omitempty"`
	CellValue  string `json:"cell_value,omitempty"`
	FileID     string `json:"file_id,omitempty"`
	Path       string `json:"path,omitempty"`
	Version    int    `json:"version,omitempty"`
	// Page, Slide and Range (with Sheet) are the exact place inside the file that was checked to hold the figure;
	// FromOCR says the page is a scan read by OCR. Set only when the backend located the passage there.
	Page    int    `json:"page,omitempty"`
	Slide   int    `json:"slide,omitempty"`
	Range   string `json:"range,omitempty"`
	FromOCR bool   `json:"from_ocr,omitempty"`
	// Formula: for a calculated figure, the arithmetic that was redone.
	Formula  string     `json:"formula,omitempty"`
	Provider string     `json:"provider,omitempty"`
	Tool     string     `json:"tool,omitempty"`
	ItemID   string     `json:"item_id,omitempty"`
	ReadAt   *time.Time `json:"read_at,omitempty"`
}

// Review verdicts (Q1).
const (
	VerdictPass   = "pass"
	VerdictRework = "rework"
	VerdictFail   = "fail"
)

// CriterionResult is the reviewer's judgement of one acceptance criterion.
type CriterionResult struct {
	Criterion string `json:"criterion"`
	Met       bool   `json:"met"`
	Note      string `json:"note,omitempty"`
}

// Review is the persisted outcome of the quality review of a task output.
// Reworks counts the extra runs the review caused; Rework exhausted means the
// last output still had a "rework" verdict when the bound was reached.
type Review struct {
	Verdict   string            `json:"verdict"` // pass|rework|fail
	Reasons   []string          `json:"reasons"`
	Criteria  []CriterionResult `json:"criteria,omitempty"`
	Evidence  []string          `json:"evidence,omitempty"`
	Reviewer  string            `json:"reviewer"` // agent id of the reviewer ("assistant" = neutral reviewer)
	Reworks   int               `json:"reworks"`
	Exhausted bool              `json:"rework_exhausted,omitempty"`
	At        time.Time         `json:"at"`
}

// Normalize makes sure no collection serializes as null.
func (o *StructuredOutput) Normalize() {
	if o.Findings == nil {
		o.Findings = []string{}
	}
	if o.Metrics == nil {
		o.Metrics = map[string]any{}
	}
	if o.Hypotheses == nil {
		o.Hypotheses = []string{}
	}
	if o.Evidence == nil {
		o.Evidence = []string{}
	}
	if o.Recommendations == nil {
		o.Recommendations = []string{}
	}
	if o.SuggestedTasks == nil {
		o.SuggestedTasks = []string{}
	}
}

type Task struct {
	ID           string            `json:"id"`
	RequestID    string            `json:"request_id"`
	WorkflowID   *string           `json:"workflow_id"`
	Title        string            `json:"title"`
	Description  string            `json:"description"`
	AgentID      string            `json:"agent_id"`
	Status       TaskStatus        `json:"status"`
	DependsOn    []string          `json:"depends_on"`
	ParentTaskID *string           `json:"parent_task_id"`
	CreatedAt    time.Time         `json:"created_at"`
	StartedAt    *time.Time        `json:"started_at"`
	FinishedAt   *time.Time        `json:"finished_at"`
	Output       *StructuredOutput `json:"output"`
	// AssignedReason says, in plain language, why this agent got the task
	// (optional: tasks created before the chat layer have none).
	AssignedReason string `json:"assigned_reason,omitempty"`
	// Helper marks the task as one part of a temporary helper group (helpers.go); nil for an ordinary task.
	Helper *TaskHelper `json:"helper,omitempty"`
	// OfficeID is the office of its request ("" = General or unknown).
	OfficeID string `json:"office_id,omitempty"`
	// SignOff marks a step of a workflow that a person signs instead of an agent doing it (application/signoff.go).
	SignOff bool `json:"signoff,omitempty"`

	Depth   int     `json:"-"` // delegation depth, 1-based
	CostUSD float64 `json:"-"`
}

type Message struct {
	ID             string    `json:"id"`
	ConversationID string    `json:"conversation_id"`
	From           string    `json:"from"`
	To             string    `json:"to"`
	Kind           string    `json:"kind"` // chat|delegation|consult|answer
	Text           string    `json:"text"`
	TaskID         *string   `json:"task_id"`
	TS             time.Time `json:"ts"`
	// OfficeID is the office the message was written in ("" = General or unknown, also all earlier history).
	OfficeID string `json:"office_id,omitempty"`

	// Chat layer (docs/architecture/chat-routing.md); all optional and omitted
	// for the messages of a request conversation. TurnID groups the replies to
	// one user message, ReplyTo is the user message they answer and RequestID is
	// the request a task turn created.
	TurnID    string  `json:"turn_id,omitempty"`
	ReplyTo   *string `json:"reply_to,omitempty"`
	RequestID *string `json:"request_id,omitempty"`
	// Files are the drive files this message refers to: what an agent produced
	// during the task, or what the user attached. References only, never content.
	Files []FileRef `json:"files,omitempty"`
	// E0 (docs/architecture/chat-history.md): the person who wrote a user message (id and display name at the
	// time of writing). Empty for agents, the system and the history written before authors were recorded.
	AuthorID   string `json:"author_id,omitempty"`
	AuthorName string `json:"author_name,omitempty"`
	// The model that gave this answer (migration 1672): its provider and whether it runs inside the company's network.
	// Absent when no model did (a person, the system, a canned line) and in the history written before it was recorded.
	ModelProvider string `json:"model_provider,omitempty"`
	ModelLocal    *bool  `json:"model_local,omitempty"`
	// SharedLegacy marks, when a person reads an agent chat, the messages of the 1:1 history written before
	// private threads existed: shared by the whole organization, read-only. Computed on read, never stored.
	SharedLegacy bool `json:"shared_legacy,omitempty"`
}

type Conversation struct {
	ID            string    `json:"id"`
	Title         string    `json:"title"`
	Participants  []string  `json:"participants"`
	RequestID     *string   `json:"request_id"`
	LastMessageAt time.Time `json:"last_message_at"`
}

type ApprovalStatus string

const (
	ApprovalPending  ApprovalStatus = "pending"
	ApprovalApproved ApprovalStatus = "approved"
	ApprovalRejected ApprovalStatus = "rejected"
)

type Approval struct {
	ID         string         `json:"id"`
	TaskID     string         `json:"task_id"`
	AgentID    string         `json:"agent_id"`
	Action     string         `json:"action"`
	Title      string         `json:"title"`
	Details    string         `json:"details"`
	Risk       string         `json:"risk"`
	Status     ApprovalStatus `json:"status"`
	Note       string         `json:"note,omitempty"`
	CreatedAt  time.Time      `json:"created_at"`
	ResolvedAt *time.Time     `json:"resolved_at"`

	// Governance (policy engine). RequiredApprovals is 1 unless the
	// organization configured double approval for this kind of action (then 2:
	// two distinct humans). RequiredRole is the minimum role of every approver
	// ("" = anyone allowed to decide). RequestedBy is the human on whose
	// behalf the agent acts; with double approval (or NoSelfApproval) that
	// person can never approve. Decisions lists the approvals received so far.
	RequiredApprovals int                `json:"required_approvals"`
	RequiredRole      string             `json:"required_role,omitempty"`
	RequestedBy       string             `json:"requested_by,omitempty"`
	NoSelfApproval    bool               `json:"no_self_approval,omitempty"`
	PolicyRule        string             `json:"policy_rule,omitempty"`
	Decisions         []ApprovalDecision `json:"decisions"`

	// Standing approvals (docs/architecture/06-permisos-autonomia.md). Tool and
	// ProjectID say what the approval is about; StandingEligible is set by the
	// server only for internal, reversible actions of a project, and is the only
	// case where the approver may choose "always allow this kind of action in
	// this project". The server re-checks it when the choice is made.
	Tool             string `json:"tool,omitempty"`
	ProjectID        string `json:"project_id,omitempty"`
	StandingEligible bool   `json:"standing_eligible,omitempty"`

	// Context is optional structured information for the approval card of a
	// connection-backed action (account, recipients, reversibility, hold
	// window, taint). It carries no secrets or message content and is not
	// persisted: it is set when the approval is requested and re-attached by
	// GET /approvals while the process that created it is alive.
	Context map[string]any `json:"context,omitempty"`

	// Delegation of authority. ApproverKind/ApproverRef say who the rule that asked for this approval names
	// (policy.Approver; "" = the default of the agent's department). DeadlineHours is how long, in business hours,
	// each level has before the approval goes up one level; Levels is how many levels it can go through (the
	// chain of approvers when it was asked, the direction last); EscalationLevel is the level it has reached
	// (0 = the first approvers). Only after the last level's deadline does it expire.
	ApproverKind string `json:"approver_kind,omitempty"`
	ApproverRef  string `json:"approver_ref,omitempty"`
	// Chain is the ordered list of approvers when each level must be decided by somebody who matches THAT level (the
	// authority matrix): the n-th decision is made by an approver of Chain[n], never by one who only qualifies for
	// another level. Empty = a plain approval (ApproverKind/ApproverRef for every decision).
	Chain           []ApprovalLevel `json:"chain,omitempty"`
	DeadlineHours   int             `json:"deadline_hours,omitempty"`
	Levels          int             `json:"levels,omitempty"`
	EscalationLevel int             `json:"escalation_level,omitempty"`
}

// ApprovalLevel is one level of the chain of an approval: who decides it (a role of the policy: dept_lead,
// budget_owner, direction..., or a person or a position by id). Label is how the sheet wrote it (data, not a sentence).
type ApprovalLevel struct {
	Kind  string `json:"kind"`
	Ref   string `json:"ref,omitempty"`
	Label string `json:"label,omitempty"`
}

// AtLevel is the approval as seen from level i (0-based) of its chain: the approver of that level takes the place of
// ApproverKind/ApproverRef. Without a chain, or out of range, the approval is returned as it is.
func (a Approval) AtLevel(i int) Approval {
	if i >= 0 && i < len(a.Chain) {
		a.ApproverKind, a.ApproverRef = a.Chain[i].Kind, a.Chain[i].Ref
	}
	return a
}

// Current is the approval as seen from the level that decides next: decisions come in order, so the next one is the
// level after the decisions already received.
func (a Approval) Current() Approval { return a.AtLevel(len(a.Decisions)) }

// ApprovalDecision is one human approval counted towards the quorum.
type ApprovalDecision struct {
	By   string    `json:"by"`
	Role string    `json:"role,omitempty"`
	Note string    `json:"note,omitempty"`
	TS   time.Time `json:"ts"`
	// ByName and OnBehalfOf are set when a substitute decided while the responsible was away ("decided by B on behalf
	// of A"): By stays the person who really decided.
	ByName     string     `json:"by_name,omitempty"`
	OnBehalfOf []OnBehalf `json:"on_behalf_of,omitempty"`
	// Via is "external_system" when the decision came from the company's own system (ERP, purchasing, ServiceNow)
	// through the API; ExternalRef is that system's own reference ("" otherwise). By is still the person who decided.
	Via         string `json:"via,omitempty"`
	ExternalRef string `json:"external_ref,omitempty"`
	// Authority is what let By decide this (the approver kind, the level it had reached): the evidence an auditor asks for.
	Authority string `json:"authority,omitempty"`
	// SelfApprovedNoOther marks the decision of the requester who approved their own request because nobody else could
	// (maker-checker exception): it carries a written justification in Note and is flagged for the direction.
	SelfApprovedNoOther bool `json:"self_approved_no_other,omitempty"`
	// Conflicted marks a decision of a person whose earlier work is incompatible with this approval (matrix of
	// incompatible functions, mode «second approver»): it never completes the approval alone.
	Conflicted bool `json:"conflicted,omitempty"`
	// Level is the level of the chain this decision satisfied (1-based; 0 = the approval has no chain).
	Level int `json:"level,omitempty"`
}

// OnBehalf is an absent person someone decides for (substitute approver).
type OnBehalf struct {
	ID   string `json:"id"`
	Name string `json:"name,omitempty"`
}

type Section struct {
	Heading string `json:"heading"`
	Body    string `json:"body"`
}

type Report struct {
	ID           string    `json:"id"`
	RequestID    string    `json:"request_id"`
	Title        string    `json:"title"`
	Summary      string    `json:"summary"`
	Sections     []Section `json:"sections"`
	Contributors []string  `json:"contributors"`
	CostUSD      float64   `json:"cost_usd"`
	CreatedAt    time.Time `json:"created_at"`
}

type ActivityItem struct {
	ID      string    `json:"id"`
	TS      time.Time `json:"ts"`
	AgentID *string   `json:"agent_id"`
	Kind    string    `json:"kind"`
	Text    string    `json:"text"`
}

type RequestStatus string

const (
	RequestPlanning         RequestStatus = "planning"
	RequestRunning          RequestStatus = "running"
	RequestAwaitingApproval RequestStatus = "awaiting_approval"
	RequestDone             RequestStatus = "done"
	RequestFailed           RequestStatus = "failed"
	// RequestCancelled: a person cancelled it while it ran (nothing else of it runs, executes or resumes).
	RequestCancelled RequestStatus = "cancelled"
)

// Plan is what the runtime planner returned for a request.
type Plan struct {
	Objectives          []string `json:"objectives"`
	ClarifyingQuestions []string `json:"clarifying_questions"`
}

type Request struct {
	ID        string        `json:"id"`
	Text      string        `json:"text"`
	Status    RequestStatus `json:"status"`
	CreatedAt time.Time     `json:"created_at"`
	ReportID  *string       `json:"report_id"`
	CostUSD   float64       `json:"cost_usd"`
	// GoalID (F1) is the company goal the request contributes to ("" = none; omitted). Set when it is created.
	GoalID string `json:"goal_id,omitempty"`
	// OfficeID is the office the request was asked from ("" = General or unknown: what was written before offices
	// scoped work). Its tasks and messages inherit it and its agents use only that office's memory and files.
	OfficeID string `json:"office_id,omitempty"`
	// Practice is set by the SERVER, when the request is made with the sample files of a department's practice mode («modo
	// práctica»). Every report and metric leaves it out; nothing a person writes can set or clear it (application/practice.go).
	Practice bool `json:"practice,omitempty"`

	Plan Plan `json:"-"`
}

type Memory struct {
	Key   string `json:"key"`
	Value string `json:"value"`
	Scope string `json:"scope"`
}

type Metrics struct {
	TasksActive      int     `json:"tasks_active"`
	TasksDone        int     `json:"tasks_done"`
	ApprovalsPending int     `json:"approvals_pending"`
	CostUSD          float64 `json:"cost_usd"`
	BudgetUSD        float64 `json:"budget_usd"`
	Errors           int     `json:"errors"`
	RequestsTotal    int     `json:"requests_total"`
}

// Event is the WebSocket frame.
type Event struct {
	ID      string    `json:"id"`
	Type    string    `json:"type"`
	TS      time.Time `json:"ts"`
	OrgID   string    `json:"org_id"`
	AgentID string    `json:"agent_id,omitempty"`
	Payload any       `json:"payload"`
	// Audience (additive) limits delivery to the sockets of these user ids inside the
	// organization (private chat messages); empty = the whole organization. The hub strips it.
	Audience []string `json:"audience,omitempty"`
}

// Event type names (WS contract).
const (
	EvRequestReceived  = "request.received"
	EvAgentCreated     = "agent.created"
	EvRequestCompleted = "request.completed"
	// EvRequestFailed (E0, additive): a request ended in failure; requested_by says who asked for it (push).
	EvRequestFailed = "request.failed"
	// EvRequestResumed: a request interrupted by a restart continues (additive, A1).
	EvRequestResumed = "request.resumed"
	// EvRequestQueued / EvRequestDequeued: a runtime call of the request waits
	// for a free slot of its organization (MAX_PARALLEL_PER_ORG) and gets it
	// (additive, A1 step 6).
	EvRequestQueued    = "request.queued"
	EvRequestDequeued  = "request.dequeued"
	EvPlanCreated      = "plan.created"
	EvAgentState       = "agent.state_changed"
	EvTaskCreated      = "task.created"
	EvTaskStarted      = "task.started"
	EvTaskCompleted    = "task.completed"
	EvTaskFailed       = "task.failed"
	EvTaskBlocked      = "task.blocked"
	EvInitiativeRaised = "initiative.raised"
	// EvInitiativeResolved: a person accepted or dismissed a suggestion ("Te necesitan" refreshes; additive).
	EvInitiativeResolved = "initiative.resolved"
	// EvAutonomyChanged: an agent's autonomy level changed (a human accepted a promotion or a demotion, or the
	// trust ladder demoted it automatically); EvTrustProposal: a promotion or demotion was suggested or resolved
	// (docs/architecture/trust-ladder.md, additive).
	EvAutonomyChanged  = "agent.autonomy_changed"
	EvTrustProposal    = "trust.proposal"
	EvMessageSent      = "message.sent"
	EvApprovalRequest  = "approval.requested"
	EvApprovalResolved = "approval.resolved"
	// EvApprovalProgress: a double-approval request received its first approval.
	EvApprovalProgress = "approval.progress"
	// EvApprovalReminder: a project approval is still pending (it never expires).
	EvApprovalReminder = "approval.reminder"
	// EvApprovalEscalated: nobody answered in time and the approval went up one level (payload {approval, level}).
	EvApprovalEscalated = "approval.escalated"
	// Needs your help (additive): a task asked a person (question.asked, payload {question, task}), the question was
	// answered or closed (question.resolved), a still open question reminds (question.reminder) and the coalesced
	// notice for people (help.notice, payload {asked_for, group, count, question_ids, reminder}): push and the
	// notification channels listen to help.notice only, so a burst of questions is one notice.
	EvTaskNeedsInput   = "task.needs_input"
	EvQuestionAsked    = "question.asked"
	EvQuestionResolved = "question.resolved"
	EvQuestionReminder = "question.reminder"
	EvHelpNotice       = "help.notice"
	// EvTaskRetrying: a task failed transiently and starts another attempt, or a
	// human re-queued it (payload.manual).
	EvTaskRetrying = "task.retrying"
	// EvTaskReviewed: the quality review judged a task output (Q1).
	EvTaskReviewed = "task.reviewed"
	// EvTaskSteered: a human sent a steer note to a task; EvTaskReassigned: a
	// human moved a pending task to another agent (V2, additive).
	EvTaskSteered    = "task.steered"
	EvTaskReassigned = "task.reassigned"
	EvReportCreated  = "report.created"
	EvActivityLogged = "activity.logged"
	EvError          = "error"
	EvMetricsUpdated = "metrics.updated"
	EvHello          = "hello"
	// Temporary helpers (additive, only with HELPERS_ENABLED): a split was proposed to the person who asked, and the
	// group changed (state, a part, its spend; coalesced). Payload {request_id, agent_id, group}.
	EvHelpersProposed = "helpers.proposed"
	EvHelpersUpdated  = "helpers.updated"
)

// AuditLog is one entry of the append-only audit trail. Details carries
// metadata only (never secrets or content). Seq, PrevHash and Hash are set by
// the store when the entry is appended: every entry commits to the previous
// one of the same organization (see package audit).
type AuditLog struct {
	ID        string
	TS        time.Time
	Actor     string
	Action    string
	Entity    string
	EntityID  string
	Details   any
	OrgID     string
	RequestID string
	Seq       int64
	PrevHash  string
	Hash      string
}
