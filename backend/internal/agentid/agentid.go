// Package agentid gives every agent (ours and the external ones registered here) a stable, verifiable identity:
//
//   - an identity record (the Card): who answers for the agent, its department, purpose, version and a summary of what
//     it may do, plus its state (active, suspended, revoked);
//   - short-lived signed credentials (Ed25519 JWTs, at most five minutes) that go out with every call to a tool, a
//     connector or an external agent, so the system that receives it, for example the company's own MCP or API, can
//     check WHICH agent calls and on behalf of WHICH person. A credential is bound to one audience;
//   - rotation of the signing key of the company, revocation of one agent (every credential issued before stops
//     working at once) and a JWKS with the public keys, so anybody can verify a credential without asking us;
//   - an introspection (Verify) that adds what a signature cannot say: the agent is still working (not paused,
//     retired or killed), it was not revoked, and a single-use credential was not used before.
//
// The private keys never leave the server: they are sealed with the vault. A credential is never stored, only its
// identifier, audience and times.
package agentid

import (
	"context"
	"crypto/ed25519"
	"crypto/rand"
	"crypto/sha256"
	"encoding/base64"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"slices"
	"strings"
	"sync"
	"time"
	"unicode"
)

// Kinds of agent.
const (
	KindInternal = "agent"    // an agent created here
	KindExternal = "extagent" // an agent registered from another platform
)

// States of an identity.
const (
	StateActive    = "active"
	StateSuspended = "suspended" // paused, retired or killed: nothing can be issued or verified
)

// Key states.
const (
	KeyActive  = "active"
	KeyRetired = "retired"
	KeyRevoked = "revoked"
)

// Limits.
const (
	MaxLifetime     = 5 * time.Minute
	DefaultLifetime = 2 * time.Minute
	MaxTokenBytes   = 2048
	MaxAudience     = 200
	MaxReason       = 300
	// Issuer prefix of the credentials: the full issuer is "wfai:<org>".
	Issuer = "wfai"
	// HeaderName carries the credential to the system that receives the call.
	HeaderName = "X-Agent-Identity"
)

// Errors. A caller maps them to a status; the screens write them in words.
var (
	ErrInvalid     = errors.New("agentid: invalid")
	ErrNotFound    = errors.New("agentid: not found")
	ErrUnavailable = errors.New("agentid: identity service unavailable")
	// Verification failures.
	ErrBadToken   = errors.New("agentid: the credential is not valid")
	ErrExpired    = errors.New("agentid: the credential expired")
	ErrRevoked    = errors.New("agentid: the credential was revoked")
	ErrInactive   = errors.New("agentid: the agent is not working")
	ErrAudience   = errors.New("agentid: the credential is for another audience")
	ErrReplay     = errors.New("agentid: the credential was already used")
	ErrUnknownJTI = errors.New("agentid: the credential was not issued here")
)

// IsRejection reports whether err is a verification failure the receiver is told about (as opposed to a failure of ours).
func IsRejection(err error) bool {
	for _, e := range []error{ErrBadToken, ErrExpired, ErrRevoked, ErrInactive, ErrAudience, ErrReplay, ErrUnknownJTI} {
		if errors.Is(err, e) {
			return true
		}
	}
	return false
}

// Facts are what the directory knows of an agent right now. Inactive says why the agent does not work ("" = it does).
type Facts struct {
	ID          string
	Kind        string
	Name        string
	OfficeID    string
	OfficeName  string
	OwnerID     string
	OwnerName   string
	Purpose     string
	Version     int
	Permissions []string // a summary of what it may do: permissions, tools, autonomy
	Inactive    string   // "" | paused | retired | killed | not_approved
}

// Directory answers what is true of an agent now. ErrNotFound when it does not exist (or is retired for good).
type Directory interface {
	Facts(ctx context.Context, org, kind, id string) (Facts, error)
}

