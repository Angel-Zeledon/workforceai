package projectteams

import (
	"context"
	"fmt"
	"sort"
	"sync"

	"aiworkforce/backend/internal/domain"
)

// MemStore is the Store in memory (tests and the demo).
type MemStore struct {
	mu      sync.Mutex
	teams   map[string]Team       // org\x00id
	members map[string]Member     // org\x00team\x00user
	agents  map[string]AgentGrant // org\x00team\x00agent
	notes   map[string][]Note     // org\x00team
}

var _ Store = (*MemStore)(nil)

// NewMemStore builds an empty store.
func NewMemStore() *MemStore {
	return &MemStore{teams: map[string]Team{}, members: map[string]Member{}, agents: map[string]AgentGrant{}, notes: map[string][]Note{}}
}

func prefix(org string) string { return org + "\x00" }

func (m *MemStore) CreateTeam(_ context.Context, org string, t Team, lead Member) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	m.teams[prefix(org)+t.ID] = t
	m.members[fmt.Sprintf("%s%s\x00%s", prefix(org), t.ID, lead.UserID)] = lead
	return nil
}

func (m *MemStore) GetTeam(_ context.Context, org, id string) (Team, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	t, ok := m.teams[prefix(org)+id]
	if !ok {
		return Team{}, fmt.Errorf("%w: team", domain.ErrNotFound)
	}
	return t, nil
}

func (m *MemStore) ListTeams(_ context.Context, org string) ([]Team, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	var out []Team
	for k, t := range m.teams {
		if len(k) > len(prefix(org)) && k[:len(prefix(org))] == prefix(org) {
			out = append(out, t)
		}
	}
	sort.Slice(out, func(i, j int) bool { return out[i].CreatedAt.Before(out[j].CreatedAt) })
	return out, nil
}

func (m *MemStore) UpdateTeam(_ context.Context, org string, t Team) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	if _, ok := m.teams[prefix(org)+t.ID]; !ok {
		return fmt.Errorf("%w: team", domain.ErrNotFound)
	}
	m.teams[prefix(org)+t.ID] = t
	return nil
}

func (m *MemStore) PutMember(_ context.Context, org string, mem Member) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	m.members[fmt.Sprintf("%s%s\x00%s", prefix(org), mem.TeamID, mem.UserID)] = mem
	return nil
}

func (m *MemStore) DeleteMember(_ context.Context, org, team, user string) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	delete(m.members, fmt.Sprintf("%s%s\x00%s", prefix(org), team, user))
	return nil
}

func (m *MemStore) DeleteUserEverywhere(_ context.Context, org, user string) (int, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	n := 0
	for k, mem := range m.members {
		if mem.UserID == user && len(k) > len(prefix(org)) && k[:len(prefix(org))] == prefix(org) {
			delete(m.members, k)
			n++
		}
	}
	return n, nil
}

func (m *MemStore) ListMembers(_ context.Context, org string) ([]Member, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	var out []Member
	for k, mem := range m.members {
		if len(k) > len(prefix(org)) && k[:len(prefix(org))] == prefix(org) {
			out = append(out, mem)
		}
	}
	sort.Slice(out, func(i, j int) bool {
		if out[i].TeamID != out[j].TeamID {
			return out[i].TeamID < out[j].TeamID
		}
		return out[i].UserID < out[j].UserID
	})
	return out, nil
}

func (m *MemStore) PutAgent(_ context.Context, org string, g AgentGrant) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	m.agents[fmt.Sprintf("%s%s\x00%s", prefix(org), g.TeamID, g.AgentID)] = g
	return nil
}

func (m *MemStore) DeleteAgent(_ context.Context, org, team, agent string) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	delete(m.agents, fmt.Sprintf("%s%s\x00%s", prefix(org), team, agent))
	return nil
}

func (m *MemStore) ListAgents(_ context.Context, org string) ([]AgentGrant, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	var out []AgentGrant
	for k, g := range m.agents {
		if len(k) > len(prefix(org)) && k[:len(prefix(org))] == prefix(org) {
			out = append(out, g)
		}
	}
	sort.Slice(out, func(i, j int) bool {
		if out[i].TeamID != out[j].TeamID {
			return out[i].TeamID < out[j].TeamID
		}
		return out[i].AgentID < out[j].AgentID
	})
	return out, nil
}

func (m *MemStore) AddNote(_ context.Context, org string, n Note) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	k := prefix(org) + n.TeamID
	m.notes[k] = append(m.notes[k], n)
	return nil
}

func (m *MemStore) ListNotes(_ context.Context, org, team string) ([]Note, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	return append([]Note{}, m.notes[prefix(org)+team]...), nil
}
