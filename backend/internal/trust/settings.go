package trust

import (
	"fmt"
	"strings"

	"aiworkforce/backend/internal/domain"
)

// Settings are the evidence rules an organization chooses (migration 1010). Every field has a floor the server
// enforces: the organization may ask for MORE evidence than the platform's minimum, never for less.
type Settings struct {
	// MinCases is how many cases the acceptance test needs before it counts as promotion evidence (floor: DefaultMinCases).
	MinCases int `json:"min_cases"`
	// ShadowTasks is how many tasks the agent proposes in shadow mode, and a person decides alone, before the
	// agreement counts (floor: MinShadowTasks).
	ShadowTasks int `json:"shadow_tasks"`
	// HastySeconds: an approval decided in less than this is flagged as a rubber stamp and does not count as evidence
	// (floor: 1, ceiling: MaxHastySeconds).
	HastySeconds int `json:"hasty_seconds"`
}

// Platform floors and defaults of the evidence rules.
const (
	DefaultMinCases     = 20
	DefaultShadowTasks  = 20
	MinShadowTasks      = 10
	DefaultHastySeconds = 5
	MaxHastySeconds     = 60
	MaxMinCases         = 500
	MaxShadowTasks      = 500
)

// DefaultSettings are the rules of an organization that never chose.
func DefaultSettings() Settings {
	return Settings{MinCases: DefaultMinCases, ShadowTasks: DefaultShadowTasks, HastySeconds: DefaultHastySeconds}
}

// Normalized fills the zero fields with the defaults (a stored row from before a field existed).
func (s Settings) Normalized() Settings {
	if s.MinCases == 0 {
		s.MinCases = DefaultMinCases
	}
	if s.ShadowTasks == 0 {
		s.ShadowTasks = DefaultShadowTasks
	}
	if s.HastySeconds == 0 {
		s.HastySeconds = DefaultHastySeconds
	}
	return s
}

// Validate refuses values below the floors (the minimum of 20 cases cannot be lowered by an organization).
func (s Settings) Validate() error {
	switch {
	case s.MinCases < DefaultMinCases || s.MinCases > MaxMinCases:
		return fmt.Errorf("%w: min_cases must be between %d and %d", domain.ErrInvalid, DefaultMinCases, MaxMinCases)
	case s.ShadowTasks < MinShadowTasks || s.ShadowTasks > MaxShadowTasks:
		return fmt.Errorf("%w: shadow_tasks must be between %d and %d", domain.ErrInvalid, MinShadowTasks, MaxShadowTasks)
	case s.HastySeconds < 1 || s.HastySeconds > MaxHastySeconds:
		return fmt.Errorf("%w: hasty_seconds must be between 1 and %d", domain.ErrInvalid, MaxHastySeconds)
	}
	return nil
}

// sameActor compares two user identifiers the way the rest of the platform does (case-insensitive, trimmed).
func sameActor(a, b string) bool {
	a, b = strings.ToLower(strings.TrimSpace(a)), strings.ToLower(strings.TrimSpace(b))
	return a != "" && a == b
}