// Card is the identity record shown in the sheet of the agent.
type Card struct {
	Subject     string   `json:"subject"`
	Kind        string   `json:"kind"`
	AgentID     string   `json:"agent_id"`
	Name        string   `json:"name"`
	OfficeID    string   `json:"office_id"`
	OfficeName  string   `json:"office_name"`
	OwnerID     string   `json:"owner_id"`
	OwnerName   string   `json:"owner_name"`
	Purpose     string   `json:"purpose"`
	Version     int      `json:"version"`
	Permissions []string `json:"permissions"`
	State       string   `json:"state"`
	// Reason says why the identity is suspended (paused, retired, killed, not_approved) or why it was revoked.
	Reason      string `json:"reason,omitempty"`
	Fingerprint string `json:"fingerprint"`
	Epoch       int    `json:"epoch"`
	// KeyID is the key that signs now; Issuer and JWKSPath say where to verify.
	KeyID      string     `json:"key_id"`
	Issuer     string     `json:"issuer"`
	JWKSPath   string     `json:"jwks_path"`
	RevokedAt  *time.Time `json:"revoked_at,omitempty"`
	RevokedBy  string     `json:"revoked_by,omitempty"`
	LastIssued *time.Time `json:"last_issued,omitempty"`
	Issued24h  int        `json:"issued_24h"`
}

// Key is a signing key as the store keeps it. Sealed is the private half sealed with the vault (nil in a memory store
// that has no vault: the private key then lives in Private only).
type Key struct {
	KID       string
	Public    ed25519.PublicKey
	Sealed    []byte
	Status    string
	CreatedAt time.Time
	RetiredAt time.Time
	// Private is filled in memory only, never stored.
	Private ed25519.PrivateKey
}

// State of the identity of one agent in the store.
type State struct {
	Epoch     int
	Reason    string
	RevokedBy string
	RevokedAt time.Time
}

// Record is the trace of an issued credential (never the token).
type Record struct {
	JTI        string
	Subject    string
	Audience   string
	OnBehalfOf string
	KID        string
	Epoch      int
	IssuedAt   time.Time
	ExpiresAt  time.Time
	UsedAt     time.Time
}

// Store keeps the keys, the epochs and the issued credentials, per organization.
type Store interface {
	Keys(ctx context.Context, org string) ([]Key, error)
	// AddKey stores a new active key. ErrConflict-like: when the organization already has an active key it returns
	// ErrActiveExists so the caller reads it again (two servers racing to create the first key).
	AddKey(ctx context.Context, org string, k Key) error
	SetKeyStatus(ctx context.Context, org, kid, status string, at time.Time) error

	State(ctx context.Context, org, subject string) (State, error)
	// Revoke raises the epoch of a subject and returns the new state.
	Revoke(ctx context.Context, org, subject, by, reason string, at time.Time) (State, error)

	Add(ctx context.Context, org string, r Record) error
	// Touch looks a credential up; with consume it marks it used and returns ErrReplay when it already was
	// (atomically). ErrUnknownJTI when it was never issued.
	Touch(ctx context.Context, org, jti string, consume bool, at time.Time) (Record, error)
	Recent(ctx context.Context, org, subject string, since time.Time, limit int) ([]Record, error)
	// PurgeExpired deletes the records that expired before t.
	PurgeExpired(ctx context.Context, before time.Time) (int, error)
}

// ErrActiveExists: the organization already has an active key.
var ErrActiveExists = errors.New("agentid: an active key exists")

// Sealer seals and opens the private keys (vault.Vault).
type Sealer interface {
	Seal(ctx context.Context, org, purpose string, plain []byte) ([]byte, error)
	Unseal(ctx context.Context, org, purpose string, sealed []byte) ([]byte, error)
}

// Config of the service.
type Config struct {
	Store     Store
	Sealer    Sealer // nil: the keys are kept unsealed (memory stores only)
	Directory Directory
	Audit     func(ctx context.Context, org, actor, action, entity, id string, d map[string]any)
	Now       func() time.Time
	// Lifetime of a credential (default DefaultLifetime, at most MaxLifetime).
	Lifetime time.Duration
	// JWKSPath is the public path of the JWKS (the card tells it; default "/.well-known/agent-jwks/{org}").
	JWKSPath string
}

// Service holds the rules.
type Service struct {
	c    Config
	mu   sync.Mutex
	priv map[string]ed25519.PrivateKey // org|kid -> private key opened once
	last map[string]time.Time          // org|subject -> last issued (cheap card field)
}

