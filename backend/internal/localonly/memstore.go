package localonly

import (
	"context"
	"sync"
	"time"
)

// MemStore is the Store of the tests and of the server without a database.
type MemStore struct {
	mu  sync.Mutex
	m   map[string]map[Key]bool
	Err error // tests: every call fails
}

var _ Store = (*MemStore)(nil)

// NewMemStore builds an empty store.
func NewMemStore() *MemStore { return &MemStore{m: map[string]map[Key]bool{}} }

// Any implements Store.
func (s *MemStore) Any(_ context.Context, org string, keys ...Key) (bool, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	for _, k := range keys {
		if s.m[org][k] {
			return true, s.Err
		}
	}
	return false, s.Err
}

// IDs implements Store.
func (s *MemStore) IDs(_ context.Context, org, kind string, limit int) ([]string, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	out := []string{}
	for k := range s.m[org] {
		if k.Kind == kind && (limit <= 0 || len(out) < limit) {
			out = append(out, k.ID)
		}
	}
	return out, s.Err
}

// Put implements Store.
func (s *MemStore) Put(_ context.Context, org string, k Key, _ string, _ time.Time) (bool, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	if s.Err != nil {
		return false, s.Err
	}
	if s.m[org] == nil {
		s.m[org] = map[Key]bool{}
	}
	added := !s.m[org][k]
	s.m[org][k] = true
	return added, nil
}

// Delete implements Store.
func (s *MemStore) Delete(_ context.Context, org string, k Key) error {
	s.mu.Lock()
	defer s.mu.Unlock()
	if s.Err == nil {
		delete(s.m[org], k)
	}
	return s.Err
}
