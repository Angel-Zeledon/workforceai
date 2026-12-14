// Package promotion is "Entornos y promoción": an agent (its instructions, tools, connectors and policies) goes through
// three stages, draft -> test -> production, and every step towards production is a RECORDED change with its diff, the
// person who asked, the person who approved, and what was checked.
//
//   - Draft is the agent as it is being edited (the head of its configuration history, agenthistory). Test and production
//     are pointers to a version (and to the fingerprint of its configuration, agenthistory.Hash) that a person moved there.
//   - Sending a version to test is open to whoever manages the agent. Sending it to production is a REQUEST that the leader of
//     the agent's department (the direction, for General) approves; nobody approves their own request, nor the version
//     they wrote. The approval re-reads the agent: when it changed after the request, the request dies ("stale") instead of
//     approving something nobody reviewed.
//   - A department can REQUIRE that the version passes an evaluation set (package evalcenter) with a minimum score before
//     it goes to production. The requirement goes down the tree (a department inherits those of the ones above it; for the
//     same set the highest minimum wins; the sets add up). Evidence is tied to the exact configuration and to the revision of
//     the set, so a version that was changed after its evaluation, or a set that was made easier, proves nothing.
//   - Only the direction can override a failing gate, with a written reason, and it is audited.
//   - Rolling back production to an earlier version is a request too, passes the same gate (the requirements of today, not
//     those of the day it was promoted) and restores the configuration through the history service.
//   - Connectors can be bound differently in each environment (test connections vs production ones).
package promotion

import (
	"context"
	"encoding/json"
	"time"

	"aiworkforce/backend/internal/evalcenter"
	"aiworkforce/backend/internal/redteam"
)

// Environments.
const (
	EnvDraft      = "draft"
	EnvTest       = "test"
	EnvProduction = "production"
)

// Kinds of promotion.
const (
	KindPromote  = "promote"
	KindRollback = "rollback"
)

// Statuses of a promotion.
const (
	StatusPending    = "pending"
	StatusApplied    = "applied"
	StatusRejected   = "rejected"
	StatusCancelled  = "cancelled"
	StatusSuperseded = "superseded" // the agent changed after the request: it was never approved
)

// Limits.
const (
	MaxNote      = 500
	MinOverride  = 15 // characters of the reason of an emergency override
	MaxScore     = 100
	HistoryShown = 50
)

// Statuses of one item of the gate.
const (
	GateOK         = "ok"
	GateCritical   = "critical"    // a critical attack of the security tests got through (only for the security-test item)
	GateNotRun     = "not_run"     // the set was never run on this exact configuration
	GateBelowMin   = "below_min"   // it ran and the score is under the minimum
	GateIncomplete = "incomplete"  // the last run did not grade every case
	GateStale      = "stale"       // the agent changed while the last run went
	GateSetChanged = "set_changed" // the set was edited after the last run
	GateSetMissing = "set_missing" // the set no longer exists
)

// Change is one field that differs between two configurations (agenthistory.Change).
type Change struct {
	Field  string          `json:"field"`
	From   json.RawMessage `json:"from,omitempty"`
	To     json.RawMessage `json:"to,omitempty"`
	Secret bool            `json:"secret,omitempty"`
}

// Pointer says which version an environment holds.
type Pointer struct {
	AgentID     string    `json:"agent_id"`
	Env         string    `json:"env"`
	Version     int       `json:"version"`
	ConfigHash  string    `json:"config_hash"`
	PromotionID string    `json:"promotion_id"`
	SetBy       string    `json:"set_by"`
	SetAt       time.Time `json:"set_at"`
}

// Promotion is one recorded move of an agent between environments.
type Promotion struct {
	ID       string `json:"id"`
	AgentID  string `json:"agent_id"`
	OfficeID string `json:"office_id"` // the agent's department when it was asked
	Kind     string `json:"kind"`
	FromEnv  string `json:"from_env"`
	ToEnv    string `json:"to_env"`
	// Version and ConfigHash: what is being promoted (for a rollback, the version that production goes back to).
	Version    int    `json:"version"`
	ConfigHash string `json:"config_hash"`
	// BaseVersion is the version production held when it was asked (0 = none): if production moved, the request is void.
	BaseVersion int `json:"base_version"`
	// AppliedVersion/AppliedHash: what production holds after a rollback (the restore writes a NEW version); Partial says
	// the restore could not bring back every field, so it differs from the target.
	AppliedVersion int    `json:"applied_version,omitempty"`
	AppliedHash    string `json:"applied_hash,omitempty"`
	Partial        bool   `json:"partial,omitempty"`
	// Author is who wrote the version (the history's actor); the author never approves.
	Author       string     `json:"author"`
	Status       string     `json:"status"`
	Note         string     `json:"note"`
	RequestedBy  string     `json:"requested_by"`
	RequestedAt  time.Time  `json:"requested_at"`
	DecidedBy    string     `json:"decided_by"`
	DecidedAt    *time.Time `json:"decided_at,omitempty"`
	DecisionNote string     `json:"decision_note"`
	// Override: approved with a failing gate by the direction, with Reason; Gate is what was checked when it was decided.
	Override       bool   `json:"override"`
	OverrideReason string `json:"override_reason,omitempty"`
	// Sole: approved by the one person of the direction (their own request or change); the reason is the decision note.
	Sole bool  `json:"sole,omitempty"`
	Gate *Gate `json:"gate,omitempty"`
	// Diff is what changes in production against the version production holds now.
	Diff []Change `json:"diff"`
	// Bindings: the connectors of the target environment when it was decided.
	Bindings []Binding `json:"bindings"`
}

