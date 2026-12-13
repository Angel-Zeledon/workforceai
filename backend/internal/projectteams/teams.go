// Package projectteams is "Equipos de proyecto": a team that cuts across departments (a launch, an audit, a migration)
// with its own members, its own agents, its own memory and an END DATE (docs/auditoria-negocio/estructura-y-personas.md #6).
//
// The rules that make it safe in a company of departments sealed from each other:
//   - Access is the union of explicit memberships, never implicit: being in a department puts nobody in a team, and a
//     team opens no department. A person is in the team because someone who leads it put them there.
//   - An agent joins a team only when the leader of the agent's own department (or an administrator) lends it: the team
//     never reaches into a department by itself, and the team's memory is the team's own, not the department's.
//   - The team ends on its end date (or when its leader closes it): from that second nobody reads its memory or uses its
//     agents, whatever was cached; Sweep then closes it for good. Leaving the team ends the access at once.
//
// Time is injected (Service.Now). Who is a person and who leads which department is asked through Hooks, so the
// package never imports the offices.
package projectteams

import (
	"context"
	"errors"
	"strings"
	"time"
	"unicode/utf8"

	"github.com/google/uuid"

	"aiworkforce/backend/internal/domain"
)

// Roles in a team.
const (
	RoleLead   = "lead"
	RoleMember = "member"
)

// Limits.
const (
	MaxName        = 120
	MaxDescription = 600
	MaxNote        = 4000
	MaxDays        = 730 // a project is for a time: two years at most in one go, renewed on purpose
	MaxMembers     = 200
	MaxAgents      = 50
)

// Error carries a stable code and a plain sentence (in Spanish) the screen can show as is.
type Error struct {
	Code string
	Msg  string
	Kind error
}

func (e *Error) Error() string { return e.Msg }
func (e *Error) Unwrap() error { return e.Kind }

func invalid(code, msg string) error { return &Error{Code: code, Msg: msg, Kind: domain.ErrInvalid} }
func forbidden(code, msg string) error {
	return &Error{Code: code, Msg: msg, Kind: domain.ErrForbidden}
}
func notFound() error {
	return &Error{Code: "not_found", Msg: "Ese equipo no existe.", Kind: domain.ErrNotFound}
}

// Is reports whether err is an *Error with the code.
func Is(err error, code string) bool {
	var e *Error
	return errors.As(err, &e) && e.Code == code
}

// Team is a project team.
type Team struct {
	ID          string     `json:"id"`
	Name        string     `json:"name"`
	Description string     `json:"description,omitempty"`
	OwnerID     string     `json:"owner_id"`
	StartsAt    time.Time  `json:"starts_at"`
	EndsAt      time.Time  `json:"ends_at"`
	ClosedAt    *time.Time `json:"closed_at,omitempty"`
	CreatedBy   string     `json:"created_by,omitempty"`
	CreatedAt   time.Time  `json:"created_at"`
}

// Active reports whether the team is alive at now: not closed and before its end date.
func (t Team) Active(now time.Time) bool { return t.ClosedAt == nil && now.Before(t.EndsAt) }

// Member is a person of a team.
type Member struct {
	TeamID  string    `json:"team_id"`
	UserID  string    `json:"user_id"`
	Role    string    `json:"role"`
	AddedBy string    `json:"added_by,omitempty"`
	AddedAt time.Time `json:"added_at"`
}

// AgentGrant is an agent lent to a team by the leader of its department.
type AgentGrant struct {
	TeamID    string    `json:"team_id"`
	AgentID   string    `json:"agent_id"`
	GrantedBy string    `json:"granted_by,omitempty"`
	GrantedAt time.Time `json:"granted_at"`
}

// Note is a memory of the team.
type Note struct {
	ID        string    `json:"id"`
	TeamID    string    `json:"team_id"`
	Text      string    `json:"text"`
	CreatedBy string    `json:"created_by,omitempty"`
	CreatedAt time.Time `json:"created_at"`
}

