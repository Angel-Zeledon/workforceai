package offices

import (
	"context"
	"errors"
	"time"

	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/policy"
)

// Guests (docs/auditoria-negocio/estructura-y-personas.md #8): an external or an auditor is in no department by default
// (not even General), leads nothing, administers nothing and sees only what was explicitly given to them: the offices
// they were put in and the agents shared with them. internal/membership decides the kind; the model applies it.

// Kinds of person that are guests.
const (
	KindExternal = "external"
	KindAuditor  = "auditor"
)

func isGuestKind(k string) bool { return k == KindExternal || k == KindAuditor }

// ProfileInfo is what the offices need to know of a person that is not a plain employee.
type ProfileInfo struct {
	Kind   string
	EndsAt *time.Time
}

// Guest reports whether the person is a guest (external or auditor).
func (m *Model) Guest(user string) bool { return m.guest[user] }

// KindOf returns the kind of a person ("" = employee or unknown).
func (m *Model) KindOf(user string) string { return m.people[user].Kind }

// sharedWith reports whether the agent was explicitly shared with the person.
func (m *Model) sharedWith(user, agentID string) bool {
	for _, s := range m.Agent(agentID).Shares {
		if s.UserID == user {
			return true
		}
	}
	return false
}

// applyProfiles drops the people whose access ended (they read as having left the organization: their agents pass to
// their office, nobody sees them as a member or a lead) and marks the kind of the others.
func applyProfiles(people []Person, profiles map[string]ProfileInfo, now time.Time) []Person {
	if len(profiles) == 0 {
		return people
	}
	out := make([]Person, 0, len(people))
	for _, p := range people {
		if pi, ok := profiles[p.UserID]; ok {
			if pi.EndsAt != nil && !now.Before(*pi.EndsAt) {
				continue
			}
			p.Kind = pi.Kind
		}
		out = append(out, p)
	}
	return out
}

// onlyWhoMayDecide keeps, among the people an approval would go to, the ones whose kind may decide it: a guest decides
// no approval, a contractor none about money (the same rule application.Approvals enforces when they try).
func (m *Model) onlyWhoMayDecide(users []string, a domain.Approval) []string {
	financial := policy.FinancialText(a.Action + " " + a.Title + " " + a.Details + " " + a.Tool)
	out := make([]string, 0, len(users))
	for _, u := range users {
		switch m.KindOf(u) {
		case KindExternal, KindAuditor:
			continue
		case "contractor":
			if financial {
				continue
			}
		}
		out = append(out, u)
	}
	return out
}

// The calls below are for internal/membership and the people the platform itself moves (a secondary department given by
// the leader of that department, a guest who loses their leads, an access that ended). The caller has already checked
// who may ask: they change memberships and nothing else.

// Join puts the person in the office with the role (an upsert).
func (s *Service) Join(ctx context.Context, org, by, office, user, role string) error {
	if office == GeneralID {
		return invalid("everybody is a member of General")
	}
	if role != RoleLead {
		role = RoleMember
	}
	s.wmu.Lock()
	defer s.wmu.Unlock()
	if err := s.cfg.Store.PutMember(ctx, org, MemberRow{OfficeID: office, UserID: user, Role: role, AddedBy: by, AddedAt: s.now()}); err != nil {
		return err
	}
	s.invalidate(org)
	s.audit(ctx, org, Viewer{UserID: by}, "office.member_set", office, map[string]any{"user": user, "role": role})
	return nil
}

// Leave takes the person out of the office (no error when they were not in it).
func (s *Service) Leave(ctx context.Context, org, office, user string) error {
	s.wmu.Lock()
	defer s.wmu.Unlock()
	if err := s.cfg.Store.DeleteMember(ctx, org, office, user); err != nil && !errors.Is(err, domain.ErrNotFound) {
		return err
	}
	s.invalidate(org)
	return nil
}

// DemoteLeads turns every lead role of the person into a plain membership.
func (s *Service) DemoteLeads(ctx context.Context, org, user string) error {
	s.wmu.Lock()
	defer s.wmu.Unlock()
	ms, err := s.cfg.Store.ListMembers(ctx, org)
	if err != nil {
		return err
	}
	for _, m := range ms {
		if m.UserID == user && m.Role == RoleLead {
			m.Role = RoleMember
			if err := s.cfg.Store.PutMember(ctx, org, m); err != nil {
				return err
			}
		}
	}
	s.invalidate(org)
	return nil
}

// DropMemberships takes the person out of every office and returns how many.
func (s *Service) DropMemberships(ctx context.Context, org, user string) (int, error) {
	s.wmu.Lock()
	defer s.wmu.Unlock()
	ms, err := s.cfg.Store.ListMembers(ctx, org)
	if err != nil {
		return 0, err
	}
	n := 0
	for _, m := range ms {
		if m.UserID != user {
			continue
		}
		if err := s.cfg.Store.DeleteMember(ctx, org, m.OfficeID, user); err != nil && !errors.Is(err, domain.ErrNotFound) {
			return n, err
		}
		n++
	}
	s.invalidate(org)
	return n, nil
}

// SetStructure installs what internal/membership and internal/projectteams tell the model (the kinds and end dates of
// people, who may use which agent through a team). Call it before serving.
func (s *Service) SetStructure(profiles func(ctx context.Context, org string) (map[string]ProfileInfo, error), teamUse func(ctx context.Context, org string) ([]TeamUse, error)) {
	s.cfg.Profiles, s.cfg.TeamUse = profiles, teamUse
}

// loadProfiles reads the kinds through the optional Config.Profiles.
func (s *Service) loadProfiles(ctx context.Context, org string, people []Person) ([]Person, error) {
	if s.cfg.Profiles == nil {
		return people, nil
	}
	pr, err := s.cfg.Profiles(ctx, org)
	if err != nil {
		return nil, err
	}
	return applyProfiles(people, pr, s.now()), nil
}

// TeamUse is the right of a person to use an agent through a project team (internal/projectteams): it lasts until the
// team ends or the person leaves it, whichever comes first.
type TeamUse struct {
	AgentID string
	UserID  string
	Until   time.Time
}

// usesViaTeam reports whether the viewer may use the agent through an active project team. It reads the clock, so the
// right ends with the team even before the model is rebuilt.
func (m *Model) usesViaTeam(user, agentID string) bool {
	until, ok := m.teamUse[agentID][user]
	return ok && time.Now().Before(until)
}

func (m *Model) setTeamUse(grants []TeamUse) {
	m.teamUse = map[string]map[string]time.Time{}
	for _, g := range grants {
		if m.teamUse[g.AgentID] == nil {
			m.teamUse[g.AgentID] = map[string]time.Time{}
		}
		if cur, ok := m.teamUse[g.AgentID][g.UserID]; !ok || g.Until.After(cur) {
			m.teamUse[g.AgentID][g.UserID] = g.Until
		}
	}
}
