package xreq

import (
	"context"
	"sort"
	"sync"

	"aiworkforce/backend/internal/domain"
)

// MemStore is the in-memory Store (tests and the demo).
type MemStore struct {
	mu    sync.Mutex
	types map[string][]Type
	reqs  map[string][]Request
}

func NewMemStore() *MemStore {
	return &MemStore{types: map[string][]Type{}, reqs: map[string][]Request{}}
}

var _ Store = (*MemStore)(nil)

func (m *MemStore) CreateType(_ context.Context, org string, t Type) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	m.types[org] = append(m.types[org], t)
	return nil
}

func (m *MemStore) UpdateType(_ context.Context, org string, t Type) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	for i, x := range m.types[org] {
		if x.ID == t.ID {
			m.types[org][i] = t
			return nil
		}
	}
	return domain.ErrNotFound
}

func (m *MemStore) GetType(_ context.Context, org, id string) (Type, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	for _, x := range m.types[org] {
		if x.ID == id {
			return x, nil
		}
	}
	return Type{}, notFound("Ese tipo de pedido")
}

func (m *MemStore) ListTypes(_ context.Context, org string) ([]Type, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	out := append([]Type(nil), m.types[org]...)
	sort.SliceStable(out, func(i, j int) bool { return out[i].CreatedAt.Before(out[j].CreatedAt) })
	return out, nil
}

func (m *MemStore) CreateRequest(_ context.Context, org string, r Request) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	m.reqs[org] = append(m.reqs[org], r)
	return nil
}

func (m *MemStore) GetRequest(_ context.Context, org, id string) (Request, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	for _, x := range m.reqs[org] {
		if x.ID == id {
			return x, nil
		}
	}
	return Request{}, notFound("Ese pedido")
}

func (m *MemStore) ListRequests(_ context.Context, org string) ([]Request, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	out := append([]Request(nil), m.reqs[org]...)
	sort.SliceStable(out, func(i, j int) bool { return out[i].CreatedAt.Before(out[j].CreatedAt) })
	return out, nil
}

func (m *MemStore) UpdateRequest(_ context.Context, org string, r Request, from string) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	for i, x := range m.reqs[org] {
		if x.ID != r.ID {
			continue
		}
		if x.Status != from {
			return conflict("xreq_changed", "Este pedido cambió mientras lo mirabas; vuelve a abrirlo.")
		}
		m.reqs[org][i] = r
		return nil
	}
	return notFound("Ese pedido")
}
