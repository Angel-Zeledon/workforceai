// Package siem ships the tamper-evident audit trail of a company to the systems of its security team: OpenTelemetry (OTLP/HTTP
// logs), syslog over TLS with CEF payloads, and a signed HTTPS webhook. One streamer per sink reads the hash chain of the
// organization IN ORDER from a stored cursor, checks every link of the chain before it ships anything, sends a batch and moves
// the cursor only after the receiver acknowledged it. Consequences, by design:
//
//   - nothing is lost: a sink that is down for hours keeps its cursor; when it is back the stream continues from the first entry it
//     never acknowledged (backoff only spaces the attempts);
//   - delivery is at least once: after a crash between the acknowledgement and the cursor write the batch is sent again, with the
//     same entry ids (org + seq + hash) and the same idempotency key, so a receiver that keeps the last seq it saw drops repeats;
//   - a chain that was tampered with (an entry changed, removed or reordered, or the tail cut) is detected by the streamer itself: it
//     ships the valid entries before the break, stops there, and shows "tampered" to the platform administration (IT) instead of
//     forwarding forged history to the security team;
//   - nothing secret leaves: secrets in strings are masked, and the sink's own credentials are sealed in the vault and never read back;
//     personal data follows the sink's mode (the company's data mode: mask, strict, allow).
package siem

import (
	"context"
	"errors"
	"sort"
	"sync"
	"time"
)

// Kinds of sink.
const (
	KindOTLP    = "otlp"
	KindSyslog  = "syslog"
	KindWebhook = "webhook"
)

// Kinds is the closed list.
var Kinds = []string{KindOTLP, KindSyslog, KindWebhook}

// Personal data modes of a sink (same words as the departments' data mode, internal/piimode).
const (
	PIIMask   = "mask"   // identifiers and secrets inside texts are masked (default)
	PIIStrict = "strict" // no details at all, actors pseudonymized: only what happened, when, to what
	PIIAllow  = "allow"  // details as stored (they were already metadata-only); secrets are still masked
)

// Status of a sink.
const (
	StatusNew      = "new"      // nothing sent yet
	StatusOK       = "ok"       // the last attempt worked
	StatusFailing  = "failing"  // the receiver does not accept; retrying with backoff, the cursor stays
	StatusTampered = "tampered" // the chain is broken at LastError's seq; the stream is stopped until IT decides
	StatusPaused   = "paused"   // switched off by IT
)

// Errors.
var (
	ErrInvalid  = errors.New("siem: invalid sink")
	ErrNotFound = errors.New("siem: sink not found")
	ErrNoVault  = errors.New("siem: the vault is not enabled, credentials cannot be stored")
)

// Sink is one destination of one organization, with its cursor.
type Sink struct {
	ID        string    `json:"id"`
	OrgID     string    `json:"-"`
	Kind      string    `json:"kind"`
	Name      string    `json:"name"`
	URL       string    `json:"url"` // OTLP: https://host/v1/logs. Webhook: https URL. Syslog: host:port (TLS)
	PII       string    `json:"pii"`
	Enabled   bool      `json:"enabled"`
	HasSecret bool      `json:"has_secret"` // credentials are stored (never returned)
	CreatedBy string    `json:"created_by,omitempty"`
	CreatedAt time.Time `json:"created_at"`

	// The cursor: the last entry the receiver acknowledged.
	CursorSeq  int64  `json:"cursor_seq"`
	CursorHash string `json:"-"`

	Status      string     `json:"status"`
	LastError   string     `json:"last_error,omitempty"` // a stable code, never a network address or a message of the receiver
	FailStreak  int        `json:"fail_streak"`
	NextAttempt time.Time  `json:"next_attempt"`
	LastOKAt    *time.Time `json:"last_ok_at,omitempty"`
	Delivered   int64      `json:"delivered"`
}

// Credentials of a sink (sealed in the vault; never returned by the API).
type Credentials struct {
	Headers       map[string]string `json:"headers,omitempty"`        // OTLP / webhook: for example Authorization
	SigningSecret string            `json:"signing_secret,omitempty"` // webhook
	CAPEM         string            `json:"ca_pem,omitempty"`         // syslog: the company's own CA
}

