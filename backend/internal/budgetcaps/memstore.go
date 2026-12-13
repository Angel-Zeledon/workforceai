package budgetcaps

import (
	"context"
	"sort"
	"sync"

	"aiworkforce/backend/internal/domain"
)

// MemStore is the in-memory Store (tests and the demo).
type MemStore struct {
	mu      sync.Mutex
	modes   map[string]map[string]domain.CapMode
	periods map[string]domain.BudgetPeriod
	reqs    map[string][]Overage
	alerts  map[string]map[string][]int
	sent    map[string]bool
}

func NewMemStore() *MemStore {
	return &MemStore{modes: map[string]map[string]domain.CapMode{}, periods: map[string]domain.BudgetPeriod{}, reqs: map[string][]Overage{},
		alerts: map[string]map[string][]int{}, sent: map[string]bool{}}
}

var _ Store = (*MemStore)(nil)

func (m *MemStore) Load(_ context.Context, org string) (Snapshot, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	sn := Snapshot{Modes: map[string]domain.CapMode{}, Extras: map[string]float64{}, Alerts: map[string][]int{}, Period: m.periods[org].Normal()}
	for k, v := range m.alerts[org] {
		sn.Alerts[k] = append([]int(nil), v...)
	}
	for k, v := range m.modes[org] {
		sn.Modes[k] = v
	}
	for _, o := range m.reqs[org] {
		if o.Status == Approved {
			sn.Extras[extraKey(o.Scope, o.ScopeID, o.PeriodStart)] += o.ExtraUSD
		}
	}
	return sn, nil
}

func (m *MemStore) SetMode(_ context.Context, org string, scope domain.BudgetScope, id string, mode domain.CapMode, _ string) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	if m.modes[org] == nil {
		m.modes[org] = map[string]domain.CapMode{}
	}
	m.modes[org][modeKey(scope, id)] = mode
	return nil
}

func (m *MemStore) SetAlerts(_ context.Context, org string, scope domain.BudgetScope, id string, pcts []int, _ string) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	if m.alerts[org] == nil {
		m.alerts[org] = map[string][]int{}
	}
	if len(pcts) == 0 {
		delete(m.alerts[org], modeKey(scope, id))
		return nil
	}
	m.alerts[org][modeKey(scope, id)] = append([]int(nil), pcts...)
	return nil
}

// ClaimAlert is first-come first-served, like the unique key of the Postgres ledger.
func (m *MemStore) ClaimAlert(_ context.Context, org, key string) (bool, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	k := org + "|" + key
	if m.sent[k] {
		return false, nil
	}
	m.sent[k] = true
	return true, nil
}

func (m *MemStore) SetPeriod(_ context.Context, org string, p domain.BudgetPeriod, _ string) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	m.periods[org] = p
	return nil
}

func (m *MemStore) CreateOverage(_ context.Context, org string, o Overage) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	m.reqs[org] = append(m.reqs[org], o)
	return nil
}

func (m *MemStore) GetOverage(_ context.Context, org, id string) (Overage, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	for _, o := range m.reqs[org] {
		if o.ID == id {
			return o, nil
		}
	}
	return Overage{}, ErrNotFound
}

func (m *MemStore) ListOverages(_ context.Context, org, status string) ([]Overage, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	var out []Overage
	for _, o := range m.reqs[org] {
		if status == "" || o.Status == status {
			out = append(out, o)
		}
	}
	sort.SliceStable(out, func(i, j int) bool { return out[i].CreatedAt.Before(out[j].CreatedAt) })
	return out, nil
}

func (m *MemStore) UpdateOverage(_ context.Context, org string, o Overage) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	for i := range m.reqs[org] {
		if m.reqs[org][i].ID == o.ID {
			m.reqs[org][i] = o
			return nil
		}
	}
	return ErrNotFound
}