// Store is the persistence (memory for tests and the demo, Postgres in production).
type Store interface {
	CreateTeam(ctx context.Context, org string, t Team, lead Member) error
	GetTeam(ctx context.Context, org, id string) (Team, error)
	ListTeams(ctx context.Context, org string) ([]Team, error)
	// UpdateTeam writes the name, description, owner, end date and closed_at.
	UpdateTeam(ctx context.Context, org string, t Team) error

	PutMember(ctx context.Context, org string, m Member) error
	DeleteMember(ctx context.Context, org, team, user string) error
	// DeleteUserEverywhere takes a person out of every team (their access ended) and returns how many.
	DeleteUserEverywhere(ctx context.Context, org, user string) (int, error)
	ListMembers(ctx context.Context, org string) ([]Member, error)

	PutAgent(ctx context.Context, org string, g AgentGrant) error
	DeleteAgent(ctx context.Context, org, team, agent string) error
	ListAgents(ctx context.Context, org string) ([]AgentGrant, error)

	AddNote(ctx context.Context, org string, n Note) error
	ListNotes(ctx context.Context, org, team string) ([]Note, error)
}

// Hooks connect the rules to the rest of the product. Every one is optional.
type Hooks struct {
	// Kind is the kind of person ("" = employee): an external or an auditor can be put in a team, never lead or own one.
	Kind func(ctx context.Context, org, user string) (string, error)
	// IsMember says whether the person belongs to the organization.
	IsMember func(ctx context.Context, org, user string) bool
	// IsAdmin says whether the person is an owner or administrator of the platform.
	IsAdmin func(ctx context.Context, org, user string) bool
	// CanLendAgent says whether the person answers for the department the agent belongs to (its leader, or an admin).
	CanLendAgent func(ctx context.Context, org, user, agentID string) bool
	// Changed runs after anything that changes who may use what (the offices model drops its cache).
	Changed func(org string)
	// Audit records an event (metadata only).
	Audit func(ctx context.Context, org, actor, action, id string, details map[string]any)
}

// Service holds the rules.
type Service struct {
	Store Store
	Hooks Hooks
	Now   func() time.Time
}

func (s *Service) now() time.Time {
	if s.Now != nil {
		return s.Now().UTC()
	}
	return time.Now().UTC()
}

func (s *Service) audit(ctx context.Context, org, actor, action, id string, d map[string]any) {
	if s.Hooks.Audit != nil {
		s.Hooks.Audit(ctx, org, actor, action, id, d)
	}
}

func (s *Service) changed(org string) {
	if s.Hooks.Changed != nil {
		s.Hooks.Changed(org)
	}
}

func (s *Service) kind(ctx context.Context, org, user string) (string, error) {
	if s.Hooks.Kind == nil {
		return "", nil
	}
	return s.Hooks.Kind(ctx, org, user)
}

func isGuest(kind string) bool { return kind == "external" || kind == "auditor" }

func clean(s string, max int) string {
	s = strings.TrimSpace(s)
	if utf8.RuneCountInString(s) > max {
		s = string([]rune(s)[:max])
	}
	return s
}

// CreateInput is what the person who starts a team fills in.
type CreateInput struct {
	Name        string
	Description string
	EndsAt      time.Time
}

// Create starts a team: the person who creates it is its owner and its first leader. A guest cannot.
func (s *Service) Create(ctx context.Context, org, by string, in CreateInput) (Team, error) {
	name := clean(in.Name, MaxName)
	if name == "" {
		return Team{}, invalid("name_required", "Ponle un nombre al equipo.")
	}
	now := s.now()
	if !in.EndsAt.After(now) {
		return Team{}, invalid("end_required", "Indica hasta cuándo trabaja el equipo: tiene que ser una fecha futura.")
	}
	if in.EndsAt.After(now.AddDate(0, 0, MaxDays)) {
		return Team{}, invalid("end_far", "Un equipo de proyecto dura como máximo dos años; se renueva a propósito.")
	}
	k, err := s.kind(ctx, org, by)
	if err != nil {
		return Team{}, err
	}
	if isGuest(k) {
		return Team{}, forbidden("guest_cannot_lead", "Una persona externa o auditora no puede crear un equipo.")
	}
	t := Team{ID: uuid.NewString(), Name: name, Description: clean(in.Description, MaxDescription), OwnerID: by,
		StartsAt: now, EndsAt: in.EndsAt.UTC(), CreatedBy: by, CreatedAt: now}
	if err := s.Store.CreateTeam(ctx, org, t, Member{TeamID: t.ID, UserID: by, Role: RoleLead, AddedBy: by, AddedAt: now}); err != nil {
		return Team{}, err
	}
	s.audit(ctx, org, by, "team.created", t.ID, map[string]any{"ends_at": t.EndsAt.Format(time.RFC3339)})
	return t, nil
}

