package trust

import (
	"context"
	"fmt"

	"aiworkforce/backend/internal/domain"
)

var _ ShadowStore = (*MemStore)(nil)

func (m *MemStore) GetShadowMode(_ context.Context, org, agentID string) (ShadowMode, bool, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	x, ok := m.shadow[org][agentID]
	return x, ok, nil
}

func (m *MemStore) PutShadowMode(_ context.Context, org string, x ShadowMode) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	if m.shadow[org] == nil {
		m.shadow[org] = map[string]ShadowMode{}
	}
	m.shadow[org][x.AgentID] = x
	return nil
}

func (m *MemStore) AddShadowCase(_ context.Context, org string, c ShadowCase) (bool, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	for _, x := range m.cases[org] {
		if x.AgentID == c.AgentID && x.SourceKey == c.SourceKey {
			return false, nil
		}
	}
	m.cases[org] = append(m.cases[org], c)
	return true, nil
}

func (m *MemStore) GetShadowCase(_ context.Context, org, id string) (ShadowCase, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	for _, x := range m.cases[org] {
		if x.ID == id {
			return x, nil
		}
	}
	return ShadowCase{}, fmt.Errorf("%w: shadow case", domain.ErrNotFound)
}

func (m *MemStore) UpdateShadowCase(_ context.Context, org string, c ShadowCase, from string) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	for i, x := range m.cases[org] {
		if x.ID != c.ID {
			continue
		}
		if x.Status != from {
			return fmt.Errorf("%w: the task is %s", domain.ErrConflict, x.Status)
		}
		m.cases[org][i] = c
		return nil
	}
	return fmt.Errorf("%w: shadow case", domain.ErrNotFound)
}

func (m *MemStore) ListShadowCases(_ context.Context, org, agentID string, limit int) ([]ShadowCase, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	if limit <= 0 {
		limit = 100
	}
	out := []ShadowCase{}
	all := m.cases[org]
	for i := len(all) - 1; i >= 0 && len(out) < limit; i-- {
		if all[i].AgentID == agentID {
			out = append(out, all[i])
		}
	}
	return out, nil
}
