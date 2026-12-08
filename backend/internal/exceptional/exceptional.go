// Package exceptional is the controlled "acceso excepcional" to the content of a private department. Nobody reads a
// private department by being made an administrator: someone of compliance asks with a reason, a SECOND person
// (compliance or direction of the business) approves, the access lasts a limited time (72 h by default), every read
// is audited and the leader of the department sees the case afterwards. The package keeps the cases only; who may ask
// or approve is decided by the caller from the person's function.
package exceptional

import (
	"context"
	"crypto/rand"
	"encoding/hex"
	"errors"
	"fmt"
	"strings"
	"sync"
	"time"

	"aiworkforce/backend/internal/domain"
)

// Limits.
const (
	DefaultHours = 72
	MaxHours     = 168
	MinReason    = 10
	MaxReason    = 600
)

// Statuses stored; State adds "active" and "expired".
const (
	StatusPending  = "pending"
	StatusApproved = "approved"
	StatusDenied   = "denied"
	StatusRevoked  = "revoked"
)

var (
	// ErrSamePerson is returned when the person who asked also tries to decide.
	ErrSamePerson = errors.New("exceptional: a second person must decide")
	// ErrDecided is returned when the case is no longer pending.
	ErrDecided = errors.New("exceptional: the case was already decided")
)

// Case is one request of exceptional access.
type Case struct {
	ID          string     `json:"id"`
	OfficeID    string     `json:"office_id"`
	OfficeName  string     `json:"office_name"`
	RequestedBy string     `json:"requested_by"`
	Reason      string     `json:"reason"`
	Hours       int        `json:"hours"`
	Status      string     `json:"status"`
	RequestedAt time.Time  `json:"requested_at"`
	DecidedBy   string     `json:"decided_by,omitempty"`
	DecidedAt   *time.Time `json:"decided_at,omitempty"`
	Note        string     `json:"decision_note,omitempty"`
	ExpiresAt   *time.Time `json:"expires_at,omitempty"`
}

// State is pending, active, expired, denied or revoked at now.
func (c Case) State(now time.Time) string {
	if c.Status == StatusApproved {
		if c.ExpiresAt != nil && !now.Before(*c.ExpiresAt) {
			return "expired"
		}
		return "active"
	}
	return c.Status
}

// Store keeps the cases. Implementations: MemStore (tests), PgStore (migration 1051).
type Store interface {
	Insert(ctx context.Context, org string, c Case) error
	Get(ctx context.Context, org, id string) (Case, error) // domain.ErrNotFound
	// Decide stores the decision of a pending case (ErrDecided when it is not pending any more).
	Decide(ctx context.Context, org string, c Case) error
	// Revoke ends an approved case (ErrDecided when it is not approved).
	Revoke(ctx context.Context, org string, c Case) error
	// List returns the cases newest first; office "" = every office.
	List(ctx context.Context, org, office string) ([]Case, error)
}

// Service applies the rules of the flow.
type Service struct {
	Store Store
	Now   func() time.Time
}

func (s *Service) now() time.Time {
	if s.Now != nil {
		return s.Now().UTC()
	}
	return time.Now().UTC()
}

func newID() string {
	b := make([]byte, 8)
	_, _ = rand.Read(b)
	return "xa-" + hex.EncodeToString(b)
}

// Request opens a pending case. hours <= 0 means the default.
func (s *Service) Request(ctx context.Context, org, by, officeID, officeName, reason string, hours int) (Case, error) {
	reason = strings.TrimSpace(reason)
	if len([]rune(reason)) < MinReason || len([]rune(reason)) > MaxReason {
		return Case{}, fmt.Errorf("%w: the reason needs between %d and %d characters", domain.ErrInvalid, MinReason, MaxReason)
	}
	if strings.TrimSpace(officeID) == "" {
		return Case{}, fmt.Errorf("%w: choose a department", domain.ErrInvalid)
	}
	if hours <= 0 {
		hours = DefaultHours
	}
	if hours > MaxHours {
		return Case{}, fmt.Errorf("%w: at most %d hours", domain.ErrInvalid, MaxHours)
	}
	c := Case{ID: newID(), OfficeID: officeID, OfficeName: officeName, RequestedBy: by, Reason: reason, Hours: hours,
		Status: StatusPending, RequestedAt: s.now()}
	return c, s.Store.Insert(ctx, org, c)
}