// leads reports whether the person leads the team or administers the platform (the structure: extend, close).
func (s *Service) leads(ctx context.Context, org, user, team string) (bool, error) {
	if s.Hooks.IsAdmin != nil && s.Hooks.IsAdmin(ctx, org, user) {
		return true, nil
	}
	return s.explicitLead(ctx, org, user, team)
}

// explicitLead reports whether the person was put in the team as its leader. An administrator manages the structure of
// a team but is not in it: they do not add people (themself included) and so never read what the team remembers.
func (s *Service) explicitLead(ctx context.Context, org, user, team string) (bool, error) {
	ms, err := s.Store.ListMembers(ctx, org)
	if err != nil {
		return false, err
	}
	for _, m := range ms {
		if m.TeamID == team && m.UserID == user && m.Role == RoleLead {
			return true, nil
		}
	}
	return false, nil
}

// Get returns a team for a person who is in it (or administers the platform); anyone else gets "not found". A team
// that ended answers the same to everybody but its leaders (they see it, for the record, and may extend it).
func (s *Service) Get(ctx context.Context, org, by, id string) (Team, error) {
	t, err := s.Store.GetTeam(ctx, org, id)
	if err != nil {
		return Team{}, err
	}
	if in, _ := s.IsActiveMember(ctx, org, by, id); in {
		return t, nil
	}
	if ok, _ := s.leads(ctx, org, by, id); ok {
		return t, nil
	}
	return Team{}, notFound()
}

// IsActiveMember reports whether the person is a member of the team right now: the team is alive and they are in it.
// It is the one question every access to a team asks.
func (s *Service) IsActiveMember(ctx context.Context, org, user, team string) (bool, error) {
	if user == "" {
		return false, nil
	}
	t, err := s.Store.GetTeam(ctx, org, team)
	if errors.Is(err, domain.ErrNotFound) {
		return false, nil
	}
	if err != nil {
		return false, err
	}
	if !t.Active(s.now()) {
		return false, nil
	}
	ms, err := s.Store.ListMembers(ctx, org)
	if err != nil {
		return false, err
	}
	for _, m := range ms {
		if m.TeamID == team && m.UserID == user {
			return true, nil
		}
	}
	return false, nil
}

// TeamView is a team with who is in it and its agents.
type TeamView struct {
	Team
	Active  bool         `json:"active"`
	Members []Member     `json:"members"`
	Agents  []AgentGrant `json:"agents"`
	Mine    string       `json:"mine,omitempty"` // the caller's role in it
}

// List returns the teams the person is in (alive ones first), with their members and agents. An administrator sees all.
func (s *Service) List(ctx context.Context, org, by string) ([]TeamView, error) {
	ts, err := s.Store.ListTeams(ctx, org)
	if err != nil {
		return nil, err
	}
	ms, err := s.Store.ListMembers(ctx, org)
	if err != nil {
		return nil, err
	}
	as, err := s.Store.ListAgents(ctx, org)
	if err != nil {
		return nil, err
	}
	admin := s.Hooks.IsAdmin != nil && s.Hooks.IsAdmin(ctx, org, by)
	now := s.now()
	var out, ended []TeamView
	for _, t := range ts {
		v := TeamView{Team: t, Active: t.Active(now), Members: []Member{}, Agents: []AgentGrant{}}
		for _, m := range ms {
			if m.TeamID == t.ID {
				v.Members = append(v.Members, m)
				if m.UserID == by {
					v.Mine = m.Role
				}
			}
		}
		if v.Mine == "" && !admin {
			continue
		}
		if v.Mine != RoleLead && !admin && !v.Active {
			continue // an ended team is for its leaders
		}
		for _, g := range as {
			if g.TeamID == t.ID {
				v.Agents = append(v.Agents, g)
			}
		}
		if v.Active {
			out = append(out, v)
		} else {
			ended = append(ended, v)
		}
	}
	return append(out, ended...), nil
}

