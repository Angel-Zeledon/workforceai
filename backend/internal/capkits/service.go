package capkits

import (
	"context"
	"slices"
	"sort"
	"sync"
	"time"

)

// Scopes of a stored rule.
const (
	ScopeCompany = "company"
	scopeOffice  = "office:"
	scopeAgent   = "agent:"
)

// OfficeScope is the scope of a department.
func OfficeScope(office string) string { return scopeOffice + office }

// AgentScope is the scope of one agent (its own choices; they ride the configuration history, internal/agenthistory,
// so they are a draft until the agent is promoted).
func AgentScope(agent string) string { return scopeAgent + agent }

// Stored is a rule with who wrote it and when.
type Stored struct {
	Scope string    `json:"scope"`
	Rule  Rule      `json:"rule"`
	By    string    `json:"by"`
	At    time.Time `json:"at"`
}

// Store keeps the rules of every scope.
type Store interface {
	ListScope(ctx context.Context, org, scope string) ([]Stored, error)
	ListAll(ctx context.Context, org string) ([]Stored, error)
	Put(ctx context.Context, org string, s Stored) error
	Delete(ctx context.Context, org, scope string, ref Ref) error
}

// Directory says where an agent or a department sits in the tree.
type Directory interface {
	// OfficeChain is the departments above an office, from the company's General down to the office itself, as scopes.
	OfficeChain(ctx context.Context, org, office string) ([]Named, error)
	// AgentOffice is the department of an agent.
	AgentOffice(ctx context.Context, org, agentID string) (string, error)
}

// Named is a scope with its display name.
type Named struct{ ID, Name string }

// Config wires the service.
type Config struct {
	Store     Store
	Directory Directory
	Audit     func(ctx context.Context, org, actor, action, id string, details map[string]any)
	Now       func() time.Time
}

// Service applies the inheritance and keeps the rules.
type Service struct{ cfg Config }

// New builds the service.
func New(cfg Config) *Service { return &Service{cfg: cfg} }

func (s *Service) now() time.Time {
	if s.cfg.Now != nil {
		return s.cfg.Now().UTC()
	}
	return time.Now().UTC()
}

func (s *Service) audit(ctx context.Context, org, actor, action, id string, d map[string]any) {
	if s.cfg.Audit != nil {
		s.cfg.Audit(ctx, org, actor, action, id, d)
	}
}

func toRules(l []Stored) []Rule {
	out := make([]Rule, 0, len(l))
	for _, s := range l {
		out = append(out, s.Rule)
	}
	return out
}

// Layers are the layers above an office and the office itself, company first: what applies to everything in it.
func (s *Service) Layers(ctx context.Context, org, office string) ([]Layer, error) {
	co, err := s.cfg.Store.ListScope(ctx, org, ScopeCompany)
	if err != nil {
		return nil, err
	}
	layers := []Layer{{Scope: ScopeCompany, Name: "company", Rules: toRules(co)}}
	if office == "" || s.cfg.Directory == nil {
		return layers, nil
	}
	chain, err := s.cfg.Directory.OfficeChain(ctx, org, office)
	if err != nil {
		return nil, err
	}
	for _, n := range chain {
		l, err := s.cfg.Store.ListScope(ctx, org, OfficeScope(n.ID))
		if err != nil {
			return nil, err
		}
		layers = append(layers, Layer{Scope: OfficeScope(n.ID), Name: n.Name, Rules: toRules(l)})
	}
	return layers, nil
}

// AgentLayers are the layers that apply to an agent: its department's and the ones above, then its own choices.
func (s *Service) AgentLayers(ctx context.Context, org, agentID string) ([]Layer, error) {
	office := ""
	if s.cfg.Directory != nil {
		var err error
		if office, err = s.cfg.Directory.AgentOffice(ctx, org, agentID); err != nil {
			return nil, err
		}
	}
	layers, err := s.Layers(ctx, org, office)
	if err != nil {
		return nil, err
	}
	own, err := s.cfg.Store.ListScope(ctx, org, AgentScope(agentID))
	if err != nil {
		return nil, err
	}
	return append(layers, Layer{Scope: AgentScope(agentID), Name: "agent", Rules: toRules(own)}), nil
}

// ForAgent resolves the items of an agent.
func (s *Service) ForAgent(ctx context.Context, org, agentID string, items []Ref) ([]State, error) {
	layers, err := s.AgentLayers(ctx, org, agentID)
	if err != nil {
		return nil, err
	}
	return Resolve(items, layers), nil
}

