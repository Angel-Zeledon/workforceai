package directory

import (
	"context"
	"sort"
	"sync"
)

// MemStore is the in-memory Store (tests and the demo).
type MemStore struct {
	mu       sync.Mutex
	settings map[string]Settings
	maps     map[[2]string]Mapping
	people   map[[2]string]Person
}

// NewMemStore builds an empty MemStore.
func NewMemStore() *MemStore {
	return &MemStore{settings: map[string]Settings{}, maps: map[[2]string]Mapping{}, people: map[[2]string]Person{}}
}

var _ Store = (*MemStore)(nil)

func (m *MemStore) GetSettings(_ context.Context, org string) (Settings, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	return m.settings[org], nil
}

func (m *MemStore) PutSettings(_ context.Context, org string, s Settings) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	m.settings[org] = s
	return nil
}

func (m *MemStore) ListMappings(_ context.Context, org string) ([]Mapping, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	out := []Mapping{}
	for k, v := range m.maps {
		if k[0] == org {
			out = append(out, v)
		}
	}
	sort.Slice(out, func(i, j int) bool { return out[i].Key < out[j].Key })
	return out, nil
}

func (m *MemStore) GetMapping(_ context.Context, org, key string) (Mapping, bool, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	v, ok := m.maps[[2]string{org, key}]
	return v, ok, nil
}

func (m *MemStore) PutMapping(_ context.Context, org string, v Mapping) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	m.maps[[2]string{org, v.Key}] = v
	return nil
}

func (m *MemStore) DeleteMapping(_ context.Context, org, key string) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	delete(m.maps, [2]string{org, key})
	return nil
}

func (m *MemStore) GetPerson(_ context.Context, org, user string) (Person, bool, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	v, ok := m.people[[2]string{org, user}]
	return v, ok, nil
}

func (m *MemStore) PutPerson(_ context.Context, org string, p Person) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	m.people[[2]string{org, p.UserID}] = p
	return nil
}

func (m *MemStore) DeletePerson(_ context.Context, org, user string) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	delete(m.people, [2]string{org, user})
	return nil
}

func (m *MemStore) ListPeople(_ context.Context, org string) ([]Person, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	out := []Person{}
	for k, v := range m.people {
		if k[0] == org {
			out = append(out, v)
		}
	}
	sort.Slice(out, func(i, j int) bool { return out[i].UserID < out[j].UserID })
	return out, nil
}

func (m *MemStore) Waiting(ctx context.Context, org string) ([]Person, error) {
	all, _ := m.ListPeople(ctx, org)
	out := []Person{}
	for _, p := range all {
		if p.ManagerRef != "" && p.ManagerUserID == "" {
			out = append(out, p)
		}
	}
	return out, nil
}
