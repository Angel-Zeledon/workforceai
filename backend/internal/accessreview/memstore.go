package accessreview

import (
	"context"
	"sort"
	"sync"
)

// MemStore is the in-memory Store (tests and the demo).
type MemStore struct {
	mu    sync.Mutex
	camps map[[2]string]Campaign
	items map[[2]string]Item
	order []([2]string)
}

// NewMemStore builds an empty MemStore.
func NewMemStore() *MemStore {
	return &MemStore{camps: map[[2]string]Campaign{}, items: map[[2]string]Item{}}
}

var _ Store = (*MemStore)(nil)

func (m *MemStore) PutCampaign(_ context.Context, org string, c Campaign) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	m.camps[[2]string{org, c.ID}] = c
	return nil
}

func (m *MemStore) GetCampaign(_ context.Context, org, id string) (Campaign, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	c, ok := m.camps[[2]string{org, id}]
	if !ok {
		return Campaign{}, ErrNotFound
	}
	return c, nil
}

func (m *MemStore) ListCampaigns(_ context.Context, org string) ([]Campaign, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	out := []Campaign{}
	for k, c := range m.camps {
		if k[0] == org {
			out = append(out, c)
		}
	}
	sort.Slice(out, func(i, j int) bool { return out[i].CreatedAt.After(out[j].CreatedAt) })
	return out, nil
}

func (m *MemStore) PutItems(_ context.Context, org string, items []Item) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	for _, it := range items {
		k := [2]string{org, it.ID}
		if _, ok := m.items[k]; !ok {
			m.order = append(m.order, k)
		}
		m.items[k] = it
	}
	return nil
}

func (m *MemStore) GetItem(_ context.Context, org, id string) (Item, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	it, ok := m.items[[2]string{org, id}]
	if !ok {
		return Item{}, ErrNotFound
	}
	return it, nil
}

func (m *MemStore) ListItems(_ context.Context, org, campaign string) ([]Item, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	out := []Item{}
	for _, k := range m.order {
		if it := m.items[k]; k[0] == org && it.CampaignID == campaign {
			out = append(out, it)
		}
	}
	return out, nil
}

func (m *MemStore) DecideItem(_ context.Context, org string, it Item) (bool, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	k := [2]string{org, it.ID}
	cur, ok := m.items[k]
	if !ok {
		return false, ErrNotFound
	}
	if cur.Status != StatusPending {
		return false, nil
	}
	m.items[k] = it
	return true, nil
}

func (m *MemStore) ReviewerItems(_ context.Context, org, reviewer string) ([]Item, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	out := []Item{}
	for _, k := range m.order {
		if it := m.items[k]; k[0] == org && it.ReviewerID == reviewer {
			out = append(out, it)
		}
	}
	return out, nil
}
