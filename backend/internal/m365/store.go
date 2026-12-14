// Package m365 is the Microsoft 365 entry of a company (decision of the owner, 2026-12-13): `@mymlflow Office` in Teams (a Bot
// Framework bot, with approvals as Adaptive Cards) and the add-ins of Word, Excel, PowerPoint and Outlook.
//
// What this package guarantees, and the rest of the app keeps:
//
//   - The organization of every call is the one BOUND to the Microsoft tenant that signed it (Bot Framework JWT or Entra
//     token, verified against Microsoft's keys). A caller never names an organization; a tenant that is not bound is refused.
//   - The person is the platform user whose VERIFIED e-mail is the one Microsoft asserts for that tenant. Their role is read
//     now, on every request: a removed or demoted person loses Teams and the add-ins at once.
//   - A request runs exactly as that person's chat does (same router, "may this person use this agent", budgets, DLP,
//     audit), restricted to the departments the administrator enabled. Nothing here grants a permission.
//   - An approval pressed in Teams is decided through the same approvals of the app as the person (their own id and role):
//     separation of duties, double approval and "never your own request" apply. The press must carry a signature we made
//     for that approval, and is applied once.
//   - Nothing is ever sent by the add-ins: Outlook drafts are written into the compose window and the person sends.
//
// The package knows nothing about HTTP routing or the orchestrator; internal/api wires it.
package m365

import (
	"context"
	"errors"
	"slices"
	"strings"
	"sync"
	"time"
)

// Errors.
var (
	ErrNotFound    = errors.New("m365: not found")
	ErrTenantTaken = errors.New("m365: that Microsoft tenant is already bound to another organization")
	ErrInvalid     = errors.New("m365: invalid input")
	// ErrNotProven: the tenant is claimed but no administrator of it has signed in to prove it is theirs (see proof.go).
	ErrNotProven = errors.New("m365: the Microsoft tenant is not proven yet")
)

// Record is the binding of an organization to its Microsoft tenant.
type Record struct {
	OrgID    string   `json:"-"`
	TenantID string   `json:"tenant_id"`
	Enabled  bool     `json:"enabled"`
	Offices  []string `json:"offices"` // departments that may use it; empty = all
	Locale   string   `json:"locale"`
	// HighRiskInApp keeps the approvals of high risk (and code runs) out of Teams: the card only opens the app.
	HighRiskInApp bool      `json:"high_risk_in_app"`
	UpdatedBy     string    `json:"updated_by,omitempty"`
	UpdatedAt     time.Time `json:"updated_at"`
	// Verified is the PROOF of ownership: an Entra administrator of the tenant signed in through our OIDC flow and the token's tid
	// matched (proof.go). Until then the claim is pending and the bot and the add-ins refuse the tenant. Only Store.Verify sets it;
	// Put keeps it while the tenant id is the same and clears it when the tenant changes.
	Verified   bool      `json:"verified"`
	VerifiedAt time.Time `json:"verified_at,omitempty"`
	VerifiedBy string    `json:"verified_by,omitempty"`
}

// AllowsOffice reports whether the department may use Microsoft 365 (an empty list = all of them).
func (r Record) AllowsOffice(id string) bool {
	return len(r.Offices) == 0 || slices.Contains(r.Offices, id)
}

// Ref is where to write to a person in Teams.
type Ref struct {
	OrgID, UserID, Conversation, ServiceURL string
	UpdatedAt                               time.Time
}

// Store is the persistence of the package.
type Store interface {
	GetByOrg(ctx context.Context, org string) (Record, bool, error)
	// ByTenant finds the organization a tenant is bound to AND proven for (a public call arrives without an organization). A
	// pending (unproven) claim is never returned.
	ByTenant(ctx context.Context, tenant string) (Record, bool, error)
	// Put saves the claim (pending unless this very tenant was already proven for the organization); ErrTenantTaken when another
	// organization already holds the tenant proven. The Verified fields of r are ignored.
	Put(ctx context.Context, r Record) error
	// Verify marks the organization's claim on this tenant as proven by the administrator `by`. ErrNotFound when the organization no
	// longer claims that tenant; ErrTenantTaken when another organization proved it first.
	Verify(ctx context.Context, org, tenant, by string) error
	// Delete removes the binding and everything attached (links, references, dedupe).
	Delete(ctx context.Context, org string) error

	GetLink(ctx context.Context, org, tenant, oid string) (userID string, ok bool, err error)
	PutLink(ctx context.Context, org, tenant, oid, userID string) error
	DeleteLinksOf(ctx context.Context, org, userID string) error

	PutRef(ctx context.Context, r Ref) error
	GetRef(ctx context.Context, org, userID string) (Ref, bool, error)

	// Claim registers a dedupe key; false = it was already claimed (a replay).
	Claim(ctx context.Context, org, key string) (bool, error)
}

