package memory

import (
	"context"
	"sort"

	"aiworkforce/backend/internal/outcomes"
)

var _ outcomes.Store = (*Store)(nil)

type baselineKey struct{ org, office, kind string }

func (s *Store) ListBaselines(_ context.Context, orgID string) ([]outcomes.Baseline, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	out := []outcomes.Baseline{}
	for k, b := range s.baselines {
		if k.org == orgID {
			out = append(out, b)
		}
	}
	sort.Slice(out, func(i, j int) bool {
		if out[i].Office != out[j].Office {
			return out[i].Office < out[j].Office
		}
		return out[i].Kind < out[j].Kind
	})
	return out, nil
}

func (s *Store) PutBaseline(_ context.Context, orgID string, b outcomes.Baseline) error {
	s.mu.Lock()
	defer s.mu.Unlock()
	if s.baselines == nil {
		s.baselines = map[baselineKey]outcomes.Baseline{}
	}
	s.baselines[baselineKey{orgID, b.Office, b.Kind}] = b
	return nil
}

func (s *Store) DeleteBaseline(_ context.Context, orgID, office, kind string) error {
	s.mu.Lock()
	defer s.mu.Unlock()
	delete(s.baselines, baselineKey{orgID, office, kind})
	return nil
}

func (s *Store) GetUsageDetail(_ context.Context, orgID string) (outcomes.UsageDetail, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	return s.usageDetail[orgID], nil
}

func (s *Store) PutUsageDetail(_ context.Context, orgID string, d outcomes.UsageDetail) error {
	s.mu.Lock()
	defer s.mu.Unlock()
	if s.usageDetail == nil {
		s.usageDetail = map[string]outcomes.UsageDetail{}
	}
	s.usageDetail[orgID] = d
	return nil
}