// Decide approves or denies a pending case. The person who asked can never decide it.
func (s *Service) Decide(ctx context.Context, org, id, by string, approve bool, note string) (Case, error) {
	c, err := s.Store.Get(ctx, org, id)
	if err != nil {
		return Case{}, err
	}
	if c.Status != StatusPending {
		return Case{}, ErrDecided
	}
	if c.RequestedBy == by {
		return Case{}, ErrSamePerson
	}
	now := s.now()
	c.DecidedBy, c.DecidedAt, c.Note = by, &now, strings.TrimSpace(note)
	if len([]rune(c.Note)) > MaxReason {
		return Case{}, fmt.Errorf("%w: note too long", domain.ErrInvalid)
	}
	if approve {
		exp := now.Add(time.Duration(c.Hours) * time.Hour)
		c.Status, c.ExpiresAt = StatusApproved, &exp
	} else {
		c.Status = StatusDenied
	}
	return c, s.Store.Decide(ctx, org, c)
}

// Revoke ends an approved access before it expires (by the requester, the approver or direction).
func (s *Service) Revoke(ctx context.Context, org, id, by string) (Case, error) {
	c, err := s.Store.Get(ctx, org, id)
	if err != nil {
		return Case{}, err
	}
	if c.State(s.now()) != "active" {
		return Case{}, ErrDecided
	}
	now := s.now()
	c.Status, c.ExpiresAt = StatusRevoked, &now
	c.Note = strings.TrimSpace(c.Note + " (cerrado por " + by + ")")
	return c, s.Store.Revoke(ctx, org, c)
}

// Active returns the case that lets user read the office right now (ok false when there is none). Only the person
// who asked holds the access.
func (s *Service) Active(ctx context.Context, org, user, office string) (Case, bool) {
	cs, err := s.Store.List(ctx, org, office)
	if err != nil {
		return Case{}, false
	}
	now := s.now()
	for _, c := range cs {
		if c.RequestedBy == user && c.State(now) == "active" {
			return c, true
		}
	}
	return Case{}, false
}

// Get returns one case.
func (s *Service) Get(ctx context.Context, org, id string) (Case, error) {
	return s.Store.Get(ctx, org, id)
}

// List returns the cases of an office ("" = all), newest first.
func (s *Service) List(ctx context.Context, org, office string) ([]Case, error) {
	return s.Store.List(ctx, org, office)
}

// MemStore is the in-memory Store (tests).
type MemStore struct {
	mu sync.Mutex
	m  map[string][]Case
}

func (s *MemStore) Insert(_ context.Context, org string, c Case) error {
	s.mu.Lock()
	defer s.mu.Unlock()
	if s.m == nil {
		s.m = map[string][]Case{}
	}
	s.m[org] = append(s.m[org], c)
	return nil
}

func (s *MemStore) Get(_ context.Context, org, id string) (Case, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	for _, c := range s.m[org] {
		if c.ID == id {
			return c, nil
		}
	}
	return Case{}, domain.ErrNotFound
}

func (s *MemStore) put(org string, c Case, from string) error {
	s.mu.Lock()
	defer s.mu.Unlock()
	for i, o := range s.m[org] {
		if o.ID == c.ID {
			if o.Status != from {
				return ErrDecided
			}
			s.m[org][i] = c
			return nil
		}
	}
	return domain.ErrNotFound
}

func (s *MemStore) Decide(_ context.Context, org string, c Case) error {
	return s.put(org, c, StatusPending)
}
func (s *MemStore) Revoke(_ context.Context, org string, c Case) error {
	return s.put(org, c, StatusApproved)
}

func (s *MemStore) List(_ context.Context, org, office string) ([]Case, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	out := []Case{}
	for i := len(s.m[org]) - 1; i >= 0; i-- {
		if c := s.m[org][i]; office == "" || c.OfficeID == office {
			out = append(out, c)
		}
	}
	return out, nil
}
