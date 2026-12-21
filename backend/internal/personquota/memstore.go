package personquota

import (
	"context"
	"slices"
	"sync"
)

// MemStore is the in-memory Store (tests and the demo).
type MemStore struct {
	mu   sync.Mutex
	cfg  map[string]Config
	ov   map[string]map[string]float64 // org -> person -> usd
	ex   map[string]map[string]float64 // org|month -> person -> usd
	reqs map[string][]Request
	dept map[string]map[string]float64 // org -> office -> usd
}

func NewMemStore() *MemStore {
	return &MemStore{cfg: map[string]Config{}, ov: map[string]map[string]float64{}, ex: map[string]map[string]float64{}, reqs: map[string][]Request{}, dept: map[string]map[string]float64{}}
}

func (m *MemStore) Config(_ context.Context, org string) (Config, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	return m.cfg[org], nil
}

func (m *MemStore) SetConfig(_ context.Context, org string, c Config) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	m.cfg[org] = c
	return nil
}

func (m *MemStore) Overrides(_ context.Context, org string) (map[string]float64, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	out := map[string]float64{}
	for k, v := range m.ov[org] {
		out[k] = v
	}
	return out, nil
}

func (m *MemStore) SetOverride(_ context.Context, org, person string, usd float64, _ string) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	if m.ov[org] == nil {
		m.ov[org] = map[string]float64{}
	}
	m.ov[org][person] = usd
	return nil
}

func (m *MemStore) DeleteOverride(_ context.Context, org, person string) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	delete(m.ov[org], person)
	return nil
}

func (m *MemStore) DeptQuotas(_ context.Context, org string) (map[string]float64, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	out := map[string]float64{}
	for k, v := range m.dept[org] {
		out[k] = v
	}
	return out, nil
}

func (m *MemStore) SetDeptQuota(_ context.Context, org, office string, usd *float64, _ string) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	if usd == nil {
		delete(m.dept[org], office)
		return nil
	}
	if m.dept[org] == nil {
		m.dept[org] = map[string]float64{}
	}
	m.dept[org][office] = *usd
	return nil
}

func (m *MemStore) Extras(_ context.Context, org, month string) (map[string]float64, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	out := map[string]float64{}
	for k, v := range m.ex[org+"|"+month] {
		out[k] = v
	}
	return out, nil
}

func (m *MemStore) AddExtra(_ context.Context, org, person, month string, usd float64) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	k := org + "|" + month
	if m.ex[k] == nil {
		m.ex[k] = map[string]float64{}
	}
	m.ex[k][person] += usd
	return nil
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
	for _, r := range m.reqs[org] {
		if r.ID == id {
			return r, nil
		}
	}
	return Request{}, ErrNotFound
}

func (m *MemStore) ListRequests(_ context.Context, org, status string) ([]Request, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	var out []Request
	for _, r := range m.reqs[org] {
		if status == "" || r.Status == status {
			out = append(out, r)
		}
	}
	return slices.Clone(out), nil
}

func (m *MemStore) UpdateRequest(_ context.Context, org string, r Request) error {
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