// AddMember puts a person in the team (its leaders). A guest may be put in as a member: it is how an external gets what
// they were explicitly given, and nothing else; a guest never leads.
func (s *Service) AddMember(ctx context.Context, org, by, team, user, role string) (Member, error) {
	if role == "" {
		role = RoleMember
	}
	if role != RoleMember && role != RoleLead {
		return Member{}, invalid("role_invalid", "El cargo en el equipo es responsable o miembro.")
	}
	t, err := s.Store.GetTeam(ctx, org, team)
	if err != nil {
		return Member{}, notFoundIfMissing(err)
	}
	if ok, err := s.explicitLead(ctx, org, by, team); err != nil {
		return Member{}, err
	} else if !ok {
		return Member{}, notFound() // who is not in the team does not learn it exists
	}
	if !t.Active(s.now()) {
		return Member{}, invalid("team_ended", "El equipo ya terminó. Amplía su fecha de fin si hay que seguir.")
	}
	if s.Hooks.IsMember != nil && !s.Hooks.IsMember(ctx, org, user) {
		return Member{}, invalid("user_unknown", "Esa persona no es parte de la empresa.")
	}
	k, err := s.kind(ctx, org, user)
	if err != nil {
		return Member{}, err
	}
	if role == RoleLead && isGuest(k) {
		return Member{}, forbidden("guest_cannot_lead", "Una persona externa o auditora no puede ser responsable del equipo.")
	}
	ms, err := s.Store.ListMembers(ctx, org)
	if err != nil {
		return Member{}, err
	}
	n := 0
	for _, m := range ms {
		if m.TeamID == team {
			n++
		}
	}
	if n >= MaxMembers {
		return Member{}, invalid("too_many_members", "El equipo ya tiene el máximo de personas.")
	}
	m := Member{TeamID: team, UserID: user, Role: role, AddedBy: by, AddedAt: s.now()}
	if err := s.Store.PutMember(ctx, org, m); err != nil {
		return Member{}, err
	}
	s.changed(org)
	s.audit(ctx, org, by, "team.member_added", team, map[string]any{"user": user, "role": role})
	return m, nil
}

func notFoundIfMissing(err error) error {
	if errors.Is(err, domain.ErrNotFound) {
		return notFound()
	}
	return err
}

// RemoveMember takes a person out of the team (its leaders, or the person themself). The team never stays without a
// leader: the last one cannot leave while the team is alive. The access ends at once.
func (s *Service) RemoveMember(ctx context.Context, org, by, team, user string) error {
	t, err := s.Store.GetTeam(ctx, org, team)
	if err != nil {
		return notFoundIfMissing(err)
	}
	isLead, err := s.leads(ctx, org, by, team)
	if err != nil {
		return err
	}
	if !isLead && by != user {
		return notFound()
	}
	if t.Active(s.now()) {
		ms, err := s.Store.ListMembers(ctx, org)
		if err != nil {
			return err
		}
		leads, target := 0, false
		for _, m := range ms {
			if m.TeamID == team && m.Role == RoleLead {
				leads++
				target = target || m.UserID == user
			}
		}
		if target && leads <= 1 {
			return invalid("last_lead", "El equipo no puede quedarse sin responsable: nombra a otra persona antes.")
		}
	}
	if err := s.Store.DeleteMember(ctx, org, team, user); err != nil {
		return err
	}
	s.changed(org)
	s.audit(ctx, org, by, "team.member_removed", team, map[string]any{"user": user})
	return nil
}

