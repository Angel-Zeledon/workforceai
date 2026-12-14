package application

import (
	"context"
	"time"
)

// Ports of the connections/controls feature (docs/architecture/
// integrations-credentials.md). The orchestrator depends only on these
// interfaces; the implementations live in internal/gateway and internal/controls.
// All of them are optional: with none set the orchestrator behaves exactly as
// before (simulation, tool requests recorded as simulated).

// GuardVerdict is the answer of an enforcement-point check.
type GuardVerdict struct {
	Allowed bool
	Code    string // kill_switch_active | agent_paused | read_only_mode | controls_unavailable
}

// ExecutionGuard enforces the kill switch, agent pause and read-only mode at
// the orchestrator's choke points (task start, before runtime calls, before
// tool calls). Implementations must fail closed.
type ExecutionGuard interface {
	// Admit: may agentID start/continue work? (kill switch, pause, drain)
	Admit(ctx context.Context, org, agentID string) GuardVerdict
	// SideEffectsBlocked reports whether side-effect tools are denied for the
	// agent by read-only mode (org or agent). Errors block.
	SideEffectsBlocked(ctx context.Context, org, agentID string) bool
	// ToolBlocked reports whether the per-tool kill switch disabled tool(.action).
	ToolBlocked(ctx context.Context, org, tool, action string) bool
	// IsSideEffect classifies a tool action (unknown actions fail closed: true).
	IsSideEffect(tool, action string) bool
}

// AnomalyObserver receives the signals of the anomaly detection rules
// (implemented by controls.Service). Optional: nil observers are skipped.
type AnomalyObserver interface {
	ObserveSpend(ctx context.Context, org string, usd float64)
	ObserveApprovalRejected(ctx context.Context, org, agentID string)
}

// GatewayRoute says how a tool request is served.
type GatewayRoute int

const (
	// RouteNone: the tool is not backed by a connection; use the legacy path.
	RouteNone GatewayRoute = iota
	// RouteRead: a connection-backed read (executed between runtime turns).
	RouteRead
	// RouteWrite: a connection-backed action with side effects.
	RouteWrite
)

// GatewayCall is a tool request on its way through the Tool Gateway.
type GatewayCall struct {
	Org, AgentID, TaskID, RequestID, OnBehalfOf string
	// Locale is the language of the run (es, en, pt): the approval card is written in it.
	Locale string
	Tool, Action                                string
	Args                                        map[string]any
	// Autonomy is the agent's autonomy level (suggest|approve_each|rules|autonomous).
	Autonomy string
	// Tainted: the task already read third-party content.
	Tainted bool
	// ReadConnections are the connection ids already read in this task.
	ReadConnections []string
	// InjectionSuspected: a read in this task looked like prompt injection.
	InjectionSuspected bool
	// ReadOnlyRequest: the human marked this request "no external actions".
	ReadOnlyRequest bool
	ApprovalID      string
	// ApprovedArgsHash is set when executing after a human approval; it must
	// equal the hash of the call's tool/action/args.
	ApprovedArgsHash string
	// Rehearsal (B9): the call belongs to a rehearsal. A side-effect call is then
	// never executed, scheduled or held, even with an approval: the gateway only
	// says what it would have done (GatewayOutcome.Rehearsal). Reads run normally.
	Rehearsal bool
	// Immediate: a person is waiting for the answer and the approval is theirs (they confirmed the exact text): the call
	// runs now instead of waiting in the hold window, so its reference can be recorded. Set only by server code that has a
	// person's explicit confirmation; an agent never sets it.
	Immediate bool
}

// RehearsalPreview is what the gateway would have done with a rehearsed write
// (B9). It is computed with the same checks as a real call, without effects.
type RehearsalPreview struct {
	WouldDecision string // allowed | needs_approval | denied (domain.Would*)
	DenyReason    string
	Risk          string
	Reversibility string
	Account       string
	Recipients    []string
	Flags         []string
}

// DecisionRehearsed is the GatewayOutcome.Decision of a side-effect call that a
// rehearsal stopped: nothing was executed.
const DecisionRehearsed = "rehearsed"

// RehearsalPolicy tells the Tool Gateway whether a call is part of a rehearsal
// besides GatewayCall.Rehearsal (the agent's switch, a rehearsal request). An
// error means "unknown" and the gateway treats the call as rehearsed (fail closed).
type RehearsalPolicy interface {
	Rehearsing(ctx context.Context, org, agentID, requestID string) (bool, error)
}

// GatewayPending describes what a human must approve (structured, no secrets).
type GatewayPending struct {
	ArgsHash       string   `json:"args_hash"`
	Title          string   `json:"title"`
	Details        string   `json:"details"`
	Risk           string   `json:"risk"`
	Reversibility  string   `json:"reversibility"`
	Account        string   `json:"account"`
	Recipients     []string `json:"recipients"`
	ExternalOrigin bool     `json:"external_origin"`
	Tainted        bool     `json:"tainted"`
	HoldSeconds    int      `json:"hold_seconds"`
	Flags          []string `json:"flags"`
	// RiskClass is the class of the action (READ | DRAFT | WRITE | DESTRUCTIVE, connections/riskclass.go).
	RiskClass string `json:"risk_class,omitempty"`
	// OutboxID is the id of the outbox item that represents this action.
	OutboxID string `json:"outbox_id,omitempty"`
	// Path and Action (native drive changes only) are the normalized drive path and the fs action (write, move,
	// delete...): the approval's context carries them so a screen can tell which file waits for a decision.
	Path   string `json:"path,omitempty"`
	Action string `json:"action,omitempty"`
}

