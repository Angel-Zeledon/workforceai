package application

import (
	"context"
	"sort"
	"sync"
	"time"
)

// MemJobQueue is the in-process JobQueue: the reference behaviour of the Postgres one (same rules), used in tests and
// by deployments that run several orchestrators over one process. Now is injectable.
type MemJobQueue struct {
	Now  func() time.Time
	mu   sync.Mutex
	jobs map[JobKey]*memJob
}

type memJob struct {
	owner    string
	until    time.Time
	attempts int
}

func NewMemJobQueue() *MemJobQueue { return &MemJobQueue{jobs: map[JobKey]*memJob{}} }

func (m *MemJobQueue) now() time.Time {
	if m.Now != nil {
		return m.Now()
	}
	return time.Now()
}

func (m *MemJobQueue) Acquire(_ context.Context, k JobKey, owner string, ttl time.Duration) (bool, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	now := m.now()
	j, ok := m.jobs[k]
	switch {
	case !ok:
		m.jobs[k] = &memJob{owner: owner, until: now.Add(ttl), attempts: 1}
	case j.owner == owner:
		j.until = now.Add(ttl)
	case !j.until.After(now):
		j.owner, j.until, j.attempts = owner, now.Add(ttl), j.attempts+1
	default:
		return false, nil
	}
	return true, nil
}

func (m *MemJobQueue) Heartbeat(_ context.Context, owner string, ttl time.Duration) ([]JobKey, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	now := m.now()
	var out []JobKey
	for k, j := range m.jobs {
		if j.owner == owner {
			j.until = now.Add(ttl)
			out = append(out, k)
		}
	}
	return out, nil
}

func (m *MemJobQueue) Claim(_ context.Context, owner string, ttl time.Duration, limit int) ([]ClaimedJob, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	now := m.now()
	var due []JobKey
	for k, j := range m.jobs {
		if j.owner != owner && !j.until.After(now) {
			due = append(due, k)
		}
	}
	sort.Slice(due, func(a, b int) bool { return m.jobs[due[a]].until.Before(m.jobs[due[b]].until) })
	if len(due) > limit {
		due = due[:limit]
	}
	out := make([]ClaimedJob, 0, len(due))
	for _, k := range due {
		j := m.jobs[k]
		out = append(out, ClaimedJob{JobKey: k, PrevOwner: j.owner, Attempts: j.attempts + 1})
		j.owner, j.until, j.attempts = owner, now.Add(ttl), j.attempts+1
	}
	return out, nil
}

func (m *MemJobQueue) Complete(_ context.Context, k JobKey, owner string) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	if j, ok := m.jobs[k]; ok && j.owner == owner {
		delete(m.jobs, k)
	}
	return nil
}

func (m *MemJobQueue) Release(_ context.Context, k JobKey, owner string) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	if j, ok := m.jobs[k]; ok && j.owner == owner {
		j.until = m.now().Add(-time.Second)
		if j.attempts > 0 {
			j.attempts--
		}
	}
	return nil
}

// Owner returns who holds the job ("" = none); for tests and diagnostics.
func (m *MemJobQueue) Owner(k JobKey) string {
	m.mu.Lock()
	defer m.mu.Unlock()
	if j, ok := m.jobs[k]; ok {
		return j.owner
	}
	return ""
}
