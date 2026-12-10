// Package exceptional is the controlled "acceso excepcional" (break-glass) to the content of a private department.
// Nobody reads a private department by being made an administrator: someone of direction, compliance or IT asks with
// a reason and a duration, and the request is decided by who answers for the department:
//
//   - a standard request (KindStandard) is approved by the LEADER of that very department (not the leader of the
//     branch above: what happens inside a private department is not decided from outside it);
//   - an investigation (KindInvestigation, compliance only) is approved by TWO different people of compliance, neither
//     of them the requester; it may be confidential (legal basis recorded), in which case the leader is told only
//     after it is closed.
//
// The access is read-only, lasts a limited time (72 h by default, 168 h at most), expires by itself, belongs to the
// person who asked, and every read is audited. The package keeps the cases and applies those rules; which person holds
// which role (leader, compliance) is decided by the caller from the model and the functions.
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
	// MinLegalBasis is the shortest legal basis of a confidential investigation.
	MinLegalBasis = 10
)

// Statuses stored; State adds "active" and "expired".
const (
	StatusPending  = "pending"
	StatusApproved = "approved"
	StatusDenied   = "denied"
	StatusRevoked  = "revoked"
)

// Kinds of case.
const (
	KindStandard      = "standard"      // approved by the leader of the department
	KindInvestigation = "investigation" // approved by two people of compliance
)

// Roles of the person who decides, as the caller resolved them.
const (
	RoleLeader     = "leader"     // direct leader of the department
	RoleCompliance = "compliance" // holds the function Cumplimiento
)

// ModeRead is the only mode: the access reads, it never changes anything.
const ModeRead = "read"

var (
	// ErrSamePerson is returned when the person who asked also tries to decide (or decides twice).
	ErrSamePerson = errors.New("exceptional: a second person must decide")
	// ErrDecided is returned when the case is no longer pending.
	ErrDecided = errors.New("exceptional: the case was already decided")
	// ErrNotEligible is returned when the person who decides does not hold the role this kind of case needs.
	ErrNotEligible = errors.New("exceptional: this person cannot decide this kind of case")
)

// Approval is one approval of a case (an investigation needs two).
type Approval struct {
	By   string    `json:"by"`
	Role string    `json:"role"`
	At   time.Time `json:"at"`
	Note string    `json:"note,omitempty"`
}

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
	// Kind is KindStandard or KindInvestigation; Mode is always ModeRead.
	Kind string `json:"kind"`
	Mode string `json:"mode"`
	// Confidential (investigations only): the leader is not told while it lasts, only after it is closed. It needs
	// the legal basis the company recorded for it.
	Confidential bool       `json:"confidential"`
	LegalBasis   string     `json:"legal_basis,omitempty"`
	Approvals    []Approval `json:"approvals"`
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

// Needed is how many approvals the case needs.
func (c Case) Needed() int {
	if c.Kind == KindInvestigation {
		return 2
	}
	return 1
}

// Closed reports whether the case can no longer open anything (expired, revoked or denied).
func (c Case) Closed(now time.Time) bool {
	switch c.State(now) {
	case "expired", StatusRevoked, StatusDenied:
		return true
	}
	return false
}

// VisibleToLeader reports whether the leader of the department may be shown the case at now. A request that waits
// for the leader's decision is shown to them; what compliance alone decides (an investigation) is not news until it
// is over, and a confidential one is told only after it was closed (a denied one never opened anything).
func (c Case) VisibleToLeader(now time.Time) bool {
	switch {
	case c.Status == StatusPending:
		return c.Kind == KindStandard
	case c.Confidential:
		return c.Closed(now) && c.Status != StatusDenied
	}
	return true
}

