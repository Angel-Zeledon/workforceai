package membership

import (
	"context"
	"sort"
	"sync"
	"time"
)

// MemStore is the Store in memory (tests and the demo).
type MemStore struct {
	mu   sync.Mutex
	prof map[string]Profile     // org\x00user
	aff  map[string]Affiliation // org\x00user\x00office
}

var _ Store = (*MemStore)(nil)

// NewMemStore builds an empty store.
func NewMemStore() *MemStore {
	return &MemStore{prof: map[string]Profile{}, aff: map[string]Affiliation{}}
}

func pk(org, user string) string { return org + "\x00" + user }

func (m *MemStore) PutProfile(_ context.Context, org string, p Profile) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	p.NoticeAt, p.CleanedAt = nil, nil // a new term starts clean
	m.prof[pk(org, p.UserID)] = p
	return nil
}

func (m *MemStore) GetProfile(_ context.Context, org, user string) (Profile, bool, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	p, ok := m.prof[pk(org, user)]
	return p, ok, nil
}

func (m *MemStore) ListProfiles(_ context.Context, org string) ([]Profile, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	var out []Profile
	for k, p := range m.prof {
		if len(k) > len(org) && k[:len(org)+1] == org+"\x00" {
			out = append(out, p)
		}
	}
	sort.Slice(out, func(i, j int) bool { return out[i].UserID < out[j].UserID })
	return out, nil
}

func (m *MemStore) DeleteProfile(_ context.Context, org, user string) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	delete(m.prof, pk(org, user))
	return nil
}

func (m *MemStore) MarkNotice(_ context.Context, org, user string, at time.Time) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	if p, ok := m.prof[pk(org, user)]; ok {
		p.NoticeAt = &at
		m.prof[pk(org, user)] = p
	}
	return nil
}

func (m *MemStore) MarkCleaned(_ context.Context, org, user string, at time.Time) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	if p, ok := m.prof[pk(org, user)]; ok {
		p.CleanedAt = &at
		m.prof[pk(org, user)] = p
	}
	return nil
}

func (m *MemStore) PutAffiliation(_ context.Context, org string, a Affiliation) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	m.aff[org+"\x00"+a.UserID+"\x00"+a.OfficeID] = a
	return nil
}

func (m *MemStore) DeleteAffiliation(_ context.Context, org, user, office string) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	delete(m.aff, org+"\x00"+user+"\x00"+office)
	return nil
}

func (m *MemStore) ListAffiliations(_ context.Context, org string) ([]Affiliation, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	var out []Affiliation
	for k, a := range m.aff {
		if len(k) > len(org) && k[:len(org)+1] == org+"\x00" {
			out = append(out, a)
		}
	}
	sort.Slice(out, func(i, j int) bool {
		if out[i].UserID != out[j].UserID {
			return out[i].UserID < out[j].UserID
		}
		return out[i].OfficeID < out[j].OfficeID
	})
	return out, nil
}
