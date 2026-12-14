package license

import (
	"context"
	"crypto/ed25519"
	"errors"
	"log/slog"
	"os"
	"strings"
	"sync"
	"time"
)

// Mode of the deployment. Hosted (our demo/trial servers) needs no license file; on-premise always does.
const (
	ModeHosted = "hosted"
	ModeOnPrem = "onprem"
)

// ModeFromEnv: DEPLOYMENT_MODE=onprem turns licensing on; anything else is hosted.
func ModeFromEnv() string {
	if strings.EqualFold(strings.TrimSpace(os.Getenv("DEPLOYMENT_MODE")), ModeOnPrem) {
		return ModeOnPrem
	}
	return ModeHosted
}

// Store persists the uploaded license and the clock high-water mark (Postgres and memory implement it).
type Store interface {
	// LoadLicense returns the stored raw file, or nil when none was uploaded.
	LoadLicense(ctx context.Context) ([]byte, error)
	SaveLicense(ctx context.Context, raw []byte, by string) error
	// HighWater is the latest instant this installation ever saw (zero when never recorded).
	HighWater(ctx context.Context) (time.Time, error)
	SetHighWater(ctx context.Context, t time.Time) error
}

// Manager holds the verified license and its status. It performs no network access.
type Manager struct {
	Mode  string
	Keys  KeySet
	Store Store
	// File is an optional path of a license file (LICENSE_FILE), used when nothing was uploaded through the screen.
	File string
	// BuildDate is when this build was released (for perpetual maintenance); zero = unknown.
	BuildDate time.Time
	// InstallID, when set, must equal a license's bound_to (when the license has one).
	InstallID string
	Now       func() time.Time
	// Witness optionally returns the newest instant seen elsewhere (e.g. the newest audit record): it feeds the clock.
	Witness func(ctx context.Context) time.Time
	Log     *slog.Logger
	// OnChange is called when the state changes (the caller writes the audit record).
	OnChange func(old, cur Status)

	mu     sync.RWMutex
	lic    *License
	status Status
	loaded bool
}

func (m *Manager) now() time.Time {
	if m.Now != nil {
		return m.Now().UTC()
	}
	return time.Now().UTC()
}

// Trusted is the clock the product believes: never behind the latest instant it has seen. rolledBack tells whether the
// system clock is behind that instant by more than ClockTolerance.
func (m *Manager) Trusted(ctx context.Context) (t time.Time, rolledBack bool) {
	sys := m.now()
	hw := time.Time{}
	if m.Store != nil {
		if v, err := m.Store.HighWater(ctx); err == nil {
			hw = v
		}
	}
	if m.Witness != nil {
		if w := m.Witness(ctx); w.After(hw) {
			hw = w
		}
	}
	t = sys
	if hw.After(sys) {
		t = hw
		rolledBack = hw.Sub(sys) > ClockTolerance
	}
	if m.Store != nil && t.After(hw) { // moving forward: remember it
		_ = m.Store.SetHighWater(ctx, t)
	}
	return t, rolledBack
}

// Refresh re-reads the license (uploaded one first, then LICENSE_FILE), verifies it and recomputes the status.
func (m *Manager) Refresh(ctx context.Context) Status {
	if m.Mode != ModeOnPrem {
		st := Status{State: StateValid, Modules: slices_clone(KnownModules)}
		m.set(nil, st)
		return st
	}
	now, rolled := m.Trusted(ctx)
	var raw []byte
	if m.Store != nil {
		raw, _ = m.Store.LoadLicense(ctx)
	}
	if len(raw) == 0 && m.File != "" {
		raw, _ = os.ReadFile(m.File)
	}
	var st Status
	var lic *License
	if len(raw) == 0 {
		st = Evaluate(nil, now, m.BuildDate)
	} else {
		var err error
		lic, err = Verify(raw, m.Keys)
		if err == nil && lic.BoundTo != "" && m.InstallID != "" && lic.BoundTo != m.InstallID {
			err, lic = ErrWrongInstall, nil
		}
		if err != nil {
			// A stored file that does not verify (edited, forged, another vendor's key) is treated as no valid license:
			// read-only, data untouched.
			st = Status{State: StateInvalid, ReadOnly: true, Modules: []string{}, Reason: reasonOf(err)}
			m.warn("stored license rejected", "reason", st.Reason)
		} else {
			st = Evaluate(lic, now, m.BuildDate)
		}
	}
	st.ClockRollback = rolled
	if rolled {
		m.warn("system clock is behind the latest instant seen: using the recorded time", "tolerance", ClockTolerance.String())
	}
	m.set(lic, st)
	return st
}

func slices_clone(in []string) []string { return append([]string{}, in...) }

func reasonOf(err error) string {
	switch {
	case errors.Is(err, ErrBadSig):
		return "bad_signature"
	case errors.Is(err, ErrNoKey):
		return "unknown_key"
	case errors.Is(err, ErrWrongInstall):
		return "other_install"
	case errors.Is(err, ErrMalformed):
		return "malformed"
	}
	return "other"
}

func (m *Manager) warn(msg string, kv ...any) {
	if m.Log != nil {
		m.Log.Warn(msg, kv...)
	}
}