// GatewayOutcome is the redacted result handed back to the orchestrator.
type GatewayOutcome struct {
	Decision   string // allowed | needs_approval | denied
	DenyReason string // stable code
	Status     string // succeeded | failed | scheduled
	Summary    string
	// RiskClass is the class of the call that ran; Notice (DRAFT only) is the sentence the person sees: something was
	// prepared on their behalf and nobody received it.
	RiskClass string
	Notice    string
	// Blocks are sanitized, delimited <untrusted_data> blocks for the runtime.
	Blocks             []string
	Tainted            bool
	InjectionSuspected bool
	// Trusted are blocks of ORGANIZATION configuration (an active, human-approved
	// skill), delivered to the runtime in their own channel, never as untrusted data.
	Trusted []TrustedBlock
	// Images an agent asked to see (fs.read view "image"); described in Blocks.
	Images []ImagePart
	// ConnectionID is internal: it is never forwarded to the runtime.
	ConnectionID string
	// Sources (B6) are the structured ids of what a successful read returned
	// (connector items, the drive file version, memory refs): the evidence chain
	// checks the citations of the task against them. Never sent to the runtime.
	Sources   []ReadSource
	Pending   *GatewayPending
	HoldID    string
	HoldUntil *time.Time
	// Ref is the reference the system gave back for what an action created (an ITSM ticket number): a short validated id.
	Ref string
	// Rehearsal is set when Decision is DecisionRehearsed (B9).
	Rehearsal *RehearsalPreview
}

// ToolGateway executes connection-backed tools with the credential and
// returns only redacted results.
type ToolGateway interface {
	Route(ctx context.Context, org, agentID, tool, action string) GatewayRoute
	Execute(ctx context.Context, c GatewayCall) GatewayOutcome
	// RegisterApproval remembers the structured context of an approval request.
	RegisterApproval(approvalID string, p GatewayPending)
	// ApprovalResolved tells the gateway how the human decided (a rejection or
	// a timeout closes the outbox item).
	ApprovalResolved(approvalID string, approved bool)
}

// NativeTool is a tool implemented inside the backend (no connection and no
// credential), served by the Tool Gateway like any other: the drive's fs.*
// actions. The gateway keeps doing what it does for every tool (kill switch,
// pause, read-only mode, approvals bound to the exact args, execution ledger,
// audit); the tool only knows its own domain rules.
type NativeTool interface {
	Name() string
	// SideEffect reports whether tool.action changes state (ok=false: unknown action).
	SideEffect(action string) (side bool, ok bool)
	// Assess validates a call and says what it needs. It must be pure: no effects.
	Assess(ctx context.Context, c GatewayCall) NativeAssessment
	// Run executes the call. It re-assesses: approved satisfies only "needs
	// approval", never a refusal.
	Run(ctx context.Context, c GatewayCall, approved bool) NativeResult
}

// NativeAssessment is the verdict of NativeTool.Assess.
type NativeAssessment struct {
	DenyCode      string // stable code; "" = not denied
	NeedsApproval bool
	// Pending is the approval card when NeedsApproval (ArgsHash is set by the gateway).
	Pending GatewayPending
}

// NativeResult is the outcome of NativeTool.Run.
type NativeResult struct {
	Status  string // succeeded | failed
	Code    string // stable failure code
	Summary string
	// Blocks are sanitized, delimited <untrusted_data> blocks for the runtime.
	Blocks             []string
	Tainted            bool
	InjectionSuspected bool
	// Trusted: see GatewayOutcome.Trusted.
	Trusted []TrustedBlock
	// Images: see GatewayOutcome.Images.
	Images []ImagePart
	// Sources: see GatewayOutcome.Sources.
	Sources []ReadSource
}

// ReadSource kinds (B6).
const (
	SourceConn   = "conn"   // an item returned by a connector read (email, event, file, issue...)
	SourceFile   = "file"   // a drive file version read with fs.read
	SourceRecall = "recall" // a memory ref returned by memory.search (task:, report:, memory:, file:)
)

// ReadSource is one thing a task read through the Tool Gateway (B6). Ids only:
// the content stays where it already was (the untrusted block for the runtime).
type ReadSource struct {
	Kind     string
	Tool     string // conn: the tool name the agent used (email, calendar...)
	Provider string // conn: provider id (gmail, google_calendar...)
	ItemID   string // conn: the item id as the runtime saw it in the block
	FileID   string // file
	Path     string // file
	Version  int    // file
	Hash     string // file: sha256 of the version read
	Query    string // conn: what the agent asked for (bounded, never a secret)
	Ref      string // recall: task:<id> | report:<id> | memory:<id> | file:/path
	Title    string // recall: title of the memory
}

