package dlp

import (
	"context"
	"crypto/rand"
	"encoding/hex"
	"fmt"
	"sort"
	"strings"
	"sync"
	"time"
	"unicode/utf8"

	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/offices"
)

// Store keeps the rules (memory, or Postgres: migration 1251).
type Store interface {
	ListRules(ctx context.Context, org string) ([]Rule, error)
	GetRule(ctx context.Context, org, id string) (Rule, bool, error)
	PutRule(ctx context.Context, org string, r Rule) error
	DeleteRule(ctx context.Context, org, id string) error
}

// Offices is what the service needs of the offices model (the department tree and where the agents work).
type Offices interface {
	Model(ctx context.Context, org string) (*offices.Model, error)
}

// Service resolves and edits the rules.
type Service struct {
	Store   Store
	Offices Offices
	Now     func() time.Time
	// Exists (optional) says whether a connection or an agent of the organization exists (scope "connection" or "agent").
	Exists func(ctx context.Context, org, scope, id string) bool
}

func (s *Service) now() time.Time {
	if s.Now != nil {
		return s.Now().UTC()
	}
	return time.Now().UTC()
}

func newID() string {
	b := make([]byte, 8)
	_, _ = rand.Read(b)
	return "dlp_" + hex.EncodeToString(b)
}

// Input is the editable part of a rule.
type Input struct {
	Scope     string   `json:"scope"`
	TargetID  string   `json:"target_id"`
	Direction string   `json:"direction"`
	Detectors []string `json:"detectors"`
	Keywords  []string `json:"keywords"`
	Action    string   `json:"action"`
	Note      string   `json:"note"`
}

func invalid(format string, a ...any) error {
	return fmt.Errorf("%w: %s", domain.ErrInvalid, fmt.Sprintf(format, a...))
}

// Clean validates and normalizes an input.
func (s *Service) Clean(ctx context.Context, org string, in Input) (Rule, error) {
	r := Rule{Scope: strings.TrimSpace(in.Scope), TargetID: strings.TrimSpace(in.TargetID),
		Direction: strings.TrimSpace(in.Direction), Action: strings.TrimSpace(in.Action), Note: strings.TrimSpace(in.Note)}
	switch r.Scope {
	case ScopeOffice, ScopeConnection, ScopeAgent:
	default:
		return Rule{}, invalid("scope must be office, connection or agent")
	}
	if r.TargetID == "" || utf8.RuneCountInString(r.TargetID) > 120 {
		return Rule{}, invalid("target_id is required")
	}
	switch r.Direction {
	case DirOut, DirIn, DirBoth:
	case "":
		r.Direction = DirBoth
	default:
		return Rule{}, invalid("direction must be out, in or both")
	}
	if r.Action == "" {
		r.Action = ActionBlock
	}
	if r.Action != ActionBlock && r.Action != ActionMask {
		return Rule{}, invalid("action must be block or mask")
	}
	if utf8.RuneCountInString(r.Note) > MaxNote {
		return Rule{}, invalid("note must be at most %d characters", MaxNote)
	}
	seen := map[string]bool{}
	for _, d := range in.Detectors {
		d = strings.ToLower(strings.TrimSpace(d))
		if !ValidDetector(d) {
			return Rule{}, invalid("unknown detector")
		}
		if !seen[d] {
			seen[d] = true
			r.Detectors = append(r.Detectors, d)
		}
	}
	if len(r.Detectors) == 0 {
		return Rule{}, invalid("choose at least one kind of data")
	}
	if seen[DetKeywords] {
		kw := map[string]bool{}
		for _, k := range in.Keywords {
			k = strings.Join(strings.Fields(k), " ")
			if n := utf8.RuneCountInString(k); n < MinKeyword || n > MaxKeyword {
				return Rule{}, invalid("each reserved word must have between %d and %d characters", MinKeyword, MaxKeyword)
			}
			if !kw[k] {
				kw[k] = true
				r.Keywords = append(r.Keywords, k)
			}
		}
		if len(r.Keywords) == 0 || len(r.Keywords) > MaxKeywords {
			return Rule{}, invalid("give between 1 and %d reserved words", MaxKeywords)
		}
	} else if len(in.Keywords) > 0 {
		return Rule{}, invalid("reserved words need the reserved words detector")
	}
	switch r.Scope {
	case ScopeOffice:
		m, err := s.Offices.Model(ctx, org)
		if err != nil {
			return Rule{}, err
		}
		if _, ok := m.Office(r.TargetID); !ok {
			return Rule{}, fmt.Errorf("%w: office", domain.ErrNotFound)
		}
	default:
		if s.Exists != nil && !s.Exists(ctx, org, r.Scope, r.TargetID) {
			return Rule{}, fmt.Errorf("%w: %s", domain.ErrNotFound, r.Scope)
		}
	}
	return r, nil
}

