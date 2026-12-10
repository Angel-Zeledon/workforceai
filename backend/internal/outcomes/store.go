package outcomes

import (
	"context"
	"fmt"
	"strings"
	"time"

	"aiworkforce/backend/internal/domain"
)

// Store keeps the baselines the leaders entered and the per-person detail switch (memory and Postgres implement it).
type Store interface {
	ListBaselines(ctx context.Context, orgID string) ([]Baseline, error)
	// PutBaseline creates or replaces the baseline of (office, kind).
	PutBaseline(ctx context.Context, orgID string, b Baseline) error
	// DeleteBaseline removes it; a baseline that is not there is not an error.
	DeleteBaseline(ctx context.Context, orgID, office, kind string) error

	// GetUsageDetail returns the switch; the zero value (disabled) when it was never set.
	GetUsageDetail(ctx context.Context, orgID string) (UsageDetail, error)
	PutUsageDetail(ctx context.Context, orgID string, d UsageDetail) error
}

// UsageDetail says whether the company sees the use of the agents with the names of the people. By default it does
// not: usage is aggregated per department, agent and kind of work. Turning it on needs the company to declare the
// legal basis (or the agreement with the workers' representatives) and it is audited; employees are told.
type UsageDetail struct {
	Enabled    bool   `json:"enabled"`
	LegalBasis string `json:"legal_basis"`
	// MinGroup is the smallest group (people of a department) whose use is shown while the detail is off: a smaller one
	// shows no figures at all, since with two or three people the aggregate says who did what. 0 = DefaultMinGroup. The
	// company may raise it, never lower it under DefaultMinGroup.
	MinGroup  int       `json:"min_group"`
	UpdatedBy string    `json:"updated_by,omitempty"`
	UpdatedAt time.Time `json:"updated_at"`
}

const (
	MinLegalBasis = 10
	MaxLegalBasis = 500
	// DefaultMinGroup is the least people a department needs for its usage figures to be shown (re-identification).
	DefaultMinGroup = 5
	// MaxMinGroup is the most a company may ask for.
	MaxMinGroup = 50
)

// EffectiveMinGroup is the group size under which the use of a department is not shown.
func (d UsageDetail) EffectiveMinGroup() int {
	if d.MinGroup < DefaultMinGroup {
		return DefaultMinGroup
	}
	return d.MinGroup
}

// SmallGroup reports whether a department of n people is too small to show its usage figures: only while the company
// has not recorded the legal basis for the named detail (with it, the figures are not anonymous anyway).
func (d UsageDetail) SmallGroup(n int) bool { return !d.Enabled && n < d.EffectiveMinGroup() }

// Validate: enabling needs a declared legal basis; disabling clears it.
func (d *UsageDetail) Validate() error {
	d.LegalBasis = strings.TrimSpace(d.LegalBasis)
	if d.MinGroup != 0 && (d.MinGroup < DefaultMinGroup || d.MinGroup > MaxMinGroup) {
		return fmt.Errorf("%w: the smallest group shown is between %d and %d people", domain.ErrInvalid, DefaultMinGroup, MaxMinGroup)
	}
	if !d.Enabled {
		d.LegalBasis = ""
		return nil
	}
	n := len([]rune(d.LegalBasis))
	if n < MinLegalBasis || n > MaxLegalBasis {
		return fmt.Errorf("%w: declare the legal basis or the agreement with the workers' representatives (%d to %d characters)", domain.ErrInvalid, MinLegalBasis, MaxLegalBasis)
	}
	return nil
}
