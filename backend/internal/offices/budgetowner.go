package offices

import (
	"context"
	"sort"
	"strings"
	"sync"
)

// The budget owner of a department (delegation of authority): whoever answers for the spend charged to it. An approval
// that a rule sends to "the budget owner of the agent's department" goes to them; a department without one has its
// leader as budget owner. Set by the direction (owner and administrators).

// BudgetOwnerStore persists the budget owner of each department.
type BudgetOwnerStore interface {
	ListBudgetOwners(ctx context.Context, org string) (map[string]string, error) // department -> person
	SetBudgetOwner(ctx context.Context, org, dept, user, by string) error
	ClearBudgetOwner(ctx context.Context, org, dept string) error
}

// MemBudgetOwners is the in-memory store.
type MemBudgetOwners struct {
	mu sync.Mutex
	m  map[string]map[string]string
}

// NewMemBudgetOwners builds an empty store.
func NewMemBudgetOwners() *MemBudgetOwners { return &MemBudgetOwners{m: map[string]map[string]string{}} }

func (s *MemBudgetOwners) ListBudgetOwners(_ context.Context, org string) (map[string]string, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	out := map[string]string{}
	for k, v := range s.m[org] {
		out[k] = v
	}
	return out, nil
}

func (s *MemBudgetOwners) SetBudgetOwner(_ context.Context, org, dept, user, _ string) error {
	s.mu.Lock()
	defer s.mu.Unlock()
	if s.m[org] == nil {
		s.m[org] = map[string]string{}
	}
	s.m[org][dept] = user
	return nil
}

func (s *MemBudgetOwners) ClearBudgetOwner(_ context.Context, org, dept string) error {
	s.mu.Lock()
	defer s.mu.Unlock()
	delete(s.m[org], dept)
	return nil
}

// BudgetOwnerRow is one department with its budget owner, for the rules screen.
type BudgetOwnerRow struct {
	DepartmentID   string `json:"department_id"`
	DepartmentName string `json:"department_name"`
	ParentID       string `json:"parent_id,omitempty"`
	// OwnerID is who was set ("" = none: the leader is the budget owner). EffectiveID is who decides in the end.
	OwnerID       string `json:"owner_id"`
	OwnerName     string `json:"owner_name,omitempty"`
	EffectiveID   string `json:"effective_id,omitempty"`
	EffectiveName string `json:"effective_name,omitempty"`
}

// BudgetOwners returns the budget owner of each department (the stored ones; the rest have their leader).
func (s *Service) BudgetOwners(ctx context.Context, org string) (map[string]string, error) {
	if s == nil || s.cfg.BudgetOwners == nil {
		return nil, nil
	}
	return s.cfg.BudgetOwners.ListBudgetOwners(ctx, org)
}

// BudgetOwnerRows lists every department with who answers for its budget.
func (s *Service) BudgetOwnerRows(ctx context.Context, org string) ([]BudgetOwnerRow, error) {
	m, err := s.Model(ctx, org)
	if err != nil {
		return nil, err
	}
	set, err := s.BudgetOwners(ctx, org)
	if err != nil {
		return nil, err
	}
	name := func(id string) string {
		if p, ok := m.Person(id); ok {
			return p.Name
		}
		return ""
	}
	var out []BudgetOwnerRow
	for _, d := range m.Departments() {
		r := BudgetOwnerRow{DepartmentID: d.ID, DepartmentName: d.Name, ParentID: d.ParentID}
		if u := set[d.ID]; u != "" {
			if _, ok := m.Person(u); ok {
				r.OwnerID, r.OwnerName = u, name(u)
			}
		}
		r.EffectiveID = r.OwnerID
		if r.EffectiveID == "" {
			if l := m.businessLeads(d.ID); len(l) > 0 {
				r.EffectiveID = l[0]
			}
		}
		r.EffectiveName = name(r.EffectiveID)
		out = append(out, r)
	}
	sort.Slice(out, func(i, j int) bool { return strings.ToLower(out[i].DepartmentName) < strings.ToLower(out[j].DepartmentName) })
	return out, nil
}

// SetBudgetOwner names the budget owner of a department (user "" clears it: the leader answers again). The person must
// belong to the organization and the department must exist. Audited.
func (s *Service) SetBudgetOwner(ctx context.Context, org string, by Viewer, dept, user string) error {
	if s.cfg.BudgetOwners == nil {
		return invalid("budget owners are not available")
	}
	if !by.Admin {
		return forbidden("only the direction names the budget owner of a department")
	}
	m, err := s.Model(ctx, org)
	if err != nil {
		return err
	}
	found := false
	for _, d := range m.Departments() {
		found = found || d.ID == dept
	}
	if !found {
		return invalid("unknown department")
	}
	if user == "" {
		if err := s.cfg.BudgetOwners.ClearBudgetOwner(ctx, org, dept); err != nil {
			return err
		}
		s.audit(ctx, org, by, "office.budget_owner_cleared", dept, nil)
		return nil
	}
	if _, ok := m.Person(user); !ok {
		return invalid("the budget owner must be a member of the organization")
	}
	if err := s.cfg.BudgetOwners.SetBudgetOwner(ctx, org, dept, user, by.UserID); err != nil {
		return err
	}
	s.audit(ctx, org, by, "office.budget_owner_set", dept, map[string]any{"owner": user})
	return nil
}