// ForOffice resolves the items for a department (what an agent of it would get before its own choices).
func (s *Service) ForOffice(ctx context.Context, org, office string, items []Ref) ([]State, error) {
	layers, err := s.Layers(ctx, org, office)
	if err != nil {
		return nil, err
	}
	return Resolve(items, layers), nil
}

// SetScope writes a rule of the company (office = "" and agent = "") or of a department. The caller has checked that the
// person may manage that scope. A lock above can never be lifted from below, and a rule that turns an item on that a
// scope above locks is refused (CheckChange).
func (s *Service) SetScope(ctx context.Context, org, actor, scope string, r Rule) error {
	above, err := s.above(ctx, org, scope)
	if err != nil {
		return err
	}
	if err := CheckChange(above, r); err != nil {
		s.audit(ctx, org, actor, "capability.refused", scope, map[string]any{"item": r.Ref.Key(), "mode": r.Mode})
		return err
	}
	if len(r.Reason) > 300 {
		r.Reason = r.Reason[:300]
	}
	if err := s.cfg.Store.Put(ctx, org, Stored{Scope: scope, Rule: r, By: actor, At: s.now()}); err != nil {
		return err
	}
	s.audit(ctx, org, actor, "capability."+r.Mode, scope, map[string]any{"item": r.Ref.Key(), "reason": r.Reason})
	return nil
}

// ClearScope removes a rule of a scope (back to inheriting). A department cannot remove a lock of a scope above: that
// one is not its rule to remove.
func (s *Service) ClearScope(ctx context.Context, org, actor, scope string, ref Ref) error {
	if !ref.Valid() {
		return ErrInvalid
	}
	if err := s.cfg.Store.Delete(ctx, org, scope, ref); err != nil {
		return err
	}
	s.audit(ctx, org, actor, "capability.inherit", scope, map[string]any{"item": ref.Key()})
	return nil
}

// above are the layers above a scope.
func (s *Service) above(ctx context.Context, org, scope string) ([]Layer, error) {
	switch {
	case scope == ScopeCompany:
		return nil, nil
	case len(scope) > len(scopeOffice) && scope[:len(scopeOffice)] == scopeOffice:
		office := scope[len(scopeOffice):]
		layers, err := s.Layers(ctx, org, office)
		if err != nil {
			return nil, err
		}
		return layers[:len(layers)-1], nil // without the office itself
	case len(scope) > len(scopeAgent) && scope[:len(scopeAgent)] == scopeAgent:
		layers, err := s.AgentLayers(ctx, org, scope[len(scopeAgent):])
		if err != nil {
			return nil, err
		}
		return layers[:len(layers)-1], nil
	}
	return nil, ErrInvalid
}

// SetAgent writes one choice of an agent (mode off, on, or "" to go back to inheriting). It is a draft: the choice
// rides the agent's configuration history and reaches the people who use the agent only when the agent is promoted
// (internal/promotion); a stricter control, a lock of a department or the company, applies at once. An agent can never lock
// anything: ModeForbid is not an agent's to give.
func (s *Service) SetAgent(ctx context.Context, org, actor, agentID string, ref Ref, mode string) error {
	if mode == "" {
		return s.ClearScope(ctx, org, actor, AgentScope(agentID), ref)
	}
	if mode != ModeOff && mode != ModeOn {
		return ErrInvalid
	}
	return s.SetScope(ctx, org, actor, AgentScope(agentID), Rule{Ref: ref, Mode: mode})
}

// AgentChoices are the own choices of an agent as two lists of keys (what the configuration history keeps).
func (s *Service) AgentChoices(ctx context.Context, org, agentID string) (off, on []string, err error) {
	l, err := s.cfg.Store.ListScope(ctx, org, AgentScope(agentID))
	if err != nil {
		return nil, nil, err
	}
	for _, st := range l {
		switch st.Rule.Mode {
		case ModeOff:
			off = append(off, st.Rule.Ref.Key())
		case ModeOn:
			on = append(on, st.Rule.Ref.Key())
		}
	}
	sort.Strings(off)
	sort.Strings(on)
	return off, on, nil
}