// New builds the service.
func New(c Config) *Service {
	if c.Now == nil {
		c.Now = time.Now
	}
	if c.Lifetime <= 0 || c.Lifetime > MaxLifetime {
		c.Lifetime = DefaultLifetime
	}
	if c.JWKSPath == "" {
		c.JWKSPath = "/.well-known/agent-jwks/{org}"
	}
	return &Service{c: c, priv: map[string]ed25519.PrivateKey{}, last: map[string]time.Time{}}
}

func (s *Service) now() time.Time { return s.c.Now().UTC() }

func (s *Service) audit(ctx context.Context, org, actor, action, id string, d map[string]any) {
	if s.c.Audit != nil {
		s.c.Audit(ctx, org, actor, action, "agent", id, d)
	}
}

// Subject is the stable name of an identity: "agent:<id>" or "extagent:<id>".
func Subject(kind, id string) string { return kind + ":" + id }

func validKind(k string) bool { return k == KindInternal || k == KindExternal }

func newID(n int) string {
	b := make([]byte, n)
	_, _ = rand.Read(b)
	return hex.EncodeToString(b)
}

// ---- keys ----

func privPurpose(kid string) string { return "agentid:" + kid }

// signing returns the key that signs now, creating the first one of the organization on demand.
func (s *Service) signing(ctx context.Context, org string) (Key, ed25519.PrivateKey, error) {
	for range 3 {
		keys, err := s.c.Store.Keys(ctx, org)
		if err != nil {
			return Key{}, nil, err
		}
		for _, k := range keys {
			if k.Status == KeyActive {
				p, err := s.private(ctx, org, k)
				return k, p, err
			}
		}
		if _, err := s.newKey(ctx, org); err != nil && !errors.Is(err, ErrActiveExists) {
			return Key{}, nil, err
		}
	}
	return Key{}, nil, ErrUnavailable
}

func (s *Service) private(ctx context.Context, org string, k Key) (ed25519.PrivateKey, error) {
	ck := org + "|" + k.KID
	s.mu.Lock()
	p, ok := s.priv[ck]
	s.mu.Unlock()
	if ok {
		return p, nil
	}
	if len(k.Private) == ed25519.PrivateKeySize {
		p = k.Private
	} else {
		if s.c.Sealer == nil || len(k.Sealed) == 0 {
			return nil, ErrUnavailable
		}
		raw, err := s.c.Sealer.Unseal(ctx, org, privPurpose(k.KID), k.Sealed)
		if err != nil || len(raw) != ed25519.SeedSize {
			return nil, ErrUnavailable
		}
		p = ed25519.NewKeyFromSeed(raw)
	}
	s.mu.Lock()
	s.priv[ck] = p
	s.mu.Unlock()
	return p, nil
}

func (s *Service) forget(org, kid string) {
	s.mu.Lock()
	delete(s.priv, org+"|"+kid)
	s.mu.Unlock()
}

func (s *Service) newKey(ctx context.Context, org string) (Key, error) {
	pub, priv, err := ed25519.GenerateKey(rand.Reader)
	if err != nil {
		return Key{}, err
	}
	k := Key{KID: "k-" + newID(8), Public: pub, Status: KeyActive, CreatedAt: s.now()}
	if s.c.Sealer != nil {
		sealed, err := s.c.Sealer.Seal(ctx, org, privPurpose(k.KID), priv.Seed())
		if err != nil {
			return Key{}, ErrUnavailable
		}
		k.Sealed = sealed
	} else {
		k.Private = priv
	}
	if err := s.c.Store.AddKey(ctx, org, k); err != nil {
		return Key{}, err
	}
	s.mu.Lock()
	s.priv[org+"|"+k.KID] = priv
	s.mu.Unlock()
	return k, nil
}

// KeyInfo is what the screens and the audit say of a key (never the secret half).
type KeyInfo struct {
	KID       string     `json:"kid"`
	Status    string     `json:"status"`
	CreatedAt time.Time  `json:"created_at"`
	RetiredAt *time.Time `json:"retired_at,omitempty"`
}

