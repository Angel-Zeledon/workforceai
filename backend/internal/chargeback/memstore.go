package chargeback

import (
	"context"
	"encoding/json"
	"sort"
	"sync"
)

type frozen struct {
	b    []byte
	rate float64
}

// Mem is the in-memory Store (tests, demo).
type Mem struct {
	mu      sync.Mutex
	centres map[string]map[string]Centre
	rules   map[string]SharedRule
	closed  map[string]map[string]frozen // org -> period -> frozen report (JSON, so a caller cannot change it)
	log     map[string][]LogEntry
}

var _ Store = (*Mem)(nil)

// NewMem returns an empty store.
func NewMem() *Mem {
	return &Mem{centres: map[string]map[string]Centre{}, rules: map[string]SharedRule{}, closed: map[string]map[string]frozen{}, log: map[string][]LogEntry{}}
}

func (m *Mem) Centres(_ context.Context, org string) (map[string]Centre, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	out := map[string]Centre{}
	for k, v := range m.centres[org] {
		out[k] = v
	}
	return out, nil
}

func (m *Mem) PutCentre(_ context.Context, org string, c Centre, _ string) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	if m.centres[org] == nil {
		m.centres[org] = map[string]Centre{}
	}
	if c.Code == "" {
		delete(m.centres[org], c.DepartmentID)
		return nil
	}
	m.centres[org][c.DepartmentID] = c
	return nil
}

func (m *Mem) Rule(_ context.Context, org string) (SharedRule, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	if r, ok := m.rules[org]; ok {
		return r, nil
	}
	return RuleNone, nil
}

func (m *Mem) PutRule(_ context.Context, org string, r SharedRule, _ string) error {
	m.mu.Lock()
	m.rules[org] = r
	m.mu.Unlock()
	return nil
}

func (m *Mem) Closed(_ context.Context, org, period string) (Report, bool, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	f, ok := m.closed[org][period]
	if !ok {
		return Report{}, false, nil
	}
	var r Report
	err := json.Unmarshal(f.b, &r)
	r.Rate = f.rate
	return r, true, err
}

func (m *Mem) ClosedPeriods(_ context.Context, org string) ([]Report, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	out := []Report{}
	for _, f := range m.closed[org] {
		var r Report
		if err := json.Unmarshal(f.b, &r); err != nil {
			return nil, err
		}
		r.Depts, r.Lines, r.Centres = nil, nil, nil
		out = append(out, r)
	}
	sort.Slice(out, func(i, j int) bool { return out[i].Period < out[j].Period })
	return out, nil
}

func (m *Mem) Close(_ context.Context, org string, r Report, _ string, e LogEntry) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	if _, ok := m.closed[org][r.Period]; ok {
		return ErrAlreadyClosed
	}
	b, err := json.Marshal(r)
	if err != nil {
		return err
	}
	if m.closed[org] == nil {
		m.closed[org] = map[string]frozen{}
	}
	m.closed[org][r.Period] = frozen{b, r.Rate}
	m.log[org] = append(m.log[org], e)
	return nil
}

func (m *Mem) Reopen(_ context.Context, org, period string, e LogEntry) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	if _, ok := m.closed[org][period]; !ok {
		return ErrNotClosed
	}
	delete(m.closed[org], period)
	m.log[org] = append(m.log[org], e)
	return nil
}

func (m *Mem) Log(_ context.Context, org string) ([]LogEntry, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	out := append([]LogEntry{}, m.log[org]...)
	sort.SliceStable(out, func(i, j int) bool { return out[i].At.After(out[j].At) })
	return out, nil
}
