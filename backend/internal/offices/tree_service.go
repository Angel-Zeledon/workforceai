package offices

import (
	"context"
	"fmt"

	"aiworkforce/backend/internal/domain"
)

// DepartmentParent returns the department above a department ("" = top level or unknown).
func (m *Model) DepartmentParent(dept string) string { return m.dparent[dept] }

// CheckCreateUnder says whether the viewer may create a sub-department under parent ("" or General = top level, which
// only the direction does) and whether the tree has room for one more level. It does not create anything.
func (s *Service) CheckCreateUnder(ctx context.Context, org string, v Viewer, parent string) error {
	m, err := s.fresh(ctx, org)
	if err != nil {
		return err
	}
	if parent == "" || parent == GeneralID {
		if !v.Admin {
			return forbidden("only an admin creates a department of the first level")
		}
		return nil
	}
	if _, ok := m.Office(parent); !ok {
		if !v.Admin {
			return forbidden("only an admin creates it")
		}
		return nil
	}
	if !m.CanManage(v, parent) {
		return forbidden("only the leader of the department or an admin creates a sub-department")
	}
	if m.Depth(parent) >= MaxTreeDepth {
		return invalid("the departments cannot go deeper than %d levels", MaxTreeDepth)
	}
	return nil
}

// CheckMove says whether the viewer may move the department id (with everything under it) under newParent ("" or
// General = the top level). A reorganization needs authority over BOTH ends: an admin, or the leader of a department
// that holds the place it leaves and the place it goes to (the common ancestor), never the leader of the moved one
// alone. An open department does not move under a private one: its history would be sealed from those who could read
// it. It does not move anything.
func (s *Service) CheckMove(ctx context.Context, org string, v Viewer, id, newParent string) error {
	if newParent == GeneralID {
		newParent = ""
	}
	m, err := s.fresh(ctx, org)
	if err != nil {
		return err
	}
	if _, ok := m.Office(id); !ok && !v.Admin {
		return forbidden("only an admin moves a department")
	}
	if newParent == id || m.IsAncestor(id, newParent) {
		return invalid("a department cannot move under itself or under one of its own")
	}
	if !v.Admin {
		from := m.DepartmentParent(id)
		if from == "" || newParent == "" || !m.CanManage(v, from) || !m.CanManage(v, newParent) {
			return forbidden("a reorganization needs the leader of the department that holds both places, or an admin")
		}
	}
	if newParent != "" {
		if _, ok := m.Office(newParent); ok && m.OwnVisibility(id) == Open && (m.OwnVisibility(newParent) == Private || m.PrivateAbove(newParent) != "") {
			return fmt.Errorf("%w: an open department cannot move under a private one; close it first (its history becomes sealed)", domain.ErrConflict)
		}
	}
	return nil
}

// AuditMove records a reorganization of the tree: where the department was and where it went.
func (s *Service) AuditMove(ctx context.Context, org string, v Viewer, id, from, to string) {
	s.audit(ctx, org, v, "office.moved", id, map[string]any{"from_parent": from, "to_parent": to})
	s.invalidate(org)
}