// Rotate retires the active key and starts a new one. Credentials signed with the old key keep verifying until they
// expire (at most five minutes); with compromised the old key is revoked: everything signed with it dies now.
func (s *Service) Rotate(ctx context.Context, org, actor string, compromised bool) (KeyInfo, error) {
	keys, err := s.c.Store.Keys(ctx, org)
	if err != nil {
		return KeyInfo{}, err
	}
	now := s.now()
	for _, k := range keys {
		if k.Status != KeyActive {
			continue
		}
		st := KeyRetired
		if compromised {
			st = KeyRevoked
		}
		if err := s.c.Store.SetKeyStatus(ctx, org, k.KID, st, now); err != nil {
			return KeyInfo{}, err
		}
		if compromised {
			s.forget(org, k.KID)
		}
	}
	k, err := s.newKey(ctx, org)
	if err != nil {
		return KeyInfo{}, err
	}
	s.audit(ctx, org, actor, "agent_identity.key_rotated", org, map[string]any{"new_key": k.KID, "compromised": compromised})
	return KeyInfo{KID: k.KID, Status: k.Status, CreatedAt: k.CreatedAt}, nil
}

// usable reports whether a key may still verify at a moment: active, or retired no longer than the life of a credential.
func usable(k Key, at time.Time) bool {
	switch k.Status {
	case KeyActive:
		return true
	case KeyRetired:
		return !k.RetiredAt.IsZero() && at.Before(k.RetiredAt.Add(MaxLifetime+time.Minute))
	}
	return false
}

// JWK is a public key as RFC 8037 writes it.
type JWK struct {
	Kty string `json:"kty"`
	Crv string `json:"crv"`
	Kid string `json:"kid"`
	Use string `json:"use"`
	Alg string `json:"alg"`
	X   string `json:"x"`
}

// JWKS is the public document of an organization.
type JWKS struct {
	Issuer string `json:"issuer"`
	Keys   []JWK  `json:"keys"`
}

// JWKS lists the public keys that may still verify a credential of the organization (nothing secret).
func (s *Service) JWKS(ctx context.Context, org string) (JWKS, error) {
	// read only on purpose: the public address never creates a key (anybody can ask for any organization id)
	keys, err := s.c.Store.Keys(ctx, org)
	if err != nil {
		return JWKS{}, err
	}
	out := JWKS{Issuer: IssuerOf(org), Keys: []JWK{}}
	now := s.now()
	for _, k := range keys {
		if usable(k, now) {
			out.Keys = append(out.Keys, JWK{Kty: "OKP", Crv: "Ed25519", Kid: k.KID, Use: "sig", Alg: "EdDSA", X: b64(k.Public)})
		}
	}
	return out, nil
}

// IssuerOf is the issuer of the credentials of an organization.
func IssuerOf(org string) string { return Issuer + ":" + org }

// ---- cards ----

func fingerprint(f Facts) string {
	perms := slices.Clone(f.Permissions)
	slices.Sort(perms)
	b, _ := json.Marshal([]any{f.Kind, f.ID, f.Name, f.OfficeID, f.OwnerID, f.Purpose, f.Version, perms})
	sum := sha256.Sum256(b)
	return "sha256:" + hex.EncodeToString(sum[:8])
}

func stateOf(f Facts) (string, string) {
	if f.Inactive != "" {
		return StateSuspended, f.Inactive
	}
	return StateActive, ""
}

// Card is the identity record of an agent.
func (s *Service) Card(ctx context.Context, org, kind, id string) (Card, error) {
	if !validKind(kind) || strings.TrimSpace(id) == "" {
		return Card{}, ErrInvalid
	}
	f, err := s.c.Directory.Facts(ctx, org, kind, id)
	if err != nil {
		return Card{}, err
	}
	sub := Subject(kind, id)
	st, err := s.c.Store.State(ctx, org, sub)
	if err != nil {
		return Card{}, err
	}
	k, _, err := s.signing(ctx, org)
	if err != nil && !errors.Is(err, ErrUnavailable) {
		return Card{}, err
	}
	state, reason := stateOf(f)
	c := Card{Subject: sub, Kind: kind, AgentID: id, Name: f.Name, OfficeID: f.OfficeID, OfficeName: f.OfficeName, OwnerID: f.OwnerID,
		OwnerName: f.OwnerName, Purpose: f.Purpose, Version: f.Version, Permissions: slices.Clone(f.Permissions), State: state, Reason: reason,
		Fingerprint: fingerprint(f), Epoch: st.Epoch, KeyID: k.KID, Issuer: IssuerOf(org), JWKSPath: strings.ReplaceAll(s.c.JWKSPath, "{org}", org)}
	if c.Permissions == nil {
		c.Permissions = []string{}
	}
	if !st.RevokedAt.IsZero() {
		t := st.RevokedAt
		c.RevokedAt, c.RevokedBy = &t, st.RevokedBy
	}
	recent, err := s.c.Store.Recent(ctx, org, sub, s.now().Add(-24*time.Hour), 500)
	if err == nil {
		c.Issued24h = len(recent)
		if len(recent) > 0 {
			t := recent[0].IssuedAt
			c.LastIssued = &t
		}
	}
	return c, nil
}

