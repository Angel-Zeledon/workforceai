package deptdefaults

import (
	"context"
	"fmt"
	"log/slog"
	"math"
	"strings"
	"time"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/offices"
	"aiworkforce/backend/internal/overrides"
	"aiworkforce/backend/internal/roles"
)

// Actor is the person asking. Admin: owner or administrator. Open: the demo without accounts.
type Actor struct {
	ID    string
	Admin bool
	Open  bool
}

// Agents is what the department needs of the agents: to read one and to give it a level (through the trust ladder:
// ceiling, controls and audit).
type Agents interface {
	GetAgent(ctx context.Context, org, id string) (domain.Agent, error)
	SetLevel(ctx context.Context, org, agentID, autonomy, actor string) error
}

// Config wires the service.
type Config struct {
	Store Store
	// Model is the offices model (departments, who leads them, the department of each agent).
	Model func(ctx context.Context, org string) (*offices.Model, error)
	// Overrides (optional) says which settings of an agent are its own: those are never touched by an inherited value.
	Overrides overrides.Store
	// Position (optional) gives the limits and the starting level of the position an agent holds.
	Position application.PositionLimitsFunc
	// CompanyLevel (optional) is the default autonomy level of the company ("" = none).
	CompanyLevel func(ctx context.Context, org string) string
	// AgentCap (optional) is the monthly cap an agent has now (its own and its position's; 0 = none), to count who a
	// new cap reaches.
	AgentCap func(ctx context.Context, org, agentID string) float64
	// Audit records every change (nil = none).
	Audit func(ctx context.Context, org, actor, action, id string, d map[string]any)
	OrgID string
	Now   func() time.Time
	Log   *slog.Logger
}

// Service is the department defaults use-case layer.
type Service struct {
	cfg    Config
	agents Agents
}

// New builds the service.
func New(cfg Config) *Service {
	if cfg.Log == nil {
		cfg.Log = slog.Default()
	}
	return &Service{cfg: cfg}
}

// SetAgents binds the agents (wiring: they exist after the departments).
func (s *Service) SetAgents(a Agents) { s.agents = a }

func (s *Service) org(ctx context.Context) string { return application.OrgFrom(ctx, s.cfg.OrgID) }

func (s *Service) now() time.Time {
	if s.cfg.Now != nil {
		return s.cfg.Now().UTC()
	}
	return time.Now().UTC()
}

func (s *Service) model(ctx context.Context, org string) (*offices.Model, error) {
	if s.cfg.Model == nil {
		return nil, forbidden("office_unavailable", "departments are not available")
	}
	m, err := s.cfg.Model(ctx, org)
	if err != nil || m == nil {
		return nil, forbidden("office_unavailable", "the departments cannot be read right now; try again")
	}
	return m, nil
}

// office loads a department the actor may look at: General is not a department, and a private one answers as if it did
// not exist to whoever is not a member (administrators included).
func (s *Service) office(ctx context.Context, org string, a Actor, officeID string) (*offices.Model, offices.Office, error) {
	m, err := s.model(ctx, org)
	if err != nil {
		return nil, offices.Office{}, err
	}
	o, ok := m.Office(officeID)
	if !ok || o.General {
		return nil, offices.Office{}, notFound("department not found")
	}
	if !a.Open && o.Visibility == offices.Private && !m.IsMember(a.ID, officeID) {
		return nil, offices.Office{}, notFound("department not found")
	}
	return m, o, nil
}

// View is the "Reglas del departamento" screen.
type View struct {
	OfficeID   string   `json:"office_id"`
	OfficeName string   `json:"office_name"`
	Defaults   Defaults `json:"defaults"`
	// ViewerLevel is "direction" or "leader"; a leader may only tighten (LowerOnly).
	ViewerLevel string `json:"viewer_level"`
	LowerOnly   bool   `json:"lower_only"`
	// CompanyLevel is the level the company starts agents with ("" = none): the bound a leader cannot pass when the
	// department has none of its own.
	CompanyLevel string `json:"company_level"`
	Agents       int    `json:"agents"`
}

