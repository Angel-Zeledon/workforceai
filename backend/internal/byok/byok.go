// Package byok is "bring your own key": the company's data at rest is sealed under a data key (DEK) that only a key the company
// manages in ITS OWN key service (KMS) can open.
//
//	plain data --AES-256-GCM(DEK)--> sealed data          the DEK is random, one per company
//	DEK        --KMS.Wrap(customer key)--> wrapped DEK    kept in the database; the DEK itself only lives in memory
//
// When the company revokes its key (or reports it revoked here), the platform can no longer unwrap the DEK: every Seal/Open of
// that company fails closed with ErrKeyRevoked, and the screens say so in plain words. There is NO copy of the DEK wrapped
// by a platform key: enabling BYOK re-wraps the vault's data keys under the DEK path (see Vault wiring) and replaces them.
//
// The KMS is an interface: LocalKMS (below) serves tests and demos; a production adapter (AWS KMS, Google Cloud KMS, Azure Key
// Vault, HashiCorp Vault transit) implements the same three methods. The DEK is cached in memory for a short time (TTL) so a
// busy company does not call its KMS on every file; a revocation reported here empties the cache at once, and a revocation made
// only in the company's KMS takes effect when the cached entry expires (at most TTL, default 30 s).
package byok

import (
	"context"
	"crypto/aes"
	"crypto/cipher"
	"crypto/rand"
	"errors"
	"fmt"
	"strings"
	"sync"
	"time"
)

// Errors.
var (
	// ErrKeyRevoked: the company revoked the key that protects its data. Nothing sealed under it can be opened.
	ErrKeyRevoked = errors.New("byok: the company's key was revoked")
	// ErrKeyUnavailable: the company's KMS cannot be reached or refuses (treated as revoked while it lasts: fail closed).
	ErrKeyUnavailable = errors.New("byok: the company's key service is not available")
	// ErrNotEnabled: the company has no key of its own.
	ErrNotEnabled = errors.New("byok: the company has no key of its own")
	// ErrUnknownKMS: the key service kind is not configured on this server.
	ErrUnknownKMS = errors.New("byok: unknown key service")
	// ErrBadData: sealed data that does not open (corrupt, or sealed for another place).
	ErrBadData = errors.New("byok: sealed data does not open")
)

// KMS is the company's key service. Implementations must be safe for concurrent use.
type KMS interface {
	// Wrap encrypts a data key under the customer key keyRef.
	Wrap(ctx context.Context, keyRef string, dek []byte) ([]byte, error)
	// Unwrap decrypts it. ErrKeyRevoked when the key is disabled/deleted/access was revoked; ErrKeyUnavailable on any other failure.
	Unwrap(ctx context.Context, keyRef string, wrapped []byte) ([]byte, error)
}

// Status of a company's key.
const (
	StatusActive  = "active"
	StatusRevoked = "revoked"
)

// Config is the stored key of one company.
type Config struct {
	OrgID      string     `json:"-"`
	KMSKind    string     `json:"kms_kind"`
	KeyRef     string     `json:"key_ref"`
	Wrapped    []byte     `json:"-"`
	Status     string     `json:"status"`
	EnabledBy  string     `json:"enabled_by,omitempty"`
	EnabledAt  time.Time  `json:"enabled_at"`
	RevokedBy  string     `json:"revoked_by,omitempty"`
	RevokedAt  *time.Time `json:"revoked_at,omitempty"`
	RevokeNote string     `json:"revoke_note,omitempty"`
}

// Store keeps the companies' keys (memory, or Postgres: migration 1282).
type Store interface {
	Get(ctx context.Context, org string) (Config, bool, error)
	Put(ctx context.Context, c Config) error
}

// Manager seals and opens data for the companies that have their own key.
type Manager struct {
	Store Store
	KMS   map[string]KMS // by kind: "local", "aws-kms"...
	TTL   time.Duration  // how long an unwrapped DEK stays in memory (default 30 s)
	Now   func() time.Time

	mu    sync.Mutex
	cache map[string]cached
}

type cached struct {
	dek []byte
	at  time.Time
}

func (m *Manager) now() time.Time {
	if m.Now != nil {
		return m.Now().UTC()
	}
	return time.Now().UTC()
}

func (m *Manager) ttl() time.Duration {
	if m.TTL > 0 {
		return m.TTL
	}
	return 30 * time.Second
}

func (m *Manager) kms(kind string) (KMS, error) {
	k, ok := m.KMS[kind]
	if !ok || k == nil {
		return nil, ErrUnknownKMS
	}
	return k, nil
}

