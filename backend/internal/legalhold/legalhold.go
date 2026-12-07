// Package legalhold is the legal hold (conservación legal) of a corporate: while a hold is active, nothing of the
// person, the department or the whole company it names is deleted, neither by retention nor by anybody's own
// deletion. The hold is opened and closed by an owner or administrator and is never shown to the people it covers.
//
// The package is a leaf (it imports nothing of the application): every place that deletes asks a *Service whether
// the data it is about to remove is held. A nil *Service holds nothing (tests and installs without Postgres).
package legalhold

import (
	"context"
	"crypto/rand"
	"encoding/hex"
	"errors"
	"fmt"
	"slices"
	"sort"
	"strings"
	"sync"
	"time"

	"aiworkforce/backend/internal/domain"
)

// Scopes of a hold.
const (
	ScopeOrg        = "org"        // the whole company
	ScopeDepartment = "department" // one office (department)
	ScopePerson     = "person"     // one person
)

// Limits.
const (
	MaxReason    = 600
	MaxActive    = 200
	MaxNote      = 600
	reasonMinLen = 3
)

// ErrHeld is returned by destructive operations that a hold forbids and that cannot be turned into a harmless
// no-op (deleting the whole organization, resetting it).
var ErrHeld = errors.New("legalhold: the data is under a legal hold")

// Hold is one legal hold.
type Hold struct {
	ID     string `json:"id"`
	Scope  string `json:"scope"`
	Target string `json:"target"` // department id or person id; "" for the whole company
	// TargetLabel is the name shown to the administrator (department name, person name or e-mail).
	TargetLabel string `json:"target_label"`
	Reason      string `json:"reason"`
	// Date is the date of the matter (the day the obligation to preserve starts).
	Date      time.Time  `json:"date"`
	OpenedBy  string     `json:"opened_by"`
	OpenedAt  time.Time  `json:"opened_at"`
	ClosedBy  string     `json:"closed_by,omitempty"`
	ClosedAt  *time.Time `json:"closed_at,omitempty"`
	CloseNote string     `json:"close_note,omitempty"`
}

// Active reports whether the hold is still open.
func (h Hold) Active() bool { return h.ClosedAt == nil }

// Store is the persistence of the holds. Everything is scoped to one organization.
type Store interface {
	Insert(ctx context.Context, org string, h Hold) error
	// List returns every hold, newest first (activeOnly: only the open ones).
	List(ctx context.Context, org string, activeOnly bool) ([]Hold, error)
	// Close closes an open hold; it returns domain.ErrNotFound when there is no open hold with that id.
	Close(ctx context.Context, org, id, by, note string, at time.Time) error
}

// Expander turns holds on departments and people into the ids of everything they cover: the person ids, the agent
// ids and the department ids (a message is in a department by its office).
type Expander interface {
	Expand(ctx context.Context, org string, holds []Hold) ([]string, error)
}

// Resolver (optional) checks the target of a new hold and returns the name to show.
type Resolver interface {
	Label(ctx context.Context, org, scope, target string) (string, error)
}

// Held is what is held in one organization right now.
type Held struct {
	// Any: there is at least one active hold (of any scope).
	Any bool
	// All: a hold on the whole company is active.
	All bool
	// IDs are the person, agent and department ids covered by the narrower holds, sorted.
	IDs []string
}

// Covers reports whether any of ids is held.
func (h Held) Covers(ids ...string) bool {
	if h.All {
		return true
	}
	for _, id := range ids {
		if id != "" && slices.Contains(h.IDs, id) {
			return true
		}
	}
	return false
}

// Service opens, closes and consults the holds.
type Service struct {
	Store    Store
	Expand   Expander
	Resolver Resolver
	Now      func() time.Time
	NewID    func() string
}

func (s *Service) now() time.Time {
	if s != nil && s.Now != nil {
		return s.Now().UTC()
	}
	return time.Now().UTC()
}

// Scope returns what is held in org. A nil service (or a nil store) holds nothing. Callers that delete must treat
// an error as "everything is held" (fail closed): Covers and AnyActive do.
func (s *Service) Scope(ctx context.Context, org string) (Held, error) {
	if s == nil || s.Store == nil {
		return Held{}, nil
	}
	hs, err := s.Store.List(ctx, org, true)
	if err != nil {
		return Held{}, err
	}
	var h Held
	var narrow []Hold
	for _, x := range hs {
		h.Any = true
		if x.Scope == ScopeOrg {
			h.All = true
			continue
		}
		narrow = append(narrow, x)
	}
	if len(narrow) > 0 && !h.All {
		if s.Expand == nil {
			for _, x := range narrow { // without an expander the target itself is all we can name
				h.IDs = append(h.IDs, x.Target)
			}
		} else {
			ids, err := s.Expand.Expand(ctx, org, narrow)
			if err != nil {
				return Held{}, err
			}
			h.IDs = ids
		}
		sort.Strings(h.IDs)
		h.IDs = slices.Compact(h.IDs)
	}
	return h, nil
}

// Covers reports whether any of ids is held in org. It fails closed: when the holds cannot be read, it says yes.
func (s *Service) Covers(ctx context.Context, org string, ids ...string) bool {
	h, err := s.Scope(ctx, org)
	if err != nil {
		return true
	}
	return h.Covers(ids...)
}