// audience decides who the person is for the department: direction (everything) or its leader (tighten only).
func (s *Service) audience(m *offices.Model, a Actor, officeID string) (level string, err error) {
	switch {
	case a.Open || a.Admin:
		return "direction", nil
	case a.ID != "" && m.IsLead(a.ID, officeID):
		return "leader", nil
	}
	return "", forbidden("forbidden", "only the direction and the leader of the department see its rules")
}

func (s *Service) agentsOf(m *offices.Model, officeID string) []offices.AgentRef {
	var out []offices.AgentRef
	for _, a := range m.Agents() {
		if m.Agent(a.ID).OfficeID == officeID {
			out = append(out, a)
		}
	}
	return out
}

func (s *Service) companyLevel(ctx context.Context, org string) string {
	if s.cfg.CompanyLevel == nil {
		return ""
	}
	return s.cfg.CompanyLevel(ctx, org)
}

// Get is the screen of a department's rules.
func (s *Service) Get(ctx context.Context, a Actor, officeID string) (View, error) {
	org := s.org(ctx)
	m, o, err := s.office(ctx, org, a, officeID)
	if err != nil {
		return View{}, err
	}
	level, err := s.audience(m, a, officeID)
	if err != nil {
		return View{}, err
	}
	d, err := s.cfg.Store.Get(ctx, org, officeID)
	if err != nil {
		return View{}, err
	}
	d.OfficeID = officeID
	return View{OfficeID: officeID, OfficeName: o.Name, Defaults: d, ViewerLevel: level, LowerOnly: level == "leader",
		CompanyLevel: application.PlainLevel(s.companyLevel(ctx, org)), Agents: len(s.agentsOf(m, officeID))}, nil
}

// validate normalizes an input against the current defaults.
func (s *Service) validate(in Input, cur Defaults) (Defaults, error) {
	d := cur
	if in.DefaultLevel != nil {
		l := strings.TrimSpace(*in.DefaultLevel)
		if l != "" && roles.AutonomyRank(l) == 0 {
			return d, invalid("default_level_invalid", "unknown autonomy level")
		}
		d.DefaultLevel = l
	}
	if in.SpendCapUSD != nil {
		v := *in.SpendCapUSD
		if math.IsNaN(v) || math.IsInf(v, 0) || v < 0 || v > MaxSpendCapUSD {
			return d, invalid("spend_cap_invalid", "the monthly cap must be a positive amount (0 = no cap)")
		}
		d.SpendCapUSD = math.Round(v*100) / 100
	}
	if in.NothingLeaves != nil {
		d.NothingLeaves = *in.NothingLeaves
	}
	return d, nil
}

// tightenOnly refuses what loosens a rule: a leader lowers a level, sets or lowers a cap and turns the switch on, never
// the opposite.
func (s *Service) tightenOnly(ctx context.Context, org string, cur, next Defaults) error {
	err := forbidden("limits_only_down", "only the direction can loosen a rule of the department; a leader can only tighten it")
	if next.DefaultLevel != cur.DefaultLevel {
		bound := cur.DefaultLevel
		if bound == "" {
			bound = s.companyLevel(ctx, org)
		}
		if cur.DefaultLevel != "" && next.DefaultLevel == "" {
			return err
		}
		if bound != "" && roles.AutonomyRank(next.DefaultLevel) > roles.AutonomyRank(bound) {
			return err
		}
	}
	if next.SpendCapUSD != cur.SpendCapUSD && cur.SpendCapUSD > 0 && (next.SpendCapUSD == 0 || next.SpendCapUSD > cur.SpendCapUSD) {
		return err
	}
	if cur.NothingLeaves && !next.NothingLeaves {
		return err
	}
	return nil
}

// Fallback is the level an agent has when neither its position nor its department say anything: the company's default
// level or the default of its specialty.
func (s *Service) Fallback(ctx context.Context, org string, a domain.Agent) string {
	if c := s.companyLevel(ctx, org); c != "" {
		return c
	}
	if t, ok := roles.Get(a.Role); ok {
		return t.Autonomy.Default
	}
	return ""
}

