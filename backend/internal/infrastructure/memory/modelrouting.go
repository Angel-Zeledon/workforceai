package memory

import (
	"context"

	"aiworkforce/backend/internal/application"
)

var _ application.DeptTierCapStore = (*Store)(nil)

func (s *Store) ListDeptTierCaps(_ context.Context, orgID string) (map[string]string, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	out := map[string]string{}
	for k, v := range s.tierCaps[orgID] {
		out[k] = v
	}
	return out, nil
}

func (s *Store) PutDeptTierCap(_ context.Context, orgID, officeID, tier, _ string) error {
	s.mu.Lock()
	defer s.mu.Unlock()
	if s.tierCaps == nil {
		s.tierCaps = map[string]map[string]string{}
	}
	if s.tierCaps[orgID] == nil {
		s.tierCaps[orgID] = map[string]string{}
	}
	s.tierCaps[orgID][officeID] = tier
	return nil
}

func (s *Store) DeleteDeptTierCap(_ context.Context, orgID, officeID string) error {
	s.mu.Lock()
	defer s.mu.Unlock()
	delete(s.tierCaps[orgID], officeID)
	return nil
}
