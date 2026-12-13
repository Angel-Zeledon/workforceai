// Package triggers starts work from events: a new file in a department's folder, a signed webhook from a company system,
// or an event pushed by an ERP connector. Every trigger belongs to ONE department (an office of the tree) and can only
// start agents that work for that department; what arrives is third-party content, so the request it starts is tainted
// (every side effect needs a person).
//
// What keeps it safe, in the order an event meets it (each refusal is recorded and audited with its reason):
//
//   - the signature: HMAC-SHA256 over "<timestamp>.<body>" with the trigger's own secret, five minutes of tolerance, and
//     a replay cache of what was already accepted (the same signed message twice, or the same event id twice, starts
//     nothing the second time);
//   - the organization's kill switch and read-only mode;
//   - loop protection: an event an AGENT caused (a file it wrote, the echo of a write it made in the ERP) is ignored unless
//     the trigger asks for it, carries the chain of triggers that led to it, and is refused when the chain contains the
//     trigger itself or is longer than MaxDepth; three loop refusals in ten minutes pause the trigger;
//   - dedupe of the same payload, a cooldown between starts, a rate limit per trigger and per organization;
//   - the department: the agent must still work for it, the folder must still be inside its own folder;
//   - the budget of the department and of every department above it (the strictest wins);
//   - then the request is submitted exactly like POST /requests (agents paused, caps, approvals).
package triggers

import (
	"errors"
	"time"
)

// Kinds.
const (
	KindWebhook   = "webhook"         // a signed POST from any company system
	KindConnector = "connector_event" // a signed POST that names a connection (an ERP) and the event types it subscribes to
	KindFolder    = "folder"          // a new file (or version) under a folder of the department
	KindSchedule  = "schedule"        // a cron-like schedule, read in the time zone of the trigger
)

// Kinds is the list a screen offers.
var Kinds = []string{KindWebhook, KindConnector, KindFolder, KindSchedule}

// Limits.
const (
	MaxName           = 80
	MaxInstruction    = 2000
	DefaultPerHour    = 20
	MaxPerHour        = 60
	DefaultCooldown   = 30 // seconds between two starts
	MaxCooldown       = 3600
	MaxPerOrgHour     = 300
	MaxPerOffice      = 20
	MaxBody           = 256 << 10
	MaxEventTypes     = 20
	MaxIdemKey        = 200
	TimestampSkew     = 5 * time.Minute
	DedupeWindow      = 10 * time.Minute
	SeenRetention     = 7 * 24 * time.Hour
	RunsRetention     = 30 * 24 * time.Hour
	RateWindow        = time.Hour
	MaxDepth          = 3
	LineageWindow     = 30 * time.Minute
	EchoWindow        = 2 * time.Minute
	BreakerWindow     = 10 * time.Minute
	BreakerLoops      = 3
	SecretGrace       = 10 * time.Minute
	SchedulerTick     = 30 * time.Second
	SchedulerLease    = 90 * time.Second
	ScheduleCatchUp   = 10 * time.Minute // a schedule that was missed (server down) fires only what is at most this old
	maxExcerptRunes   = 3000
	MaxRunsListed     = 100
	DefaultRunsListed = 30
)

// Why an event did not start work (the "reason" of a run and of the audit entry).
const (
	SkipDisabled      = "disabled"
	SkipPaused        = "paused"
	SkipOrgBlocked    = "org_blocked" // kill switch or read-only mode
	SkipEventType     = "event_type"  // the trigger does not subscribe to it
	SkipFolder        = "folder_out_of_office"
	SkipAgentOrigin   = "agent_origin"    // an agent caused it and the trigger does not react to agents
	SkipLoop          = "loop"            // the chain of triggers came back to this one
	SkipTooDeep       = "too_deep"        // a chain longer than MaxDepth
	SkipDuplicate     = "duplicate_event" // the same event id or signed message
	SkipSamePayload   = "duplicate_payload"
	SkipCooldown      = "cooldown"
	SkipRate          = "rate_limited"
	SkipOrgRate       = "org_rate_limited"
	SkipOtherOffice   = "agent_other_office"
	SkipOfficeGone    = "office_unavailable"
	SkipBudget        = "budget_exceeded"
	SkipBudgetUnk     = "budget_unavailable"
	SkipRefused       = "request_refused"
	SkipNoRequester   = "no_requester"
	SkipRequesterLeft = "requester_left" // the person the work is for no longer belongs to the department
	SkipUnavailable   = "activity_unavailable"
)

// Run statuses.
const (
	RunStarted = "started"
	RunSkipped = "skipped"
)

// Errors with their own HTTP mapping.
var (
	// ErrUnauthorized covers an unknown trigger, a missing or wrong signature and a stale timestamp alike: the caller
	// cannot tell them apart.
	ErrUnauthorized = errors.New("triggers: unauthorized")
	ErrTooLarge     = errors.New("triggers: body too large")
	ErrRateLimited  = errors.New("triggers: rate limited")
)

