package evalcenter

import (
	"context"
	"fmt"
	"sort"
	"sync"

	"aiworkforce/backend/internal/domain"
)

// MemStore is the in-memory Store (tests, and installations without Postgres).
type MemStore struct {
	mu   sync.Mutex
	sets map[string]Set // org/id
	runs map[string][]Run
}

// NewMemStore builds an empty store.
func NewMemStore() *MemStore { return &MemStore{sets: map[string]Set{}, runs: map[string][]Run{}} }

var _ Store = (*MemStore)(nil)

func (m *MemStore) ListSets(_ context.Context, org string) ([]Set, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	out := []Set{}
	for k, s := range m.sets {
		if len(k) > len(org) && k[:len(org)+1] == org+"/" {
			out = append(out, s)
		}
	}
	sort.Slice(out, func(i, j int) bool {
		return out[i].CreatedAt.Before(out[j].CreatedAt) || out[i].CreatedAt.Equal(out[j].CreatedAt) && out[i].ID < out[j].ID
	})
	return out, nil
}

func (m *MemStore) GetSet(_ context.Context, org, id string) (Set, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	if s, ok := m.sets[org+"/"+id]; ok {
		return s, nil
	}
	return Set{}, fmt.Errorf("%w: evaluation set", domain.ErrNotFound)
}

func (m *MemStore) PutSet(_ context.Context, org string, s Set, rev int) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	cur, ok := m.sets[org+"/"+s.ID]
	switch {
	case rev == 0 && ok:
		return fmt.Errorf("%w: the set already exists", domain.ErrConflict)
	case rev > 0 && (!ok || cur.Revision != rev):
		return fmt.Errorf("%w: the set was edited by someone else: reload it", domain.ErrConflict)
	}
	m.sets[org+"/"+s.ID] = s
	return nil
}

func (m *MemStore) DeleteSet(_ context.Context, org, id string) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	if _, ok := m.sets[org+"/"+id]; !ok {
		return fmt.Errorf("%w: evaluation set", domain.ErrNotFound)
	}
	delete(m.sets, org+"/"+id)
	return nil
}

func (m *MemStore) AddRun(_ context.Context, org string, r Run) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	m.runs[org] = append(m.runs[org], r)
	return nil
}

func (m *MemStore) GetRun(_ context.Context, org, id string) (Run, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	for _, r := range m.runs[org] {
		if r.ID == id {
			return r, nil
		}
	}
	return Run{}, fmt.Errorf("%w: evaluation run", domain.ErrNotFound)
}

func (m *MemStore) ListRuns(_ context.Context, org, agentID, setID string, limit int) ([]Run, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	out := []Run{}
	for _, r := range m.runs[org] {
		if (agentID == "" || r.AgentID == agentID) && (setID == "" || r.SetID == setID) {
			out = append(out, r)
		}
	}
	sort.SliceStable(out, func(i, j int) bool {
		if !out[i].FinishedAt.Equal(out[j].FinishedAt) {
			return out[i].FinishedAt.After(out[j].FinishedAt)
		}
		return out[i].ID > out[j].ID
	})
	if limit > 0 && len(out) > limit {
		out = out[:limit]
	}
	return out, nil
}
