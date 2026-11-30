package employeetest

import (
	"context"
	"sort"
	"strings"
	"sync"

	"aiworkforce/backend/internal/domain"
)

// MemStore is the in-memory Store (tests, and installations without Postgres).
type MemStore struct {
	mu    sync.Mutex
	cases map[string]Case // org/id
	runs  map[string][]Run
}

// NewMemStore builds an empty store.
func NewMemStore() *MemStore { return &MemStore{cases: map[string]Case{}, runs: map[string][]Run{}} }

var _ Store = (*MemStore)(nil)

func (m *MemStore) ListCases(_ context.Context, org, agentID string) ([]Case, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	out := []Case{}
	for k, c := range m.cases {
		if strings.HasPrefix(k, org+"/") && c.AgentID == agentID {
			out = append(out, c)
		}
	}
	sort.Slice(out, func(i, j int) bool {
		if !out[i].CreatedAt.Equal(out[j].CreatedAt) {
			return out[i].CreatedAt.Before(out[j].CreatedAt)
		}
		return out[i].ID < out[j].ID
	})
	return out, nil
}

func (m *MemStore) GetCase(_ context.Context, org, agentID, id string) (Case, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	c, ok := m.cases[org+"/"+id]
	if !ok || c.AgentID != agentID {
		return Case{}, domain.ErrNotFound
	}
	return c, nil
}

func (m *MemStore) PutCase(_ context.Context, org string, c Case) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	m.cases[org+"/"+c.ID] = c
	return nil
}

func (m *MemStore) DeleteCase(_ context.Context, org, agentID, id string) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	c, ok := m.cases[org+"/"+id]
	if !ok || c.AgentID != agentID {
		return domain.ErrNotFound
	}
	delete(m.cases, org+"/"+id)
	return nil
}

func (m *MemStore) AddRun(_ context.Context, org string, r Run) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	k := org + "/" + r.AgentID
	m.runs[k] = append([]Run{r}, m.runs[k]...)
	return nil
}

func (m *MemStore) ListRuns(_ context.Context, org, agentID string, limit int) ([]Run, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	l := m.runs[org+"/"+agentID]
	if limit > 0 && len(l) > limit {
		l = l[:limit]
	}
	return append([]Run{}, l...), nil
}
