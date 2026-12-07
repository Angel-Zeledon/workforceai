package offices

import (
	"context"
	"fmt"
	"slices"
	"sort"
	"time"

	"aiworkforce/backend/internal/domain"
)

// The person who answers for an agent (Agent 365 / Entra Agent ID: "who is responsible for this agent?"). It is not
// the owner of agent_access (who may use the agent): this one is always a person, is set when the agent is hired and
// changes only by the direction or by the leader of the agent's office. It is computed against the people and offices
// of today: when the person leaves the company, stops leading the office or is removed from it, the agent is shown as
// "without a responsible" (Unowned) until somebody assigns another.

// Responsible is the stored responsible of one agent. Lead says the person led the office (or was an admin) when they
// were assigned: losing that leadership leaves the agent without a responsible, while a plain member keeps it for as
// long as they are in the office.
type Responsible struct {
	AgentID    string    `json:"agent_id"`
	UserID     string    `json:"user_id"`
	Lead       bool      `json:"lead"`
	AssignedBy string    `json:"assigned_by"`
	AssignedAt time.Time `json:"assigned_at"`
}

// ResponsibleState is the responsible of an agent as the model computes it.
type ResponsibleState struct {
	UserID   string `json:"user_id"`  // "" when nobody answers for it
	Missing  bool   `json:"missing"`  // it has none
	Previous string `json:"previous"` // who it had (when Missing)
	Implicit bool   `json:"implicit"` // never set: the leader of the office answers by default
	// Deputy (P8): the person it had left the company or the office, so the leader of the office answers meanwhile
	// (UserID is the leader, Previous who it had). The direction is told until somebody confirms or picks another.
	Deputy bool `json:"deputy"`
}

func (m *Model) setResponsible(rows []Responsible) {
	m.resp = map[string]Responsible{}
	for _, r := range rows {
		m.resp[r.AgentID] = r
	}
}

// validResponsible reports whether the person may answer for an agent of the office today.
func (m *Model) validResponsible(r Responsible, office string) bool {
	p, ok := m.people[r.UserID]
	if !ok {
		return false // left the company
	}
	if p.Admin {
		return true
	}
	if office == GeneralID {
		return false // General is answered for by the direction
	}
	if r.Lead {
		return m.IsLead(r.UserID, office)
	}
	return m.IsMember(r.UserID, office)
}

// ResponsibleOf is the person who answers for an agent today.
func (m *Model) ResponsibleOf(agentID string) ResponsibleState {
	office := m.Agent(agentID).OfficeID
	r, ok := m.resp[agentID]
	if !ok {
		// an agent created by another path: the leader of its office (the admins when it has none) answers
		if o, ok := m.byID[office]; ok && len(o.Leads) > 0 {
			return ResponsibleState{UserID: o.Leads[0], Implicit: true}
		}
		return ResponsibleState{Missing: true}
	}
	if m.validResponsible(r, office) {
		return ResponsibleState{UserID: r.UserID}
	}
	// the deputy: a real leader of the office takes over (never in General, never the person who just left, never
	// the admins an office without a leader falls back to: then it stays "without a responsible")
	if _, ok := m.byID[office]; ok && office != GeneralID {
		for _, l := range keys(m.lead[office]) {
			if _, known := m.people[l]; known && l != r.UserID {
				return ResponsibleState{UserID: l, Deputy: true, Previous: r.UserID}
			}
		}
	}
	return ResponsibleState{Missing: true, Previous: r.UserID}
}

// UnownedAgent is an agent without a responsible.
type UnownedAgent struct {
	AgentID  string `json:"agent_id"`
	Name     string `json:"name"`
	OfficeID string `json:"office_id"`
	Previous string `json:"previous"`
	// Deputy: the leader of the office answers for it meanwhile (P8); only the direction is told about these.
	Deputy bool `json:"deputy"`
	// Now is who answers for it at this moment (the deputy), "" when nobody.
	Now string `json:"now"`
}

// Unowned lists the agents without a responsible that the viewer manages (the direction: all; a leader: their offices),
// and, for the direction, the ones a deputy answers for until somebody confirms them.
func (m *Model) Unowned(v Viewer) []UnownedAgent {
	out := []UnownedAgent{}
	for _, a := range m.agents {
		st := m.ResponsibleOf(a.ID)
		if !st.Missing && !(st.Deputy && v.Admin) {
			continue
		}
		office := m.Agent(a.ID).OfficeID
		if !m.CanManage(v, office) {
			continue
		}
		out = append(out, UnownedAgent{AgentID: a.ID, Name: a.Name, OfficeID: office, Previous: st.Previous, Deputy: st.Deputy, Now: st.UserID})
	}
	sort.Slice(out, func(i, j int) bool { return out[i].AgentID < out[j].AgentID })
	return out
}

