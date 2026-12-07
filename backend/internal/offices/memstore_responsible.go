package offices

import (
	"context"
	"sort"
)

func (m *MemStore) ListResponsible(_ context.Context, org string) ([]Responsible, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	out := make([]Responsible, 0)
	if m.resp != nil {
		for _, r := range sub(m.resp, org) {
			out = append(out, r)
		}
	}
	sort.Slice(out, func(i, j int) bool { return out[i].AgentID < out[j].AgentID })
	return out, nil
}

func (m *MemStore) PutResponsible(_ context.Context, org string, r Responsible) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	if m.resp == nil {
		m.resp = map[string]map[string]Responsible{}
	}
	sub(m.resp, org)[r.AgentID] = r
	return nil
}

func (m *MemStore) DeleteResponsible(_ context.Context, org, agentID string) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	if m.resp != nil {
		delete(sub(m.resp, org), agentID)
	}
	return nil
}
