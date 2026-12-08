package positions

import (
	"context"
	"math"
	"strings"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/catalog"
	"aiworkforce/backend/internal/overrides"
	"aiworkforce/backend/internal/roles"
)

// What a position limits and what it starts its occupants with (spec 2026-12-07, P4). The strictest limit wins:
// the autonomy ceiling of an agent is the lower of its specialty's and the ones of its position and of the positions
// above it; the monthly cap is the lower positive of its own and the ones of its position and of the positions above.

// directionOnly: only the direction (an administrator, or the open demo) loosens a limit; a department leader may only
// lower what is already there.
func directionOnly(a Actor) bool { return !(a.Admin || a.Open) }

// applyInput copies the optional fields of an input onto the position p (already normalized from the same input),
// keeping cur's value for what was omitted, and validates them. all are the positions of the department (p's chain is
// resolved through them to check the default level against the ceilings above).
func applyInput(a Actor, in Input, cur Position, p *Position, all []Position) error {
	p.Capacity, p.SuggestedSpecialty, p.AutonomyCeiling, p.SpendCapUSD = cur.Capacity, cur.SuggestedSpecialty, cur.AutonomyCeiling, cur.SpendCapUSD
	p.DefaultLevel, p.DefaultTone = cur.DefaultLevel, cur.DefaultTone
	if in.Capacity != nil {
		if *in.Capacity < 0 || *in.Capacity > MaxCapacity {
			return invalid("capacity_invalid", "the capacity must be between 0 (unlimited) and %d", MaxCapacity)
		}
		p.Capacity = *in.Capacity
	}
	if in.SuggestedSpecialty != nil {
		sp := strings.TrimSpace(*in.SuggestedSpecialty)
		if sp != "" {
			if _, ok := roles.Get(sp); !ok {
				return invalid("specialty_invalid", "unknown specialty")
			}
		}
		p.SuggestedSpecialty = sp
	}
	if in.AutonomyCeiling != nil {
		c := strings.TrimSpace(*in.AutonomyCeiling)
		if c != "" && roles.AutonomyRank(c) == 0 {
			return invalid("ceiling_invalid", "unknown autonomy level")
		}
		p.AutonomyCeiling = c
	}
	if in.SpendCapUSD != nil {
		v := *in.SpendCapUSD
		if math.IsNaN(v) || math.IsInf(v, 0) || v < 0 || v > MaxSpendCapUSD {
			return invalid("spend_cap_invalid", "the monthly cap must be a positive amount (0 = no cap)")
		}
		p.SpendCapUSD = math.Round(v*100) / 100
	}
	if in.DefaultLevel != nil {
		l := strings.TrimSpace(*in.DefaultLevel)
		if l != "" && roles.AutonomyRank(l) == 0 {
			return invalid("default_level_invalid", "unknown autonomy level")
		}
		p.DefaultLevel = l
	}
	if in.DefaultTone != nil {
		t := strings.TrimSpace(*in.DefaultTone)
		if t != "" {
			n, ok := catalog.NormalizeTone(t)
			if !ok {
				return invalid("tone_invalid", "unknown tone")
			}
			t = n
		}
		p.DefaultTone = t
	}
	// a department leader only lowers: the direction decided what is there
	if cur.ID != "" && directionOnly(a) {
		if cur.AutonomyCeiling != "" && (p.AutonomyCeiling == "" || roles.AutonomyRank(p.AutonomyCeiling) > roles.AutonomyRank(cur.AutonomyCeiling)) {
			return forbidden("limits_only_down", "only the direction can raise or remove a limit; a leader can only lower it")
		}
		if cur.SpendCapUSD > 0 && (p.SpendCapUSD == 0 || p.SpendCapUSD > cur.SpendCapUSD) {
			return forbidden("limits_only_down", "only the direction can raise or remove a limit; a leader can only lower it")
		}
	}
	if p.DefaultLevel != "" {
		eff := p.AutonomyCeiling
		if p.ReportsTo != "" {
			eff = application.StrictestCeiling(eff, chainLimits(all, find(all, p.ReportsTo)).AutonomyCeiling)
		}
		if eff != "" && roles.AutonomyRank(p.DefaultLevel) > roles.AutonomyRank(eff) {
			return invalid("default_level_above_ceiling", "the starting level cannot be above the ceiling of the position")
		}
	}
	return nil
}

