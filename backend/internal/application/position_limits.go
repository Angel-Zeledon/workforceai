package application

import (
	"context"

	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/roles"
)

// Limits of the position an agent holds (internal/positions): the highest autonomy its occupants may reach and the
// monthly spend of each occupant. The strictest limit always wins: the effective autonomy ceiling of an agent is the
// lower of its specialty's (roles.AutonomyCeiling) and its position's; the effective monthly cap is the lower positive
// of its own cap and its position's. A position that reports to another already carries the limits of its superiors
// (positions.Service resolves the chain), so this layer only sees the result.

// PositionLimits is what the position of an agent allows. Zero values mean "no limit of the position".
type PositionLimits struct {
	AutonomyCeiling string  `json:"autonomy_ceiling"` // "" = none; suggest | approve_each | rules | autonomous
	SpendCapUSD     float64 `json:"spend_cap_usd"`    // monthly, per occupant; 0 = none
	// DefaultLevel is the level the position itself starts a new occupant with ("" = none): it comes before the
	// organization's default level, being the more specific.
	DefaultLevel string `json:"default_level"`
}

// PositionLimitsFunc resolves the limits of the position an agent holds (no position = zero limits). An error means
// "unknown": the callers fail closed where a limit protects (autonomy is never raised, a call is not let through).
type PositionLimitsFunc func(ctx context.Context, org, agentID string) (PositionLimits, error)

// StrictestCeiling is the lower of two autonomy ceilings; "" (no ceiling) never wins over a real one, and an
// unknown value counts as the lowest level.
func StrictestCeiling(a, b string) string {
	switch {
	case a == "":
		return b
	case b == "":
		return a
	}
	if roles.AutonomyRank(b) < roles.AutonomyRank(a) {
		return b
	}
	return a
}

// StrictestCap is the lower positive of two caps (0 = none).
func StrictestCap(a, b float64) float64 {
	switch {
	case a <= 0:
		return b
	case b <= 0:
		return a
	case b < a:
		return b
	}
	return a
}

// EffectiveCeiling is the highest autonomy the agent may reach: its specialty's ceiling and its position's, the
// strictest. When the position cannot be read it answers the lowest level (fail closed: autonomy is not raised
// on a guess), and err says so.
func (f PositionLimitsFunc) EffectiveCeiling(ctx context.Context, org string, a domain.Agent) (string, error) {
	c := roles.AutonomyCeiling(a.Role)
	if f == nil {
		return c, nil
	}
	l, err := f(ctx, org, a.ID)
	if err != nil {
		return "suggest", err
	}
	return StrictestCeiling(c, l.AutonomyCeiling), nil
}

// SpendCap is the monthly cap that applies to an agent given its own: the strictest with its position's. An unknown
// position fails closed to the agent's own cap (the call still runs under every other cap).
func (f PositionLimitsFunc) SpendCap(ctx context.Context, org, agentID string, own float64) float64 {
	if f == nil {
		return own
	}
	l, err := f(ctx, org, agentID)
	if err != nil {
		return own
	}
	return StrictestCap(own, l.SpendCapUSD)
}
