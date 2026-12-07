package memory

import (
	"context"
	"fmt"
	"sort"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/domain"
)

var _ application.AgentRetirer = (*Store)(nil)

// RetireAgent implements application.AgentRetirer.
func (s *Store) RetireAgent(_ context.Context, _ string, r application.Retirement) error {
	s.mu.Lock()
	defer s.mu.Unlock()
	a, ok := s.agents[r.AgentID]
	if !ok || a.State == domain.StateRetired {
		return fmt.Errorf("%w: agent %s", domain.ErrNotFound, r.AgentID)
	}
	a.State, a.Activity, a.CurrentTaskID, a.Progress = domain.StateRetired, "Dado de baja", nil, 0
	s.agents[r.AgentID] = a
	if s.retirements == nil {
		s.retirements = map[string]application.Retirement{}
	}
	s.retirements[r.AgentID] = r
	return nil
}

// ReinstateAgent implements application.AgentRetirer.
func (s *Store) ReinstateAgent(_ context.Context, _, agentID string) error {
	s.mu.Lock()
	defer s.mu.Unlock()
	a, ok := s.agents[agentID]
	if !ok || a.State != domain.StateRetired {
		return fmt.Errorf("%w: agent %s", domain.ErrNotFound, agentID)
	}
	a.State, a.Activity = domain.StateIdle, "Disponible"
	s.agents[agentID] = a
	delete(s.retirements, agentID)
	return nil
}

// ListRetiredAgents implements application.AgentRetirer (newest retirement first).
func (s *Store) ListRetiredAgents(_ context.Context, _ string) ([]application.RetiredAgent, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	out := []application.RetiredAgent{}
	for _, id := range s.agentOrder {
		if a := s.agents[id]; a.State == domain.StateRetired {
			out = append(out, application.RetiredAgent{Agent: a, Retirement: s.retirements[id]})
		}
	}
	sort.SliceStable(out, func(i, j int) bool { return out[i].Retirement.RetiredAt.After(out[j].Retirement.RetiredAt) })
	return out, nil
}

// GetRetiredAgent implements application.AgentRetirer.
func (s *Store) GetRetiredAgent(_ context.Context, _, agentID string) (application.RetiredAgent, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	a, ok := s.agents[agentID]
	if !ok || a.State != domain.StateRetired {
		return application.RetiredAgent{}, fmt.Errorf("%w: agent %s", domain.ErrNotFound, agentID)
	}
	return application.RetiredAgent{Agent: a, Retirement: s.retirements[agentID]}, nil
}