// Extend moves the end date of the team (its leaders), also bringing back one that ended.
func (s *Service) Extend(ctx context.Context, org, by, team string, until time.Time) (Team, error) {
	t, err := s.Store.GetTeam(ctx, org, team)
	if err != nil {
		return Team{}, notFoundIfMissing(err)
	}
	if ok, err := s.leads(ctx, org, by, team); err != nil {
		return Team{}, err
	} else if !ok {
		return Team{}, notFound()
	}
	now := s.now()
	if !until.After(now) || until.After(now.AddDate(0, 0, MaxDays)) {
		return Team{}, invalid("end_invalid", "La fecha de fin tiene que ser futura y dentro de dos años.")
	}
	t.EndsAt, t.ClosedAt = until.UTC(), nil
	if err := s.Store.UpdateTeam(ctx, org, t); err != nil {
		return Team{}, err
	}
	s.changed(org)
	s.audit(ctx, org, by, "team.extended", team, map[string]any{"ends_at": t.EndsAt.Format(time.RFC3339)})
	return t, nil
}

// Close ends the team now (its leaders): nobody reads its memory or uses its agents from this second.
func (s *Service) Close(ctx context.Context, org, by, team string) (Team, error) {
	t, err := s.Store.GetTeam(ctx, org, team)
	if err != nil {
		return Team{}, notFoundIfMissing(err)
	}
	if ok, err := s.leads(ctx, org, by, team); err != nil {
		return Team{}, err
	} else if !ok {
		return Team{}, notFound()
	}
	now := s.now()
	t.ClosedAt = &now
	if err := s.Store.UpdateTeam(ctx, org, t); err != nil {
		return Team{}, err
	}
	s.changed(org)
	s.audit(ctx, org, by, "team.closed", team, nil)
	return t, nil
}

// LendAgent lends an agent to the team: only the person who answers for the agent's own department (or an administrator)
// may, whether or not they are in the team. The team does not reach into a department by itself.
func (s *Service) LendAgent(ctx context.Context, org, by, team, agentID string) (AgentGrant, error) {
	t, err := s.Store.GetTeam(ctx, org, team)
	if err != nil {
		return AgentGrant{}, notFoundIfMissing(err)
	}
	if !t.Active(s.now()) {
		return AgentGrant{}, invalid("team_ended", "El equipo ya terminó.")
	}
	if s.Hooks.CanLendAgent == nil || !s.Hooks.CanLendAgent(ctx, org, by, agentID) {
		return AgentGrant{}, forbidden("not_agent_owner", "Solo quien responde del departamento del agente puede prestarlo a un equipo.")
	}
	as, err := s.Store.ListAgents(ctx, org)
	if err != nil {
		return AgentGrant{}, err
	}
	n := 0
	for _, g := range as {
		if g.TeamID == team {
			n++
		}
	}
	if n >= MaxAgents {
		return AgentGrant{}, invalid("too_many_agents", "El equipo ya tiene el máximo de agentes.")
	}
	g := AgentGrant{TeamID: team, AgentID: agentID, GrantedBy: by, GrantedAt: s.now()}
	if err := s.Store.PutAgent(ctx, org, g); err != nil {
		return AgentGrant{}, err
	}
	s.changed(org)
	s.audit(ctx, org, by, "team.agent_lent", team, map[string]any{"agent": agentID})
	return g, nil
}

// RecallAgent takes an agent back from the team (who lent it, the leader of its department, an administrator, or the
// leaders of the team, who may give up what they were lent).
func (s *Service) RecallAgent(ctx context.Context, org, by, team, agentID string) error {
	if _, err := s.Store.GetTeam(ctx, org, team); err != nil {
		return notFoundIfMissing(err)
	}
	owner := s.Hooks.CanLendAgent != nil && s.Hooks.CanLendAgent(ctx, org, by, agentID)
	lead, err := s.leads(ctx, org, by, team)
	if err != nil {
		return err
	}
	if !owner && !lead {
		return notFound()
	}
	if err := s.Store.DeleteAgent(ctx, org, team, agentID); err != nil {
		return err
	}
	s.changed(org)
	s.audit(ctx, org, by, "team.agent_recalled", team, map[string]any{"agent": agentID})
	return nil
}