// TrustedBlock is approved organization configuration returned by a native
// read tool (skill.load). It guides HOW to work and never grants tools,
// connections, permissions or approvals.
type TrustedBlock struct {
	Kind    string   `json:"kind"` // skill
	Name    string   `json:"name"`
	Version int      `json:"version"`
	File    string   `json:"file,omitempty"` // set when a resource file was loaded
	Text    string   `json:"text"`
	Files   []string `json:"files,omitempty"`
}

// StatusAlreadyExecuted is the status of a GatewayOutcome for an approved call
// whose approval was already executed (the execution ledger refused a second run).
const StatusAlreadyExecuted = "already_executed"

// GatewayRestorer is optionally implemented by a ToolGateway that keeps the
// approval context (outbox item) in memory: after a restart the orchestrator
// restores it from the task checkpoint before waiting on the approval again.
type GatewayRestorer interface {
	RestoreApproval(ctx context.Context, approvalID string, c GatewayCall, p GatewayPending)
}

// PlanTaskInfo is a task of a plan under review.
type PlanTaskInfo struct {
	ID        string   `json:"id"`
	Title     string   `json:"title"`
	AgentID   string   `json:"agent_id"`
	DependsOn []string `json:"depends_on"`
}

// ReachableConnection is an upper bound of what an agent could touch.
type ReachableConnection struct {
	ConnectionID string   `json:"connection_id"`
	Label        string   `json:"label"`
	AgentID      string   `json:"agent_id"`
	Capabilities []string `json:"capabilities"`
	Writes       bool     `json:"writes"`
}

// PlanPreflight is the deterministic pre-run summary (never invented by the LLM).
type PlanPreflight struct {
	RequestID            string                `json:"request_id"`
	State                string                `json:"state"` // pending | approved | rejected
	Tasks                []PlanTaskInfo        `json:"tasks"`
	ReachableConnections []ReachableConnection `json:"reachable_connections"`
	TouchesWrites        bool                  `json:"touches_writes"`
	ApprovalsExpected    struct {
		Min        int      `json:"min"`
		ReasonKeys []string `json:"reason_keys"`
	} `json:"approvals_expected"`
	Note string `json:"note,omitempty"`
}

// PlanDecision is the human's answer to a plan review.
type PlanDecision struct {
	Approved          bool
	RemoveTaskIDs     []string
	NoExternalActions bool
	Note              string
}

// PlanReviewer implements the mandatory plan review (owner decision 7).
type PlanReviewer interface {
	// Begin decides whether the request needs review. When required it
	// registers the review and returns a channel that yields the decision.
	Begin(ctx context.Context, org, requestID string, tasks []PlanTaskInfo) (pf PlanPreflight, required bool, wait <-chan PlanDecision, err error)
	// Forget drops a review that nobody answered (timeout, cancellation).
	Forget(org, requestID string)
}

// SourceLister (optional, implemented by the Tool Gateway) lists what an agent
// may consult: the read tools of the connections granted to it. It feeds the
// "sources" block of the run so the agent knows which platforms it can query
// and how, instead of guessing tool names. Metadata written by admins only:
// never a credential, a connection id or a URL.
type SourceLister interface {
	SourcesFor(ctx context.Context, org, agentID string) []SourceRef
}

// SourceRef is one platform an agent may query.
type SourceRef struct {
	// Alias is what the agent passes as connection_alias.
	Alias string `json:"alias"`
	Label string `json:"label"`
	// Provider is the provider id (google_gmail, custom_api, ...).
	Provider    string           `json:"provider"`
	Description string           `json:"description,omitempty"`
	Tools       []string         `json:"tools"` // "tool.action" reads
	Endpoints   []SourceEndpoint `json:"endpoints,omitempty"`
	// Simulated: the connection answers with sample data, not the real platform.
	Simulated bool `json:"simulated,omitempty"`
	// Engine and Schemas describe a read-only database source (provider database): the SQL dialect and the
	// schemas the admin allowed (empty = every schema the database user may read).
	Engine  string   `json:"engine,omitempty"`
	Schemas []string `json:"schemas,omitempty"`
	// McpTools lists what an MCP server connection (provider mcp) lets the agent call: tool names and parameter
	// names only (identifiers an admin approved, never the server's free text) and whether the tool is a read
	// ("read") or an action every call of which a person approves ("act").
	McpTools []McpToolRef `json:"mcp_tools,omitempty"`
}

// McpToolRef is one callable tool of an MCP connection.
type McpToolRef struct {
	Name   string   `json:"name"`
	Params []string `json:"params,omitempty"`
	Mode   string   `json:"mode"` // read | act
}

// SourceEndpoint is a named query of a generic source.
type SourceEndpoint struct {
	Name        string   `json:"name"`
	Description string   `json:"description,omitempty"`
	Params      []string `json:"params,omitempty"`
}
