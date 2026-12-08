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
	Enabled    bool      `json:"enabled"`
	LegalBasis string    `json:"legal_basis"`
	UpdatedBy  string    `json:"updated_by,omitempty"`
	UpdatedAt  time.Time `json:"updated_at"`
}

const (
	MinLegalBasis = 10
	MaxLegalBasis = 500
)

// Validate: enabling needs a declared legal basis; disabling clears it.
func (d *UsageDetail) Validate() error {
	d.LegalBasis = strings.TrimSpace(d.LegalBasis)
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
