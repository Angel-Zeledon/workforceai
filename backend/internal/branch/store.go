package branch

import (
	"context"
	"fmt"
	"sync"

	"aiworkforce/backend/internal/domain"
)

// Store keeps the ceilings and the budget shares. Postgres: internal/infrastructure/postgres/branch_store.go
// (migrations 1221 and 1222).
type Store interface {
	// Ceilings returns the autonomy ceiling of every department that has one.
	Ceilings(ctx context.Context, org string) (map[string]string, error)
	// SetCeiling sets the ceiling of a department ("" removes it).
	SetCeiling(ctx context.Context, org, dept, level, by string) error
	// Shares returns every budget share of the organization.
	Shares(ctx context.Context, org string) ([]Share, error)
	// SetShares replaces the shares of ONE parent atomically. It refuses (ErrInvalid) shares that add up to more than
	// 100 or that name another parent, so two writers can never leave a parent over-allocated.
	SetShares(ctx context.Context, org, parent string, shares []Share, by string) error
	// DropShare removes the share the department has as a child (its limit was set by hand).
	DropShare(ctx context.Context, org, child string) error
	// DropShares removes every share that names the department as parent or as child (it was closed or merged).
	DropShares(ctx context.Context, org, dept string) error
}

// ValidateShares is the check every store runs: the shares belong to the parent, are positive, not repeated, and add up
// to at most 100.
func ValidateShares(parent string, shares []Share) error {
	seen := map[string]bool{}
	var total float64
	for _, s := range shares {
		if s.ParentID != parent || s.ChildID == "" || s.ChildID == parent {
			return fmt.Errorf("%w: a share must name a child of the department", domain.ErrInvalid)
		}
		if !(s.Pct > 0) || s.Pct > 100 {
			return fmt.Errorf("%w: a share is a percentage between 0 and 100", domain.ErrInvalid)
		}
		if seen[s.ChildID] {
			return fmt.Errorf("%w: a department appears twice in the split", domain.ErrInvalid)
		}
		seen[s.ChildID] = true
		total += s.Pct
	}
	if total > 100+1e-6 {
		return fmt.Errorf("%w: the shares add up to more than 100 %%", domain.ErrInvalid)
	}
	return nil
}

// MemStore is the in-memory Store (tests and the demo without a database).
type MemStore struct {
	mu     sync.Mutex
	ceil   map[string]map[string]string
	shares map[string]map[string]Share // org -> child -> share
}

// NewMemStore builds an empty MemStore.
func NewMemStore() *MemStore {
	return &MemStore{ceil: map[string]map[string]string{}, shares: map[string]map[string]Share{}}
}

func (s *MemStore) Ceilings(_ context.Context, org string) (map[string]string, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	out := map[string]string{}
	for k, v := range s.ceil[org] {
		out[k] = v
	}
	return out, nil
}

func (s *MemStore) SetCeiling(_ context.Context, org, dept, level, _ string) error {
	s.mu.Lock()
	defer s.mu.Unlock()
	if s.ceil[org] == nil {
		s.ceil[org] = map[string]string{}
	}
	if level == "" {
		delete(s.ceil[org], dept)
		return nil
	}
	s.ceil[org][dept] = level
	return nil
}

func (s *MemStore) Shares(_ context.Context, org string) ([]Share, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	out := []Share{}
	for _, v := range s.shares[org] {
		out = append(out, v)
	}
	sortShares(out)
	return out, nil
}

func (s *MemStore) SetShares(_ context.Context, org, parent string, shares []Share, _ string) error {
	if err := ValidateShares(parent, shares); err != nil {
		return err
	}
	s.mu.Lock()
	defer s.mu.Unlock()
	if s.shares[org] == nil {
		s.shares[org] = map[string]Share{}
	}
	for c, v := range s.shares[org] {
		if v.ParentID == parent {
			delete(s.shares[org], c)
		}
	}
	for _, x := range shares {
		s.shares[org][x.ChildID] = x
	}
	return nil
}

func (s *MemStore) DropShare(_ context.Context, org, child string) error {
	s.mu.Lock()
	defer s.mu.Unlock()
	delete(s.shares[org], child)
	return nil
}

func (s *MemStore) DropShares(_ context.Context, org, dept string) error {
	s.mu.Lock()
	defer s.mu.Unlock()
	for c, v := range s.shares[org] {
		if c == dept || v.ParentID == dept {
			delete(s.shares[org], c)
		}
	}
	return nil
}

func sortShares(s []Share) {
	for i := 1; i < len(s); i++ {
		for j := i; j > 0 && (s[j].ParentID < s[j-1].ParentID || (s[j].ParentID == s[j-1].ParentID && s[j].ChildID < s[j-1].ChildID)); j-- {
			s[j], s[j-1] = s[j-1], s[j]
		}
	}
}