func (m *Manager) set(l *License, st Status) {
	m.mu.Lock()
	old, had := m.status, m.loaded
	m.lic, m.status, m.loaded = l, st, true
	cb := m.OnChange
	m.mu.Unlock()
	if cb != nil && had && (old.State != st.State || old.LicenseID != st.LicenseID) {
		cb(old, st)
	}
}

// Status is the last computed status (Refresh when it never ran).
func (m *Manager) Status() Status {
	m.mu.RLock()
	ok, st := m.loaded, m.status
	m.mu.RUnlock()
	if !ok {
		return m.Refresh(context.Background())
	}
	return st
}

// Current returns the verified license (nil in hosted mode or when none is valid).
func (m *Manager) Current() *License {
	m.mu.RLock()
	defer m.mu.RUnlock()
	return m.lic
}

// Upload verifies a license file and stores it. A file that does not verify is refused and nothing changes. A license
// issued BEFORE the installed one (other id) is refused too: an old, more generous file cannot replace a newer one.
func (m *Manager) Upload(ctx context.Context, raw []byte, by string) (Status, error) {
	if m.Mode != ModeOnPrem {
		return m.Status(), errors.New("license: this installation is hosted and does not use a license file")
	}
	lic, err := Verify(raw, m.Keys)
	if err != nil {
		return m.Status(), err
	}
	if lic.BoundTo != "" && m.InstallID != "" && lic.BoundTo != m.InstallID {
		return m.Status(), ErrWrongInstall
	}
	if cur := m.Current(); cur != nil && cur.ID != lic.ID && lic.IssuedAt.Before(cur.IssuedAt) {
		return m.Status(), ErrOlder
	}
	if err := m.Store.SaveLicense(ctx, raw, by); err != nil {
		return m.Status(), err
	}
	return m.Refresh(ctx), nil
}

// Run re-verifies at start and then every interval (24 h by default) until ctx ends.
func (m *Manager) Run(ctx context.Context, every time.Duration) {
	if every <= 0 {
		every = 24 * time.Hour
	}
	m.Refresh(ctx)
	t := time.NewTicker(every)
	defer t.Stop()
	for {
		select {
		case <-ctx.Done():
			return
		case <-t.C:
			m.Refresh(ctx)
		}
	}
}

// ---- the gate ----

// Allowed says whether a request may go through now. Reads are always allowed. Writes are refused while the status is
// read-only, except what is needed to get out of it (sign in, upload a license) and the health checks.
func (m *Manager) Allowed(method, path string) bool {
	if m.Mode != ModeOnPrem {
		return true
	}
	switch method {
	case "GET", "HEAD", "OPTIONS":
		return true
	}
	if !m.Status().ReadOnly {
		return true
	}
	for _, p := range openWhenReadOnly {
		if path == p || strings.HasPrefix(path, p+"/") {
			return true
		}
	}
	return false
}

var openWhenReadOnly = []string{"/api/v1/auth", "/api/v1/license", "/api/v1/healthz", "/api/v1/sso", "/api/v1/invitations"}

// WithinSeats / WithinDepartments: whether adding one more would stay inside the license (0 = unlimited; hosted = always).
func (m *Manager) WithinSeats(current int) bool {
	st := m.Status()
	return m.Mode != ModeOnPrem || st.Seats == 0 || current < st.Seats
}
func (m *Manager) WithinDepartments(current int) bool {
	st := m.Status()
	return m.Mode != ModeOnPrem || st.Departments == 0 || current < st.Departments
}

// Covers: whether the license includes a module (hosted = everything).
func (m *Manager) Covers(module string) bool {
	return m.Mode != ModeOnPrem || m.Status().Covers(module)
}

// ---- keys ----

// ParseKeys reads "kid:base64url-public-key" lines (comments with #). Used for the embedded vendor keys.
func ParseKeys(text string) (KeySet, error) {
	ks := KeySet{}
	for _, line := range strings.Split(text, "\n") {
		line = strings.TrimSpace(line)
		if line == "" || strings.HasPrefix(line, "#") {
			continue
		}
		kid, b64, ok := strings.Cut(line, ":")
		if !ok {
			return nil, errors.New("license: malformed key line")
		}
		raw, err := enc.DecodeString(strings.TrimSpace(b64))
		if err != nil || len(raw) != ed25519.PublicKeySize {
			return nil, errors.New("license: malformed public key")
		}
		ks[strings.TrimSpace(kid)] = ed25519.PublicKey(raw)
	}
	return ks, nil
}

// EncodeKey writes a public key in the ParseKeys form.
func EncodeKey(kid string, pub ed25519.PublicKey) string { return kid + ":" + enc.EncodeToString(pub) }

// MemStore is the in-memory Store (tests, and installs without Postgres).
type MemStore struct {
	mu  sync.Mutex
	raw []byte
	hw  time.Time
}

func (s *MemStore) LoadLicense(context.Context) ([]byte, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	return append([]byte(nil), s.raw...), nil
}
func (s *MemStore) SaveLicense(_ context.Context, raw []byte, _ string) error {
	s.mu.Lock()
	defer s.mu.Unlock()
	s.raw = append([]byte(nil), raw...)
	return nil
}
func (s *MemStore) HighWater(context.Context) (time.Time, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	return s.hw, nil
}
func (s *MemStore) SetHighWater(_ context.Context, t time.Time) error {
	s.mu.Lock()
	defer s.mu.Unlock()
	if t.After(s.hw) {
		s.hw = t
	}
	return nil
}