// checkResponsible validates a person as the responsible of an agent of the office: a member of it, or the direction.
func (m *Model) checkResponsible(user, office string) (lead bool, err error) {
	p, ok := m.people[user]
	if !ok {
		return false, invalid("%s is not a member of the organization", user)
	}
	if p.Admin {
		return true, nil
	}
	if office == GeneralID {
		return false, invalid("the agents of General are answered for by the direction")
	}
	if !m.IsMember(user, office) {
		return false, invalid("the responsible must belong to the agent's office or be part of the direction")
	}
	return m.IsLead(user, office), nil
}

// DefaultResponsible is who answers for a new agent of the office when nobody was asked for: whoever hires it when
// they lead that office (or are an admin), else the leader of the office; in General, the direction.
func (m *Model) DefaultResponsible(v Viewer, office string) string {
	if office != GeneralID && m.IsLead(v.UserID, office) || v.Admin && (office == GeneralID || m.IsMember(v.UserID, office)) {
		return v.UserID
	}
	if o, ok := m.byID[office]; ok && len(o.Leads) > 0 {
		return o.Leads[0]
	}
	if len(m.admins) > 0 {
		return m.admins[0]
	}
	return v.UserID
}

// SetResponsible changes who answers for an agent. Only the direction and the leader of the agent's office do it; the
// new responsible belongs to that office or is part of the direction.
func (s *Service) SetResponsible(ctx context.Context, org string, v Viewer, agentID, user string) (ResponsibleState, error) {
	s.wmu.Lock()
	defer s.wmu.Unlock()
	m, err := s.fresh(ctx, org)
	if err != nil {
		return ResponsibleState{}, err
	}
	if !slices.ContainsFunc(m.Agents(), func(a AgentRef) bool { return a.ID == agentID }) {
		return ResponsibleState{}, fmt.Errorf("%w: agent %s", domain.ErrNotFound, agentID)
	}
	office := m.Agent(agentID).OfficeID
	if !m.CanManage(v, office) {
		return ResponsibleState{}, forbidden("only the direction or the leader of the agent's office changes who answers for it")
	}
	lead, err := m.checkResponsible(user, office)
	if err != nil {
		return ResponsibleState{}, err
	}
	from := m.ResponsibleOf(agentID)
	if err := s.cfg.Store.PutResponsible(ctx, org, Responsible{AgentID: agentID, UserID: user, Lead: lead, AssignedBy: v.UserID, AssignedAt: s.now()}); err != nil {
		return ResponsibleState{}, err
	}
	s.audit(ctx, org, v, "agent.responsible_changed", agentID, map[string]any{"to": user, "from": from.UserID, "previous": from.Previous})
	after, err := s.fresh(ctx, org)
	if err != nil {
		return ResponsibleState{}, err
	}
	return after.ResponsibleOf(agentID), nil
}

// AssignOnHire fixes who answers for a just hired agent: the one asked for ("" = the default, see DefaultResponsible).
// The hiring was already allowed by CheckHire; the person must still belong to the office.
func (s *Service) AssignOnHire(ctx context.Context, org string, v Viewer, agentID, officeID, requested string) (string, error) {
	s.wmu.Lock()
	defer s.wmu.Unlock()
	m, err := s.fresh(ctx, org)
	if err != nil {
		return "", err
	}
	if officeID == "" {
		officeID = GeneralID
	}
	user := requested
	if user == "" {
		user = m.DefaultResponsible(v, officeID)
	}
	lead, err := m.checkResponsible(user, officeID)
	if err != nil {
		if requested == "" {
			return "", nil // nobody in the directory can answer yet (a caller without a person): the default applies
		}
		return "", err
	}
	if err := s.cfg.Store.PutResponsible(ctx, org, Responsible{AgentID: agentID, UserID: user, Lead: lead, AssignedBy: v.UserID, AssignedAt: s.now()}); err != nil {
		return "", err
	}
	s.invalidate(org)
	s.audit(ctx, org, v, "agent.responsible_set", agentID, map[string]any{"user": user, "office": officeID})
	return user, nil
}

// CheckResponsibleFor validates a responsible asked for in a hire before anything is created ("" is always fine).
func (s *Service) CheckResponsibleFor(ctx context.Context, org, officeID, user string) error {
	if user == "" {
		return nil
	}
	m, err := s.fresh(ctx, org)
	if err != nil {
		return err
	}
	if officeID == "" {
		officeID = GeneralID
	}
	_, err = m.checkResponsible(user, officeID)
	return err
}

// UnownedFor lists the agents without a responsible that the viewer manages.
func (s *Service) UnownedFor(ctx context.Context, org string, v Viewer) ([]UnownedAgent, error) {
	m, err := s.Model(ctx, org)
	if err != nil {
		return nil, err
	}
	return m.Unowned(v), nil
}