// ReplaceAgentChoices sets the own choices of an agent to exactly these lists (a restore). Every choice is checked
// against what is locked above (a locked item is never turned on) and keys that name nothing are dropped.
func (s *Service) ReplaceAgentChoices(ctx context.Context, org, actor, agentID string, off, on []string) error {
	above, err := s.above(ctx, org, AgentScope(agentID))
	if err != nil {
		return err
	}
	want := map[string]Rule{}
	for _, k := range off {
		if r, ok := ParseRef(k); ok {
			want[k] = Rule{Ref: r, Mode: ModeOff}
		}
	}
	for _, k := range on {
		if r, ok := ParseRef(k); ok {
			if CheckChange(above, Rule{Ref: r, Mode: ModeOn}) != nil {
				continue // locked above: it stays off
			}
			want[k] = Rule{Ref: r, Mode: ModeOn}
		}
	}
	cur, err := s.cfg.Store.ListScope(ctx, org, AgentScope(agentID))
	if err != nil {
		return err
	}
	for _, c := range cur {
		if _, keep := want[c.Rule.Ref.Key()]; !keep {
			if err := s.cfg.Store.Delete(ctx, org, AgentScope(agentID), c.Rule.Ref); err != nil {
				return err
			}
		}
	}
	for _, r := range want {
		if err := s.cfg.Store.Put(ctx, org, Stored{Scope: AgentScope(agentID), Rule: r, By: actor, At: s.now()}); err != nil {
			return err
		}
	}
	s.audit(ctx, org, actor, "capability.agent_restored", agentID, map[string]any{"off": len(off), "on": len(on)})
	return nil
}

// Rules lists the stored rules of a scope.
func (s *Service) Rules(ctx context.Context, org, scope string) ([]Stored, error) {
	return s.cfg.Store.ListScope(ctx, org, scope)
}

// AllRules lists every stored rule of the company (the bulk view groups them by agent).
func (s *Service) AllRules(ctx context.Context, org string) ([]Stored, error) {
	return s.cfg.Store.ListAll(ctx, org)
}

// Blocked is what the runtime takes away from an agent: the keys of the items that are not enabled after every layer, with
// the scope that decided it.
// pinnedOff, when given, replaces the agent's own choices with the ones of the production snapshot (a draft choice
// reaches the people who use the agent only when it is promoted); what the company and the departments lock or turn
// off is always read live, because a stricter control never waits for a promotion.
func (s *Service) Blocked(ctx context.Context, org, agentID string, pinnedOff, pinnedOn []string, pinned bool) (map[string]string, error) {
	layers, err := s.AgentLayers(ctx, org, agentID)
	if err != nil {
		return nil, err
	}
	if pinned {
		own := Layer{Scope: AgentScope(agentID), Name: "agent"}
		for _, k := range pinnedOff {
			if r, ok := ParseRef(k); ok {
				own.Rules = append(own.Rules, Rule{Ref: r, Mode: ModeOff})
			}
		}
		for _, k := range pinnedOn {
			if r, ok := ParseRef(k); ok {
				own.Rules = append(own.Rules, Rule{Ref: r, Mode: ModeOn})
			}
		}
		layers[len(layers)-1] = own
	}
	// every ref any layer talks about
	var items []Ref
	for _, l := range layers {
		for _, r := range l.Rules {
			if !slices.Contains(items, r.Ref) {
				items = append(items, r.Ref)
			}
		}
	}
	return Disabled(Resolve(items, layers)), nil
}

// ---- in-memory store (tests and the demo) ----

// MemStore is the in-memory Store.
type MemStore struct {
	mu   sync.Mutex
	rows map[string][]Stored // org -> rows
}

// NewMemStore builds an empty MemStore.
func NewMemStore() *MemStore { return &MemStore{rows: map[string][]Stored{}} }

func (m *MemStore) ListScope(_ context.Context, org, scope string) ([]Stored, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	var out []Stored
	for _, r := range m.rows[org] {
		if r.Scope == scope {
			out = append(out, r)
		}
	}
	return out, nil
}

func (m *MemStore) ListAll(_ context.Context, org string) ([]Stored, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	return slices.Clone(m.rows[org]), nil
}

func (m *MemStore) Put(_ context.Context, org string, s Stored) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	for i, r := range m.rows[org] {
		if r.Scope == s.Scope && r.Rule.Ref == s.Rule.Ref {
			m.rows[org][i] = s
			return nil
		}
	}
	m.rows[org] = append(m.rows[org], s)
	return nil
}

func (m *MemStore) Delete(_ context.Context, org, scope string, ref Ref) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	rows := m.rows[org][:0]
	for _, r := range m.rows[org] {
		if !(r.Scope == scope && r.Rule.Ref == ref) {
			rows = append(rows, r)
		}
	}
	m.rows[org] = rows
	return nil
}