// Store keeps the cases. Implementations: MemStore (tests), PgStore (migrations 1051 and 1300).
type Store interface {
	Insert(ctx context.Context, org string, c Case) error
	Get(ctx context.Context, org, id string) (Case, error) // domain.ErrNotFound
	// Decide stores a decision of a pending case: the case still has prev approvals stored (ErrDecided when it is
	// not pending any more or somebody else approved in the meantime).
	Decide(ctx context.Context, org string, c Case, prev int) error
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

// Input is a request of access.
type Input struct {
	By         string
	OfficeID   string
	OfficeName string
	Reason     string
	Hours      int // <= 0: the default
	// Kind "" is KindStandard. A confidential investigation needs the LegalBasis recorded.
	Kind         string
	Confidential bool
	LegalBasis   string
}

// Request opens a pending standard case. hours <= 0 means the default.
func (s *Service) Request(ctx context.Context, org, by, officeID, officeName, reason string, hours int) (Case, error) {
	return s.Open(ctx, org, Input{By: by, OfficeID: officeID, OfficeName: officeName, Reason: reason, Hours: hours})
}

// Open opens a pending case.
func (s *Service) Open(ctx context.Context, org string, in Input) (Case, error) {
	reason := strings.TrimSpace(in.Reason)
	if len([]rune(reason)) < MinReason || len([]rune(reason)) > MaxReason {
		return Case{}, fmt.Errorf("%w: the reason needs between %d and %d characters", domain.ErrInvalid, MinReason, MaxReason)
	}
	if strings.TrimSpace(in.OfficeID) == "" {
		return Case{}, fmt.Errorf("%w: choose a department", domain.ErrInvalid)
	}
	hours := in.Hours
	if hours <= 0 {
		hours = DefaultHours
	}
	if hours > MaxHours {
		return Case{}, fmt.Errorf("%w: at most %d hours", domain.ErrInvalid, MaxHours)
	}
	kind := in.Kind
	if kind == "" {
		kind = KindStandard
	}
	if kind != KindStandard && kind != KindInvestigation {
		return Case{}, fmt.Errorf("%w: unknown kind of access", domain.ErrInvalid)
	}
	basis := strings.TrimSpace(in.LegalBasis)
	if in.Confidential {
		if kind != KindInvestigation {
			return Case{}, fmt.Errorf("%w: only an investigation can be confidential", domain.ErrInvalid)
		}
		if n := len([]rune(basis)); n < MinLegalBasis || n > MaxReason {
			return Case{}, fmt.Errorf("%w: a confidential investigation needs its legal basis (%d to %d characters)", domain.ErrInvalid, MinLegalBasis, MaxReason)
		}
	} else if len([]rune(basis)) > MaxReason {
		return Case{}, fmt.Errorf("%w: the legal basis is too long", domain.ErrInvalid)
	}
	c := Case{ID: newID(), OfficeID: in.OfficeID, OfficeName: in.OfficeName, RequestedBy: in.By, Reason: reason, Hours: hours,
		Status: StatusPending, RequestedAt: s.now(), Kind: kind, Mode: ModeRead, Confidential: in.Confidential, LegalBasis: basis,
		Approvals: []Approval{}}
	return c, s.Store.Insert(ctx, org, c)
}

// Decide approves or denies a pending case as a person holding role (RoleLeader for a standard case, RoleCompliance
// for an investigation). The person who asked can never decide it and nobody approves twice; an investigation stays
// pending until two different people approved it, while one denial closes any case.
func (s *Service) Decide(ctx context.Context, org, id, by, role string, approve bool, note string) (Case, error) {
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
	if (c.Kind == KindInvestigation) != (role == RoleCompliance) || role != RoleCompliance && role != RoleLeader {
		return Case{}, ErrNotEligible
	}
	for _, a := range c.Approvals {
		if a.By == by {
			return Case{}, ErrSamePerson
		}
	}
	note = strings.TrimSpace(note)
	if len([]rune(note)) > MaxReason {
		return Case{}, fmt.Errorf("%w: note too long", domain.ErrInvalid)
	}
	now := s.now()
	prev := len(c.Approvals)
	if !approve {
		c.DecidedBy, c.DecidedAt, c.Note, c.Status = by, &now, note, StatusDenied
		return c, s.Store.Decide(ctx, org, c, prev)
	}
	c.Approvals = append(append([]Approval{}, c.Approvals...), Approval{By: by, Role: role, At: now, Note: note})
	if len(c.Approvals) >= c.Needed() {
		exp := now.Add(time.Duration(c.Hours) * time.Hour) // the clock starts when the last approval comes
		c.DecidedBy, c.DecidedAt, c.Note, c.Status, c.ExpiresAt = by, &now, note, StatusApproved, &exp
	}
	return c, s.Store.Decide(ctx, org, c, prev)
}

// Revoke ends an approved access before it expires (by the requester, an approver or compliance).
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
// who asked holds the access, and it is read from the store on every call: nothing is cached past its expiry.
func (s *Service) Active(ctx context.Context, org, user, office string) (Case, bool) {
	cs, err := s.Store.List(ctx, org, office)
	if err != nil {
		return Case{}, false
	}
	now := s.now()
	for _, c := range cs {
		if c.RequestedBy == user && c.OfficeID == office && c.State(now) == "active" {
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

func (s *MemStore) put(org string, c Case, from string, prev int) error {
	s.mu.Lock()
	defer s.mu.Unlock()
	for i, o := range s.m[org] {
		if o.ID == c.ID {
			if o.Status != from || prev >= 0 && len(o.Approvals) != prev {
				return ErrDecided
			}
			s.m[org][i] = c
			return nil
		}
	}
	return domain.ErrNotFound
}

func (s *MemStore) Decide(_ context.Context, org string, c Case, prev int) error {
	return s.put(org, c, StatusPending, prev)
}
func (s *MemStore) Revoke(_ context.Context, org string, c Case) error {
	return s.put(org, c, StatusApproved, -1)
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