// chainLimits are the limits of a position and of every position above it: the strictest of each.
func chainLimits(all []Position, p Position) application.PositionLimits {
	byID := make(map[string]Position, len(all))
	for _, x := range all {
		byID[x.ID] = x
	}
	l := application.PositionLimits{AutonomyCeiling: p.AutonomyCeiling, SpendCapUSD: p.SpendCapUSD, DefaultLevel: p.DefaultLevel}
	for id, n := p.ReportsTo, 0; id != "" && n <= len(all); n++ {
		x, ok := byID[id]
		if !ok {
			break
		}
		l.AutonomyCeiling = application.StrictestCeiling(l.AutonomyCeiling, x.AutonomyCeiling)
		l.SpendCapUSD = application.StrictestCap(l.SpendCapUSD, x.SpendCapUSD)
		id = x.ReportsTo
	}
	return l
}

// PositionLimits implements application.PositionLimitsFunc: the limits of the position an agent holds right now, with
// those of the positions above it (no position = no limits). An error means "unknown": the callers fail closed.
func (s *Service) PositionLimits(ctx context.Context, org, agentID string) (application.PositionLimits, error) {
	p, ok, err := s.PositionOf(ctx, org, agentID)
	if err != nil || !ok {
		return application.PositionLimits{}, err
	}
	all, err := s.cfg.Store.ListPositions(ctx, org, p.OfficeID)
	if err != nil {
		return application.PositionLimits{}, err
	}
	return chainLimits(all, p), nil
}

// full reports whether a position has no free place for another agent (the agent itself, when it already holds it,
// does not count).
func full(p Position, agentID string) bool {
	if p.Capacity <= 0 {
		return false
	}
	n := 0
	for _, o := range p.Occupants {
		if o != agentID {
			n++
		}
	}
	return n >= p.Capacity
}

func fullErr(p Position) error {
	return conflict("position_full", "the position %q has no free place", p.Name)
}

// settle puts an occupant inside the limits of its position and, when it has just been hired into it (fresh), gives it
// the starting level and tone of the position. Nothing here fails the caller: an occupant whose level cannot be
// written now is still held back at runtime by the ceiling (application.PositionLimitsFunc).
func (s *Service) settle(ctx context.Context, org string, a Actor, agentID string, p Position, lim application.PositionLimits, fresh bool) {
	if s.ops == nil {
		return
	}
	ag, err := s.ops.GetAgent(ctx, org, agentID)
	if err != nil {
		s.cfg.Log.Warn("positions: agent not read to settle it", "agent", agentID, "err", err)
		return
	}
	ceiling := application.StrictestCeiling(roles.AutonomyCeiling(ag.Role), lim.AutonomyCeiling)
	want := ag.Autonomy
	if fresh && p.DefaultLevel != "" {
		want = p.DefaultLevel
	}
	if roles.AutonomyRank(want) > roles.AutonomyRank(ceiling) {
		want = ceiling
	}
	if want != ag.Autonomy {
		if err := s.ops.SetLevel(ctx, org, agentID, want, a.ID); err != nil {
			s.cfg.Log.Warn("positions: level not applied", "agent", agentID, "to", want, "err", err)
		} else {
			s.audit(ctx, org, a, "position.level_applied", p.ID, map[string]any{"agent_id": agentID, "from": ag.Autonomy, "to": want, "fresh": fresh})
		}
	}
	if fresh && p.DefaultTone != "" {
		if err := s.ops.SetTone(overrides.WithInherited(ctx), org, agentID, p.DefaultTone); err != nil {
			s.cfg.Log.Warn("positions: tone not applied", "agent", agentID, "err", err)
		}
	}
}

// settleAll puts every occupant of the given positions (and of the positions below them, which inherit) inside the
// limits of its position: after a ceiling is lowered.
func (s *Service) settleAll(ctx context.Context, org string, a Actor, all []Position) {
	for _, p := range all {
		lim := chainLimits(all, p)
		for _, agent := range p.Occupants {
			s.settle(ctx, org, a, agent, p, lim, false)
		}
	}
}
