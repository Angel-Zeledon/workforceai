package rollout

import (
	"context"
	"slices"
	"sync"
)

// Mem is the Store in memory (the demo without Postgres and the tests).
type Mem struct {
	mu   sync.Mutex
	orgs map[string]*State
}

// NewMem returns an empty store.
func NewMem() *Mem { return &Mem{orgs: map[string]*State{}} }

var _ Store = (*Mem)(nil)

func (m *Mem) st(org string) *State {
	if m.orgs[org] == nil {
		m.orgs[org] = &State{}
	}
	return m.orgs[org]
}

func (m *Mem) Load(_ context.Context, org string) (State, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	s := m.st(org)
	return State{Waves: slices.Clone(s.Waves), Assignments: slices.Clone(s.Assignments), Readiness: slices.Clone(s.Readiness),
		Decisions: slices.Clone(s.Decisions)}, nil
}

func (m *Mem) PutWave(_ context.Context, org string, w Wave) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	s := m.st(org)
	for i := range s.Waves {
		if s.Waves[i].ID == w.ID {
			s.Waves[i] = w
			return nil
		}
	}
	s.Waves = append(s.Waves, w)
	return nil
}

func (m *Mem) Transition(_ context.Context, org, from string, w Wave) (bool, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	s := m.st(org)
	for i := range s.Waves {
		if s.Waves[i].ID == w.ID {
			if s.Waves[i].Status != from {
				return false, nil
			}
			s.Waves[i] = w
			return true, nil
		}
	}
	return false, nil
}

func (m *Mem) PutAssignment(_ context.Context, org string, a Assignment) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	s := m.st(org)
	for i := range s.Assignments {
		if s.Assignments[i].DeptID == a.DeptID {
			s.Assignments[i] = a
			return nil
		}
	}
	s.Assignments = append(s.Assignments, a)
	return nil
}

func (m *Mem) DeleteAssignment(_ context.Context, org, dept string) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	s := m.st(org)
	s.Assignments = slices.DeleteFunc(s.Assignments, func(a Assignment) bool { return a.DeptID == dept })
	return nil
}

func (m *Mem) PutReadiness(_ context.Context, org string, r Readiness) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	s := m.st(org)
	for i := range s.Readiness {
		if s.Readiness[i].DeptID == r.DeptID && s.Readiness[i].Item == r.Item {
			s.Readiness[i] = r
			return nil
		}
	}
	s.Readiness = append(s.Readiness, r)
	return nil
}

func (m *Mem) AddDecision(_ context.Context, org string, d Decision) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	s := m.st(org)
	s.Decisions = append(s.Decisions, d)
	return nil
}
