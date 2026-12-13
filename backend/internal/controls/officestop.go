package controls

import (
	"context"
	"fmt"
	"strings"
	"sync"
	"time"
)

// The switch of a department (an office): the leader of a branch, or the direction, stops one department and nothing of
// it runs until it is resumed: not the agents that belong to it, not what is asked from it (the assistant, a trigger,
// a request). It is inherited down the tree: stopping Finanzas stops Finanzas › Cuentas por pagar › Proveedores
// nacionales. Every enforcement point that asks Check or Admit (the gateway, the scheduler, the assistant, the
// triggers) gets it for free. Any doubt (the store or the tree fails) denies.

// CodeOfficeStopped is the deny code of an agent whose department (or one above it) is stopped.
const CodeOfficeStopped = "office_stopped"

// OfficeStop is a stopped department.
type OfficeStop struct {
	OfficeID  string    `json:"office_id"`
	Reason    string    `json:"reason"`
	StoppedBy string    `json:"stopped_by"`
	StoppedAt time.Time `json:"stopped_at"`
}

// OfficeStore is what a Store implements to keep stopped departments (an optional extension of Store: a store
// without it simply has no department switch).
type OfficeStore interface {
	ListOfficeStops(ctx context.Context, org string) ([]OfficeStop, error)
	PutOfficeStop(ctx context.Context, org string, s OfficeStop) error
	DeleteOfficeStop(ctx context.Context, org, officeID string) error
}

// OfficeTree is the department tree as the switch needs it.
type OfficeTree interface {
	// AgentOffice is the department an agent belongs to ("" when unknown).
	AgentOffice(ctx context.Context, org, agentID string) string
	// Chain is the department followed by the ones above it, up to and including the one of the whole company.
	Chain(ctx context.Context, org, office string) []string
	// Exists reports whether the department exists.
	Exists(ctx context.Context, org, office string) bool
}

type stopCache struct {
	mu sync.Mutex
	by map[string]stopEntry
}

type stopEntry struct {
	stops []OfficeStop
	at    time.Time
}

// stopTTL is how long a read of the stops is reused. A stop made by this process is visible at once; one made by another
// instance within a second.
const stopTTL = time.Second

func (s *Service) officeStore() (OfficeStore, bool) {
	if s.Offices == nil {
		return nil, false
	}
	os, ok := s.Store.(OfficeStore)
	return os, ok
}

func (s *Service) loadStops(ctx context.Context, org string) ([]OfficeStop, error) {
	os, ok := s.officeStore()
	if !ok {
		return nil, nil
	}
	s.stops.mu.Lock()
	if e, hit := s.stops.by[org]; hit && time.Since(e.at) < stopTTL {
		s.stops.mu.Unlock()
		return e.stops, nil
	}
	s.stops.mu.Unlock()
	list, err := os.ListOfficeStops(ctx, org)
	if err != nil {
		return nil, err
	}
	s.stops.mu.Lock()
	if s.stops.by == nil {
		s.stops.by = map[string]stopEntry{}
	}
	s.stops.by[org] = stopEntry{stops: list, at: time.Now()}
	s.stops.mu.Unlock()
	return list, nil
}

func (s *Service) forgetStops(org string) {
	s.stops.mu.Lock()
	delete(s.stops.by, org)
	s.stops.mu.Unlock()
}

// OfficeStopped answers whether the agent (or the department a request is asked from) falls under a stopped
// department. The first return is the stop that applies.
func (s *Service) OfficeStopped(ctx context.Context, org, agentID string) (OfficeStop, bool, error) {
	if _, ok := s.officeStore(); !ok {
		return OfficeStop{}, false, nil
	}
	stops, err := s.loadStops(ctx, org)
	if err != nil {
		return OfficeStop{}, true, err
	}
	if len(stops) == 0 {
		return OfficeStop{}, false, nil
	}
	by := make(map[string]OfficeStop, len(stops))
	for _, st := range stops {
		by[st.OfficeID] = st
	}
	var offices []string
	if agentID != "" {
		if o := s.Offices.AgentOffice(ctx, org, agentID); o != "" {
			offices = append(offices, o)
		}
	}
	if s.ContextOffice != nil {
		if o := s.ContextOffice(ctx); o != "" {
			offices = append(offices, o)
		}
	}
	for _, o := range offices {
		chain := s.Offices.Chain(ctx, org, o)
		if len(chain) == 0 {
			chain = []string{o}
		}
		for _, c := range chain {
			if st, hit := by[c]; hit {
				return st, true, nil
			}
		}
	}
	return OfficeStop{}, false, nil
}

