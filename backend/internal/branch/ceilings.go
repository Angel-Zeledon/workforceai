package branch

import (
	"context"
	"strings"
	"time"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/offices"
	"aiworkforce/backend/internal/roles"
)

// Inherited autonomy ceilings: the highest autonomy level an agent may have is capped by its department and by every
// department above it; the strictest ceiling along the path wins (and the specialty's and the position's still apply
// on top: application.PositionLimitsFunc). The ceiling an agent chose for itself is never touched by a MOVE or by a
// ceiling that is later raised; a ceiling that is lowered (or a move under a stricter one) puts the agents above it down
// to it, audited, because the runtime only checks a ceiling when a level is chosen.

const ceilingTTL = 5 * time.Second

// ceilings reads the ceilings of the organization (a few seconds old at most: the budget guard asks on every call).
func (s *Service) ceilings(ctx context.Context, org string) (map[string]string, error) {
	s.cmu.Lock()
	if at, ok := s.ceilAt[org]; ok && time.Since(at) < ceilingTTL {
		v := s.ceilVal[org]
		s.cmu.Unlock()
		return v, nil
	}
	s.cmu.Unlock()
	v, err := s.cfg.Store.Ceilings(ctx, org)
	if err != nil {
		return nil, err
	}
	s.cmu.Lock()
	s.ceilAt[org], s.ceilVal[org] = time.Now(), v
	s.cmu.Unlock()
	return v, nil
}

func (s *Service) forgetCeilings(org string) {
	s.cmu.Lock()
	delete(s.ceilAt, org)
	s.cmu.Unlock()
}

// CeilingFor is the strictest ceiling the departments of the agent set ("" = none). An error means "unknown": the
// callers that protect something fail closed.
func (s *Service) CeilingFor(ctx context.Context, org, agentID string) (string, error) {
	m, err := s.cfg.Offices.Model(ctx, org)
	if err != nil {
		return "", err
	}
	office := m.Agent(agentID).OfficeID
	if office == "" || office == offices.GeneralID {
		return "", nil
	}
	ceil, err := s.ceilings(ctx, org)
	if err != nil {
		return "", err
	}
	return treeOf(m).EffectiveCeiling(ceil, office), nil
}

// CeilingView is what a department has and what it inherits.
type CeilingView struct {
	Office    Ref    `json:"office"`
	Own       string `json:"own"`       // set by this department ("" = none)
	Inherited string `json:"inherited"` // the strictest of the departments above
	Effective string `json:"effective"` // the strictest of both
	// By names the department that sets the effective ceiling.
	By       Ref  `json:"by"`
	CanSet   bool `json:"can_set"`
	CanLoose bool `json:"can_loosen"` // only the direction raises or removes a ceiling
}

// Ceiling returns the ceiling of a department.
func (s *Service) Ceiling(ctx context.Context, a Actor, id string) (CeilingView, error) {
	org := s.org(ctx)
	m, err := s.cfg.Offices.Model(ctx, org)
	if err != nil {
		return CeilingView{}, err
	}
	o, err := visibleOffice(m, a.viewer(), id)
	if err != nil || o.General {
		return CeilingView{}, notFound("department")
	}
	ceil, err := s.ceilings(ctx, org)
	if err != nil {
		return CeilingView{}, err
	}
	t := treeOf(m)
	v := CeilingView{Office: Ref{ID: id, Name: o.Name, Path: o.Path}, Own: ceil[id], Inherited: t.CeilingAbove(ceil, id)}
	v.Effective = Strictest(v.Own, v.Inherited)
	for _, n := range t.Chain(id) {
		if ceil[n] != "" && ceil[n] == v.Effective {
			v.By = Ref{ID: n, Name: s.nameOf(m, n)}
			break
		}
	}
	v.CanSet = a.Open || a.Admin || m.CanManage(a.viewer(), id)
	v.CanLoose = a.Open || a.Admin
	return v, nil
}

// CeilingResult is what setting a ceiling did (or would do, in a dry run).
type CeilingResult struct {
	View    CeilingView   `json:"view"`
	Lowered []LevelChange `json:"lowered"`
	Applied bool          `json:"applied"`
}

