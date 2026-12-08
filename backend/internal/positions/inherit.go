package positions

import (
	"context"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/overrides"
	"aiworkforce/backend/internal/roles"
)

// Values a position hands down to the agents that hold it (spec 2026-12-07, P6): the starting level and the tone. An
// agent FOLLOWS the position while the value is not its own: nobody set it just for this agent, and (for the agents
// from before own values were tracked) it still has what the position had. When the position changes the value, the
// followers change and the agents with an own value keep theirs. A limit (the ceiling) is different: it lowers
// everybody, own value or not.

// ToneReader is optionally implemented by AgentOps: the tone an agent has of its own ("" = none).
type ToneReader interface {
	AgentTone(ctx context.Context, org, agentID string) string
}

func (s *Service) own(ctx context.Context, org, agentID string) map[string]bool {
	if s.ovr == nil {
		return map[string]bool{}
	}
	set, err := s.ovr.Of(ctx, org, agentID)
	if err != nil {
		// unknown: everything is treated as its own, so nothing is changed on a guess
		return map[string]bool{overrides.SettingLevel: true, overrides.SettingTone: true}
	}
	return set
}

func (s *Service) levelBelow(ctx context.Context, org string, p Position, a domain.Agent) string {
	if s.below == nil {
		if t, ok := roles.Get(a.Role); ok {
			return t.Autonomy.Default
		}
		return ""
	}
	return s.below(ctx, org, p.OfficeID, a)
}

// agentImpact lists what the saved change does to the agents of the position and of the positions it cuts.
func (s *Service) agentImpact(ctx context.Context, org string, pl planned, after []Position) overrides.Impact {
	imp := overrides.NewImpact()
	if s.ops == nil {
		return imp
	}
	tones, _ := s.ops.(ToneReader)
	levelChanged, toneChanged := pl.p.DefaultLevel != pl.cur.DefaultLevel, pl.p.DefaultTone != pl.cur.DefaultTone
	ceilingChanged := pl.p.AutonomyCeiling != pl.cur.AutonomyCeiling
	seen := map[string]bool{}
	for _, pos := range after {
		if len(pos.Occupants) == 0 {
			continue
		}
		isMain := pos.ID == pl.p.ID
		cut := false
		for _, c := range pl.changed {
			cut = cut || c.ID == pos.ID
		}
		if !isMain && !cut {
			continue
		}
		lim := chainLimits(after, pos)
		for _, id := range pos.Occupants {
			if seen[id] {
				continue
			}
			seen[id] = true
			ag, err := s.ops.GetAgent(ctx, org, id)
			if err != nil {
				continue
			}
			name := ag.Name
			ceiling := application.StrictestCeiling(roles.AutonomyCeiling(ag.Role), lim.AutonomyCeiling)
			own := s.own(ctx, org, id)

			// level: a ceiling pushes down whoever is above it; otherwise a changed starting level reaches the followers
			switch {
			case roles.AutonomyRank(ag.Autonomy) > roles.AutonomyRank(ceiling):
				if isMain && !ceilingChanged && !cut {
					break // it was above its limit before this change: not caused by it
				}
				imp.Changing = append(imp.Changing, overrides.Change{AgentID: id, Name: name, Setting: overrides.SettingLevel, From: ag.Autonomy, To: ceiling, Reason: overrides.ReasonLimit})
			case isMain && levelChanged:
				oldInh, newInh := pl.cur.DefaultLevel, pl.p.DefaultLevel
				if oldInh == "" {
					oldInh = s.levelBelow(ctx, org, pl.p, ag)
				}
				if newInh == "" {
					newInh = s.levelBelow(ctx, org, pl.p, ag)
				}
				if newInh == oldInh {
					break
				}
				if own[overrides.SettingLevel] || (oldInh != "" && ag.Autonomy != oldInh) {
					imp.Kept = append(imp.Kept, overrides.Kept{AgentID: id, Name: name, Setting: overrides.SettingLevel, Reason: overrides.ReasonOwn})
					break
				}
				to := newInh
				if to != "" && roles.AutonomyRank(to) > roles.AutonomyRank(ceiling) {
					to = ceiling
				}
				if to != "" && to != ag.Autonomy {
					imp.Changing = append(imp.Changing, overrides.Change{AgentID: id, Name: name, Setting: overrides.SettingLevel, From: ag.Autonomy, To: to})
				}
			}

			// tone: only the position itself hands one down
			if isMain && toneChanged {
				cur := ""
				if tones != nil {
					cur = tones.AgentTone(ctx, org, id)
				}
				switch {
				case own[overrides.SettingTone] || (tones != nil && cur != "" && cur != pl.cur.DefaultTone):
					imp.Kept = append(imp.Kept, overrides.Kept{AgentID: id, Name: name, Setting: overrides.SettingTone, Reason: overrides.ReasonOwn})
				case cur != pl.p.DefaultTone:
					imp.Changing = append(imp.Changing, overrides.Change{AgentID: id, Name: name, Setting: overrides.SettingTone, From: cur, To: pl.p.DefaultTone})
				}
			}
		}
	}
	return imp
}

// followInherited gives the followers of a position the value it now hands down. The writes are marked as inherited:
// they are not own values of the agents.
func (s *Service) followInherited(ctx context.Context, org string, a Actor, pl planned, imp overrides.Impact) {
	if s.ops == nil {
		return
	}
	ictx := overrides.WithInherited(ctx)
	for _, c := range imp.Changing {
		if c.Reason == overrides.ReasonLimit {
			continue // settleAll already lowered it
		}
		switch c.Setting {
		case overrides.SettingLevel:
			if err := s.ops.SetLevel(ictx, org, c.AgentID, c.To, a.ID); err != nil {
				s.cfg.Log.Warn("positions: inherited level not applied", "agent", c.AgentID, "to", c.To, "err", err)
				continue
			}
		case overrides.SettingTone:
			if err := s.ops.SetTone(ictx, org, c.AgentID, c.To); err != nil {
				s.cfg.Log.Warn("positions: inherited tone not applied", "agent", c.AgentID, "err", err)
				continue
			}
		}
		s.audit(ctx, org, a, "position.inherited_applied", pl.p.ID, map[string]any{"agent_id": c.AgentID, "setting": c.Setting, "from": c.From, "to": c.To})
	}
	for _, k := range imp.Kept {
		s.audit(ctx, org, a, "position.own_value_kept", pl.p.ID, map[string]any{"agent_id": k.AgentID, "setting": k.Setting})
	}
}
