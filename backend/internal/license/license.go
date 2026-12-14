// Package license is the offline licensing of the on-premise product (docs/onprem/licencias.md).
//
// A license is a file the vendor signs with an Ed25519 private key that never leaves the vendor. The product carries only
// the PUBLIC key(s) and verifies the file at start and every day. There is no call to any server, ever: nothing here
// opens a network connection.
//
// What a license says: customer, edition, seats, departments, modules, valid-until + grace days, or perpetual +
// maintenance-until. What happens when it runs out (never data loss, never a deletion):
//
//	valid            everything works
//	expiring         everything works; warnings start 60 days before the end
//	grace            valid-until has passed: everything still works, with a loud warning, for grace_days
//	expired          read-only: people can read, search and EXPORT everything; nothing new can be written
//	                 (only the license upload and sign-in stay open, so the fix is one upload away)
//	perpetual        never locks. maintenance-until only decides whether a newer BUILD is covered
//
// Clock rollback: the clock the product trusts is max(system clock, high-water mark), where the high-water mark is the
// latest instant it ever saw (stored in the database and refreshed daily, plus the newest audit record when the
// installation provides one). Setting the server clock back therefore does not extend a license.
package license

import (
	"crypto/ed25519"
	"encoding/base64"
	"encoding/json"
	"errors"
	"fmt"
	"slices"
	"strings"
	"time"
)

const (
	// Format is the envelope identifier. The signed bytes are DomainTag + payload, so a signature made for another
	// purpose (or another product) never validates as a license.
	Format    = "wfai-license-v1"
	DomainTag = "wfai-license-v1\n"
	// WarnDays is how long before valid-until the warnings begin.
	WarnDays = 60
	// DefaultGraceDays applies when a license does not say.
	DefaultGraceDays = 30
	// ClockTolerance is how far behind the high-water mark the system clock may be before it is reported as a rollback.
	ClockTolerance = 24 * time.Hour
)

// Modules a license can cover. Empty Modules in a license means all of them.
var KnownModules = []string{"core", "directory", "external_agents", "compliance", "finance", "sso_scim", "api", "local_models", "sandbox"}

// Editions are names only; what each includes is decided by the Modules and limits the vendor puts in the file.
var KnownEditions = []string{"standard", "enterprise", "sovereign"}

// Payload is the signed content.
type Payload struct {
	Version     int        `json:"v"`
	ID          string     `json:"id"`
	Customer    string     `json:"customer"`
	Edition     string     `json:"edition"`
	Seats       int        `json:"seats"`       // people; 0 = unlimited
	Departments int        `json:"departments"` // offices; 0 = unlimited
	Modules     []string   `json:"modules,omitempty"`
	IssuedAt    time.Time  `json:"issued_at"`
	ValidUntil  *time.Time `json:"valid_until,omitempty"`
	GraceDays   int        `json:"grace_days"`
	Perpetual   bool       `json:"perpetual,omitempty"`
	// MaintenanceUntil: for a perpetual license, builds released after this date are not covered (the running build keeps
	// working forever). Ignored for a term license.
	MaintenanceUntil *time.Time `json:"maintenance_until,omitempty"`
	// BoundTo optionally ties the license to one installation id (see `server ctl license-fingerprint`); empty = any.
	BoundTo string `json:"bound_to,omitempty"`
}

// Envelope is the file as it travels.
type Envelope struct {
	Format  string `json:"format"`
	KeyID   string `json:"kid"`
	Payload string `json:"payload"` // base64url (no padding) of the JSON Payload; these exact bytes are signed
	Sig     string `json:"sig"`     // base64url (no padding) of the Ed25519 signature
}

// KeySet maps a key id to a vendor public key (several, so the key can be rotated without breaking installed licenses).
type KeySet map[string]ed25519.PublicKey

// Errors callers translate into a sentence for the person (never shown raw).
var (
	ErrMalformed    = errors.New("license: not a license file")
	ErrNoKey        = errors.New("license: signed with a key this product does not know")
	ErrBadSig       = errors.New("license: signature does not verify")
	ErrInvalid      = errors.New("license: the content is inconsistent")
	ErrWrongInstall = errors.New("license: issued for another installation")
	ErrOlder        = errors.New("license: older than the one installed")
)

var enc = base64.RawURLEncoding

// Sign builds the file for a payload (used by `server ctl license-issue` with the vendor's private key, and by tests).
func Sign(priv ed25519.PrivateKey, kid string, p Payload) ([]byte, error) {
	p.Version = 1
	if err := p.validate(); err != nil {
		return nil, err
	}
	raw, err := json.Marshal(p)
	if err != nil {
		return nil, err
	}
	sig := ed25519.Sign(priv, append([]byte(DomainTag), raw...))
	return json.MarshalIndent(Envelope{Format: Format, KeyID: kid, Payload: enc.EncodeToString(raw), Sig: enc.EncodeToString(sig)}, "", "  ")
}

func (p Payload) validate() error {
	switch {
	case strings.TrimSpace(p.Customer) == "", strings.TrimSpace(p.ID) == "":
		return fmt.Errorf("%w: customer and id are required", ErrInvalid)
	case p.Seats < 0 || p.Departments < 0 || p.GraceDays < 0 || p.GraceDays > 365:
		return fmt.Errorf("%w: negative or absurd limits", ErrInvalid)
	case p.IssuedAt.IsZero():
		return fmt.Errorf("%w: issued_at is required", ErrInvalid)
	case !p.Perpetual && p.ValidUntil == nil:
		return fmt.Errorf("%w: a term license needs valid_until", ErrInvalid)
	case p.ValidUntil != nil && p.ValidUntil.Before(p.IssuedAt):
		return fmt.Errorf("%w: valid_until before issued_at", ErrInvalid)
	}
	for _, m := range p.Modules {
		if !slices.Contains(KnownModules, m) {
			return fmt.Errorf("%w: unknown module %q", ErrInvalid, m)
		}
	}
	return nil
}

