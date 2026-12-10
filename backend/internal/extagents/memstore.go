package extagents

import (
	"context"
	"slices"
	"sort"
	"sync"
	"time"
)

// MemStore keeps everything in memory (tests and the demo without Postgres).
type MemStore struct {
	mu     sync.Mutex
	agents map[string]Agent
	calls  map[string]Call
	net    map[string]NetPolicy
}

// NewMemStore builds an empty MemStore.
func NewMemStore() *MemStore {
	return &MemStore{agents: map[string]Agent{}, calls: map[string]Call{}, net: map[string]NetPolicy{}}
}

var _ Store = (*MemStore)(nil)

func cloneAgent(a Agent) Agent {
	a.Data, a.Actions = slices.Clone(a.Data), slices.Clone(a.Actions)
	a.Secret = slices.Clone(a.Secret)
	a.Skills = slices.Clone(a.Skills)
	return a
}

func (m *MemStore) GetAgent(_ context.Context, org, id string) (Agent, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	a, ok := m.agents[org+"/"+id]
	if !ok {
		return Agent{}, ErrNotFound
	}
	return cloneAgent(a), nil
}

func (m *MemStore) ListAgents(_ context.Context, org string) ([]Agent, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	out := []Agent{}
	for k, a := range m.agents {
		if len(k) > len(org) && k[:len(org)+1] == org+"/" {
			out = append(out, cloneAgent(a))
		}
	}
	sort.Slice(out, func(i, j int) bool { return out[i].ID < out[j].ID })
	return out, nil
}

func (m *MemStore) PutAgent(_ context.Context, org string, a Agent) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	m.agents[org+"/"+a.ID] = cloneAgent(a)
	return nil
}

func (m *MemStore) GetCall(_ context.Context, org, id string) (Call, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	c, ok := m.calls[org+"/"+id]
	if !ok {
		return Call{}, ErrNotFound
	}
	return c, nil
}

func (m *MemStore) PutCall(_ context.Context, org string, c Call) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	m.calls[org+"/"+c.ID] = c
	return nil
}

func (m *MemStore) inOrg(org string, f func(Call) bool) []Call {
	out := []Call{}
	for k, c := range m.calls {
		if len(k) > len(org) && k[:len(org)+1] == org+"/" && f(c) {
			out = append(out, c)
		}
	}
	sort.Slice(out, func(i, j int) bool {
		if !out[i].CreatedAt.Equal(out[j].CreatedAt) {
			return out[i].CreatedAt.After(out[j].CreatedAt)
		}
		return out[i].ID > out[j].ID
	})
	return out
}

func (m *MemStore) ListCalls(_ context.Context, org, extID string, limit int) ([]Call, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	out := m.inOrg(org, func(c Call) bool { return extID == "" || c.ExtID == extID })
	if limit > 0 && len(out) > limit {
		out = out[:limit]
	}
	return out, nil
}

func (m *MemStore) ListPending(_ context.Context, org string) ([]Call, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	return m.inOrg(org, func(c Call) bool { return c.Status == CallPending }), nil
}

var _ NetPolicyStore = (*MemStore)(nil)

func (m *MemStore) GetNetPolicy(_ context.Context, org string) (NetPolicy, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	p := m.net[org]
	p.Allow, p.Ports = slices.Clone(p.Allow), slices.Clone(p.Ports)
	return p, nil
}

func (m *MemStore) PutNetPolicy(_ context.Context, org string, p NetPolicy) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	p.Allow, p.Ports = slices.Clone(p.Allow), slices.Clone(p.Ports)
	m.net[org] = p
	return nil
}

func (m *MemStore) Spend(_ context.Context, org, extID, officeID string, since time.Time) (float64, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	var s float64
	for _, c := range m.inOrg(org, func(c Call) bool {
		return c.Status == CallOK && !c.CreatedAt.Before(since) && (extID == "" || c.ExtID == extID) && (officeID == "" || c.OfficeID == officeID)
	}) {
		s += c.CostUSD
	}
	return s, nil
}