// Create stores a new rule.
func (s *Service) Create(ctx context.Context, org, actor string, in Input) (Rule, error) {
	r, err := s.Clean(ctx, org, in)
	if err != nil {
		return Rule{}, err
	}
	all, err := s.Store.ListRules(ctx, org)
	if err != nil {
		return Rule{}, err
	}
	n := 0
	for _, x := range all {
		if x.Scope == r.Scope && x.TargetID == r.TargetID {
			n++
		}
	}
	if n >= MaxRulesPerTarget {
		return Rule{}, invalid("too many rules for this target (max %d)", MaxRulesPerTarget)
	}
	r.ID, r.CreatedBy, r.CreatedAt, r.UpdatedAt = newID(), actor, s.now(), s.now()
	if err := s.Store.PutRule(ctx, org, r); err != nil {
		return Rule{}, err
	}
	return r, nil
}

// Update changes a rule. Scope and target are fixed: another target is another rule.
func (s *Service) Update(ctx context.Context, org, id string, in Input) (old, now Rule, err error) {
	cur, ok, err := s.Store.GetRule(ctx, org, id)
	if err != nil {
		return Rule{}, Rule{}, err
	}
	if !ok {
		return Rule{}, Rule{}, fmt.Errorf("%w: rule", domain.ErrNotFound)
	}
	in.Scope, in.TargetID = cur.Scope, cur.TargetID
	r, err := s.Clean(ctx, org, in)
	if err != nil {
		return Rule{}, Rule{}, err
	}
	r.ID, r.CreatedBy, r.CreatedAt, r.UpdatedAt = cur.ID, cur.CreatedBy, cur.CreatedAt, s.now()
	if err := s.Store.PutRule(ctx, org, r); err != nil {
		return Rule{}, Rule{}, err
	}
	return cur, r, nil
}

// Delete removes a rule and returns it (for the audit).
func (s *Service) Delete(ctx context.Context, org, id string) (Rule, error) {
	cur, ok, err := s.Store.GetRule(ctx, org, id)
	if err != nil {
		return Rule{}, err
	}
	if !ok {
		return Rule{}, fmt.Errorf("%w: rule", domain.ErrNotFound)
	}
	return cur, s.Store.DeleteRule(ctx, org, id)
}

// Get returns one rule.
func (s *Service) Get(ctx context.Context, org, id string) (Rule, error) {
	r, ok, err := s.Store.GetRule(ctx, org, id)
	if err != nil {
		return Rule{}, err
	}
	if !ok {
		return Rule{}, fmt.Errorf("%w: rule", domain.ErrNotFound)
	}
	return r, nil
}

// OfficeView is the rules of a department: its own and the ones it inherits from above.
type OfficeView struct {
	OfficeID   string `json:"office_id"`
	OfficeName string `json:"office_name"`
	Own        []Rule `json:"own"`
	Inherited  []Rule `json:"inherited"`
}

// ForOffice lists the rules of a department and the ones that come down to it from the departments above (and General).
func (s *Service) ForOffice(ctx context.Context, org, office string) (OfficeView, error) {
	m, err := s.Offices.Model(ctx, org)
	if err != nil {
		return OfficeView{}, err
	}
	o, ok := m.Office(office)
	if !ok {
		return OfficeView{}, fmt.Errorf("%w: office", domain.ErrNotFound)
	}
	all, err := s.Store.ListRules(ctx, org)
	if err != nil {
		return OfficeView{}, err
	}
	above := map[string]bool{}
	for _, a := range m.Ancestors(office) {
		above[a] = true
	}
	if office != offices.GeneralID {
		above[offices.GeneralID] = true
	}
	v := OfficeView{OfficeID: o.ID, OfficeName: o.Name, Own: []Rule{}, Inherited: []Rule{}}
	for _, r := range all {
		if r.Scope != ScopeOffice {
			continue
		}
		switch {
		case r.TargetID == office:
			r.Origin = o.Name
			v.Own = append(v.Own, r)
		case above[r.TargetID]:
			if oo, ok := m.Office(r.TargetID); ok {
				r.Origin = oo.Name
			}
			v.Inherited = append(v.Inherited, r)
		}
	}
	return v, nil
}