// LevelBelowPosition is the level an agent inherits from its department, or from the company and its specialty when
// the department has none: what it would have if its position said nothing.
func (s *Service) LevelBelowPosition(ctx context.Context, org, officeID string, a domain.Agent) string {
	if d, err := s.cfg.Store.Get(ctx, org, officeID); err == nil && d.DefaultLevel != "" {
		return d.DefaultLevel
	}
	return s.Fallback(ctx, org, a)
}

// DefaultLevelFor is the starting level the department of an agent gives ("" = none). Used when somebody is hired.
func (s *Service) DefaultLevelFor(ctx context.Context, org, agentID string) string {
	m, err := s.model(ctx, org)
	if err != nil {
		return ""
	}
	d, err := s.cfg.Store.Get(ctx, org, m.Agent(agentID).OfficeID)
	if err != nil {
		return ""
	}
	return d.DefaultLevel
}

// ForAgent is the rules of the department of an agent (zero values for General or a department without rules).
func (s *Service) ForAgent(ctx context.Context, org, agentID string) (Defaults, error) {
	m, err := s.model(ctx, org)
	if err != nil {
		return Defaults{}, err
	}
	office := m.Agent(agentID).OfficeID
	if o, ok := m.Office(office); !ok || o.General {
		return Defaults{}, nil
	}
	return s.cfg.Store.Get(ctx, org, office)
}

// NothingLeaves reports whether the department of the agent requires a person's approval for everything that leaves.
// An error means "unknown": the caller fails towards a human.
func (s *Service) NothingLeaves(ctx context.Context, org, agentID string) (bool, error) {
	d, err := s.ForAgent(ctx, org, agentID)
	return d.NothingLeaves, err
}

// SpendCap is the monthly cap the department puts on each of its agents (0 = none).
func (s *Service) SpendCap(ctx context.Context, org, agentID string) (float64, error) {
	d, err := s.ForAgent(ctx, org, agentID)
	return d.SpendCapUSD, err
}

func money(v float64) string { return fmt.Sprintf("%.2f", v) }

// ceilingOf is the highest level the agent may reach: its specialty's and its position's, the strictest.
func (s *Service) ceilingOf(ctx context.Context, org string, ag domain.Agent, pos application.PositionLimits) string {
	return application.StrictestCeiling(roles.AutonomyCeiling(ag.Role), pos.AutonomyCeiling)
}

// plan says what a change of the defaults does to the agents of the department.
func (s *Service) plan(ctx context.Context, org string, m *offices.Model, officeID string, cur, next Defaults) overrides.Impact {
	imp := overrides.NewImpact()
	levelChanged := next.DefaultLevel != cur.DefaultLevel
	capChanged := next.SpendCapUSD != cur.SpendCapUSD && next.SpendCapUSD > 0
	strictOn := next.NothingLeaves && !cur.NothingLeaves
	if !levelChanged && !capChanged && !strictOn {
		return imp
	}
	for _, ref := range s.agentsOf(m, officeID) {
		name := ref.Name
		if name == "" {
			name = ref.ID
		}
		if strictOn {
			imp.Changing = append(imp.Changing, overrides.Change{AgentID: ref.ID, Name: name, Setting: "nothing_leaves", From: "off", To: "on"})
		}
		if capChanged && s.cfg.AgentCap != nil {
			if now := s.cfg.AgentCap(ctx, org, ref.ID); now == 0 || now > next.SpendCapUSD {
				imp.Changing = append(imp.Changing, overrides.Change{AgentID: ref.ID, Name: name, Setting: "spend_cap", From: money(now), To: money(next.SpendCapUSD), Reason: overrides.ReasonLimit})
			}
		}
		if !levelChanged || s.agents == nil {
			continue
		}
		ag, err := s.agents.GetAgent(ctx, org, ref.ID)
		if err != nil {
			continue
		}
		var pos application.PositionLimits
		if s.cfg.Position != nil {
			if pos, err = s.cfg.Position(ctx, org, ref.ID); err != nil {
				continue // an unreadable position: nothing is changed on a guess
			}
		}
		if pos.DefaultLevel != "" { // the position is more specific
			imp.Kept = append(imp.Kept, overrides.Kept{AgentID: ref.ID, Name: name, Setting: overrides.SettingLevel, Reason: overrides.ReasonPosition})
			continue
		}
		own := false
		if s.cfg.Overrides != nil {
			if set, err := s.cfg.Overrides.Of(ctx, org, ref.ID); err == nil {
				own = set[overrides.SettingLevel]
			} else {
				own = true // unknown: it is left alone
			}
		}
		old := cur.DefaultLevel
		if old == "" {
			old = s.Fallback(ctx, org, ag)
		}
		if own || (old != "" && ag.Autonomy != old) { // an own value, or a legacy one set by hand before values were tracked
			imp.Kept = append(imp.Kept, overrides.Kept{AgentID: ref.ID, Name: name, Setting: overrides.SettingLevel, Reason: overrides.ReasonOwn})
			continue
		}
		target := next.DefaultLevel
		if target == "" {
			target = s.Fallback(ctx, org, ag)
		}
		if c := s.ceilingOf(ctx, org, ag, pos); target != "" && roles.AutonomyRank(target) > roles.AutonomyRank(c) {
			target = c
		}
		if target != "" && target != ag.Autonomy {
			imp.Changing = append(imp.Changing, overrides.Change{AgentID: ref.ID, Name: name, Setting: overrides.SettingLevel, From: ag.Autonomy, To: target})
		}
	}
	return imp
}

