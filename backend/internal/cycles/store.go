package cycles

import (
	"context"
	"sort"
	"sync"
	"time"
)

// Settings is how a department reads its calendar: the country (its holidays and its usual time zone), the region, the
// company's own days off and the kind of department. A department without settings uses the nearest department above
// it that has them (the branch inherits), and General's are the company's.
type Settings struct {
	OfficeID string `json:"office_id"`
	Country  string `json:"country"`
	Region   string `json:"region,omitempty"`
	Timezone string `json:"timezone,omitempty"` // empty = the country's usual zone
	// Profession: the kind of department whose cycle it follows (accounting, hr, legal, support, direction). Empty = guessed from its name.
	Profession string    `json:"profession,omitempty"`
	Extra      []Extra   `json:"extra,omitempty"`
	UpdatedBy  string    `json:"updated_by,omitempty"`
	UpdatedAt  time.Time `json:"updated_at"`
}

// Activation is a cycle task a leader switched on: it points at the department's schedule (internal/triggers) that runs
// it. The rule is frozen at activation (the template may change in a later version); the calendar is always read live.
type Activation struct {
	ID         string    `json:"id"`
	OfficeID   string    `json:"office_id"`
	EventID    string    `json:"event_id"`
	TriggerID  string    `json:"trigger_id"`
	AgentRole  string    `json:"agent_role"`
	Rule       Rule      `json:"rule"`
	Profession string    `json:"profession"`
	Locale     string    `json:"locale"` // the language of the task text, fixed when it was switched on
	CreatedBy  string    `json:"created_by"`
	CreatedAt  time.Time `json:"created_at"`
}

// Store keeps the settings and the activations of the organization (memory, or Postgres: migration 1450).
type Store interface {
	GetSettings(ctx context.Context, org, office string) (Settings, bool, error)
	PutSettings(ctx context.Context, org string, s Settings) error
	ListActivations(ctx context.Context, org, office string) ([]Activation, error)
	GetActivation(ctx context.Context, org, office, eventID string) (Activation, bool, error)
	ActivationByTrigger(ctx context.Context, org, triggerID string) (Activation, bool, error)
	// PutActivation inserts or replaces (one activation per department and event).
	PutActivation(ctx context.Context, org string, a Activation) error
	DeleteActivation(ctx context.Context, org, office, eventID string) error
}

// MemStore is the in-memory Store (tests and the demo without a database).
type MemStore struct {
	mu   sync.Mutex
	sets map[string]Settings   // org|office
	acts map[string]Activation // org|office|event
}

// NewMemStore builds an empty MemStore.
func NewMemStore() *MemStore {
	return &MemStore{sets: map[string]Settings{}, acts: map[string]Activation{}}
}

func (m *MemStore) GetSettings(_ context.Context, org, office string) (Settings, bool, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	s, ok := m.sets[org+"|"+office]
	return s, ok, nil
}

func (m *MemStore) PutSettings(_ context.Context, org string, s Settings) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	m.sets[org+"|"+s.OfficeID] = s
	return nil
}

func (m *MemStore) ListActivations(_ context.Context, org, office string) ([]Activation, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	var out []Activation
	for k, a := range m.acts {
		if len(k) > len(org) && k[:len(org)+1] == org+"|" && (office == "" || a.OfficeID == office) {
			out = append(out, a)
		}
	}
	sort.Slice(out, func(i, j int) bool {
		return out[i].CreatedAt.Before(out[j].CreatedAt) || (out[i].CreatedAt.Equal(out[j].CreatedAt) && out[i].EventID < out[j].EventID)
	})
	return out, nil
}

func (m *MemStore) GetActivation(_ context.Context, org, office, eventID string) (Activation, bool, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	a, ok := m.acts[org+"|"+office+"|"+eventID]
	return a, ok, nil
}

func (m *MemStore) ActivationByTrigger(_ context.Context, org, triggerID string) (Activation, bool, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	for k, a := range m.acts {
		if len(k) > len(org) && k[:len(org)+1] == org+"|" && a.TriggerID == triggerID {
			return a, true, nil
		}
	}
	return Activation{}, false, nil
}

func (m *MemStore) PutActivation(_ context.Context, org string, a Activation) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	m.acts[org+"|"+a.OfficeID+"|"+a.EventID] = a
	return nil
}

func (m *MemStore) DeleteActivation(_ context.Context, org, office, eventID string) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	delete(m.acts, org+"|"+office+"|"+eventID)
	return nil
}