// ---- memory implementation (tests, and the deployment without Postgres) ----

// MemStore implements Store in memory.
type MemStore struct {
	mu     sync.Mutex
	rec    map[string]Record
	links  map[string]string
	refs   map[string]Ref
	claims map[string]bool
}

// NewMemStore returns an empty store.
func NewMemStore() *MemStore {
	return &MemStore{rec: map[string]Record{}, links: map[string]string{}, refs: map[string]Ref{}, claims: map[string]bool{}}
}

func key(parts ...string) string { return strings.Join(parts, "\x00") }

func (m *MemStore) GetByOrg(_ context.Context, org string) (Record, bool, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	r, ok := m.rec[org]
	return r, ok, nil
}

func (m *MemStore) ByTenant(_ context.Context, tenant string) (Record, bool, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	for _, r := range m.rec {
		if r.Verified && strings.EqualFold(r.TenantID, tenant) {
			return r, true, nil
		}
	}
	return Record{}, false, nil
}

func (m *MemStore) Put(_ context.Context, r Record) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	for org, o := range m.rec {
		if org != r.OrgID && o.Verified && strings.EqualFold(o.TenantID, r.TenantID) {
			return ErrTenantTaken
		}
	}
	r.Verified, r.VerifiedAt, r.VerifiedBy = false, time.Time{}, ""
	if old, ok := m.rec[r.OrgID]; ok {
		if strings.EqualFold(old.TenantID, r.TenantID) {
			r.Verified, r.VerifiedAt, r.VerifiedBy = old.Verified, old.VerifiedAt, old.VerifiedBy
		} else {
			for k := range m.links { // another tenant: the old links no longer mean anything
				if strings.HasPrefix(k, r.OrgID+"\x00") {
					delete(m.links, k)
				}
			}
		}
	}
	m.rec[r.OrgID] = r
	return nil
}

func (m *MemStore) Verify(_ context.Context, org, tenant, by string) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	r, ok := m.rec[org]
	if !ok || !strings.EqualFold(r.TenantID, tenant) {
		return ErrNotFound
	}
	for o, x := range m.rec {
		if o != org && x.Verified && strings.EqualFold(x.TenantID, tenant) {
			return ErrTenantTaken
		}
	}
	r.Verified, r.VerifiedAt, r.VerifiedBy = true, time.Now().UTC(), by
	m.rec[org] = r
	return nil
}

func (m *MemStore) Delete(_ context.Context, org string) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	delete(m.rec, org)
	for k := range m.links {
		if strings.HasPrefix(k, org+"\x00") {
			delete(m.links, k)
		}
	}
	for k := range m.refs {
		if strings.HasPrefix(k, org+"\x00") {
			delete(m.refs, k)
		}
	}
	for k := range m.claims {
		if strings.HasPrefix(k, org+"\x00") {
			delete(m.claims, k)
		}
	}
	return nil
}

func (m *MemStore) GetLink(_ context.Context, org, tenant, oid string) (string, bool, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	u, ok := m.links[key(org, strings.ToLower(tenant), strings.ToLower(oid))]
	return u, ok, nil
}

func (m *MemStore) PutLink(_ context.Context, org, tenant, oid, userID string) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	m.links[key(org, strings.ToLower(tenant), strings.ToLower(oid))] = userID
	return nil
}

func (m *MemStore) DeleteLinksOf(_ context.Context, org, userID string) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	for k, u := range m.links {
		if u == userID && strings.HasPrefix(k, org+"\x00") {
			delete(m.links, k)
		}
	}
	return nil
}

func (m *MemStore) PutRef(_ context.Context, r Ref) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	m.refs[key(r.OrgID, r.UserID)] = r
	return nil
}

func (m *MemStore) GetRef(_ context.Context, org, userID string) (Ref, bool, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	r, ok := m.refs[key(org, userID)]
	return r, ok, nil
}

func (m *MemStore) Claim(_ context.Context, org, k string) (bool, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	kk := key(org, k)
	if m.claims[kk] {
		return false, nil
	}
	m.claims[kk] = true
	return true, nil
}