// Kinds are the key services this server can talk to.
func (m *Manager) Kinds() []string {
	out := make([]string, 0, len(m.KMS))
	for k := range m.KMS {
		out = append(out, k)
	}
	return out
}

// Status of the company's key; found=false when the company has no key of its own.
func (m *Manager) Status(ctx context.Context, org string) (Config, bool, error) {
	return m.Store.Get(ctx, org)
}

// Enabled says whether the company has a key of its own that is not revoked.
func (m *Manager) Enabled(ctx context.Context, org string) bool {
	c, ok, err := m.Store.Get(ctx, org)
	return err == nil && ok && c.Status == StatusActive
}

// Has says whether the company has a key of its own, revoked or not: what decides if data must be opened through it.
func (m *Manager) Has(ctx context.Context, org string) (bool, error) {
	_, ok, err := m.Store.Get(ctx, org)
	return ok, err
}

// Enable gives the company a new data key wrapped by its customer key. A company that already has one must restore it, not replace
// it (a new DEK would leave everything sealed so far unreadable forever).
func (m *Manager) Enable(ctx context.Context, org, actor, kind, keyRef string) (Config, error) {
	kind, keyRef = strings.TrimSpace(kind), strings.TrimSpace(keyRef)
	if keyRef == "" || len(keyRef) > 500 {
		return Config{}, fmt.Errorf("byok: the key reference is required")
	}
	if _, ok, err := m.Store.Get(ctx, org); err != nil {
		return Config{}, err
	} else if ok {
		return Config{}, fmt.Errorf("byok: the company already has a key of its own")
	}
	k, err := m.kms(kind)
	if err != nil {
		return Config{}, err
	}
	dek := make([]byte, 32)
	if _, err := rand.Read(dek); err != nil {
		return Config{}, err
	}
	defer zero(dek)
	w, err := k.Wrap(ctx, keyRef, dek)
	if err != nil {
		return Config{}, err
	}
	// The wrapped DEK must open again before we rely on it: a key that wraps but cannot unwrap would lock the company out.
	back, err := k.Unwrap(ctx, keyRef, w)
	if err != nil {
		return Config{}, err
	}
	ok := len(back) == len(dek) && string(back) == string(dek)
	zero(back)
	if !ok {
		return Config{}, ErrKeyUnavailable
	}
	c := Config{OrgID: org, KMSKind: kind, KeyRef: keyRef, Wrapped: w, Status: StatusActive, EnabledBy: actor, EnabledAt: m.now()}
	if err := m.Store.Put(ctx, c); err != nil {
		return Config{}, err
	}
	m.forget(org)
	return c, nil
}

// Revoke cuts the company's data off: from now on nothing sealed under its key opens. The wrapped DEK is kept so the company
// can restore access (Restore) after it restores its key.
func (m *Manager) Revoke(ctx context.Context, org, actor, note string) (Config, error) {
	c, ok, err := m.Store.Get(ctx, org)
	if err != nil {
		return Config{}, err
	}
	if !ok {
		return Config{}, ErrNotEnabled
	}
	t := m.now()
	c.Status, c.RevokedBy, c.RevokedAt, c.RevokeNote = StatusRevoked, actor, &t, strings.TrimSpace(note)
	if len(c.RevokeNote) > 300 {
		c.RevokeNote = c.RevokeNote[:300]
	}
	if err := m.Store.Put(ctx, c); err != nil {
		return Config{}, err
	}
	m.forget(org) // the cached key goes at once: no revoked company is served from memory
	return c, nil
}

// Restore reconnects a revoked company once its key works again. It proves it by unwrapping the stored DEK.
func (m *Manager) Restore(ctx context.Context, org, actor string) (Config, error) {
	c, ok, err := m.Store.Get(ctx, org)
	if err != nil {
		return Config{}, err
	}
	if !ok {
		return Config{}, ErrNotEnabled
	}
	k, err := m.kms(c.KMSKind)
	if err != nil {
		return Config{}, err
	}
	d, err := k.Unwrap(ctx, c.KeyRef, c.Wrapped)
	if err != nil {
		return Config{}, err
	}
	zero(d)
	c.Status, c.RevokedBy, c.RevokedAt, c.RevokeNote = StatusActive, "", nil, ""
	if err := m.Store.Put(ctx, c); err != nil {
		return Config{}, err
	}
	m.forget(org)
	return c, nil
}

func (m *Manager) forget(org string) {
	m.mu.Lock()
	if c, ok := m.cache[org]; ok {
		zero(c.dek)
		delete(m.cache, org)
	}
	m.mu.Unlock()
}