// StopOffice stops a department (and, by inheritance, everything below it). A written reason is required.
func (s *Service) StopOffice(ctx context.Context, org, office, reason, actor string) (OfficeStop, error) {
	reason = strings.TrimSpace(reason)
	if reason == "" {
		return OfficeStop{}, ErrNoReason
	}
	os, ok := s.officeStore()
	if !ok {
		return OfficeStop{}, fmt.Errorf("%w: departments cannot be stopped here", ErrInvalid)
	}
	if office == "" || !s.Offices.Exists(ctx, org, office) {
		return OfficeStop{}, fmt.Errorf("%w: that department does not exist", ErrInvalid)
	}
	st := OfficeStop{OfficeID: office, Reason: reason, StoppedBy: actor, StoppedAt: s.now()}
	if err := os.PutOfficeStop(ctx, org, st); err != nil {
		return OfficeStop{}, err
	}
	s.forgetStops(org)
	s.Audit(ctx, org, actor, "control.office_stop", "office", office, map[string]any{"scope": "office", "office_id": office, "reason": reason, "by": actor})
	s.Emit(ctx, org, "control.changed", map[string]any{"scope": "office", "office_id": office, "stopped": true, "reason": reason, "by": actor})
	return st, nil
}

// ResumeOffice lifts the stop of a department. Stops of the departments above it keep holding.
func (s *Service) ResumeOffice(ctx context.Context, org, office, reason, actor string) error {
	os, ok := s.officeStore()
	if !ok {
		return fmt.Errorf("%w: departments cannot be stopped here", ErrInvalid)
	}
	if err := os.DeleteOfficeStop(ctx, org, office); err != nil {
		return err
	}
	s.forgetStops(org)
	s.Audit(ctx, org, actor, "control.office_resume", "office", office, map[string]any{"scope": "office", "office_id": office, "reason": strings.TrimSpace(reason), "by": actor})
	s.Emit(ctx, org, "control.changed", map[string]any{"scope": "office", "office_id": office, "stopped": false, "by": actor})
	return nil
}

// OfficeStops lists the stopped departments.
func (s *Service) OfficeStops(ctx context.Context, org string) ([]OfficeStop, error) {
	os, ok := s.officeStore()
	if !ok {
		return []OfficeStop{}, nil
	}
	l, err := os.ListOfficeStops(ctx, org)
	if l == nil {
		l = []OfficeStop{}
	}
	return l, err
}

// ---- MemStore implements OfficeStore ----

var _ OfficeStore = (*MemStore)(nil)

func (m *MemStore) ListOfficeStops(_ context.Context, org string) ([]OfficeStop, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	if m.Fail != nil {
		return nil, m.Fail
	}
	var out []OfficeStop
	for k, v := range m.officeStops {
		if strings.HasPrefix(k, org+"\x00") {
			out = append(out, v)
		}
	}
	return out, nil
}

func (m *MemStore) PutOfficeStop(_ context.Context, org string, s OfficeStop) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	if m.Fail != nil {
		return m.Fail
	}
	if m.officeStops == nil {
		m.officeStops = map[string]OfficeStop{}
	}
	m.officeStops[org+"\x00"+s.OfficeID] = s
	return nil
}

func (m *MemStore) DeleteOfficeStop(_ context.Context, org, officeID string) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	if m.Fail != nil {
		return m.Fail
	}
	delete(m.officeStops, org+"\x00"+officeID)
	return nil
}