// Revoke makes every credential issued so far to the agent stop working, now. A new credential can be issued
// afterwards (it carries the new epoch) as long as the agent works.
func (s *Service) Revoke(ctx context.Context, org, kind, id, actor, reason string) (Card, error) {
	if !validKind(kind) || strings.TrimSpace(id) == "" {
		return Card{}, ErrInvalid
	}
	reason = strings.TrimSpace(reason)
	if r := []rune(reason); len(r) > MaxReason {
		reason = string(r[:MaxReason])
	}
	if _, err := s.c.Directory.Facts(ctx, org, kind, id); err != nil {
		return Card{}, err
	}
	if _, err := s.c.Store.Revoke(ctx, org, Subject(kind, id), actor, reason, s.now()); err != nil {
		return Card{}, err
	}
	s.audit(ctx, org, actor, "agent_identity.revoked", id, map[string]any{"kind": kind, "reason": reason})
	return s.Card(ctx, org, kind, id)
}

// RevokeQuietly is Revoke for the system: an agent was paused or retired, so what it had in flight dies with it.
// It never fails the caller.
func (s *Service) RevokeQuietly(ctx context.Context, org, kind, id, why string) {
	if _, err := s.c.Store.Revoke(ctx, org, Subject(kind, id), "system", why, s.now()); err == nil {
		s.audit(ctx, org, "system", "agent_identity.revoked", id, map[string]any{"kind": kind, "reason": why})
	}
}

// Recent lists the credentials issued to an agent in the last day (for the sheet).
func (s *Service) Recent(ctx context.Context, org, kind, id string, limit int) ([]Record, error) {
	if !validKind(kind) {
		return nil, ErrInvalid
	}
	return s.c.Store.Recent(ctx, org, Subject(kind, id), s.now().Add(-24*time.Hour), min(max(limit, 1), 200))
}

// Purge deletes the records of credentials that expired a day ago.
func (s *Service) Purge(ctx context.Context) (int, error) {
	return s.c.Store.PurgeExpired(ctx, s.now().Add(-24*time.Hour))
}

// ---- issue ----

// Claims are what a credential says.
type Claims struct {
	Iss        string   `json:"iss"`
	Sub        string   `json:"sub"`
	Aud        string   `json:"aud"`
	Exp        int64    `json:"exp"`
	Nbf        int64    `json:"nbf"`
	Iat        int64    `json:"iat"`
	JTI        string   `json:"jti"`
	Org        string   `json:"org"`
	Name       string   `json:"name"`
	Dept       string   `json:"dept"`
	DeptName   string   `json:"dept_name,omitempty"`
	Owner      string   `json:"own,omitempty"`
	Ver        int      `json:"ver"`
	OnBehalfOf string   `json:"obo,omitempty"`
	Epoch      int      `json:"ep"`
	Perms      []string `json:"perms,omitempty"`
}

// IssueRequest asks for a credential.
type IssueRequest struct {
	Kind  string
	Agent string
	// Audience is who will receive it: a connection id, an external agent id, a host. A credential is useless to anybody else.
	Audience string
	// OnBehalfOf is the person the agent works for ("" when nobody: a scheduled task).
	OnBehalfOf string
}

// Credential is an issued credential: Token goes in the header of the call and nowhere else.
type Credential struct {
	Token     string    `json:"token"`
	JTI       string    `json:"jti"`
	ExpiresAt time.Time `json:"expires_at"`
}

func cleanAudience(a string) (string, bool) {
	a = strings.TrimSpace(a)
	if a == "" || len([]rune(a)) > MaxAudience {
		return "", false
	}
	for _, r := range a {
		if unicode.IsControl(r) || unicode.IsSpace(r) {
			return "", false
		}
	}
	return a, true
}

