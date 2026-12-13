// Package riskallow holds the permissions of the compliance function to let a WRITE capability run without a person
// approving each call (docs: the risk classes of internal/connections/riskclass.go).
//
// The rule is closed by default: a call of class WRITE always waits for a person, whatever the autonomy or the trust
// level of the agent. The only exception is an allowance: for ONE capability ("provider/capability", e.g.
// "slack/chat.read" is not one, "github/repo.issue_write" is) in ONE department (or the whole company), set by the
// compliance function with a written reason. It is audited and shown wherever the capability is shown. It goes down
// the department tree and the strictest reading wins: an explicit refusal anywhere on the way from the department up
// to the company beats any allowance. DESTRUCTIVE calls have no allowance at all; they are refused here.
package riskallow

import (
	"context"
	"fmt"
	"strings"
	"sync"
	"time"

	"aiworkforce/backend/internal/connections"
	"aiworkforce/backend/internal/domain"
)

// OrgKey is the department id of an allowance for the whole company.
const OrgKey = ""

// Allowance is one decision of the compliance function.
type Allowance struct {
	DeptID     string    `json:"dept_id"`    // "" = the whole company
	Capability string    `json:"capability"` // "provider/capability"
	Allow      bool      `json:"allow"`      // false = refused on purpose (cancels an allowance coming from above)
	Reason     string    `json:"reason"`
	SetBy      string    `json:"set_by"`
	SetAt      time.Time `json:"set_at"`
}

// Store keeps the allowances.
type Store interface {
	List(ctx context.Context, org string) ([]Allowance, error)
	Put(ctx context.Context, org string, a Allowance) error
	Delete(ctx context.Context, org, dept, capability string) error
}

// Tree is the department tree.
type Tree interface {
	// Chain is the department followed by the ones above it, nearest first.
	Chain(ctx context.Context, org, dept string) []string
	// Exists reports whether the department exists.
	Exists(ctx context.Context, org, dept string) bool
}

// Service is the allowances.
type Service struct {
	Store Store
	Tree  Tree
	Audit func(ctx context.Context, org, action, id string, d map[string]any)
	Now   func() time.Time
}

func (s *Service) now() time.Time {
	if s.Now != nil {
		return s.Now().UTC()
	}
	return time.Now().UTC()
}

// Key is the capability key of a provider capability.
func Key(provider, capability string) string { return provider + "/" + capability }

// Validate checks what the compliance function typed against the manifests: only a capability that exists and is of
// class WRITE can be allowed (a READ/DRAFT one needs nothing, a DESTRUCTIVE one can never be).
func Validate(a Allowance, manifests map[string]connections.Manifest) error {
	if strings.TrimSpace(a.Reason) == "" {
		return fmt.Errorf("%w: a written reason is required", domain.ErrInvalid)
	}
	if len([]rune(a.Reason)) > 500 {
		return fmt.Errorf("%w: the reason is too long", domain.ErrInvalid)
	}
	prov, capName, ok := strings.Cut(a.Capability, "/")
	if !ok {
		return fmt.Errorf("%w: unknown capability", domain.ErrInvalid)
	}
	m, found := manifests[prov]
	if !found {
		return fmt.Errorf("%w: unknown capability", domain.ErrInvalid)
	}
	spec, found := m.Capabilities[capName]
	if !found {
		return fmt.Errorf("%w: unknown capability", domain.ErrInvalid)
	}
	switch spec.RiskClass() {
	case connections.ClassDestructive:
		return fmt.Errorf("%w: a destructive action is always approved by a person; it cannot be allowed", domain.ErrInvalid)
	case connections.ClassRead, connections.ClassDraft:
		return fmt.Errorf("%w: that capability does not need approval", domain.ErrInvalid)
	}
	return nil
}