// ForTarget lists the rules written for one connection or one agent.
func (s *Service) ForTarget(ctx context.Context, org, scope, id string) ([]Rule, error) {
	all, err := s.Store.ListRules(ctx, org)
	if err != nil {
		return nil, err
	}
	out := []Rule{}
	for _, r := range all {
		if r.Scope == scope && r.TargetID == id {
			out = append(out, r)
		}
	}
	return out, nil
}

// For is every rule that applies to a call by the agent through the connection (whose department is connOffice, "" =
// General). The departments of the agent (its own and the ones that accepted it), their branches upward, General, the
// connection and the agent itself all count; the strictest wins when they are compiled. An error means the rules could
// not be read: the caller must refuse the call (fail closed).
func (s *Service) For(ctx context.Context, org, agentID, connectionID, connOffice string) ([]Rule, error) {
	all, err := s.Store.ListRules(ctx, org)
	if err != nil {
		return nil, err
	}
	if len(all) == 0 {
		return nil, nil
	}
	var m *offices.Model
	for _, r := range all {
		if r.Scope == ScopeOffice {
			if m, err = s.Offices.Model(ctx, org); err != nil {
				return nil, err
			}
			break
		}
	}
	offs := map[string]string{} // office id -> name
	if m != nil {
		add := func(id string) {
			if id == "" {
				id = offices.GeneralID
			}
			if _, done := offs[id]; done {
				return
			}
			name := id
			if o, ok := m.Office(id); ok {
				name = o.Name
			}
			offs[id] = name
			for _, a := range m.Ancestors(id) {
				if o, ok := m.Office(a); ok {
					offs[a] = o.Name
				} else {
					offs[a] = a
				}
			}
		}
		ea := m.Agent(agentID)
		add(ea.OfficeID)
		for _, x := range m.AgentOffices(agentID) {
			if x.Accepted() {
				add(x.OfficeID)
			}
		}
		add(connOffice)
		offs[offices.GeneralID] = "General"
	}
	var out []Rule
	for _, r := range all {
		switch r.Scope {
		case ScopeOffice:
			name, ok := offs[r.TargetID]
			if !ok {
				continue
			}
			r.Origin = name
		case ScopeConnection:
			if r.TargetID != connectionID {
				continue
			}
			r.Origin = "esta conexión"
		case ScopeAgent:
			if r.TargetID != agentID {
				continue
			}
			r.Origin = "este agente"
		default:
			continue
		}
		out = append(out, r)
	}
	sort.Slice(out, func(i, j int) bool { return out[i].ID < out[j].ID })
	return out, nil
}

// MemStore is the in-memory Store (tests and the demo without a database).
type MemStore struct {
	mu    sync.Mutex
	rules map[string]map[string]Rule
}

// NewMemStore builds an empty MemStore.
func NewMemStore() *MemStore { return &MemStore{rules: map[string]map[string]Rule{}} }

func (m *MemStore) ListRules(_ context.Context, org string) ([]Rule, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	out := make([]Rule, 0, len(m.rules[org]))
	for _, r := range m.rules[org] {
		out = append(out, r)
	}
	sort.Slice(out, func(i, j int) bool {
		return out[i].CreatedAt.Before(out[j].CreatedAt) || (out[i].CreatedAt.Equal(out[j].CreatedAt) && out[i].ID < out[j].ID)
	})
	return out, nil
}

func (m *MemStore) GetRule(_ context.Context, org, id string) (Rule, bool, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	r, ok := m.rules[org][id]
	return r, ok, nil
}

func (m *MemStore) PutRule(_ context.Context, org string, r Rule) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	if m.rules[org] == nil {
		m.rules[org] = map[string]Rule{}
	}
	m.rules[org][r.ID] = r
	return nil
}

func (m *MemStore) DeleteRule(_ context.Context, org, id string) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	delete(m.rules[org], id)
	return nil
}
