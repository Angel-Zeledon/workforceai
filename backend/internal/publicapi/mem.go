package publicapi

import (
	"context"
	"sync"
	"time"
)

// MemStore is the in-memory Store (tests and a deployment without a database).
type MemStore struct {
	mu     sync.Mutex
	apps   map[string]App // id
	hashes map[string]string
	codes  map[string]Code
	tokens map[string]Token
	usage  map[string]*UsageDay
}

func NewMemStore() *MemStore {
	return &MemStore{apps: map[string]App{}, hashes: map[string]string{}, codes: map[string]Code{}, tokens: map[string]Token{}, usage: map[string]*UsageDay{}}
}

func (m *MemStore) Insert(_ context.Context, a App, keyHash string) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	m.apps[a.ID] = a
	m.hashes[keyHash] = a.ID
	return nil
}

func (m *MemStore) List(_ context.Context, org string) ([]App, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	out := []App{}
	for _, a := range m.apps {
		if a.OrgID == org {
			out = append(out, a)
		}
	}
	return out, nil
}

func (m *MemStore) Get(_ context.Context, org, id string) (App, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	a, ok := m.apps[id]
	if !ok || a.OrgID != org {
		return App{}, ErrNotFound
	}
	return a, nil
}

func (m *MemStore) Revoke(_ context.Context, org, id string, at time.Time) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	a, ok := m.apps[id]
	if !ok || a.OrgID != org {
		return ErrNotFound
	}
	if a.RevokedAt == nil {
		a.RevokedAt = &at
		m.apps[id] = a
	}
	return nil
}

func (m *MemStore) Lookup(_ context.Context, keyHash string) (App, string, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	id, ok := m.hashes[keyHash]
	if !ok {
		return App{}, "", ErrNotFound
	}
	return m.apps[id], keyHash, nil
}

func (m *MemStore) Touch(_ context.Context, org, id string, at time.Time) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	if a, ok := m.apps[id]; ok && a.OrgID == org {
		a.LastUsedAt = &at
		m.apps[id] = a
	}
	return nil
}

func (m *MemStore) Count(_ context.Context, org, appID string, day time.Time, failed bool) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	d := day.UTC().Truncate(24 * time.Hour)
	k := org + "|" + appID + "|" + d.Format("2006-01-02")
	u := m.usage[k]
	if u == nil {
		u = &UsageDay{AppID: appID, Day: d}
		m.usage[k] = u
	}
	u.Calls++
	if failed {
		u.Errors++
	}
	return nil
}

func (m *MemStore) Usage(_ context.Context, org string, since time.Time) ([]UsageDay, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	out := []UsageDay{}
	for k, u := range m.usage {
		if len(k) > len(org) && k[:len(org)+1] == org+"|" && !u.Day.Before(since) {
			out = append(out, *u)
		}
	}
	return out, nil
}

func (m *MemStore) PutCode(_ context.Context, hash string, c Code) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	m.codes[hash] = c
	return nil
}

func (m *MemStore) TakeCode(_ context.Context, _ string, hash string) (Code, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	c, ok := m.codes[hash]
	if !ok {
		return Code{}, ErrNotFound
	}
	delete(m.codes, hash)
	return c, nil
}

func (m *MemStore) PutToken(_ context.Context, hash string, t Token) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	m.tokens[hash] = t
	return nil
}

func (m *MemStore) LookupToken(_ context.Context, hash string) (Token, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	t, ok := m.tokens[hash]
	if !ok {
		return Token{}, ErrNotFound
	}
	return t, nil
}

func (m *MemStore) MarkUsed(_ context.Context, _ string, hash string) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	if t, ok := m.tokens[hash]; ok {
		t.Used = true
		m.tokens[hash] = t
	}
	return nil
}

func (m *MemStore) RevokeFamily(_ context.Context, org, family string) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	for h, t := range m.tokens {
		if t.OrgID == org && t.Family == family {
			t.Revoked = true
			m.tokens[h] = t
		}
	}
	return nil
}

func (m *MemStore) RevokeAppTokens(_ context.Context, org, appID string) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	for h, t := range m.tokens {
		if t.OrgID == org && t.AppID == appID {
			t.Revoked = true
			m.tokens[h] = t
		}
	}
	return nil
}