// dek returns the company's data key, unwrapping it with the company's KMS when it is not cached. A revoked company, or a KMS
// that refuses, gets an error and the cache is emptied.
func (m *Manager) dek(ctx context.Context, org string) ([]byte, error) {
	c, ok, err := m.Store.Get(ctx, org) // always read: a revocation recorded by any request is seen by the next one
	if err != nil {
		return nil, err
	}
	if !ok {
		return nil, ErrNotEnabled
	}
	if c.Status != StatusActive {
		m.forget(org)
		return nil, ErrKeyRevoked
	}
	m.mu.Lock()
	if e, ok := m.cache[org]; ok && m.now().Sub(e.at) < m.ttl() {
		out := append([]byte(nil), e.dek...)
		m.mu.Unlock()
		return out, nil
	}
	m.mu.Unlock()
	k, err := m.kms(c.KMSKind)
	if err != nil {
		return nil, err
	}
	d, err := k.Unwrap(ctx, c.KeyRef, c.Wrapped)
	if err != nil {
		m.forget(org)
		if errors.Is(err, ErrKeyRevoked) {
			m.markRevoked(ctx, c, "the key service refused to unwrap the data key")
			return nil, ErrKeyRevoked
		}
		return nil, fmt.Errorf("%w: %v", ErrKeyUnavailable, err)
	}
	m.mu.Lock()
	if m.cache == nil {
		m.cache = map[string]cached{}
	}
	m.cache[org] = cached{dek: append([]byte(nil), d...), at: m.now()}
	m.mu.Unlock()
	return d, nil
}

// markRevoked records that the company's KMS itself refused (so every instance and the screens see it).
func (m *Manager) markRevoked(ctx context.Context, c Config, note string) {
	t := m.now()
	c.Status, c.RevokedBy, c.RevokedAt, c.RevokeNote = StatusRevoked, "system", &t, note
	_ = m.Store.Put(context.WithoutCancel(ctx), c)
}

// Seal encrypts plain for the company, bound to where it belongs (aad: the object key, the purpose...). The result starts with the
// magic header, so a reader can tell sealed data from older plain data.
func (m *Manager) Seal(ctx context.Context, org, aad string, plain []byte) ([]byte, error) {
	d, err := m.dek(ctx, org)
	if err != nil {
		return nil, err
	}
	defer zero(d)
	blk, err := aes.NewCipher(d)
	if err != nil {
		return nil, err
	}
	g, err := cipher.NewGCM(blk)
	if err != nil {
		return nil, err
	}
	n := make([]byte, g.NonceSize())
	if _, err := rand.Read(n); err != nil {
		return nil, err
	}
	out := append(append([]byte{}, Magic...), n...)
	return g.Seal(out, n, plain, []byte(org+"|"+aad)), nil
}

// Open reverses Seal. The aad must be the one used to seal: sealed data moved to another place does not open.
func (m *Manager) Open(ctx context.Context, org, aad string, sealed []byte) ([]byte, error) {
	if !IsSealed(sealed) {
		return nil, ErrBadData
	}
	d, err := m.dek(ctx, org)
	if err != nil {
		return nil, err
	}
	defer zero(d)
	blk, err := aes.NewCipher(d)
	if err != nil {
		return nil, err
	}
	g, err := cipher.NewGCM(blk)
	if err != nil {
		return nil, err
	}
	body := sealed[len(Magic):]
	if len(body) < g.NonceSize()+g.Overhead() {
		return nil, ErrBadData
	}
	out, err := g.Open(nil, body[:g.NonceSize()], body[g.NonceSize():], []byte(org+"|"+aad))
	if err != nil {
		return nil, ErrBadData
	}
	return out, nil
}

// Magic starts every sealed value.
var Magic = []byte("WFBK1\x00")

// Overhead is how many bytes sealing adds to the plain data.
const Overhead = 6 + 12 + 16

// IsSealed says whether data starts with the sealed header.
func IsSealed(b []byte) bool {
	return len(b) >= len(Magic) && string(b[:len(Magic)]) == string(Magic)
}

func zero(b []byte) {
	for i := range b {
		b[i] = 0
	}
}

// ---- the vault ----

// WrapForVault wraps one data key of the company's VAULT with the company's own DEK, and unwraps it. It lets the vault
// (internal/vault) keep its per-company data keys under the company's key: the vault's DEK is sealed by the company's DEK, which
// only the company's KMS can open.
func (m *Manager) WrapForVault(ctx context.Context, org string, vaultDEK []byte) (wrapped []byte, id string, err error) {
	c, ok, err := m.Store.Get(ctx, org)
	if err != nil || !ok {
		return nil, "", err
	}
	w, err := m.Seal(ctx, org, "vault-dek", vaultDEK)
	if err != nil {
		return nil, "", err
	}
	return w, VaultKEKPrefix + c.KMSKind, nil
}

