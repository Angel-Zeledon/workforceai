package connectors

import (
	"context"
	"sort"
	"sync"
	"time"
)

// Store is the persistence port. ByHash is the one lookup that happens before any tenant is known (the enrolment
// token or the credential is all the caller has).
type Store interface {
	Create(ctx context.Context, c Connector) error
	Get(ctx context.Context, org, id string) (Connector, error) // ErrNotFound
	List(ctx context.Context, org string) ([]Connector, error)  // oldest first
	Update(ctx context.Context, c Connector) error              // ErrNotFound
	// ByHash finds the connector whose enrolment hash, credential hash or next credential hash is hash.
	ByHash(ctx context.Context, hash string) (Connector, error) // ErrNotFound
	// Enrol atomically turns a pending connector into an active one: it only succeeds while the stored enrolment hash
	// is still expectHash (a token works once, even when two programs use it at the same moment). ErrNotFound otherwise.
	Enrol(ctx context.Context, c Connector, expectHash string) error
	// Touch records a sign of life (version and platform when given).
	Touch(ctx context.Context, org, id string, at time.Time, version, platform string) error
}

// MemStore is the in-memory Store (tests, the open demo).
type MemStore struct {
	mu sync.Mutex
	m  map[string]Connector // by id (ids are globally unique)
}

func NewMemStore() *MemStore { return &MemStore{m: map[string]Connector{}} }

func (s *MemStore) Create(_ context.Context, c Connector) error {
	s.mu.Lock()
	defer s.mu.Unlock()
	if _, dup := s.m[c.ID]; dup {
		return ErrConflict
	}
	s.m[c.ID] = c
	return nil
}

func (s *MemStore) Get(_ context.Context, org, id string) (Connector, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	c, ok := s.m[id]
	if !ok || c.OrgID != org {
		return Connector{}, ErrNotFound
	}
	return c, nil
}

func (s *MemStore) List(_ context.Context, org string) ([]Connector, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	var out []Connector
	for _, c := range s.m {
		if c.OrgID == org {
			out = append(out, c)
		}
	}
	sort.Slice(out, func(i, j int) bool { return out[i].CreatedAt.Before(out[j].CreatedAt) })
	return out, nil
}

func (s *MemStore) Update(_ context.Context, c Connector) error {
	s.mu.Lock()
	defer s.mu.Unlock()
	if old, ok := s.m[c.ID]; !ok || old.OrgID != c.OrgID {
		return ErrNotFound
	}
	s.m[c.ID] = c
	return nil
}

func (s *MemStore) ByHash(_ context.Context, hash string) (Connector, error) {
	if hash == "" {
		return Connector{}, ErrNotFound
	}
	s.mu.Lock()
	defer s.mu.Unlock()
	for _, c := range s.m {
		if c.EnrolHash == hash || c.CredHash == hash || c.NextCredHash == hash {
			return c, nil
		}
	}
	return Connector{}, ErrNotFound
}

func (s *MemStore) Enrol(_ context.Context, c Connector, expectHash string) error {
	s.mu.Lock()
	defer s.mu.Unlock()
	old, ok := s.m[c.ID]
	if !ok || old.OrgID != c.OrgID || expectHash == "" || old.EnrolHash != expectHash {
		return ErrNotFound
	}
	s.m[c.ID] = c
	return nil
}

func (s *MemStore) Touch(_ context.Context, org, id string, at time.Time, version, platform string) error {
	s.mu.Lock()
	defer s.mu.Unlock()
	c, ok := s.m[id]
	if !ok || c.OrgID != org {
		return ErrNotFound
	}
	c.LastSeenAt = &at
	if version != "" {
		c.Version = version
	}
	if platform != "" {
		c.Platform = platform
	}
	s.m[id] = c
	return nil
}