// AnyActive reports whether org has any active hold. It fails closed.
func (s *Service) AnyActive(ctx context.Context, org string) bool {
	h, err := s.Scope(ctx, org)
	return err != nil || h.Any
}

// OpenInput is the request to open a hold.
type OpenInput struct {
	Scope  string
	Target string
	Reason string
	Date   time.Time // zero = today
}

func invalid(format string, a ...any) error {
	return fmt.Errorf("%w: "+format, append([]any{domain.ErrInvalid}, a...)...)
}

// Open opens a hold.
func (s *Service) Open(ctx context.Context, org, by string, in OpenInput) (Hold, error) {
	if s == nil || s.Store == nil {
		return Hold{}, invalid("legal holds are not available")
	}
	in.Reason = strings.TrimSpace(in.Reason)
	in.Target = strings.TrimSpace(in.Target)
	switch in.Scope {
	case ScopeOrg:
		in.Target = ""
	case ScopeDepartment, ScopePerson:
		if in.Target == "" {
			return Hold{}, invalid("the %s to hold is required", in.Scope)
		}
	default:
		return Hold{}, invalid("scope must be org, department or person")
	}
	if n := len([]rune(in.Reason)); n < reasonMinLen || n > MaxReason {
		return Hold{}, invalid("the reason is required (up to %d characters)", MaxReason)
	}
	now := s.now()
	if in.Date.IsZero() {
		in.Date = now
	}
	if in.Date.After(now.Add(24 * time.Hour)) {
		return Hold{}, invalid("the date of the matter cannot be in the future")
	}
	active, err := s.Store.List(ctx, org, true)
	if err != nil {
		return Hold{}, err
	}
	if len(active) >= MaxActive {
		return Hold{}, fmt.Errorf("%w: too many active legal holds", domain.ErrConflict)
	}
	label := in.Target
	if s.Resolver != nil && in.Scope != ScopeOrg {
		if label, err = s.Resolver.Label(ctx, org, in.Scope, in.Target); err != nil {
			return Hold{}, err
		}
	}
	id := ""
	if s.NewID != nil {
		id = s.NewID()
	} else {
		id = newID()
	}
	h := Hold{ID: id, Scope: in.Scope, Target: in.Target, TargetLabel: label, Reason: in.Reason,
		Date: in.Date.UTC().Truncate(24 * time.Hour), OpenedBy: by, OpenedAt: now}
	if err := s.Store.Insert(ctx, org, h); err != nil {
		return Hold{}, err
	}
	return h, nil
}

// CloseHold closes a hold by hand.
func (s *Service) CloseHold(ctx context.Context, org, id, by, note string) error {
	if s == nil || s.Store == nil {
		return domain.ErrNotFound
	}
	note = strings.TrimSpace(note)
	if len([]rune(note)) > MaxNote {
		return invalid("the note is too long")
	}
	return s.Store.Close(ctx, org, id, by, note, s.now())
}

// List returns the holds of org, newest first.
func (s *Service) List(ctx context.Context, org string, activeOnly bool) ([]Hold, error) {
	if s == nil || s.Store == nil {
		return []Hold{}, nil
	}
	hs, err := s.Store.List(ctx, org, activeOnly)
	if hs == nil {
		hs = []Hold{}
	}
	return hs, err
}

func newID() string {
	b := make([]byte, 8)
	_, _ = rand.Read(b)
	return "lh_" + hex.EncodeToString(b)
}

// ---- memory store (tests, installs without Postgres) ----

// MemoryStore keeps the holds in memory.
type MemoryStore struct {
	mu    sync.Mutex
	holds map[string][]Hold
}

// NewMemoryStore returns an empty store.
func NewMemoryStore() *MemoryStore { return &MemoryStore{holds: map[string][]Hold{}} }

func (m *MemoryStore) Insert(_ context.Context, org string, h Hold) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	m.holds[org] = append(m.holds[org], h)
	return nil
}

func (m *MemoryStore) List(_ context.Context, org string, activeOnly bool) ([]Hold, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	out := []Hold{}
	for i := len(m.holds[org]) - 1; i >= 0; i-- {
		h := m.holds[org][i]
		if activeOnly && !h.Active() {
			continue
		}
		out = append(out, h)
	}
	return out, nil
}

func (m *MemoryStore) Close(_ context.Context, org, id, by, note string, at time.Time) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	for i, h := range m.holds[org] {
		if h.ID == id && h.Active() {
			h.ClosedBy, h.CloseNote = by, note
			t := at
			h.ClosedAt = &t
			m.holds[org][i] = h
			return nil
		}
	}
	return fmt.Errorf("%w: legal hold %s", domain.ErrNotFound, id)
}

// StaticExpander maps a department or person target to fixed ids (tests).
type StaticExpander map[string][]string

func (e StaticExpander) Expand(_ context.Context, _ string, holds []Hold) ([]string, error) {
	var out []string
	for _, h := range holds {
		out = append(out, h.Target)
		out = append(out, e[h.Target]...)
	}
	return out, nil
}