// Set stores an allowance (or a refusal) for a department or the whole company.
func (s *Service) Set(ctx context.Context, org string, a Allowance, manifests map[string]connections.Manifest, by string) error {
	a.Reason = strings.TrimSpace(a.Reason)
	if err := Validate(a, manifests); err != nil {
		return err
	}
	if a.DeptID != OrgKey && (s.Tree == nil || !s.Tree.Exists(ctx, org, a.DeptID)) {
		return fmt.Errorf("%w: that department does not exist", domain.ErrNotFound)
	}
	a.SetBy, a.SetAt = by, s.now()
	if err := s.Store.Put(ctx, org, a); err != nil {
		return err
	}
	if s.Audit != nil {
		s.Audit(ctx, org, "write_allowance.set", a.DeptID, map[string]any{"capability": a.Capability, "allow": a.Allow, "reason": a.Reason, "by": by})
	}
	return nil
}

// Clear removes one decision.
func (s *Service) Clear(ctx context.Context, org, dept, capability, by string) error {
	if err := s.Store.Delete(ctx, org, dept, capability); err != nil {
		return err
	}
	if s.Audit != nil {
		s.Audit(ctx, org, "write_allowance.cleared", dept, map[string]any{"capability": capability, "by": by})
	}
	return nil
}

// List is every decision.
func (s *Service) List(ctx context.Context, org string) ([]Allowance, error) {
	return s.Store.List(ctx, org)
}

// Verdict is what applies to a capability in a department.
type Verdict struct {
	Allowed bool
	// Source is the department the deciding row comes from ("" = the whole company) and Reason its reason.
	Source string
	Reason string
	By     string
}

// Effective answers whether the capability may run without approval in the department: allowed only when some node on
// the way up (the department, the ones above it, the company) allows it AND none of them refuses it. Any error or an
// unknown department answers "not allowed" (the call waits for a person).
func (s *Service) Effective(ctx context.Context, org, dept, capability string) Verdict {
	all, err := s.Store.List(ctx, org)
	if err != nil || len(all) == 0 {
		return Verdict{}
	}
	by := map[string]Allowance{}
	for _, a := range all {
		if a.Capability == capability {
			by[a.DeptID] = a
		}
	}
	if len(by) == 0 {
		return Verdict{}
	}
	var keys []string // nearest first: the department, the ones above it, the company
	if dept != "" {
		if s.Tree == nil {
			return Verdict{}
		}
		keys = s.Tree.Chain(ctx, org, dept)
		if len(keys) == 0 {
			return Verdict{} // a department the tree does not know: not allowed
		}
	}
	keys = append(keys, OrgKey)
	var v Verdict
	for _, k := range keys {
		a, ok := by[k]
		if !ok {
			continue
		}
		if !a.Allow {
			return Verdict{Source: a.DeptID, Reason: a.Reason, By: a.SetBy} // the strictest wins
		}
		if !v.Allowed { // the nearest allowance is the one shown
			v = Verdict{Allowed: true, Source: a.DeptID, Reason: a.Reason, By: a.SetBy}
		}
	}
	return v
}

// Mem is the Store in memory (the demo without Postgres and the tests).
type Mem struct {
	mu sync.Mutex
	m  map[string]map[string]Allowance
}

// NewMem returns an empty store.
func NewMem() *Mem { return &Mem{m: map[string]map[string]Allowance{}} }

func (m *Mem) List(_ context.Context, org string) ([]Allowance, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	out := make([]Allowance, 0, len(m.m[org]))
	for _, a := range m.m[org] {
		out = append(out, a)
	}
	return out, nil
}

func (m *Mem) Put(_ context.Context, org string, a Allowance) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	if m.m[org] == nil {
		m.m[org] = map[string]Allowance{}
	}
	m.m[org][a.DeptID+"\x00"+a.Capability] = a
	return nil
}

func (m *Mem) Delete(_ context.Context, org, dept, capability string) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	delete(m.m[org], dept+"\x00"+capability)
	return nil
}