// Issue signs a credential for an agent that works. A paused, retired, killed or unknown agent gets none (ErrInactive).
func (s *Service) Issue(ctx context.Context, org string, req IssueRequest) (Credential, error) {
	aud, ok := cleanAudience(req.Audience)
	if !ok || !validKind(req.Kind) || strings.TrimSpace(req.Agent) == "" {
		return Credential{}, ErrInvalid
	}
	if r := []rune(req.OnBehalfOf); len(r) > 120 {
		return Credential{}, ErrInvalid
	}
	f, err := s.c.Directory.Facts(ctx, org, req.Kind, req.Agent)
	if err != nil {
		if errors.Is(err, ErrNotFound) {
			return Credential{}, ErrInactive
		}
		return Credential{}, err
	}
	if f.Inactive != "" {
		return Credential{}, fmt.Errorf("%w: %s", ErrInactive, f.Inactive)
	}
	sub := Subject(req.Kind, req.Agent)
	st, err := s.c.Store.State(ctx, org, sub)
	if err != nil {
		return Credential{}, err
	}
	k, priv, err := s.signing(ctx, org)
	if err != nil {
		return Credential{}, err
	}
	now := s.now()
	exp := now.Add(s.c.Lifetime)
	cl := Claims{Iss: IssuerOf(org), Sub: sub, Aud: aud, Exp: exp.Unix(), Nbf: now.Unix(), Iat: now.Unix(), JTI: newID(12), Org: org, Name: f.Name,
		Dept: f.OfficeID, DeptName: f.OfficeName, Owner: f.OwnerID, Ver: f.Version, OnBehalfOf: strings.TrimSpace(req.OnBehalfOf), Epoch: st.Epoch}
	token, err := sign(priv, k.KID, cl)
	if err != nil {
		return Credential{}, err
	}
	if err := s.c.Store.Add(ctx, org, Record{JTI: cl.JTI, Subject: sub, Audience: aud, OnBehalfOf: cl.OnBehalfOf, KID: k.KID, Epoch: st.Epoch, IssuedAt: now, ExpiresAt: exp}); err != nil {
		return Credential{}, err
	}
	return Credential{Token: token, JTI: cl.JTI, ExpiresAt: exp}, nil
}

// ---- verify ----

// VerifyOptions say what the receiver requires.
type VerifyOptions struct {
	// Audience the credential must be for ("" = any: the receiver does not bind it).
	Audience string
	// Consume makes the credential single use: the second Verify of it fails with ErrReplay.
	Consume bool
}

// Verify checks a credential on behalf of the organization that holds the API token asking: the signature (a key of
// that organization that may still verify), the times, the audience, that the agent was not revoked and still works,
// and, with Consume, that nobody used it before. A credential of another organization is a bad token, whatever the
// reason. Nothing about the other organization leaks.
func (s *Service) Verify(ctx context.Context, org, token string, o VerifyOptions) (Claims, error) {
	cl, kid, signed, sig, err := parse(token)
	if err != nil || cl.Org != org || cl.Iss != IssuerOf(org) {
		return Claims{}, ErrBadToken
	}
	keys, err := s.c.Store.Keys(ctx, org)
	if err != nil {
		return Claims{}, err
	}
	now := s.now()
	var key *Key
	for i := range keys {
		if keys[i].KID == kid {
			key = &keys[i]
		}
	}
	if key == nil || !usable(*key, now) || !ed25519.Verify(key.Public, signed, sig) {
		return Claims{}, ErrBadToken
	}
	if now.Unix() >= cl.Exp || cl.Exp-cl.Iat > int64(MaxLifetime/time.Second) {
		return Claims{}, ErrExpired
	}
	if now.Unix() < cl.Nbf-1 {
		return Claims{}, ErrBadToken
	}
	if o.Audience != "" && cl.Aud != o.Audience {
		return Claims{}, ErrAudience
	}
	kind, id, ok := strings.Cut(cl.Sub, ":")
	if !ok || !validKind(kind) {
		return Claims{}, ErrBadToken
	}
	st, err := s.c.Store.State(ctx, org, cl.Sub)
	if err != nil {
		return Claims{}, err
	}
	if cl.Epoch < st.Epoch {
		return Claims{}, ErrRevoked
	}
	f, err := s.c.Directory.Facts(ctx, org, kind, id)
	if err != nil {
		if errors.Is(err, ErrNotFound) {
			return Claims{}, ErrInactive
		}
		return Claims{}, err
	}
	if f.Inactive != "" {
		return Claims{}, fmt.Errorf("%w: %s", ErrInactive, f.Inactive)
	}
	if _, err := s.c.Store.Touch(ctx, org, cl.JTI, o.Consume, now); err != nil {
		return Claims{}, err
	}
	// what the receiver learns is the live truth, not what was true when it was signed
	cl.Name, cl.Dept, cl.DeptName, cl.Owner, cl.Ver, cl.Perms = f.Name, f.OfficeID, f.OfficeName, f.OwnerID, f.Version, f.Permissions
	return cl, nil
}