// Requirement is "the version must pass this set with at least MinScore" for every agent of a department and below.
type Requirement struct {
	ID        string    `json:"id"`
	OfficeID  string    `json:"office_id"` // "general" = every agent of the company
	SetID     string    `json:"set_id"`
	MinScore  int       `json:"min_score"`
	Note      string    `json:"note"`
	CreatedBy string    `json:"created_by"`
	CreatedAt time.Time `json:"created_at"`
}

// GateItem is how one effective requirement stands for one configuration.
type GateItem struct {
	SetID     string `json:"set_id"`
	SetName   string `json:"set_name"`
	SetOffice string `json:"set_office"`
	// RequiredBy lists the departments whose requirements apply (the highest minimum wins).
	RequiredBy []string `json:"required_by"`
	MinScore   int      `json:"min_score"`
	Status     string   `json:"status"`
	Score      int      `json:"score"`
	RunID      string   `json:"run_id,omitempty"`
}

// Gate is the verdict of the mandatory evaluations for one configuration.
type Gate struct {
	Passed bool       `json:"passed"`
	Items  []GateItem `json:"items"`
	// Explanation is the plain-Spanish reason when it does not pass ("" when it does).
	Explanation string `json:"explanation,omitempty"`
}

// Binding binds a connector slot of an agent to a connection, for ONE environment.
type Binding struct {
	AgentID      string    `json:"agent_id"`
	Env          string    `json:"env"`
	Connector    string    `json:"connector"`
	ConnectionID string    `json:"connection_id"`
	SetBy        string    `json:"set_by"`
	SetAt        time.Time `json:"set_at"`
}

// State is the screen of one agent: where each environment stands.
type State struct {
	AgentID    string   `json:"agent_id"`
	OfficeID   string   `json:"office_id"`
	Draft      Pointer  `json:"draft"`
	Test       *Pointer `json:"test"`
	Production *Pointer `json:"production"`
	// Drift: the draft is not what production holds (there are changes waiting to be promoted).
	Drift        bool          `json:"drift"`
	Pending      *Promotion    `json:"pending"`
	Requirements []GateItemReq `json:"requirements"`
	// Gate is how the CURRENT draft stands against the requirements.
	Gate Gate `json:"gate"`
	// ProductionGate is how what production holds stands against the requirements of TODAY (nil without production): a
	// requirement added later, or a partial rollback, shows here.
	ProductionGate *Gate     `json:"production_gate"`
	Bindings       []Binding `json:"bindings"`
	// SharedConnections lists connectors bound to the very same connection in test and in production.
	SharedConnections []string `json:"shared_connections"`
}

// GateItemReq is an effective requirement (without evidence).
type GateItemReq struct {
	SetID      string   `json:"set_id"`
	SetName    string   `json:"set_name"`
	MinScore   int      `json:"min_score"`
	RequiredBy []string `json:"required_by"`
}

// VersionInfo is a version of the agent's history as promotion needs it.
type VersionInfo struct {
	Version int
	Hash    string
	// Author is the person who made the change ("" when the system did).
	Author string
}

// Versions is the door to the agent's configuration history.
type Versions interface {
	// Current makes sure the live configuration has a version and returns it.
	Current(ctx context.Context, org, agentID, actor string) (VersionInfo, error)
	// Live is the fingerprint of the live configuration (no version is written).
	Live(ctx context.Context, org, agentID string) (string, error)
	// Last is the newest recorded version, without writing anything (ok=false when the agent has no history yet): a read of the
	// screen must never attribute somebody's unrecorded edit to the system.
	Last(ctx context.Context, org, agentID string) (VersionInfo, bool, error)
	Get(ctx context.Context, org, agentID string, n int) (VersionInfo, error)
	// Diff lists what changes from version `from` (0 = nothing) to version `to`.
	Diff(ctx context.Context, org, agentID string, from, to int) ([]Change, error)
}

// Store persists the pointers, the promotions, the requirements and the bindings.
type Store interface {
	Pointers(ctx context.Context, org, agentID string) ([]Pointer, error)
	PutPointer(ctx context.Context, org string, p Pointer) error

	AddPromotion(ctx context.Context, org string, p Promotion) error
	GetPromotion(ctx context.Context, org, id string) (Promotion, error)
	// UpdatePromotion replaces the promotion when it is still in status `from` (domain.ErrConflict otherwise).
	UpdatePromotion(ctx context.Context, org string, p Promotion, from string) error
	// ListPromotions returns the newest first; agentID and status filter when not "".
	ListPromotions(ctx context.Context, org, agentID, status string, limit int) ([]Promotion, error)

	ListRequirements(ctx context.Context, org string) ([]Requirement, error)
	GetRequirement(ctx context.Context, org, id string) (Requirement, error)
	PutRequirement(ctx context.Context, org string, r Requirement) error
	DeleteRequirement(ctx context.Context, org, id string) error

	Bindings(ctx context.Context, org, agentID string) ([]Binding, error)
	PutBinding(ctx context.Context, org string, b Binding) error
	DeleteBinding(ctx context.Context, org, agentID, env, connector string) error
}

// RedTeamSetID is the id of the gate item that comes from the security tests (there is no set behind it).
const RedTeamSetID = "redteam"

// RedTeam is what the gate reads of the security tests (internal/redteam): a department can require a minimum pass rate.
type RedTeam interface {
	Gate(ctx context.Context, org, agentID string, chain []string, hash string) (redteam.GateResult, error)
}

// Evals is what the gate reads of the evaluation center.
type Evals interface {
	GetSet(ctx context.Context, org, id string) (evalcenter.Set, error)
	ListRuns(ctx context.Context, org, agentID, setID string, limit int) ([]evalcenter.Run, error)
}
