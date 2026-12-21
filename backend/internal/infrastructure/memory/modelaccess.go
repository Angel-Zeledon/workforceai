package memory

import (
	"context"
	"slices"

	"aiworkforce/backend/internal/application"
)

var _ application.DeptModelAccessStore = (*Store)(nil)

func (s *Store) ListDeptModelAccess(_ context.Context, orgID string) (map[string]application.ModelAccessRule, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	out := map[string]application.ModelAccessRule{}
	for k, v := range s.modelAccess[orgID] {
		v.Models = slices.Clone(v.Models)
		out[k] = v
	}
	return out, nil
}

func (s *Store) PutDeptModelAccess(_ context.Context, orgID, officeID string, r application.ModelAccessRule, _ string) error {
	s.mu.Lock()
	defer s.mu.Unlock()
	if s.modelAccess == nil {
		s.modelAccess = map[string]map[string]application.ModelAccessRule{}
	}
	if s.modelAccess[orgID] == nil {
		s.modelAccess[orgID] = map[string]application.ModelAccessRule{}
	}
	r.Models = slices.Clone(r.Models)
	s.modelAccess[orgID][officeID] = r
	return nil
}

func (s *Store) DeleteDeptModelAccess(_ context.Context, orgID, officeID string) error {
	s.mu.Lock()
	defer s.mu.Unlock()
	delete(s.modelAccess[orgID], officeID)
	return nil
}