// VaultKEKPrefix marks vault data keys wrapped under a company's own key.
const VaultKEKPrefix = "byok:" // = vault.OrgKEKPrefix (kept apart to avoid an import cycle)

// UnwrapForVault opens a vault data key sealed by WrapForVault.
func (m *Manager) UnwrapForVault(ctx context.Context, org string, wrapped []byte) ([]byte, error) {
	return m.Open(ctx, org, "vault-dek", wrapped)
}

// ---- Local KMS ----

// LocalKMS is an in-memory key service for tests and demos. Keys are AES-256 and live only in this process.
type LocalKMS struct {
	mu   sync.Mutex
	keys map[string]*localKey
}

type localKey struct {
	key     []byte
	revoked bool
	down    bool
}

// NewLocalKMS builds an empty one.
func NewLocalKMS() *LocalKMS { return &LocalKMS{keys: map[string]*localKey{}} }

// CreateKey makes a customer key and returns its reference.
func (l *LocalKMS) CreateKey(ref string) string {
	k := make([]byte, 32)
	_, _ = rand.Read(k)
	l.mu.Lock()
	l.keys[ref] = &localKey{key: k}
	l.mu.Unlock()
	return ref
}

// SetRevoked disables (true) or restores (false) a customer key: what the company does in its own KMS console.
func (l *LocalKMS) SetRevoked(ref string, v bool) {
	l.mu.Lock()
	if k, ok := l.keys[ref]; ok {
		k.revoked = v
	}
	l.mu.Unlock()
}

// SetDown makes the service fail for every call of the key (an outage, not a revocation).
func (l *LocalKMS) SetDown(ref string, v bool) {
	l.mu.Lock()
	if k, ok := l.keys[ref]; ok {
		k.down = v
	}
	l.mu.Unlock()
}

func (l *LocalKMS) get(ref string) (*localKey, error) {
	l.mu.Lock()
	defer l.mu.Unlock()
	k, ok := l.keys[ref]
	if !ok {
		return nil, ErrKeyRevoked // a key that does not exist (any more) is gone as far as the company is concerned
	}
	if k.down {
		return nil, errors.New("kms down")
	}
	if k.revoked {
		return nil, ErrKeyRevoked
	}
	return k, nil
}

func (l *LocalKMS) Wrap(_ context.Context, ref string, dek []byte) ([]byte, error) {
	k, err := l.get(ref)
	if err != nil {
		return nil, err
	}
	return gcmSeal(k.key, dek, []byte(ref))
}

func (l *LocalKMS) Unwrap(_ context.Context, ref string, wrapped []byte) ([]byte, error) {
	k, err := l.get(ref)
	if err != nil {
		return nil, err
	}
	out, err := gcmOpen(k.key, wrapped, []byte(ref))
	if err != nil {
		return nil, ErrKeyRevoked
	}
	return out, nil
}

func gcmSeal(key, plain, aad []byte) ([]byte, error) {
	blk, err := aes.NewCipher(key)
	if err != nil {
		return nil, err
	}
	g, err := cipher.NewGCM(blk)
	if err != nil {
		return nil, err
	}
	n := make([]byte, g.NonceSize())
	if _, err := rand.Read(n); err != nil {
		return nil, err
	}
	return g.Seal(n, n, plain, aad), nil
}

func gcmOpen(key, blob, aad []byte) ([]byte, error) {
	blk, err := aes.NewCipher(key)
	if err != nil {
		return nil, err
	}
	g, err := cipher.NewGCM(blk)
	if err != nil {
		return nil, err
	}
	if len(blob) < g.NonceSize() {
		return nil, ErrBadData
	}
	return g.Open(nil, blob[:g.NonceSize()], blob[g.NonceSize():], aad)
}

// MemStore is the in-memory Store (tests and the demo without a database).
type MemStore struct {
	mu   sync.Mutex
	rows map[string]Config
}

func NewMemStore() *MemStore { return &MemStore{rows: map[string]Config{}} }

func (m *MemStore) Get(_ context.Context, org string) (Config, bool, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	c, ok := m.rows[org]
	c.Wrapped = append([]byte(nil), c.Wrapped...)
	return c, ok, nil
}

func (m *MemStore) Put(_ context.Context, c Config) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	m.rows[c.OrgID] = c
	return nil
}
