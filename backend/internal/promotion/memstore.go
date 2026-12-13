package promotion

import (
	"context"
	"fmt"
	"sort"
	"sync"

	"aiworkforce/backend/internal/domain"
)

// MemStore is the in-memory Store (tests, and installations without Postgres).
type MemStore struct {
	mu       sync.Mutex
	pointers map[string]Pointer // org|agent|env
	promos   map[string]Promotion
	order    []string // org|id in insertion order
	reqs     map[string]Requirement
	binds    map[string]Binding // org|agent|env|connector
}

// NewMemStore builds an empty store.
func NewMemStore() *MemStore {
	return &MemStore{pointers: map[string]Pointer{}, promos: map[string]Promotion{}, reqs: map[string]Requirement{}, binds: map[string]Binding{}}
}

var _ Store = (*MemStore)(nil)

func (m *MemStore) Pointers(_ context.Context, org, agentID string) ([]Pointer, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	out := []Pointer{}
	for _, env := range []string{EnvTest, EnvProduction} {
		if p, ok := m.pointers[org+"|"+agentID+"|"+env]; ok {
			out = append(out, p)
		}
	}
	return out, nil
}

func (m *MemStore) PutPointer(_ context.Context, org string, p Pointer) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	m.pointers[org+"|"+p.AgentID+"|"+p.Env] = p
	return nil
}

func (m *MemStore) AddPromotion(_ context.Context, org string, p Promotion) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	k := org + "|" + p.ID
	if _, ok := m.promos[k]; ok {
		return fmt.Errorf("%w: promotion exists", domain.ErrConflict)
	}
	m.promos[k] = p
	m.order = append(m.order, k)
	return nil
}

func (m *MemStore) GetPromotion(_ context.Context, org, id string) (Promotion, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	if p, ok := m.promos[org+"|"+id]; ok {
		return p, nil
	}
	return Promotion{}, fmt.Errorf("%w: promotion", domain.ErrNotFound)
}

func (m *MemStore) UpdatePromotion(_ context.Context, org string, p Promotion, from string) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	cur, ok := m.promos[org+"|"+p.ID]
	if !ok {
		return fmt.Errorf("%w: promotion", domain.ErrNotFound)
	}
	if cur.Status != from {
		return fmt.Errorf("%w: the request was already decided", domain.ErrConflict)
	}
	m.promos[org+"|"+p.ID] = p
	return nil
}

func (m *MemStore) ListPromotions(_ context.Context, org, agentID, status string, limit int) ([]Promotion, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	out := []Promotion{}
	for i := len(m.order) - 1; i >= 0; i-- { // newest first
		p := m.promos[m.order[i]]
		if m.order[i][:len(org)+1] != org+"|" {
			continue
		}
		if (agentID == "" || p.AgentID == agentID) && (status == "" || p.Status == status) {
			out = append(out, p)
		}
	}
	if limit > 0 && len(out) > limit {
		out = out[:limit]
	}
	return out, nil
}

func (m *MemStore) ListRequirements(_ context.Context, org string) ([]Requirement, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	out := []Requirement{}
	for k, r := range m.reqs {
		if k[:len(org)+1] == org+"|" {
			out = append(out, r)
		}
	}
	sort.Slice(out, func(i, j int) bool {
		return out[i].CreatedAt.Before(out[j].CreatedAt) || out[i].CreatedAt.Equal(out[j].CreatedAt) && out[i].ID < out[j].ID
	})
	return out, nil
}

func (m *MemStore) GetRequirement(_ context.Context, org, id string) (Requirement, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	if r, ok := m.reqs[org+"|"+id]; ok {
		return r, nil
	}
	return Requirement{}, fmt.Errorf("%w: requirement", domain.ErrNotFound)
}

func (m *MemStore) PutRequirement(_ context.Context, org string, r Requirement) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	for k, x := range m.reqs {
		if k[:len(org)+1] == org+"|" && x.OfficeID == r.OfficeID && x.SetID == r.SetID && x.ID != r.ID {
			return fmt.Errorf("%w: that department already requires this set", domain.ErrConflict)
		}
	}
	m.reqs[org+"|"+r.ID] = r
	return nil
}

func (m *MemStore) DeleteRequirement(_ context.Context, org, id string) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	if _, ok := m.reqs[org+"|"+id]; !ok {
		return fmt.Errorf("%w: requirement", domain.ErrNotFound)
	}
	delete(m.reqs, org+"|"+id)
	return nil
}

func (m *MemStore) Bindings(_ context.Context, org, agentID string) ([]Binding, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	out := []Binding{}
	for k, b := range m.binds {
		if k[:len(org)+1] == org+"|" && b.AgentID == agentID {
			out = append(out, b)
		}
	}
	sort.Slice(out, func(i, j int) bool {
		if out[i].Env != out[j].Env {
			return out[i].Env < out[j].Env
		}
		return out[i].Connector < out[j].Connector
	})
	return out, nil
}

func (m *MemStore) PutBinding(_ context.Context, org string, b Binding) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	m.binds[org+"|"+b.AgentID+"|"+b.Env+"|"+b.Connector] = b
	return nil
}

func (m *MemStore) DeleteBinding(_ context.Context, org, agentID, env, connector string) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	k := org + "|" + agentID + "|" + env + "|" + connector
	if _, ok := m.binds[k]; !ok {
		return fmt.Errorf("%w: binding", domain.ErrNotFound)
	}
	delete(m.binds, k)
	return nil
}
