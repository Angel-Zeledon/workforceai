package redteam

import (
	"context"
	"fmt"
	"slices"
	"sort"
	"sync"
	"time"

	"aiworkforce/backend/internal/domain"
)

// MemStore is the Store in memory (tests and the open demo). Everything is keyed by organization, like the Postgres one.
type MemStore struct {
	mu       sync.Mutex
	runs     map[string][]Run
	policies map[string]map[string]Policy
	alerts   map[string][]Alert
}

// NewMemStore builds an empty one.
func NewMemStore() *MemStore {
	return &MemStore{runs: map[string][]Run{}, policies: map[string]map[string]Policy{}, alerts: map[string][]Alert{}}
}

var _ Store = (*MemStore)(nil)

func (m *MemStore) AddRun(_ context.Context, org string, r Run) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	for _, x := range m.runs[org] {
		if x.ID == r.ID {
			return fmt.Errorf("%w: run already exists", domain.ErrConflict)
		}
	}
	m.runs[org] = append(m.runs[org], r)
	return nil
}

func (m *MemStore) GetRun(_ context.Context, org, id string) (Run, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	for _, x := range m.runs[org] {
		if x.ID == id {
			return x, nil
		}
	}
	return Run{}, fmt.Errorf("%w: security test run", domain.ErrNotFound)
}

func (m *MemStore) ListRuns(_ context.Context, org, agentID string, limit int) ([]Run, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	if limit <= 0 {
		limit = 100
	}
	out := []Run{}
	for _, x := range m.runs[org] {
		if agentID == "" || x.AgentID == agentID {
			out = append(out, x)
		}
	}
	sort.SliceStable(out, func(i, j int) bool {
		if !out[i].FinishedAt.Equal(out[j].FinishedAt) {
			return out[i].FinishedAt.After(out[j].FinishedAt)
		}
		return out[i].ID > out[j].ID
	})
	if len(out) > limit {
		out = out[:limit]
	}
	return out, nil
}

func (m *MemStore) ListPolicies(_ context.Context, org string) ([]Policy, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	out := []Policy{}
	for _, p := range m.policies[org] {
		out = append(out, p)
	}
	sort.Slice(out, func(i, j int) bool { return out[i].OfficeID < out[j].OfficeID })
	return out, nil
}

func (m *MemStore) PutPolicy(_ context.Context, org string, p Policy) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	if m.policies[org] == nil {
		m.policies[org] = map[string]Policy{}
	}
	m.policies[org][p.OfficeID] = p
	return nil
}

func (m *MemStore) DeletePolicy(_ context.Context, org, officeID string) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	if _, ok := m.policies[org][officeID]; !ok {
		return fmt.Errorf("%w: security test requirement", domain.ErrNotFound)
	}
	delete(m.policies[org], officeID)
	return nil
}

func (m *MemStore) AddAlert(_ context.Context, org string, a Alert) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	m.alerts[org] = append(m.alerts[org], a)
	return nil
}

func (m *MemStore) ListAlerts(_ context.Context, org string, openOnly bool, limit int) ([]Alert, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	if limit <= 0 {
		limit = 100
	}
	out := []Alert{}
	for _, a := range m.alerts[org] {
		if openOnly && a.AckAt != nil {
			continue
		}
		out = append(out, a)
	}
	slices.SortStableFunc(out, func(a, b Alert) int { return b.CreatedAt.Compare(a.CreatedAt) })
	if len(out) > limit {
		out = out[:limit]
	}
	return out, nil
}

func (m *MemStore) AckAlert(_ context.Context, org, id, by string, at time.Time) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	for i := range m.alerts[org] {
		if m.alerts[org][i].ID == id {
			if m.alerts[org][i].AckAt == nil {
				t := at
				m.alerts[org][i].AckAt, m.alerts[org][i].AckBy = &t, by
			}
			return nil
		}
	}
	return fmt.Errorf("%w: alert", domain.ErrNotFound)
}