// Store keeps the sinks and their cursors (memory, or Postgres: migration 1360).
type Store interface {
	Put(ctx context.Context, s Sink, sealed []byte) error
	// Update changes name, URL, mode and enabled flag; sealed != nil replaces the credentials.
	Update(ctx context.Context, s Sink, sealed []byte) error
	Get(ctx context.Context, org, id string) (Sink, []byte, bool, error)
	List(ctx context.Context, org string) ([]Sink, error)
	Delete(ctx context.Context, org, id string) error
	// Advance moves the cursor from fromSeq to toSeq (with the hash of toSeq) only if it is still at fromSeq: two instances working
	// the same sink cannot move it backwards or skip. It reports whether it moved.
	Advance(ctx context.Context, org, id string, fromSeq, toSeq int64, toHash string, n int, at time.Time) (bool, error)
	// SetState records the outcome of an attempt that did not move the cursor.
	SetState(ctx context.Context, org, id, status, lastErr string, failStreak int, next time.Time) error
	// SetCursor places the cursor (a new sink, or IT acknowledging a broken chain) and clears the state.
	SetCursor(ctx context.Context, org, id string, seq int64, hash string) error
}

// MemStore is the in-memory store (tests, no-database runs).
type MemStore struct {
	mu   sync.Mutex
	rows map[string]memRow
}

type memRow struct {
	s      Sink
	sealed []byte
}

func NewMemStore() *MemStore { return &MemStore{rows: map[string]memRow{}} }

func k(org, id string) string { return org + "\x00" + id }

func (m *MemStore) Put(_ context.Context, s Sink, sealed []byte) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	m.rows[k(s.OrgID, s.ID)] = memRow{s, sealed}
	return nil
}

func (m *MemStore) Update(_ context.Context, s Sink, sealed []byte) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	r, ok := m.rows[k(s.OrgID, s.ID)]
	if !ok {
		return ErrNotFound
	}
	r.s.Name, r.s.URL, r.s.PII, r.s.Enabled = s.Name, s.URL, s.PII, s.Enabled
	if sealed != nil {
		r.sealed, r.s.HasSecret = sealed, true
	}
	m.rows[k(s.OrgID, s.ID)] = r
	return nil
}

func (m *MemStore) Get(_ context.Context, org, id string) (Sink, []byte, bool, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	r, ok := m.rows[k(org, id)]
	return r.s, r.sealed, ok, nil
}

func (m *MemStore) List(_ context.Context, org string) ([]Sink, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	var out []Sink
	for _, r := range m.rows {
		if r.s.OrgID == org {
			out = append(out, r.s)
		}
	}
	sortSinks(out)
	return out, nil
}

func (m *MemStore) Delete(_ context.Context, org, id string) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	delete(m.rows, k(org, id))
	return nil
}

func (m *MemStore) Advance(_ context.Context, org, id string, from, to int64, hash string, n int, at time.Time) (bool, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	r, ok := m.rows[k(org, id)]
	if !ok || r.s.CursorSeq != from {
		return false, nil
	}
	r.s.CursorSeq, r.s.CursorHash, r.s.Delivered = to, hash, r.s.Delivered+int64(n)
	r.s.Status, r.s.LastError, r.s.FailStreak, r.s.LastOKAt = StatusOK, "", 0, &at
	m.rows[k(org, id)] = r
	return true, nil
}

func (m *MemStore) SetState(_ context.Context, org, id, status, lastErr string, fails int, next time.Time) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	r, ok := m.rows[k(org, id)]
	if !ok {
		return ErrNotFound
	}
	r.s.Status, r.s.LastError, r.s.FailStreak, r.s.NextAttempt = status, lastErr, fails, next
	m.rows[k(org, id)] = r
	return nil
}

func (m *MemStore) SetCursor(_ context.Context, org, id string, seq int64, hash string) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	r, ok := m.rows[k(org, id)]
	if !ok {
		return ErrNotFound
	}
	r.s.CursorSeq, r.s.CursorHash = seq, hash
	r.s.Status, r.s.LastError, r.s.FailStreak, r.s.NextAttempt = StatusNew, "", 0, time.Time{}
	m.rows[k(org, id)] = r
	return nil
}

func sortSinks(s []Sink) {
	sort.Slice(s, func(i, j int) bool {
		if !s[i].CreatedAt.Equal(s[j].CreatedAt) {
			return s[i].CreatedAt.Before(s[j].CreatedAt)
		}
		return s[i].ID < s[j].ID
	})
}
