package triggers

import (
	"context"
	"fmt"
	"sort"
	"strings"
	"sync"
	"time"

	"aiworkforce/backend/internal/domain"
)

// MemStore is the in-memory Store (tests and the demo without a database).
type MemStore struct {
	mu    sync.Mutex
	trigs map[string]map[string]Trigger // org -> id
	seen  map[string]time.Time          // org|trigger|key
	runs  map[string][]Run              // org
	lease map[string]memLease
}

type memLease struct {
	holder string
	until  time.Time
}

func (m *MemStore) TryLease(_ context.Context, name, holder string, ttl time.Duration, now time.Time) (bool, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	if l, ok := m.lease[name]; ok && l.holder != holder && now.Before(l.until) {
		return false, nil
	}
	m.lease[name] = memLease{holder, now.Add(ttl)}
	return true, nil
}

// NewMemStore builds an empty MemStore.
func NewMemStore() *MemStore {
	return &MemStore{trigs: map[string]map[string]Trigger{}, seen: map[string]time.Time{}, runs: map[string][]Run{}, lease: map[string]memLease{}}
}

func (m *MemStore) CreateTrigger(_ context.Context, org string, t Trigger) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	if m.trigs[org] == nil {
		m.trigs[org] = map[string]Trigger{}
	}
	if _, ok := m.trigs[org][t.ID]; ok {
		return domain.ErrConflict
	}
	m.trigs[org][t.ID] = t
	return nil
}

func (m *MemStore) UpdateTrigger(_ context.Context, org string, t Trigger) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	if _, ok := m.trigs[org][t.ID]; !ok {
		return domain.ErrNotFound
	}
	m.trigs[org][t.ID] = t
	return nil
}

func (m *MemStore) TouchTrigger(_ context.Context, org, id string, at time.Time) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	t, ok := m.trigs[org][id]
	if !ok {
		return domain.ErrNotFound
	}
	t.LastFiredAt = &at
	m.trigs[org][id] = t
	return nil
}

func (m *MemStore) GetTrigger(_ context.Context, org, id string) (Trigger, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	t, ok := m.trigs[org][id]
	if !ok {
		return Trigger{}, domain.ErrNotFound
	}
	return t, nil
}

func (m *MemStore) ListTriggers(_ context.Context, org, office string) ([]Trigger, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	var out []Trigger
	for _, t := range m.trigs[org] {
		if office == "" || t.OfficeID == office {
			out = append(out, t)
		}
	}
	sort.Slice(out, func(i, j int) bool {
		return out[i].CreatedAt.Before(out[j].CreatedAt) || (out[i].CreatedAt.Equal(out[j].CreatedAt) && out[i].ID < out[j].ID)
	})
	return out, nil
}

func (m *MemStore) DeleteTrigger(_ context.Context, org, id string) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	if _, ok := m.trigs[org][id]; !ok {
		return domain.ErrNotFound
	}
	delete(m.trigs[org], id)
	var keep []Run
	for _, r := range m.runs[org] {
		if r.TriggerID != id {
			keep = append(keep, r)
		}
	}
	m.runs[org] = keep
	return nil
}

func (m *MemStore) TriggerByID(_ context.Context, id string) (string, Trigger, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	for org, ts := range m.trigs {
		if t, ok := ts[id]; ok {
			return org, t, nil
		}
	}
	return "", Trigger{}, domain.ErrNotFound
}

func (m *MemStore) ClaimKey(_ context.Context, org, triggerID, key string, at time.Time) (bool, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	k := fmt.Sprintf("%s|%s|%s", org, triggerID, key)
	if _, ok := m.seen[k]; ok {
		return false, nil
	}
	m.seen[k] = at
	return true, nil
}

func (m *MemStore) AddRun(_ context.Context, org string, r Run) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	m.runs[org] = append(m.runs[org], r)
	return nil
}

func (m *MemStore) Runs(_ context.Context, org, triggerID string, limit int) ([]Run, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	var out []Run
	for i := len(m.runs[org]) - 1; i >= 0 && len(out) < limit; i-- {
		if r := m.runs[org][i]; r.TriggerID == triggerID {
			out = append(out, r)
		}
	}
	return out, nil
}

func (m *MemStore) CountStarted(_ context.Context, org, triggerID string, since time.Time) (int, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	n := 0
	for _, r := range m.runs[org] {
		if r.Status == RunStarted && !r.At.Before(since) && (triggerID == "" || r.TriggerID == triggerID) {
			n++
		}
	}
	return n, nil
}

func (m *MemStore) LastStarted(_ context.Context, org, triggerID string) (time.Time, bool, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	var last time.Time
	ok := false
	for _, r := range m.runs[org] {
		if r.Status == RunStarted && r.TriggerID == triggerID && r.At.After(last) {
			last, ok = r.At, true
		}
	}
	return last, ok, nil
}

func (m *MemStore) StartedWithPayload(_ context.Context, org, triggerID, hash string, since time.Time) (bool, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	for _, r := range m.runs[org] {
		if r.Status == RunStarted && r.TriggerID == triggerID && r.PayloadHash == hash && !r.At.Before(since) {
			return true, nil
		}
	}
	return false, nil
}

func (m *MemStore) RecentStarted(_ context.Context, org string, since time.Time) ([]Run, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	var out []Run
	for i := len(m.runs[org]) - 1; i >= 0; i-- {
		if r := m.runs[org][i]; r.Status == RunStarted && !r.At.Before(since) {
			out = append(out, r)
		}
	}
	return out, nil
}

func (m *MemStore) CountSkipped(_ context.Context, org, triggerID string, reasons []string, since time.Time) (int, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	n := 0
	for _, r := range m.runs[org] {
		if r.Status == RunSkipped && r.TriggerID == triggerID && !r.At.Before(since) && containsStr(reasons, r.Reason) {
			n++
		}
	}
	return n, nil
}

func (m *MemStore) Prune(_ context.Context, org string, seenBefore, runsBefore time.Time) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	for k, at := range m.seen {
		if strings.HasPrefix(k, org+"|") && at.Before(seenBefore) {
			delete(m.seen, k)
		}
	}
	var keep []Run
	for _, r := range m.runs[org] {
		if !r.At.Before(runsBefore) {
			keep = append(keep, r)
		}
	}
	m.runs[org] = keep
	return nil
}
