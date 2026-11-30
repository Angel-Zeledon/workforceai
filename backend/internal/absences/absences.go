// Package absences keeps the "while I am away" delegation of approvals: a person names a substitute for a window of
// time, and while it is active the substitute also notifies and decides the approvals the absent person would
// (offices.ApprovalPolicy applies it; application.Approvals.Decide audits both names). After "until" it stops by itself:
// nothing has to be turned off, the window is checked on every read.
package absences

import (
	"context"
	"fmt"
	"strings"
	"sync"
	"time"

	"aiworkforce/backend/internal/domain"
)

// MaxWindow is the longest absence that can be set (a longer delegation is a change of responsible, not an absence).
const MaxWindow = 180 * 24 * time.Hour

// Absence is one person's delegation. One per person and organization.
type Absence struct {
	UserID       string    `json:"user_id"`
	SubstituteID string    `json:"substitute_id"`
	From         time.Time `json:"from"`
	Until        time.Time `json:"until"`
	SetBy        string    `json:"set_by,omitempty"`
	UpdatedAt    time.Time `json:"updated_at"`
}

// ActiveAt reports whether the delegation applies at t: from is inclusive, until is exclusive.
func (a Absence) ActiveAt(t time.Time) bool { return !t.Before(a.From) && t.Before(a.Until) }

// Store keeps the absences (memory, or Postgres: migration 837).
type Store interface {
	GetAbsence(ctx context.Context, org, userID string) (Absence, bool, error)
	PutAbsence(ctx context.Context, org string, a Absence) error
	DeleteAbsence(ctx context.Context, org, userID string) error
	ListAbsences(ctx context.Context, org string) ([]Absence, error)
}

// Service validates and reads absences.
type Service struct {
	Store Store
	// Eligible (optional) refuses a substitute who cannot stand in for the absent person: not a member, cannot decide
	// approvals, or cannot see the work of the offices the absent person leads. offices.ApprovalPolicy.CanSubstitute.
	Eligible func(ctx context.Context, org, absent, substitute string) error
	Now      func() time.Time
}

func (s *Service) now() time.Time {
	if s.Now != nil {
		return s.Now().UTC()
	}
	return time.Now().UTC()
}

// Set stores the delegation of a.UserID (replacing the previous one) after validating the window and the substitute.
func (s *Service) Set(ctx context.Context, org, setBy string, a Absence) (Absence, error) {
	a.UserID, a.SubstituteID = strings.TrimSpace(a.UserID), strings.TrimSpace(a.SubstituteID)
	a.From, a.Until = a.From.UTC(), a.Until.UTC()
	now := s.now()
	switch {
	case a.UserID == "":
		return Absence{}, fmt.Errorf("%w: who is away is required", domain.ErrInvalid)
	case a.SubstituteID == "":
		return Absence{}, fmt.Errorf("%w: choose who approves in your place", domain.ErrInvalid)
	case a.SubstituteID == a.UserID:
		return Absence{}, fmt.Errorf("%w: you cannot be your own substitute", domain.ErrInvalid)
	case a.From.IsZero() || a.Until.IsZero():
		return Absence{}, fmt.Errorf("%w: from and until are required", domain.ErrInvalid)
	case !a.Until.After(a.From):
		return Absence{}, fmt.Errorf("%w: until must be after from", domain.ErrInvalid)
	case !a.Until.After(now):
		return Absence{}, fmt.Errorf("%w: until is already in the past", domain.ErrInvalid)
	case a.Until.Sub(a.From) > MaxWindow:
		return Absence{}, fmt.Errorf("%w: an absence lasts at most %d days", domain.ErrInvalid, int(MaxWindow.Hours()/24))
	}
	if s.Eligible != nil {
		if err := s.Eligible(ctx, org, a.UserID, a.SubstituteID); err != nil {
			return Absence{}, err
		}
	}
	a.SetBy, a.UpdatedAt = setBy, now
	if err := s.Store.PutAbsence(ctx, org, a); err != nil {
		return Absence{}, err
	}
	return a, nil
}

// Get returns the stored delegation of the person (active or not: the window is the caller's to read).
func (s *Service) Get(ctx context.Context, org, userID string) (Absence, bool, error) {
	return s.Store.GetAbsence(ctx, org, userID)
}

// Delete ends the delegation of the person now.
func (s *Service) Delete(ctx context.Context, org, userID string) error {
	return s.Store.DeleteAbsence(ctx, org, userID)
}

// List returns every stored delegation of the organization.
func (s *Service) List(ctx context.Context, org string) ([]Absence, error) {
	return s.Store.ListAbsences(ctx, org)
}

// Substitutes returns who stands in for whom right now: absent person -> substitute, only for the windows that are
// active at this moment.
func (s *Service) Substitutes(ctx context.Context, org string) (map[string]string, error) {
	all, err := s.Store.ListAbsences(ctx, org)
	if err != nil {
		return nil, err
	}
	now := s.now()
	out := map[string]string{}
	for _, a := range all {
		if a.ActiveAt(now) {
			out[a.UserID] = a.SubstituteID
		}
	}
	return out, nil
}

// MemStore keeps the absences in memory (demo without Postgres, tests).
type MemStore struct {
	mu sync.Mutex
	m  map[string]Absence // org + "\x00" + user
}

var _ Store = (*MemStore)(nil)

// NewMemStore builds an empty store.
func NewMemStore() *MemStore { return &MemStore{m: map[string]Absence{}} }

func key(org, user string) string { return org + "\x00" + user }

// GetAbsence returns the delegation of the person, found=false when there is none.
func (s *MemStore) GetAbsence(_ context.Context, org, userID string) (Absence, bool, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	a, ok := s.m[key(org, userID)]
	return a, ok, nil
}

// PutAbsence stores (or replaces) the delegation.
func (s *MemStore) PutAbsence(_ context.Context, org string, a Absence) error {
	s.mu.Lock()
	defer s.mu.Unlock()
	s.m[key(org, a.UserID)] = a
	return nil
}

// DeleteAbsence removes the delegation (a missing one is not an error).
func (s *MemStore) DeleteAbsence(_ context.Context, org, userID string) error {
	s.mu.Lock()
	defer s.mu.Unlock()
	delete(s.m, key(org, userID))
	return nil
}

// ListAbsences returns the delegations of the organization.
func (s *MemStore) ListAbsences(_ context.Context, org string) ([]Absence, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	var out []Absence
	for k, a := range s.m {
		if strings.HasPrefix(k, org+"\x00") {
			out = append(out, a)
		}
	}
	return out, nil
}
