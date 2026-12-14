// Package agentbuilder is "Crear un agente": the no-code builder for leaders (and employees who only PROPOSE).
//
// A person describes the agent in plain words, step by step (what it does, example requests, which folders it may read,
// which tools, how much autonomy, who can use it) and tries it against practice data. What comes out is a DRAFT: a
// description stored here, not yet an agent. Turning it into an agent is a separate step that only the leader of the
// department takes, through the normal hiring path; the new agent is born held in test, so it still goes through the
// ficha (intake), the environments/promotion path and the mandatory evaluations of its department.
//
// Nothing here widens anybody's power:
//   - the tools of a draft are chosen ONLY among the tools its department allows (the connections of that department or
//     of the whole company); DESTRUCTIVE ones are never offered, WRITE ones only to a leader, and the call still waits for
//     a person (risk classes, internal/connections/riskclass.go);
//   - the autonomy of a draft never exceeds the ceiling of its department;
//   - an employee's draft is a proposal: it becomes an agent only when a leader other than the proposer approves it;
//   - text that came from another platform (package agentimport) is untrusted: it is cleaned, scanned for instructions
//     aimed at the model, and it can never switch a tool or a level on.
package agentbuilder

import "time"

// Statuses of a draft.
const (
	StatusDraft    = "draft"    // being written
	StatusProposed = "proposed" // an employee sent it to the leader
	StatusRejected = "rejected" // the leader sent it back
	StatusCreated  = "created"  // it became an agent (held, in test)
)

// Origins of a draft: OriginBuilder, or OriginImport + ":" + format (import:custom_gpt).
const (
	OriginBuilder = "builder"
	OriginImport  = "import"
)

// Risk classes as the builder offers them (same words as internal/connections).
const (
	ClassRead        = "READ"
	ClassDraft       = "DRAFT"
	ClassWrite       = "WRITE"
	ClassDestructive = "DESTRUCTIVE"
)

// Limits.
const (
	MaxName         = 60
	MaxTitle        = 80
	MaxPurpose      = 600
	MaxInstructions = 8000
	MaxStarters     = 8
	MaxStarterLen   = 300
	MaxFolders      = 20
	MaxTools        = 30
	MaxPeople       = 200
	MaxPreviews     = 20
	MaxPreviewText  = 2000
	// A practice try is cheap by design: one try may cost up to MaxPreviewCostMicro (micro-USD) and a draft up to MaxDraftCostMicro in all.
	MaxPreviewCostMicro = 100_000
	MaxDraftCostMicro   = 1_000_000
	MaxNote             = 500
	MaxKnowledge        = 100
	MaxProposed         = 100
)

// ToolRef is one capability of one connection of the department.
type ToolRef struct {
	ConnectionID string `json:"connection_id"`
	Capability   string `json:"capability"`
}

// Key identifies the tool in sets and messages.
func (t ToolRef) Key() string { return t.ConnectionID + "|" + t.Capability }

// Tool is what the builder offers: a capability the department allows, with its risk class.
type Tool struct {
	ToolRef
	Provider string `json:"provider"`
	Label    string `json:"label"`
	Class    string `json:"class"`
}

// Folder is a source of the department the agent may read.
type Folder struct {
	ID   string `json:"id"`
	Name string `json:"name"`
}

// Audience says who may use the agent once it exists.
type Audience struct {
	// Mode: "department" (everybody in the department) or "people" (only the listed ones).
	Mode   string   `json:"mode"`
	People []string `json:"people,omitempty"`
}

// Spec is the agent as the person described it.
type Spec struct {
	Name         string    `json:"name"`
	Title        string    `json:"title"`
	Purpose      string    `json:"purpose"`      // what it does, in plain words
	Instructions string    `json:"instructions"` // the role prompt
	Starters     []string  `json:"starters"`     // example requests (guided requests)
	Folders      []string  `json:"folders"`      // ids of folders of the department
	Tools        []ToolRef `json:"tools"`
	// Level is the autonomy it starts with ("" = the department's default). Never above the department's ceiling.
	Level      string   `json:"level"`
	Audience   Audience `json:"audience"`
	TemplateID string   `json:"template_id"` // the role it starts from ("" = assistant)
}

