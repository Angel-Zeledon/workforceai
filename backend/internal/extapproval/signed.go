package extapproval

import (
	"context"
	"errors"
	"fmt"
	"strings"
	"sync"
	"time"

	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/webhooks"
)

// Signed, idempotent callbacks (docs/auditoria-negocio/aprobaciones-y-control.md #5): the approval becomes a step of the
// company's own flow. The company's system calls POST /api/v1/approvals/{id}/decision with the token of scope
// approvals:decide AND, when the organization turned the signature on, a header
//
//	X-AIWOS-Signature: t=<unix seconds>,v1=<hex HMAC-SHA256(secret, "<t>." + body)>
//
// (the same scheme as our outgoing webhooks, so one verifier serves both). The body must carry "approval_id" equal to the one
// in the URL, which binds the signature to ONE approval: a captured call cannot be replayed against another. The timestamp
// is accepted within SignatureTolerance. Every decision carries the system's own reference (external_ref) or an
// Idempotency-Key: the first call decides and is audited, the same call again (a retry, a replay inside the window) gets
// the first answer back and changes nothing, and the same reference with another decision is refused.

// SignatureTolerance is how far the timestamp of a signed call may be from our clock.
const SignatureTolerance = 5 * time.Minute

// HeaderSignature is the header of a signed call.
const HeaderSignature = webhooks.HeaderSignature

// ErrSignature is what a call with a missing or wrong signature reads.
var ErrSignature = fmt.Errorf("%w: the signature of the call is missing or not valid", domain.ErrForbidden)

// ErrReplayConflict is what a repeated reference with another decision reads.
var ErrReplayConflict = fmt.Errorf("%w: that reference already decided this approval another way", domain.ErrConflict)

// Entry is a decision already applied.
type Entry struct {
	Decision string
	Person   string
	At       time.Time
}

// Ledger is the record of the external decisions already applied.
type Ledger interface {
	// Claim reserves (approval, key). claimed is false when it was already reserved: prev is then the first decision.
	Claim(ctx context.Context, org, approvalID, key, decision, person string) (prev Entry, claimed bool, err error)
	// Release gives the reservation back (the decision failed: the system may try again).
	Release(ctx context.Context, org, approvalID, key string) error
}

// SigningStore keeps the sealed signing secret of the organizations.
type SigningStore interface {
	Get(ctx context.Context, org string) (sealed []byte, ok bool, err error)
	Put(ctx context.Context, org string, sealed []byte, hint, by string) error
	Delete(ctx context.Context, org string) error
}

// Sealer seals secrets under the organization's data key (internal/vault).
type Sealer interface {
	Enabled() bool
	Seal(ctx context.Context, org, purpose string, plain []byte) ([]byte, error)
	Unseal(ctx context.Context, org, purpose string, sealed []byte) ([]byte, error)
}

const sealPurpose = "ext-approval-signing"

// Signing is the signing secret of an organization's callbacks.
type Signing struct {
	Store  SigningStore
	Sealer Sealer
}

// Secret is the signing secret of the organization; ok is false when the signature is not turned on.
func (g *Signing) Secret(ctx context.Context, org string) (secret string, ok bool, err error) {
	if g == nil || g.Store == nil {
		return "", false, nil
	}
	sealed, has, err := g.Store.Get(ctx, org)
	if err != nil || !has {
		return "", false, err
	}
	plain, err := g.Sealer.Unseal(ctx, org, sealPurpose, sealed)
	if err != nil {
		return "", true, err
	}
	return string(plain), true, nil
}

// Rotate creates a new secret (turning the signature on) and returns it once.
func (g *Signing) Rotate(ctx context.Context, org, by string) (string, error) {
	if g == nil || g.Store == nil || g.Sealer == nil || !g.Sealer.Enabled() {
		return "", fmt.Errorf("%w: the signature cannot be turned on here", domain.ErrConflict)
	}
	secret, err := webhooks.NewSecret()
	if err != nil {
		return "", err
	}
	sealed, err := g.Sealer.Seal(ctx, org, sealPurpose, []byte(secret))
	if err != nil {
		return "", err
	}
	if err := g.Store.Put(ctx, org, sealed, secret[len(secret)-4:], by); err != nil {
		return "", err
	}
	return secret, nil
}

// Disable turns the signature off.
func (g *Signing) Disable(ctx context.Context, org string) error {
	if g == nil || g.Store == nil {
		return nil
	}
	return g.Store.Delete(ctx, org)
}

// Verify checks the signature of a call against the organization's secret. It answers ok = false when the signature is
// not turned on (nothing to check); an error when it is on and the call is not valid.
func (s *Service) Verify(ctx context.Context, org, header string, body []byte, now time.Time) (checked bool, err error) {
	secret, on, err := s.Signing.Secret(ctx, org)
	if err != nil {
		return true, ErrSignature
	}
	if !on {
		return false, nil
	}
	if strings.TrimSpace(header) == "" {
		return true, ErrSignature
	}
	if err := webhooks.Verify(secret, header, body, now, SignatureTolerance); err != nil {
		return true, ErrSignature
	}
	return true, nil
}

// SigningOn reports whether the organization requires signed calls.
func (s *Service) SigningOn(ctx context.Context, org string) bool {
	_, on, _ := s.Signing.Secret(ctx, org)
	return on
}

// Replay is the answer of a call that was already applied.
type Replay struct {
	Approval domain.Approval `json:"approval"`
	Replayed bool            `json:"replayed"`
}

// IsReplay marks the answer for the HTTP layer (no second audit entry as a new decision).
func (Replay) IsReplay() bool { return true }

var _ = errors.New

// MemLedger is the Ledger in memory (the demo and the tests).
type MemLedger struct {
	mu sync.Mutex
	m  map[string]Entry
}

// NewMemLedger returns an empty ledger.
func NewMemLedger() *MemLedger { return &MemLedger{m: map[string]Entry{}} }

func (l *MemLedger) Claim(_ context.Context, org, approvalID, key, decision, person string) (Entry, bool, error) {
	l.mu.Lock()
	defer l.mu.Unlock()
	k := org + "\x00" + approvalID + "\x00" + key
	if e, ok := l.m[k]; ok {
		return e, false, nil
	}
	l.m[k] = Entry{Decision: decision, Person: person, At: time.Now().UTC()}
	return Entry{}, true, nil
}

func (l *MemLedger) Release(_ context.Context, org, approvalID, key string) error {
	l.mu.Lock()
	defer l.mu.Unlock()
	delete(l.m, org+"\x00"+approvalID+"\x00"+key)
	return nil
}

// MemSigning is the SigningStore in memory.
type MemSigning struct {
	mu sync.Mutex
	m  map[string][]byte
}

// NewMemSigning returns an empty store.
func NewMemSigning() *MemSigning { return &MemSigning{m: map[string][]byte{}} }

func (s *MemSigning) Get(_ context.Context, org string) ([]byte, bool, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	v, ok := s.m[org]
	return v, ok, nil
}

func (s *MemSigning) Put(_ context.Context, org string, sealed []byte, _, _ string) error {
	s.mu.Lock()
	defer s.mu.Unlock()
	s.m[org] = sealed
	return nil
}

func (s *MemSigning) Delete(_ context.Context, org string) error {
	s.mu.Lock()
	defer s.mu.Unlock()
	delete(s.m, org)
	return nil
}