// AddNote writes a memory of the team (its active members only).
func (s *Service) AddNote(ctx context.Context, org, by, team, text string) (Note, error) {
	if in, err := s.IsActiveMember(ctx, org, by, team); err != nil {
		return Note{}, err
	} else if !in {
		return Note{}, notFound()
	}
	text = clean(text, MaxNote)
	if text == "" {
		return Note{}, invalid("note_empty", "Escribe qué quieres que recuerde el equipo.")
	}
	n := Note{ID: uuid.NewString(), TeamID: team, Text: text, CreatedBy: by, CreatedAt: s.now()}
	if err := s.Store.AddNote(ctx, org, n); err != nil {
		return Note{}, err
	}
	return n, nil
}

// Notes reads the memory of the team (its active members only: once the team ended, nobody).
func (s *Service) Notes(ctx context.Context, org, by, team string) ([]Note, error) {
	if in, err := s.IsActiveMember(ctx, org, by, team); err != nil {
		return nil, err
	} else if !in {
		return nil, notFound()
	}
	return s.Store.ListNotes(ctx, org, team)
}

// TeamUse is who may use which agent through a team, until when: what the offices model reads. Only the teams alive
// now and only their present members count, so the right ends with the team and with each person's membership.
func (s *Service) TeamUse(ctx context.Context, org string) ([]Use, error) {
	ts, err := s.Store.ListTeams(ctx, org)
	if err != nil {
		return nil, err
	}
	ms, err := s.Store.ListMembers(ctx, org)
	if err != nil {
		return nil, err
	}
	as, err := s.Store.ListAgents(ctx, org)
	if err != nil {
		return nil, err
	}
	now := s.now()
	alive := map[string]Team{}
	for _, t := range ts {
		if t.Active(now) {
			alive[t.ID] = t
		}
	}
	var out []Use
	for _, g := range as {
		t, ok := alive[g.TeamID]
		if !ok {
			continue
		}
		for _, m := range ms {
			if m.TeamID == g.TeamID {
				out = append(out, Use{AgentID: g.AgentID, UserID: m.UserID, Until: t.EndsAt})
			}
		}
	}
	return out, nil
}

// Use is the right of a person to use an agent through a team until the team ends.
type Use struct {
	AgentID string
	UserID  string
	Until   time.Time
}

// Sweep closes the teams whose end date passed and takes their lent agents back. It is idempotent. The access itself
// never waited for it: every check reads the end date.
func (s *Service) Sweep(ctx context.Context, org string) (int, error) {
	ts, err := s.Store.ListTeams(ctx, org)
	if err != nil {
		return 0, err
	}
	now := s.now()
	as, err := s.Store.ListAgents(ctx, org)
	if err != nil {
		return 0, err
	}
	closed := 0
	for _, t := range ts {
		if t.ClosedAt != nil || now.Before(t.EndsAt) {
			continue
		}
		t.ClosedAt = &now
		if err := s.Store.UpdateTeam(ctx, org, t); err != nil {
			return closed, err
		}
		for _, g := range as {
			if g.TeamID == t.ID {
				_ = s.Store.DeleteAgent(ctx, org, t.ID, g.AgentID)
			}
		}
		s.audit(ctx, org, "system", "team.ended", t.ID, nil)
		closed++
	}
	if closed > 0 {
		s.changed(org)
	}
	return closed, nil
}

// RemoveUserEverywhere takes a person out of every team (their access ended).
func (s *Service) RemoveUserEverywhere(ctx context.Context, org, user string) (int, error) {
	n, err := s.Store.DeleteUserEverywhere(ctx, org, user)
	if err == nil && n > 0 {
		s.changed(org)
	}
	return n, err
}