// Put changes the rules of a department. The direction sets anything; a leader only tightens. The agents that inherit a
// changed starting level follow it, the ones with an own value (or whose position has its own) keep theirs. With dryRun
// nothing is saved: the screen shows the impact first.
func (s *Service) Put(ctx context.Context, a Actor, officeID string, in Input, dryRun bool) (Defaults, overrides.Impact, error) {
	org := s.org(ctx)
	if !a.Open && application.PersonID(a.ID) == "" {
		return Defaults{}, overrides.Impact{}, forbidden("humans_only", "only a person changes the rules of a department")
	}
	m, _, err := s.office(ctx, org, a, officeID)
	if err != nil {
		return Defaults{}, overrides.Impact{}, err
	}
	level, err := s.audience(m, a, officeID)
	if err != nil {
		return Defaults{}, overrides.Impact{}, err
	}
	cur, err := s.cfg.Store.Get(ctx, org, officeID)
	if err != nil {
		return Defaults{}, overrides.Impact{}, err
	}
	cur.OfficeID = officeID
	next, err := s.validate(in, cur)
	if err != nil {
		return Defaults{}, overrides.Impact{}, err
	}
	if level == "leader" {
		if err := s.tightenOnly(ctx, org, cur, next); err != nil {
			return Defaults{}, overrides.Impact{}, err
		}
	}
	next.OfficeID, next.UpdatedBy, next.UpdatedAt = officeID, a.ID, s.now()
	imp := s.plan(ctx, org, m, officeID, cur, next)
	if dryRun {
		return next, imp, nil
	}
	if err := s.cfg.Store.Put(ctx, org, next); err != nil {
		return Defaults{}, overrides.Impact{}, err
	}
	if s.cfg.Audit != nil {
		s.cfg.Audit(ctx, org, a.ID, "office.defaults_updated", officeID, map[string]any{
			"default_level": next.DefaultLevel, "spend_cap_usd": next.SpendCapUSD, "nothing_leaves": next.NothingLeaves,
			"from_default_level": cur.DefaultLevel, "from_spend_cap_usd": cur.SpendCapUSD, "from_nothing_leaves": cur.NothingLeaves,
			"agents_changing": imp.AgentsChanging(), "agents_kept": imp.AgentsKept()})
	}
	for _, c := range imp.Changing {
		if c.Setting != overrides.SettingLevel || s.agents == nil {
			continue
		}
		if err := s.agents.SetLevel(overrides.WithInherited(ctx), org, c.AgentID, c.To, a.ID); err != nil {
			s.cfg.Log.Warn("deptdefaults: level not applied", "agent", c.AgentID, "to", c.To, "err", err)
		}
	}
	return next, imp, nil
}