// SetCeiling sets (level "" removes) the autonomy ceiling of a department. The direction sets and removes any; the
// leader of the department or of one above it only lowers (a leader never loosens what the direction put). A ceiling
// above the one the departments above already set would change nothing and is refused, so what is shown is what holds.
func (s *Service) SetCeiling(ctx context.Context, a Actor, id, level string, dryRun bool) (CeilingResult, error) {
	if err := person(a); err != nil {
		return CeilingResult{}, err
	}
	org := s.org(ctx)
	ctx = application.WithOrg(ctx, org)
	level = strings.TrimSpace(level)
	if level != "" && roles.AutonomyRank(level) == 0 {
		return CeilingResult{}, invalid("ceiling_invalid", "unknown autonomy level")
	}
	s.mu.Lock()
	defer s.mu.Unlock()
	m, err := s.cfg.Offices.Fresh(ctx, org)
	if err != nil {
		return CeilingResult{}, err
	}
	o, err := visibleOffice(m, a.viewer(), id)
	if err != nil || o.General {
		return CeilingResult{}, notFound("department")
	}
	v := a.viewer()
	if !a.Open && !a.Admin && !m.CanManage(v, id) {
		return CeilingResult{}, forbidden("not_your_branch", "only the leader of the department or of one above it, or the direction, sets its ceiling")
	}
	s.forgetCeilings(org)
	ceil, err := s.cfg.Store.Ceilings(ctx, org)
	if err != nil {
		return CeilingResult{}, err
	}
	t := treeOf(m)
	cur := ceil[id]
	if !a.Open && !a.Admin {
		if level == "" || (cur != "" && roles.AutonomyRank(level) > roles.AutonomyRank(cur)) {
			return CeilingResult{}, forbidden("only_down", "only the direction can raise or remove a ceiling; a leader can only lower it")
		}
	}
	if above := t.CeilingAbove(ceil, id); level != "" && above != "" && roles.AutonomyRank(level) > roles.AutonomyRank(above) {
		return CeilingResult{}, conflict("above_inherited", "a department above already limits autonomy to a lower level; a ceiling cannot loosen it")
	}
	next := map[string]string{}
	for k, x := range ceil {
		next[k] = x
	}
	if level == "" {
		delete(next, id)
	} else {
		next[id] = level
	}
	res := CeilingResult{Lowered: []LevelChange{}}
	lowered, err := s.levelsOver(ctx, org, m, t, next, t.Branch(id))
	if err != nil {
		return res, err
	}
	res.Lowered = lowered
	if dryRun {
		res.View, err = s.viewWith(m, t, next, id, a)
		return res, err
	}
	if err := s.cfg.Store.SetCeiling(ctx, org, id, level, a.UserID); err != nil {
		return res, err
	}
	s.forgetCeilings(org)
	n := s.settle(ctx, org, a, lowered)
	s.audit(ctx, org, a, "branch.ceiling_set", id, map[string]any{"from": cur, "to": level, "levels_lowered": n, "departments": len(t.Branch(id))})
	res.Applied = true
	res.View, err = s.viewWith(m, t, next, id, a)
	return res, err
}

func (s *Service) viewWith(m *offices.Model, t Tree, ceil map[string]string, id string, a Actor) (CeilingView, error) {
	o, _ := m.Office(id)
	v := CeilingView{Office: Ref{ID: id, Name: o.Name, Path: o.Path}, Own: ceil[id], Inherited: t.CeilingAbove(ceil, id)}
	v.Effective = Strictest(v.Own, v.Inherited)
	for _, n := range t.Chain(id) {
		if ceil[n] != "" && ceil[n] == v.Effective {
			v.By = Ref{ID: n, Name: s.nameOf(m, n)}
			break
		}
	}
	v.CanSet = a.Open || a.Admin || m.CanManage(a.viewer(), id)
	v.CanLoose = a.Open || a.Admin
	return v, nil
}

// levelsOver lists the agents of the given departments whose level is above the ceiling their department has under the
// given ceilings.
func (s *Service) levelsOver(ctx context.Context, org string, m *offices.Model, t Tree, ceil map[string]string, depts []string) ([]LevelChange, error) {
	out := []LevelChange{}
	if s.cfg.Agents == nil {
		return out, nil
	}
	list, err := s.cfg.Agents.ListAgents(ctx, org)
	if err != nil {
		return out, err
	}
	byID := map[string]domain.Agent{}
	for _, ag := range list {
		byID[ag.ID] = ag
	}
	in := set(depts)
	for _, ref := range s.agentsIn(m, in) {
		ag, ok := byID[ref.ID]
		if !ok {
			continue
		}
		c := t.EffectiveCeiling(ceil, m.Agent(ref.ID).OfficeID)
		if c != "" && roles.AutonomyRank(ag.Autonomy) > roles.AutonomyRank(c) {
			out = append(out, LevelChange{AgentID: ref.ID, Name: ref.Name, From: ag.Autonomy, To: c})
		}
	}
	return out, nil
}

// settle puts the agents down to their ceiling (through the trust ladder, which audits each change) and returns how many
// it could. One that cannot be written is still held back when a level is chosen: nothing fails the caller.
func (s *Service) settle(ctx context.Context, org string, a Actor, changes []LevelChange) int {
	n := 0
	for _, c := range changes {
		if err := s.cfg.Agents.SetLevel(ctx, org, c.AgentID, c.To, a.UserID); err == nil {
			n++
		}
	}
	return n
}

// settleBranch lowers the agents of the branch that are over the ceiling their department has now (after a move).
func (s *Service) settleBranch(ctx context.Context, org string, a Actor, id string) int {
	if s.cfg.Agents == nil {
		return 0
	}
	m, err := s.cfg.Offices.Fresh(ctx, org)
	if err != nil {
		return 0
	}
	s.forgetCeilings(org)
	ceil, err := s.cfg.Store.Ceilings(ctx, org)
	if err != nil {
		return 0
	}
	t := treeOf(m)
	over, err := s.levelsOver(ctx, org, m, t, ceil, t.Branch(id))
	if err != nil {
		return 0
	}
	return s.settle(ctx, org, a, over)
}
