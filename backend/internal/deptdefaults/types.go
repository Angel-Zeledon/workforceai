// Package deptdefaults holds the rules of a department (docs/superpowers/specs/2026-12-07-puesto-agente-configuracion-
// design.md, P5): the defaults its positions and agents inherit. Inheritance order: company > department > position >
// specialty ceiling > agent. A DEFAULT (the starting level) is won by the most specific level; a LIMIT (the monthly cap
// per agent, "nothing leaves without approval") is won by the strictest. Only the direction (owner and administrators)
// sets them; the leader of the department may only tighten them.
package deptdefaults

import (
	"context"
	"errors"
	"fmt"
	"sync"
	"time"

	"aiworkforce/backend/internal/domain"
)

// Limits.
const MaxSpendCapUSD = 1000000

// Defaults are the rules of one department. Zero values mean "nothing set here": the company's own apply.
type Defaults struct {
	OfficeID string `json:"office_id"`
	// DefaultLevel is the autonomy level a newly hired agent of the department starts with and the one its agents
	// without an own value follow ("" = none; suggest | approve_each | rules | autonomous).
	DefaultLevel string `json:"default_level"`
	// SpendCapUSD is the monthly cap of EACH agent of the department (0 = none). The strictest cap always wins.
	SpendCapUSD float64 `json:"spend_cap_usd"`
	// NothingLeaves: every outbound or external action of the department's agents needs a person's approval,
	// whatever their level.
	NothingLeaves bool      `json:"nothing_leaves"`
	UpdatedBy     string    `json:"updated_by"`
	UpdatedAt     time.Time `json:"updated_at"`
}

// IsZero reports whether the department sets nothing.
func (d Defaults) IsZero() bool { return d.DefaultLevel == "" && d.SpendCapUSD == 0 && !d.NothingLeaves }

// Input is what a person writes. Omitted (null) fields keep what the department has.
type Input struct {
	DefaultLevel  *string  `json:"default_level"`
	SpendCapUSD   *float64 `json:"spend_cap_usd"`
	NothingLeaves *bool    `json:"nothing_leaves"`
}

// Store keeps the defaults. Postgres: internal/infrastructure/postgres/overrides.go (migration 946).
type Store interface {
	// Get returns the defaults of a department (zero values when it has none).
	Get(ctx context.Context, org, officeID string) (Defaults, error)
	Put(ctx context.Context, org string, d Defaults) error
}

// MemStore is an in-memory Store for tests and the demo.
type MemStore struct {
	mu sync.Mutex
	m  map[string]map[string]Defaults
}

// NewMemStore builds an empty MemStore.
func NewMemStore() *MemStore { return &MemStore{m: map[string]map[string]Defaults{}} }

func (s *MemStore) Get(_ context.Context, org, officeID string) (Defaults, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	d, ok := s.m[org][officeID]
	if !ok {
		return Defaults{OfficeID: officeID}, nil
	}
	return d, nil
}

func (s *MemStore) Put(_ context.Context, org string, d Defaults) error {
	s.mu.Lock()
	defer s.mu.Unlock()
	if s.m[org] == nil {
		s.m[org] = map[string]Defaults{}
	}
	s.m[org][d.OfficeID] = d
	return nil
}

// Error is a deptdefaults error with a stable code (the API sends it in the body).
type Error struct {
	Code string
	Kind error
	Msg  string
}

func (e *Error) Error() string { return e.Code + ": " + e.Msg }
func (e *Error) Unwrap() error { return e.Kind }

func invalid(code, format string, a ...any) *Error {
	return &Error{Code: code, Kind: domain.ErrInvalid, Msg: fmt.Sprintf(format, a...)}
}
func notFound(format string, a ...any) *Error {
	return &Error{Code: "not_found", Kind: domain.ErrNotFound, Msg: fmt.Sprintf(format, a...)}
}
func forbidden(code, format string, a ...any) *Error {
	return &Error{Code: code, Kind: domain.ErrForbidden, Msg: fmt.Sprintf(format, a...)}
}

// CodeOf is the stable code of an error ("" when it has none).
func CodeOf(err error) string {
	var e *Error
	if errors.As(err, &e) {
		return e.Code
	}
	return ""
}
