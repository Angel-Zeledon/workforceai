// Package connectors lets agents use an MCP server that lives inside a company's own network. The company's IT runs a
// small program (the connector, folder connector/ at the repository root) inside the network; it opens ONE outbound
// connection (WebSocket over 443) to this server, authenticated with a long-lived credential, and relays MCP requests
// only to the internal addresses written in its own file. No inbound port is opened on the company side.
//
// What lives here:
//   - the registry: an admin creates a connector and gets a one-time enrolment token; the connector exchanges it for
//     the credential (stored hashed); rotate, re-issue the token, revoke; one organization per connector;
//   - the hub: the live links, the relay of one request through one link (rate limit, payload and time limits);
//   - the transport the MCP client uses, so the relay is invisible to it (connections.ConnectorRelay);
//   - the HTTP side the connector talks to (enrol, link, download).
//
// Isolation: every relay names the organization of the CONNECTION, and the hub refuses a link whose organization is
// another one, so a connection can never reach another organization's connector. The connector's allow-list is its own:
// nothing here can add an address to it. Audit keeps the tool name of each call, never its arguments or its answer.
package connectors

import (
	"errors"
	"time"
)

// Status of a connector record.
const (
	StatusPending = "pending" // created, not enrolled yet (or a new token was issued)
	StatusActive  = "active"
	StatusRevoked = "revoked"
)

// Limits.
const (
	MaxPerOrg        = 20
	EnrolTTL         = 24 * time.Hour
	MaxRequestBytes  = 256 << 10 // body of a relayed request
	MaxResponseBytes = 1 << 20   // body of a relayed answer (same as the MCP client's limit)
	MaxFrameBytes    = 2 << 20   // one frame read from a connector (an answer, base64 included)
	MaxInFlight      = 16        // relayed requests at the same time per connector
	PerMinute        = 300       // relayed requests per minute per connector
	RelayTimeout     = 30 * time.Second
	PingEvery        = 25 * time.Second
	IdleTimeout      = 75 * time.Second
	touchEvery       = time.Minute
	maxNameRunes     = 80
)

// Errors of the registry.
var (
	ErrNotFound     = errors.New("connectors: not found")
	ErrInvalid      = errors.New("connectors: invalid input")
	ErrConflict     = errors.New("connectors: conflict")
	ErrUnauthorized = errors.New("connectors: unauthorized")
	ErrLimit        = errors.New("connectors: too many connectors")
	// ErrOffline: the connector is not connected right now (or is not the organization's).
	ErrOffline = errors.New("connectors: offline")
)

// Errors of one relayed request (the transport turns them into stable codes for the MCP client).
var (
	ErrBusy        = errors.New("connectors: connector is busy")
	ErrRateLimited = errors.New("connectors: relay rate limit")
	ErrNotAllowed  = errors.New("connectors: address not on the connector's allow-list")
	ErrUnreachable = errors.New("connectors: internal server unreachable")
	ErrTimeout     = errors.New("connectors: timeout")
	ErrTooLarge    = errors.New("connectors: payload too large")
)

// Connector is the stored record. Hashes are SHA-256 of high-entropy random tokens; the tokens themselves are shown
// once and never stored.
type Connector struct {
	ID             string
	OrgID          string
	Name           string
	Status         string
	EnrolHash      string // one-time token; empty once used
	EnrolExpiresAt *time.Time
	CredHash       string
	NextCredHash   string // a rotation in progress: both credentials are accepted until the connector uses the new one
	CredHint       string // last characters of the credential, to tell them apart on screen
	Version        string
	Platform       string
	CreatedBy      string
	CreatedAt      time.Time
	EnrolledAt     *time.Time
	LastSeenAt     *time.Time
	RotatedAt      *time.Time
	RevokedAt      *time.Time
	RevokedBy      string
}

// View is what the admin screen gets (no hashes). State: waiting (not enrolled), online, offline, revoked.
type View struct {
	ID             string     `json:"id"`
	Name           string     `json:"name"`
	Status         string     `json:"status"`
	State          string     `json:"state"`
	Online         bool       `json:"online"`
	Version        string     `json:"version,omitempty"`
	Platform       string     `json:"platform,omitempty"`
	CredHint       string     `json:"cred_hint,omitempty"`
	CreatedAt      time.Time  `json:"created_at"`
	EnrolledAt     *time.Time `json:"enrolled_at,omitempty"`
	LastSeenAt     *time.Time `json:"last_seen_at,omitempty"`
	EnrolExpiresAt *time.Time `json:"enrol_expires_at,omitempty"`
	RevokedAt      *time.Time `json:"revoked_at,omitempty"`
}