// Trigger is one trigger.
type Trigger struct {
	ID          string `json:"id"`
	OfficeID    string `json:"office_id"`
	Name        string `json:"name"`
	Kind        string `json:"kind"`
	Instruction string `json:"instruction"`
	// AgentID gives the work to one agent of the department ("" = the department's assistant plans it).
	AgentID string `json:"agent_id"`
	Enabled bool   `json:"enabled"`
	// PausedReason is set by the system when it stopped the trigger itself ("loop_suspected"); a person resumes it.
	PausedReason    string `json:"paused_reason,omitempty"`
	MaxPerHour      int    `json:"max_per_hour"`
	CooldownSeconds int    `json:"cooldown_seconds"`
	// FolderPath (kind folder) is the folder watched: it must be the department's own folder or a folder below it.
	FolderPath string `json:"folder_path,omitempty"`
	// ConnectionID (kind connector_event) is the connection (an ERP) whose events this trigger listens to.
	ConnectionID string `json:"connection_id,omitempty"`
	// EventTypes filters what a webhook or connector trigger starts on ("invoice.overdue"); empty = every type (webhook).
	EventTypes []string `json:"event_types"`
	// AllowAgentEvents lets the trigger react to files an agent wrote (never on by default: it is how loops start).
	AllowAgentEvents bool `json:"allow_agent_events"`
	// Cron and Timezone (kind schedule): "0 9 * * mon-fri" read in an IANA zone ("America/Mexico_City").
	Cron     string `json:"cron,omitempty"`
	Timezone string `json:"timezone,omitempty"`
	// NextAt is when the schedule fires next (computed for the screen, never stored).
	NextAt *time.Time `json:"next_at,omitempty"`

	SecretSealed     []byte     `json:"-"`
	SecretHint       string     `json:"secret_hint,omitempty"`
	PrevSecretSealed []byte     `json:"-"`
	PrevUntil        *time.Time `json:"-"`

	RequestedBy string     `json:"requested_by"`
	CreatedBy   string     `json:"created_by"`
	CreatedAt   time.Time  `json:"created_at"`
	UpdatedAt   time.Time  `json:"updated_at"`
	LastFiredAt *time.Time `json:"last_fired_at,omitempty"`
}

// View is a trigger as a screen sees it (never a secret).
type View struct {
	Trigger
	// EventPath is the address the company system posts to ("/api/v1/triggers/<id>/events"); "" for a folder trigger.
	EventPath string `json:"event_path,omitempty"`
}

// Created is returned at creation and at rotation: Secret is the only copy.
type Created struct {
	View
	Secret string `json:"secret,omitempty"`
}

// Input creates or edits a trigger. Office, kind and connection are fixed after creation.
type Input struct {
	Name             string   `json:"name"`
	Kind             string   `json:"kind"`
	Instruction      string   `json:"instruction"`
	AgentID          string   `json:"agent_id"`
	Enabled          *bool    `json:"enabled"`
	MaxPerHour       int      `json:"max_per_hour"`
	CooldownSeconds  *int     `json:"cooldown_seconds"`
	FolderPath       string   `json:"folder_path"`
	ConnectionID     string   `json:"connection_id"`
	EventTypes       []string `json:"event_types"`
	AllowAgentEvents *bool    `json:"allow_agent_events"`
	Cron             string   `json:"cron"`
	Timezone         string   `json:"timezone"`
}

// Origin says who caused an event.
type Origin struct {
	Kind    string // external | human | agent | inbox | system
	AgentID string
}

// Event is what happened.
type Event struct {
	Type    string
	IdemKey string
	Payload []byte // the body, for the excerpt and the hash (never stored)
	Origin  Origin
	// Folder events.
	Path    string
	FileID  string
	Version int
	// ConnectionID is the connection an event of a connector trigger came through (from the signed body or header).
	// Scheduled is the wall-clock occurrence of a schedule ("2026-03-08T02:30").
	Scheduled string
	// Quiet: a duplicate of this event is not worth a record (the scheduler of another instance fired it).
	Quiet bool
	Echo  bool // set by the service: an agent wrote to the connection a moment ago
}

// Run is the record of one event meeting one trigger.
type Run struct {
	ID          string    `json:"id"`
	TriggerID   string    `json:"trigger_id"`
	OfficeID    string    `json:"office_id"`
	At          time.Time `json:"at"`
	Status      string    `json:"status"`
	Reason      string    `json:"reason,omitempty"`
	RequestID   string    `json:"request_id,omitempty"`
	EventType   string    `json:"event_type,omitempty"`
	PayloadHash string    `json:"-"`
	AgentID     string    `json:"agent_id,omitempty"`
	Depth       int       `json:"depth"`
	Lineage     []string  `json:"-"`
	Origin      string    `json:"origin,omitempty"`
}

// Outcome is what the sender of an event is told.
type Outcome struct {
	Started   bool   `json:"started"`
	Duplicate bool   `json:"duplicate,omitempty"`
	Reason    string `json:"reason,omitempty"`
	RequestID string `json:"request_id,omitempty"`
}
