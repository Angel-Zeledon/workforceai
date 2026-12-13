// Package approvalsla is the plazo of the approvals (docs/auditoria-negocio/aprobaciones-y-control.md #7): how long each
// level of the chain (leader, leader above, direction) waits before the approval goes up, and how often the level in
// course is reminded. Dirección sets it for the whole organization and, below it, per department; rules go down the tree
// and the strictest wins. An approval nobody answers goes up a level at each plazo and only expires, as a rejection that
// does not count against the agent, after the last one (application/approvals.go).
package approvalsla

import (
	"context"
	"fmt"
	"sync"

	"aiworkforce/backend/internal/domain"
)

// OrgKey is the department id of the plazo of the whole organization.
const OrgKey = ""

// Config is one plazo.
type Config struct {
	DeptID      string `json:"dept_id"`      // "" = the whole organization
	LevelHours  int    `json:"level_hours"`  // business hours each level waits (1..720)
	RemindHours int    `json:"remind_hours"` // remind the level in course every this many business hours (0 = no reminders)
}

// Validate checks what Dirección typed.
func (c Config) Validate() error {
	if c.LevelHours < 1 || c.LevelHours > 720 {
		return fmt.Errorf("%w: each level waits between 1 and 720 business hours", domain.ErrInvalid)
	}
	if c.RemindHours < 0 || c.RemindHours > 720 || c.RemindHours > 0 && c.RemindHours >= c.LevelHours {
		return fmt.Errorf("%w: the reminder must come before the level's plazo ends", domain.ErrInvalid)
	}
	return nil
}

// Store keeps the plazos.
type Store interface {
	List(ctx context.Context, org string) ([]Config, error)
	Put(ctx context.Context, org string, c Config, by string) error
	Delete(ctx context.Context, org, dept string) error
}

// Tree is the department tree.
type Tree interface {
	// Chain is the department followed by the ones above it, nearest first ("" when it does not exist).
	Chain(ctx context.Context, org, dept string) []string
	// Exists reports whether the department exists.
	Exists(ctx context.Context, org, dept string) bool
}

// Service is the plazos.
type Service struct {
	Store Store
	Tree  Tree
	Audit func(ctx context.Context, org, action, id string, d map[string]any)
}

// Set stores the plazo of the organization (dept "") or of a department.
func (s *Service) Set(ctx context.Context, org string, c Config, by string) error {
	if err := c.Validate(); err != nil {
		return err
	}
	if c.DeptID != OrgKey && (s.Tree == nil || !s.Tree.Exists(ctx, org, c.DeptID)) {
		return fmt.Errorf("%w: that department does not exist", domain.ErrNotFound)
	}
	if err := s.Store.Put(ctx, org, c, by); err != nil {
		return err
	}
	if s.Audit != nil {
		s.Audit(ctx, org, "approval_sla.set", c.DeptID, map[string]any{"level_hours": c.LevelHours, "remind_hours": c.RemindHours, "by": by})
	}
	return nil
}

// Clear removes the plazo of a department (or of the organization).
func (s *Service) Clear(ctx context.Context, org, dept, by string) error {
	if err := s.Store.Delete(ctx, org, dept); err != nil {
		return err
	}
	if s.Audit != nil {
		s.Audit(ctx, org, "approval_sla.cleared", dept, map[string]any{"by": by})
	}
	return nil
}

// List is every plazo set.
func (s *Service) List(ctx context.Context, org string) ([]Config, error) {
	return s.Store.List(ctx, org)
}

// Effective is the plazo that applies to an approval of the department: the strictest (smallest) of the department, the
// ones above it and the organization, for the level plazo and, separately, for the reminder. 0 = not configured.
func (s *Service) Effective(ctx context.Context, org, dept string) (levelHours, remindHours int) {
	all, err := s.Store.List(ctx, org)
	if err != nil || len(all) == 0 {
		return 0, 0
	}
	by := map[string]Config{}
	for _, c := range all {
		by[c.DeptID] = c
	}
	keys := []string{OrgKey}
	if s.Tree != nil && dept != "" {
		keys = append(keys, s.Tree.Chain(ctx, org, dept)...)
	}
	for _, k := range keys {
		c, ok := by[k]
		if !ok {
			continue
		}
		if levelHours == 0 || c.LevelHours < levelHours {
			levelHours = c.LevelHours
		}
		if c.RemindHours > 0 && (remindHours == 0 || c.RemindHours < remindHours) {
			remindHours = c.RemindHours
		}
	}
	if remindHours >= levelHours { // a stricter level plazo from another node: keep the reminder inside it
		remindHours = max(levelHours/2, 0)
	}
	return levelHours, remindHours
}

// Mem is the Store in memory (the demo without Postgres and the tests).
type Mem struct {
	mu sync.Mutex
	m  map[string]map[string]Config
}

// NewMem returns an empty store.
func NewMem() *Mem { return &Mem{m: map[string]map[string]Config{}} }

func (m *Mem) List(_ context.Context, org string) ([]Config, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	out := make([]Config, 0, len(m.m[org]))
	for _, c := range m.m[org] {
		out = append(out, c)
	}
	return out, nil
}

func (m *Mem) Put(_ context.Context, org string, c Config, _ string) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	if m.m[org] == nil {
		m.m[org] = map[string]Config{}
	}
	m.m[org][c.DeptID] = c
	return nil
}

func (m *Mem) Delete(_ context.Context, org, dept string) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	delete(m.m[org], dept)
	return nil
}
