package desk

import (
	"context"
	"slices"
	"sort"
	"sync"
	"time"
)

// MemStore is the Store in memory (the demo and the tests).
type MemStore struct {
	mu   sync.Mutex
	sets map[string]map[string]Settings
	qs   map[string][]Question
}

var _ Store = (*MemStore)(nil)

func NewMemStore() *MemStore {
	return &MemStore{sets: map[string]map[string]Settings{}, qs: map[string][]Question{}}
}

func (m *MemStore) GetSettings(_ context.Context, org, office string) (Settings, bool, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	s, ok := m.sets[org][office]
	s.Paths = slices.Clone(s.Paths)
	return s, ok, nil
}

func (m *MemStore) PutSettings(_ context.Context, org string, s Settings) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	if m.sets[org] == nil {
		m.sets[org] = map[string]Settings{}
	}
	s.Paths = slices.Clone(s.Paths)
	m.sets[org][s.OfficeID] = s
	return nil
}

func (m *MemStore) ListEnabled(_ context.Context, org string) ([]Settings, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	var out []Settings
	for _, s := range m.sets[org] {
		if s.Enabled {
			out = append(out, s)
		}
	}
	sort.Slice(out, func(i, j int) bool { return out[i].OfficeID < out[j].OfficeID })
	return out, nil
}

func (m *MemStore) AddQuestion(_ context.Context, org string, q Question) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	m.qs[org] = append(m.qs[org], cloneQ(q))
	return nil
}

func (m *MemStore) GetQuestion(_ context.Context, org, id string) (Question, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	for _, q := range m.qs[org] {
		if q.ID == id {
			return cloneQ(q), nil
		}
	}
	return Question{}, ErrNotFound
}

func (m *MemStore) UpdateQuestion(_ context.Context, org string, q Question) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	for i := range m.qs[org] {
		if m.qs[org][i].ID == q.ID {
			m.qs[org][i] = cloneQ(q)
			return nil
		}
	}
	return ErrNotFound
}

func (m *MemStore) filter(org string, keep func(Question) bool, newestFirst bool, limit int) []Question {
	m.mu.Lock()
	defer m.mu.Unlock()
	var out []Question
	for _, q := range m.qs[org] {
		if keep(q) {
			out = append(out, cloneQ(q))
		}
	}
	sort.SliceStable(out, func(i, j int) bool {
		if newestFirst {
			return out[i].CreatedAt.After(out[j].CreatedAt)
		}
		return out[i].CreatedAt.Before(out[j].CreatedAt)
	})
	if limit > 0 && len(out) > limit {
		out = out[:limit]
	}
	return out
}

func (m *MemStore) ByOffice(_ context.Context, org, office, status string, limit int) ([]Question, error) {
	return m.filter(org, func(q Question) bool { return q.OfficeID == office && (status == "" || q.Status == status) }, true, limit), nil
}

func (m *MemStore) ByAsker(_ context.Context, org, asker string, limit int) ([]Question, error) {
	return m.filter(org, func(q Question) bool { return q.AskerID == asker }, true, limit), nil
}

func (m *MemStore) Escalated(_ context.Context, org string) ([]Question, error) {
	return m.filter(org, func(q Question) bool { return q.Status == StatusEscalated }, false, 0), nil
}

func (m *MemStore) CountSince(_ context.Context, org, asker string, since time.Time) (int, error) {
	return len(m.filter(org, func(q Question) bool { return q.AskerID == asker && !q.CreatedAt.Before(since) }, true, 0)), nil
}

func cloneQ(q Question) Question {
	q.Cites = slices.Clone(q.Cites)
	if q.Cites == nil {
		q.Cites = []string{}
	}
	return q
}
