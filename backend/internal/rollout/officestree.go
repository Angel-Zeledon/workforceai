package rollout

import (
	"context"

	"aiworkforce/backend/internal/offices"
)

// OfficesTree reads the org chart (the offices model) for the waves, the annual budget and the approval plazos: it implements
// rollout.Tree, procurement.Tree and approvalsla.Tree.
type OfficesTree struct{ Svc *offices.Service }

func (t *OfficesTree) Model(ctx context.Context, org string) *offices.Model {
	m, err := t.Svc.Model(ctx, org)
	if err != nil {
		return nil
	}
	return m
}

func (t *OfficesTree) Dept(ctx context.Context, org, id string) (string, string, bool) {
	m := t.Model(ctx, org)
	if m == nil {
		return "", "", false
	}
	o, ok := m.Office(id)
	if !ok {
		return "", "", false
	}
	if o.General {
		return o.Name, "", true
	}
	return o.Name, m.ParentOf(id), true
}

// Parent makes the tree the one the annual budget follows (procurement.Tree).
func (t *OfficesTree) Parent(ctx context.Context, org, dept string) (string, bool) {
	_, parent, ok := t.Dept(ctx, org, dept)
	return parent, ok && dept != offices.GeneralID
}

// Chain is the department and the ones above it, nearest first (approvalsla.Tree).
func (t *OfficesTree) Chain(ctx context.Context, org, dept string) []string {
	var out []string
	for cur, guard := dept, 0; cur != "" && guard < 64; guard++ {
		out = append(out, cur)
		_, parent, ok := t.Dept(ctx, org, cur)
		if !ok {
			break
		}
		cur = parent
	}
	return out
}

// Exists reports whether the department exists (approvalsla.Tree).
func (t *OfficesTree) Exists(ctx context.Context, org, dept string) bool {
	_, _, ok := t.Dept(ctx, org, dept)
	return ok && dept != offices.GeneralID
}

func (t *OfficesTree) HasLeader(ctx context.Context, org, id string) bool {
	m := t.Model(ctx, org)
	return m != nil && len(m.NamedLeaders(id)) > 0
}

func (t *OfficesTree) Offices(ctx context.Context, org, person string) []string {
	m := t.Model(ctx, org)
	if m == nil {
		return nil
	}
	var out []string
	for _, o := range m.OfficesOf(person) {
		if o != offices.GeneralID {
			out = append(out, o)
		}
	}
	return out
}

func (t *OfficesTree) Direction(ctx context.Context, org, person string) bool {
	m := t.Model(ctx, org)
	if m == nil {
		return false
	}
	p, ok := m.Person(person)
	return ok && p.Admin
}