// KnowledgeItem is a file of the original platform that somebody must upload by hand (nothing is fetched).
type KnowledgeItem struct {
	Name string `json:"name"`
	Done bool   `json:"done"`
}

// ProposedConnection is an action of the original agent (an OpenAPI operation, a connector). It is only a PROPOSAL for the
// administrator: it never becomes a tool of the draft by itself.
type ProposedConnection struct {
	Name   string `json:"name"`
	Source string `json:"source"`         // where it came from: openapi, connector, plugin
	Host   string `json:"host,omitempty"` // host of the API (never the whole URL, never a key)
	Method string `json:"method,omitempty"`
	// Risk is a guess from the verb: READ (GET), WRITE (POST/PUT/PATCH), DESTRUCTIVE (DELETE) or "" when unknown.
	Risk   string `json:"risk"`
	Status string `json:"status"` // always "needs_admin_approval"
}

// Unmapped is something in the original that could not be brought over, and why (a code the screen phrases).
type Unmapped struct {
	Code   string `json:"code"`
	Field  string `json:"field,omitempty"`
	Detail string `json:"detail,omitempty"` // short, plain; never the raw content
}

// Finding is something suspicious in imported text.
type Finding struct {
	Code     string `json:"code"`
	Severity string `json:"severity"` // block | warn
	Field    string `json:"field"`
}

// Draft is one draft agent.
type Draft struct {
	ID       string `json:"id"`
	OfficeID string `json:"office_id"`
	Spec     Spec   `json:"spec"`
	Origin   string `json:"origin"`
	Status   string `json:"status"`

	Knowledge []KnowledgeItem      `json:"knowledge"`
	Proposed  []ProposedConnection `json:"proposed_connections"`
	Unmapped  []Unmapped           `json:"unmapped"`
	Findings  []Finding            `json:"findings"`

	CreatedBy  string     `json:"created_by"`
	CreatedAt  time.Time  `json:"created_at"`
	UpdatedAt  time.Time  `json:"updated_at"`
	ProposedBy string     `json:"proposed_by,omitempty"`
	ProposedAt *time.Time `json:"proposed_at,omitempty"`
	DecidedBy  string     `json:"decided_by,omitempty"`
	DecidedAt  *time.Time `json:"decided_at,omitempty"`
	Note       string     `json:"note,omitempty"`
	AgentID    string     `json:"agent_id,omitempty"`
	Previews   int        `json:"previews"`
	// PreviewCostMicro is what the tries of this draft have cost so far, in millionths of a dollar.
	PreviewCostMicro int64 `json:"preview_cost_micro"`
}

// Imported reports whether the draft came from another platform.
func (d Draft) Imported() bool {
	return len(d.Origin) >= len(OriginImport) && d.Origin[:len(OriginImport)] == OriginImport
}

// Problem is one reason a spec cannot be turned into an agent (a code; the screen phrases it).
type Problem struct {
	Code  string `json:"code"`
	Field string `json:"field,omitempty"`
	Ref   string `json:"ref,omitempty"`
}

// Actor is the person acting, as the API resolved them from the session.
type Actor struct {
	UserID string
	// Leads: leads the department of the draft (or belongs to the direction).
	Leads bool
	// Member: belongs to the department (or leads it).
	Member bool
}

// Ceiling is the most a department allows.
type Ceiling struct {
	// MaxLevel is the highest autonomy ("" = approve_each).
	MaxLevel string `json:"max_level"`
	// DefaultLevel is what an agent without its own level starts with ("" = approve_each).
	DefaultLevel string `json:"default_level"`
}
