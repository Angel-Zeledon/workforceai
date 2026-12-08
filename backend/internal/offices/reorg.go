package offices

import (
	"context"
	"fmt"
	"slices"

	"aiworkforce/backend/internal/domain"
)

// Reorganisations (spec 2026-12-07, P9): the pieces of the offices model that move when an agent changes department or
// a department is merged into another. internal/reorg decides who may do it and in which order; the checks here are
// only the ones that keep the model consistent. Everything is audited by the caller (one entry per reorganisation).

// SetBaseOffice changes the base office of an agent in the offices model: the explicit owner (when the agent has one
// owned by an office) and the row that made it work for the new base office besides its own. The department of the
// org chart is changed by the caller (orgchart.AssignAgent): without an explicit row that is what decides.
func (s *Service) SetBaseOffice(ctx context.Context, org string, v Viewer, agentID, officeID string) error {
	s.wmu.Lock()
	defer s.wmu.Unlock()
	m, err := s.fresh(ctx, org)
	if err != nil {
		return err
	}
	if !slices.ContainsFunc(m.Agents(), func(a AgentRef) bool { return a.ID == agentID }) {
		return fmt.Errorf("%w: agent %s", domain.ErrNotFound, agentID)
	}
	if _, ok := m.Office(officeID); !ok {
		return fmt.Errorf("%w: office %s", domain.ErrNotFound, officeID)
	}
	cur := m.Agent(agentID)
	if cur.OwnerKind == OwnerPerson {
		return invalid("a personal agent works for its person only")
	}
	if row, ok := m.rows[agentID]; ok && row.OwnerKind == OwnerOffice {
		row.OwnerID, row.UpdatedBy, row.UpdatedAt = officeID, v.UserID, s.now()
		if err := s.cfg.Store.PutAgentAccess(ctx, org, row); err != nil {
			return err
		}
	}
	// it now works for this office as its own: the extra row (if any) says nothing any more
	rows, err := s.cfg.Store.ListAgentOffices(ctx, org)
	if err != nil {
		return err
	}
	if slices.ContainsFunc(rows, func(r AgentOffice) bool { return r.AgentID == agentID && r.OfficeID == officeID }) {
		if err := s.cfg.Store.DeleteAgentOffice(ctx, org, agentID, officeID); err != nil {
			return err
		}
	}
	s.invalidate(org)
	return nil
}

// Absorbed is what AbsorbOffice moved.
type Absorbed struct {
	Members int `json:"members"`
	Leaders int `json:"leaders"`
	Notes   int `json:"notes"`
	Homes   int `json:"homes"`  // personal agents whose home office is now the new one
	Extras  int `json:"extras"` // agents that also worked for the old office and now also work for the new one
}

// AbsorbOffice gives office `to` what office `from` had besides its agents: its members with the role they had (the
// leaders become leaders only when listed in keepLeads, else plain members; whoever already is in `to` keeps the
// higher of the two), its notes, the home office of the personal agents and the agents that also worked for it. Run
// it twice and the second run changes nothing.
func (s *Service) AbsorbOffice(ctx context.Context, org string, v Viewer, from, to string, keepLeads []string) (Absorbed, error) {
	var out Absorbed
	if from == GeneralID || to == GeneralID || from == to {
		return out, invalid("choose two different departments")
	}
	s.wmu.Lock()
	defer s.wmu.Unlock()
	m, err := s.fresh(ctx, org)
	if err != nil {
		return out, err
	}
	for _, id := range []string{from, to} {
		if _, ok := m.Office(id); !ok {
			return out, fmt.Errorf("%w: office %s", domain.ErrNotFound, id)
		}
	}
	members, err := s.cfg.Store.ListMembers(ctx, org)
	if err != nil {
		return out, err
	}
	now := s.now()
	here := map[string]MemberRow{}
	for _, r := range members {
		if r.OfficeID == to {
			here[r.UserID] = r
		}
	}
	for _, r := range members {
		if r.OfficeID != from {
			continue
		}
		if _, ok := m.Person(r.UserID); !ok {
			continue // left the company
		}
		role := RoleMember
		if r.Role == RoleLead && slices.Contains(keepLeads, r.UserID) {
			role = RoleLead
		}
		if cur, ok := here[r.UserID]; ok && (cur.Role == RoleLead || role == RoleMember) {
			continue // already in with a role at least as high
		}
		if err := s.cfg.Store.PutMember(ctx, org, MemberRow{OfficeID: to, UserID: r.UserID, Role: role, AddedBy: v.UserID, AddedAt: now}); err != nil {
			return out, err
		}
		out.Members++
		if role == RoleLead {
			out.Leaders++
		}
	}
	if out.Notes, err = s.cfg.Store.MoveNotes(ctx, org, from, to); err != nil {
		return out, err
	}
	access, err := s.cfg.Store.ListAgentAccess(ctx, org)
	if err != nil {
		return out, err
	}
	for _, a := range access {
		if a.OwnerKind == OwnerPerson && a.HomeOffice == from {
			a.HomeOffice, a.UpdatedBy, a.UpdatedAt = to, v.UserID, now
			if err := s.cfg.Store.PutAgentAccess(ctx, org, a); err != nil {
				return out, err
			}
			out.Homes++
		}
	}
	extras, err := s.cfg.Store.ListAgentOffices(ctx, org)
	if err != nil {
		return out, err
	}
	for _, x := range extras {
		if x.OfficeID != from {
			continue
		}
		if err := s.cfg.Store.DeleteAgentOffice(ctx, org, x.AgentID, from); err != nil {
			return out, err
		}
		if m.Agent(x.AgentID).OfficeID == to {
			continue // it works for `to` as its own
		}
		x.OfficeID = to
		if err := s.cfg.Store.PutAgentOffice(ctx, org, x); err != nil {
			return out, err
		}
		out.Extras++
	}
	s.invalidate(org)
	return out, nil
}

// NotesOf counts the notes of an office (memory notes written for it).
func (s *Service) NotesOf(ctx context.Context, org, officeID string) (int, error) {
	ns, err := s.cfg.Store.ListNotes(ctx, org, ScopeOffice, officeID)
	return len(ns), err
}