// License is a verified payload. The zero value is not valid: only Verify makes one.
type License struct {
	Payload
	KeyID string
}

// Verify checks the envelope and the signature against keys and returns the license. It reads nothing but its arguments.
func Verify(raw []byte, keys KeySet) (*License, error) {
	var env Envelope
	if err := json.Unmarshal(raw, &env); err != nil || env.Format != Format || env.Payload == "" || env.Sig == "" {
		return nil, ErrMalformed
	}
	pub, ok := keys[env.KeyID]
	if !ok || len(pub) != ed25519.PublicKeySize {
		return nil, ErrNoKey
	}
	body, err := enc.DecodeString(env.Payload)
	if err != nil {
		return nil, ErrMalformed
	}
	sig, err := enc.DecodeString(env.Sig)
	if err != nil || len(sig) != ed25519.SignatureSize {
		return nil, ErrMalformed
	}
	if !ed25519.Verify(pub, append([]byte(DomainTag), body...), sig) {
		return nil, ErrBadSig
	}
	var p Payload
	if err := json.Unmarshal(body, &p); err != nil || p.Version != 1 {
		return nil, ErrMalformed
	}
	if err := p.validate(); err != nil {
		return nil, err
	}
	return &License{Payload: p, KeyID: env.KeyID}, nil
}

// State of a license at an instant.
type State string

const (
	StateMissing  State = "missing" // on-premise install with no license yet
	StateValid    State = "valid"
	StateExpiring State = "expiring"
	StateGrace    State = "grace"
	StateExpired  State = "expired" // read-only
	StateInvalid  State = "invalid" // the stored file does not verify (tampered or foreign key): read-only
)

// Status is what the screens, the doctor and the gate read.
type Status struct {
	State State `json:"state"`
	// ReadOnly: writes are refused (reads and exports keep working). Never set in hosted mode.
	ReadOnly         bool       `json:"read_only"`
	Customer         string     `json:"customer,omitempty"`
	Edition          string     `json:"edition,omitempty"`
	LicenseID        string     `json:"license_id,omitempty"`
	Seats            int        `json:"seats"`
	Departments      int        `json:"departments"`
	Modules          []string   `json:"modules"`
	Perpetual        bool       `json:"perpetual"`
	ValidUntil       *time.Time `json:"valid_until,omitempty"`
	GraceUntil       *time.Time `json:"grace_until,omitempty"`
	MaintenanceUntil *time.Time `json:"maintenance_until,omitempty"`
	// MaintenanceExpired: perpetual license whose maintenance ended before this build was released (the product keeps
	// working; newer builds are not covered).
	MaintenanceExpired bool `json:"maintenance_expired"`
	DaysLeft           int  `json:"days_left"` // to valid-until (negative once passed); 0 for perpetual
	// ClockRollback: the system clock is behind the latest instant this installation ever saw.
	ClockRollback bool `json:"clock_rollback"`
	// Reason is a stable code for invalid/missing (no_license | bad_signature | unknown_key | malformed | other_install).
	Reason string `json:"reason,omitempty"`
}

// Evaluate computes the status of l at `now` (already the trusted time) for a build released on buildDate (zero = unknown).
func Evaluate(l *License, now, buildDate time.Time) Status {
	st := Status{State: StateValid, Modules: []string{}}
	if l == nil {
		st.State, st.ReadOnly, st.Reason = StateMissing, true, "no_license"
		return st
	}
	st.Customer, st.Edition, st.LicenseID = l.Customer, l.Edition, l.ID
	st.Seats, st.Departments, st.Perpetual = l.Seats, l.Departments, l.Perpetual
	st.Modules = l.EffectiveModules()
	if l.Perpetual {
		st.MaintenanceUntil = l.MaintenanceUntil
		if l.MaintenanceUntil != nil && !buildDate.IsZero() && buildDate.After(*l.MaintenanceUntil) {
			st.MaintenanceExpired = true
		}
		return st
	}
	end := *l.ValidUntil
	grace := l.GraceDays
	if grace == 0 {
		grace = DefaultGraceDays
	}
	graceEnd := end.AddDate(0, 0, grace)
	st.ValidUntil, st.GraceUntil = &end, &graceEnd
	st.DaysLeft = int(end.Sub(now).Hours() / 24)
	switch {
	case !now.After(end) && end.Sub(now) <= WarnDays*24*time.Hour:
		st.State = StateExpiring
	case !now.After(end):
		st.State = StateValid
	case !now.After(graceEnd):
		st.State = StateGrace
	default:
		st.State, st.ReadOnly = StateExpired, true
	}
	return st
}

// EffectiveModules: an empty list in the file means every known module.
func (p Payload) EffectiveModules() []string {
	if len(p.Modules) == 0 {
		return slices.Clone(KnownModules)
	}
	out := slices.Clone(p.Modules)
	slices.Sort(out)
	return out
}

// Covers reports whether the license includes a module.
func (s Status) Covers(module string) bool {
	if s.State == StateMissing || s.State == StateInvalid {
		return module == "core"
	}
	return slices.Contains(s.Modules, module)
}
