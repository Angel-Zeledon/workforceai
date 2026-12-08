// Package overrides records, per agent, which of its settings are its OWN (a person set them just for this agent) and
// which it merely inherits (docs/superpowers/specs/2026-12-07-puesto-agente-configuracion-design.md, P6). When a
// position or a department changes a value (the starting level, the tone), the agents that inherit it follow and the
// ones with an own value are left alone. Limits (autonomy ceiling, spend caps, "nothing leaves without approval") are
// not values: the strictest always wins, so they never need an override.
package overrides

import (
	"context"
	"sync"
	"time"
)

// The settings that can be an own value of an agent.
const (
	SettingLevel = "autonomy_level"
	SettingTone  = "tone"
)

// Settings lists them in display order.
var Settings = []string{SettingLevel, SettingTone}

// Valid reports whether a setting name can be an override.
func Valid(setting string) bool {
	for _, s := range Settings {
		if s == setting {
			return true
		}
	}
	return false
}

// Store keeps the own values. Postgres: internal/infrastructure/postgres/overrides.go (migration 945).
type Store interface {
	// Of lists the settings of one agent that are its own.
	Of(ctx context.Context, org, agentID string) (map[string]bool, error)
	// Set marks a setting as the agent's own; Clear returns it to inheriting.
	Set(ctx context.Context, org, agentID, setting, by string) error
	Clear(ctx context.Context, org, agentID, setting string) error
}

type inheritedKey struct{}

// WithInherited marks a write as made by inheritance (a position or a department applying its value): it is not an
// own value of the agent and must not be recorded as one.
func WithInherited(ctx context.Context) context.Context {
	return context.WithValue(ctx, inheritedKey{}, true)
}

// IsInherited reports whether the write is an inheritance write.
func IsInherited(ctx context.Context) bool {
	v, _ := ctx.Value(inheritedKey{}).(bool)
	return v
}

// Reasons an agent keeps its value when a position or a department changes one.
const (
	ReasonOwn      = "own"      // the agent has an own value
	ReasonPosition = "position" // its position has a more specific default
	ReasonLimit    = "limit"    // (in a Change) a limit lowers it, own value or not
)

// Change is one agent whose value changes because of the inheritance.
type Change struct {
	AgentID string `json:"agent_id"`
	Name    string `json:"name"`
	Setting string `json:"setting"`
	From    string `json:"from"`
	To      string `json:"to"`
	// Reason is "limit" when a limit forces it (a lowered ceiling reaches own values too); empty when it follows.
	Reason string `json:"reason,omitempty"`
}

// Kept is one agent that keeps its value although the setting changed above it.
type Kept struct {
	AgentID string `json:"agent_id"`
	Name    string `json:"name"`
	Setting string `json:"setting"`
	Reason  string `json:"reason"`
}

// Impact is what a change of a position or a department does to its agents.
type Impact struct {
	Changing []Change `json:"changing"`
	Kept     []Kept   `json:"kept"`
}

// NewImpact is an empty impact (slices never nil: the screen reads them).
func NewImpact() Impact { return Impact{Changing: []Change{}, Kept: []Kept{}} }

// AgentsChanging is how many different agents change.
func (i Impact) AgentsChanging() int {
	seen := map[string]bool{}
	for _, c := range i.Changing {
		seen[c.AgentID] = true
	}
	return len(seen)
}

// AgentsKept is how many different agents keep their own value and do not change at all.
func (i Impact) AgentsKept() int {
	changing := map[string]bool{}
	for _, c := range i.Changing {
		changing[c.AgentID] = true
	}
	seen := map[string]bool{}
	for _, k := range i.Kept {
		if !changing[k.AgentID] {
			seen[k.AgentID] = true
		}
	}
	return len(seen)
}

// Summary is Impact plus its counts, as the API sends it.
type Summary struct {
	Impact
	AgentsChanging int `json:"agents_changing"`
	AgentsKept     int `json:"agents_kept"`
}

// Summarize adds the counts.
func (i Impact) Summarize() Summary {
	if i.Changing == nil {
		i.Changing = []Change{}
	}
	if i.Kept == nil {
		i.Kept = []Kept{}
	}
	return Summary{Impact: i, AgentsChanging: i.AgentsChanging(), AgentsKept: i.AgentsKept()}
}

// Names lists the settings of a set in display order.
func Names(set map[string]bool) []string {
	out := []string{}
	for _, s := range Settings {
		if set[s] {
			out = append(out, s)
		}
	}
	return out
}

// MemStore is an in-memory Store for tests and the demo.
type MemStore struct {
	mu sync.Mutex
	m  map[string]map[string]map[string]time.Time // org -> agent -> setting -> when
}

// NewMemStore builds an empty MemStore.
func NewMemStore() *MemStore { return &MemStore{m: map[string]map[string]map[string]time.Time{}} }

func (s *MemStore) Of(_ context.Context, org, agentID string) (map[string]bool, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	out := map[string]bool{}
	for k := range s.m[org][agentID] {
		out[k] = true
	}
	return out, nil
}

func (s *MemStore) Set(_ context.Context, org, agentID, setting, _ string) error {
	s.mu.Lock()
	defer s.mu.Unlock()
	if s.m[org] == nil {
		s.m[org] = map[string]map[string]time.Time{}
	}
	if s.m[org][agentID] == nil {
		s.m[org][agentID] = map[string]time.Time{}
	}
	s.m[org][agentID][setting] = time.Now().UTC()
	return nil
}

func (s *MemStore) Clear(_ context.Context, org, agentID, setting string) error {
	s.mu.Lock()
	defer s.mu.Unlock()
	delete(s.m[org][agentID], setting)
	return nil
}

// Mark records an own value unless the write comes from the inheritance. store may be nil (nothing recorded).
func Mark(ctx context.Context, store Store, org, agentID, setting, by string) error {
	if store == nil || IsInherited(ctx) {
		return nil
	}
	return store.Set(ctx, org, agentID, setting, by)
}
