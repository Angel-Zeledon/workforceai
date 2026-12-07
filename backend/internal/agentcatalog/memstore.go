package agentcatalog

import (
	"context"
	"sync"

	"aiworkforce/backend/internal/domain"
)

// MemStore keeps the catalog in memory (tests and the demo).
type MemStore struct {
	mu sync.Mutex
	m  map[string]map[string]Entry
}

func NewMemStore() *MemStore { return &MemStore{m: map[string]map[string]Entry{}} }

func (s *MemStore) List(_ context.Context, org string) ([]Entry, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	out := []Entry{}
	for _, e := range s.m[org] {
		out = append(out, e)
	}
	return out, nil
}

func (s *MemStore) Get(_ context.Context, org, id string) (Entry, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	e, ok := s.m[org][id]
	if !ok {
		return Entry{}, domain.ErrNotFound
	}
	e.Uses = append([]Usage{}, e.Uses...)
	return e, nil
}

func (s *MemStore) Put(_ context.Context, org string, e Entry) error {
	s.mu.Lock()
	defer s.mu.Unlock()
	if s.m[org] == nil {
		s.m[org] = map[string]Entry{}
	}
	e.Uses = append([]Usage{}, e.Uses...)
	s.m[org][e.ID] = e
	return nil
}
