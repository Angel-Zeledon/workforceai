package agentchange

import (
	"context"
	"sync"
)

// MemStore is the in-memory Store (tests and the demo).
type MemStore struct {
	mu   sync.Mutex
	reqs map[string][]Request
}

func NewMemStore() *MemStore { return &MemStore{reqs: map[string][]Request{}} }

func (m *MemStore) Create(_ context.Context, org string, r Request) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	m.reqs[org] = append(m.reqs[org], r)
	return nil
}

func (m *MemStore) Get(_ context.Context, org, id string) (Request, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	for _, r := range m.reqs[org] {
		if r.ID == id {
			return r, nil
		}
	}
	return Request{}, ErrNotFound
}

func (m *MemStore) List(_ context.Context, org, status, person string) ([]Request, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	var out []Request
	for _, r := range m.reqs[org] {
		if (status == "" || r.Status == status) && (person == "" || r.Person == person) {
			out = append(out, r)
		}
	}
	return out, nil
}

func (m *MemStore) Update(_ context.Context, org string, r Request) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	for i := range m.reqs[org] {
		if m.reqs[org][i].ID == r.ID {
			m.reqs[org][i] = r
			return nil
		}
	}
	return ErrNotFound
}

func (m *MemStore) MarkSeen(_ context.Context, org, person string) (int, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	n := 0
	for i := range m.reqs[org] {
		if r := &m.reqs[org][i]; r.Person == person && r.Status != Pending && !r.Seen {
			r.Seen = true
			n++
		}
	}
	return n, nil
}