// ---- memory store ----

// MemStore is the Store in memory (demo, tests).
type MemStore struct {
	mu    sync.Mutex
	keys  map[string][]Key
	state map[string]State
	recs  map[string]Record
	order map[string][]string // org|subject -> jtis, oldest first
}

// NewMemStore builds an empty store.
func NewMemStore() *MemStore {
	return &MemStore{keys: map[string][]Key{}, state: map[string]State{}, recs: map[string]Record{}, order: map[string][]string{}}
}

var _ Store = (*MemStore)(nil)

func (m *MemStore) Keys(_ context.Context, org string) ([]Key, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	return slices.Clone(m.keys[org]), nil
}

func (m *MemStore) AddKey(_ context.Context, org string, k Key) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	if k.Status == KeyActive {
		for _, o := range m.keys[org] {
			if o.Status == KeyActive {
				return ErrActiveExists
			}
		}
	}
	m.keys[org] = append(m.keys[org], k)
	return nil
}

func (m *MemStore) SetKeyStatus(_ context.Context, org, kid, status string, at time.Time) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	for i := range m.keys[org] {
		if m.keys[org][i].KID == kid {
			m.keys[org][i].Status = status
			if status != KeyActive {
				m.keys[org][i].RetiredAt = at
			}
			return nil
		}
	}
	return ErrNotFound
}

func (m *MemStore) State(_ context.Context, org, subject string) (State, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	return m.state[org+"|"+subject], nil
}

func (m *MemStore) Revoke(_ context.Context, org, subject, by, reason string, at time.Time) (State, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	st := m.state[org+"|"+subject]
	st.Epoch++
	st.Reason, st.RevokedBy, st.RevokedAt = reason, by, at
	m.state[org+"|"+subject] = st
	return st, nil
}

func (m *MemStore) Add(_ context.Context, org string, r Record) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	k := org + "|" + r.JTI
	if _, dup := m.recs[k]; dup {
		return errors.New("agentid: duplicate credential id")
	}
	m.recs[k] = r
	m.order[org+"|"+r.Subject] = append(m.order[org+"|"+r.Subject], r.JTI)
	return nil
}

func (m *MemStore) Touch(_ context.Context, org, jti string, consume bool, at time.Time) (Record, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	r, ok := m.recs[org+"|"+jti]
	if !ok {
		return Record{}, ErrUnknownJTI
	}
	if consume {
		if !r.UsedAt.IsZero() {
			return Record{}, ErrReplay
		}
		r.UsedAt = at
		m.recs[org+"|"+jti] = r
	}
	return r, nil
}

func (m *MemStore) Recent(_ context.Context, org, subject string, since time.Time, limit int) ([]Record, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	var out []Record
	ids := m.order[org+"|"+subject]
	for i := len(ids) - 1; i >= 0 && len(out) < limit; i-- {
		if r := m.recs[org+"|"+ids[i]]; !r.IssuedAt.Before(since) {
			out = append(out, r)
		}
	}
	return out, nil
}

func (m *MemStore) PurgeExpired(_ context.Context, before time.Time) (int, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	n := 0
	for k, r := range m.recs {
		if r.ExpiresAt.Before(before) {
			delete(m.recs, k)
			n++
		}
	}
	return n, nil
}

func b64(b []byte) string { return base64.RawURLEncoding.EncodeToString(b) }
