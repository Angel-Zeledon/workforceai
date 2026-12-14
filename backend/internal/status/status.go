// Package status serves the public status page (/estado): the live health of the app, the API, the agent runtime and the
// database, plus the incidents the platform's operator publishes. It is public and shows no internal detail: a component is
// "operational", "degraded" or "down", never an error text, host name or version.
package status

import (
	"context"
	"errors"
	"sort"
	"strings"
	"sync"
	"time"
)

// States of a component and of the whole.
const (
	Operational = "operational"
	Degraded    = "degraded"
	Down        = "down"
)

var (
	impacts = map[string]bool{"minor": true, "major": true, "critical": true, "maintenance": true}
	states  = map[string]bool{"investigating": true, "identified": true, "monitoring": true, "resolved": true}
)

// ErrInvalid and ErrNotFound are the only errors callers need to tell apart.
var (
	ErrInvalid  = errors.New("status: invalid incident")
	ErrNotFound = errors.New("status: incident not found")
)

// Incident is one published incident or maintenance window.
type Incident struct {
	ID         string     `json:"id"`
	Title      string     `json:"title"`
	Body       string     `json:"body"`
	Impact     string     `json:"impact"`
	State      string     `json:"state"`
	Components []string   `json:"components"`
	StartedAt  time.Time  `json:"started_at"`
	UpdatedAt  time.Time  `json:"updated_at"`
	ResolvedAt *time.Time `json:"resolved_at,omitempty"`
}

// Store is the persistence port (memory for tests, Postgres in production).
type Store interface {
	Create(ctx context.Context, in Incident) error
	Update(ctx context.Context, id, state, body string, at time.Time) (Incident, error) // ErrNotFound
	List(ctx context.Context, since time.Time, limit int) ([]Incident, error)           // newest first
}

// Component is one line of the page.
type Component struct {
	ID    string `json:"id"`
	Name  string `json:"name"`
	State string `json:"state"`
}

// Probe answers nil when the component works. It must be cheap.
type Probe struct {
	ID, Name string
	Check    func(ctx context.Context) error
}

// Snapshot is what GET /status returns.
type Snapshot struct {
	UpdatedAt  time.Time   `json:"updated_at"`
	Overall    string      `json:"overall"`
	Components []Component `json:"components"`
	Incidents  []Incident  `json:"incidents"`
}

// Service answers the page. The probes are cached for TTL so a crowd of visitors (or a loop) cannot load the database.
type Service struct {
	Store  Store
	Probes []Probe
	TTL    time.Duration // default 30 s
	Window time.Duration // how far back resolved incidents are listed (default 90 days)
	Now    func() time.Time

	mu    sync.Mutex
	at    time.Time
	cache []Component
}

func (s *Service) now() time.Time {
	if s.Now != nil {
		return s.Now().UTC()
	}
	return time.Now().UTC()
}

func (s *Service) components(ctx context.Context) []Component {
	ttl := s.TTL
	if ttl <= 0 {
		ttl = 30 * time.Second
	}
	s.mu.Lock()
	defer s.mu.Unlock()
	if s.cache != nil && s.now().Sub(s.at) < ttl {
		return s.cache
	}
	out := make([]Component, len(s.Probes))
	var wg sync.WaitGroup
	for i, p := range s.Probes {
		wg.Add(1)
		go func(i int, p Probe) {
			defer wg.Done()
			c, cancel := context.WithTimeout(ctx, 2*time.Second)
			defer cancel()
			st := Operational
			if p.Check != nil && p.Check(c) != nil {
				st = Down
			}
			out[i] = Component{ID: p.ID, Name: p.Name, State: st}
		}(i, p)
	}
	wg.Wait()
	s.cache, s.at = out, s.now()
	return out
}

// Snapshot builds the page: probes (cached), then the incidents. An open major or critical incident that names a
// component degrades it even when its probe is green, so the page never says "operational" while the operator says otherwise.
func (s *Service) Snapshot(ctx context.Context) Snapshot {
	comps := append([]Component(nil), s.components(ctx)...)
	var incs []Incident
	if s.Store != nil {
		w := s.Window
		if w <= 0 {
			w = 90 * 24 * time.Hour
		}
		incs, _ = s.Store.List(ctx, s.now().Add(-w), 50)
	}
	if incs == nil {
		incs = []Incident{}
	}
	for _, in := range incs {
		if in.State == "resolved" || in.Impact == "maintenance" || in.Impact == "minor" {
			continue
		}
		for i := range comps {
			for _, id := range in.Components {
				if comps[i].ID == id && comps[i].State == Operational {
					comps[i].State = Degraded
				}
			}
		}
	}
	overall := Operational
	for _, c := range comps {
		switch {
		case c.State == Down:
			overall = Down
		case c.State == Degraded && overall == Operational:
			overall = Degraded
		}
	}
	return Snapshot{UpdatedAt: s.now(), Overall: overall, Components: comps, Incidents: incs}
}

// Open publishes an incident. Components are component ids (may be empty for a general notice).
func (s *Service) Open(ctx context.Context, id, title, body, impact string, components []string) (Incident, error) {
	title, body, impact = strings.TrimSpace(title), strings.TrimSpace(body), strings.TrimSpace(impact)
	if impact == "" {
		impact = "minor"
	}
	if id == "" || title == "" || len(title) > 160 || len(body) > 2000 || !impacts[impact] {
		return Incident{}, ErrInvalid
	}
	known := map[string]bool{}
	for _, p := range s.Probes {
		known[p.ID] = true
	}
	for _, c := range components {
		if !known[c] {
			return Incident{}, ErrInvalid
		}
	}
	now := s.now()
	in := Incident{ID: id, Title: title, Body: body, Impact: impact, State: "investigating", Components: append([]string{}, components...), StartedAt: now, UpdatedAt: now}
	return in, s.Store.Create(ctx, in)
}

// Progress moves an incident to a new state with a public note; "resolved" closes it.
func (s *Service) Progress(ctx context.Context, id, state, body string) (Incident, error) {
	if !states[state] || len(body) > 2000 {
		return Incident{}, ErrInvalid
	}
	return s.Store.Update(ctx, id, state, strings.TrimSpace(body), s.now())
}

// Mem is the in-memory Store used by tests and the open demo.
type Mem struct {
	mu  sync.Mutex
	Set map[string]Incident
}

func (m *Mem) Create(_ context.Context, in Incident) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	if m.Set == nil {
		m.Set = map[string]Incident{}
	}
	if _, ok := m.Set[in.ID]; ok {
		return ErrInvalid
	}
	m.Set[in.ID] = in
	return nil
}

func (m *Mem) Update(_ context.Context, id, state, body string, at time.Time) (Incident, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	in, ok := m.Set[id]
	if !ok {
		return Incident{}, ErrNotFound
	}
	in.State, in.UpdatedAt = state, at
	if body != "" {
		in.Body = body
	}
	if state == "resolved" {
		in.ResolvedAt = &at
	}
	m.Set[id] = in
	return in, nil
}

func (m *Mem) List(_ context.Context, since time.Time, limit int) ([]Incident, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	var out []Incident
	for _, in := range m.Set {
		if in.State != "resolved" || !in.StartedAt.Before(since) {
			out = append(out, in)
		}
	}
	sort.Slice(out, func(i, j int) bool { return out[i].StartedAt.After(out[j].StartedAt) })
	if limit > 0 && len(out) > limit {
		out = out[:limit]
	}
	return out, nil
}
