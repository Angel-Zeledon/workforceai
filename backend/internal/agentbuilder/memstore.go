package agentbuilder

import (
	"context"
	"encoding/json"
	"sync"

	"aiworkforce/backend/internal/domain"
)

// MemStore keeps drafts in memory (tests and the demo).
type MemStore struct {
	mu sync.Mutex
	m  map[string]map[string]Draft
}

func NewMemStore() *MemStore { return &MemStore{m: map[string]map[string]Draft{}} }

func clone(d Draft) Draft {
	b, _ := json.Marshal(d)
	var o Draft
	_ = json.Unmarshal(b, &o)
	return o
}

func (s *MemStore) List(_ context.Context, org, officeID string) ([]Draft, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	var out []Draft
	for _, d := range s.m[org] {
		if officeID == "" || d.OfficeID == officeID {
			out = append(out, clone(d))
		}
	}
	return out, nil
}

func (s *MemStore) Get(_ context.Context, org, id string) (Draft, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	d, ok := s.m[org][id]
	if !ok {
		return Draft{}, domain.ErrNotFound
	}
	return clone(d), nil
}

func (s *MemStore) Put(_ context.Context, org string, d Draft) error {
	s.mu.Lock()
	defer s.mu.Unlock()
	if s.m[org] == nil {
		s.m[org] = map[string]Draft{}
	}
	s.m[org][d.ID] = clone(d)
	return nil
}

func (s *MemStore) Transition(_ context.Context, org string, d Draft, from string) error {
	s.mu.Lock()
	defer s.mu.Unlock()
	cur, ok := s.m[org][d.ID]
	if !ok {
		return domain.ErrNotFound
	}
	if cur.Status != from {
		return conflict(CodeBadStatus, "the draft changed")
	}
	s.m[org][d.ID] = clone(d)
	return nil
}
