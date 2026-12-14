package domain

import (
	"fmt"
	"slices"
)

// Alert thresholds of a spending cap: the percentages of the cap at which the people who answer for the budget are told
// (once per threshold and period). A cap nobody configured keeps what it always had (the notice at 80 %; at 100 % and
// every +10 % above only for a cap in «avisar» mode); a configured list is exactly what the cap tells.

// DefaultAlertPcts is what the screens propose for a cap: 80 % and 100 %.
var DefaultAlertPcts = []int{80, 100}

// MaxAlertPcts bounds the list; MaxAlertPct bounds one threshold (a warn-mode cap may be overspent by far).
const (
	MaxAlertPcts = 8
	MaxAlertPct  = 300
)

// NormalizeAlertPcts validates a list of thresholds and returns it sorted without duplicates. An empty list means
// "nobody configured it" (the legacy behaviour).
func NormalizeAlertPcts(in []int) ([]int, error) {
	if len(in) > MaxAlertPcts {
		return nil, fmt.Errorf("%w: at most %d alert thresholds", ErrInvalid, MaxAlertPcts)
	}
	out := make([]int, 0, len(in))
	for _, p := range in {
		if p < 1 || p > MaxAlertPct {
			return nil, fmt.Errorf("%w: an alert threshold is a percentage between 1 and %d", ErrInvalid, MaxAlertPct)
		}
		if !slices.Contains(out, p) {
			out = append(out, p)
		}
	}
	slices.Sort(out)
	return out, nil
}

// HighestReached returns the highest threshold of the sorted list that pct has reached (0 = none).
func HighestReached(pcts []int, pct float64) int {
	best := 0
	for _, t := range pcts {
		if pct+1e-9 >= float64(t) && t > best {
			best = t
		}
	}
	return best
}
