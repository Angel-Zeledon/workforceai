package postgres

import (
	"context"
	"errors"
	"time"

	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/outcomes"
)

var _ outcomes.Store = (*Store)(nil)

// ListBaselines reads the baselines of the kinds of work (migration 1020).
func (s *Store) ListBaselines(ctx context.Context, orgID string) ([]outcomes.Baseline, error) {
	return many(ctx, s, orgID, func(r scanner) (outcomes.Baseline, error) {
		var b outcomes.Baseline
		err := r.Scan(&b.Office, &b.Kind, &b.BaselineHours, &b.TargetHours, &b.Note, &b.UpdatedBy, &b.UpdatedAt)
		return b, err
	}, `SELECT office_id, kind, baseline_hours, target_hours, note, updated_by, updated_at FROM work_baselines WHERE org_id=$1 ORDER BY office_id, kind`, orgID)
}

// PutBaseline upserts the baseline of (office, kind).
func (s *Store) PutBaseline(ctx context.Context, orgID string, b outcomes.Baseline) error {
	if b.UpdatedAt.IsZero() {
		b.UpdatedAt = time.Now().UTC()
	}
	return s.exec(ctx, orgID, `INSERT INTO work_baselines (org_id, office_id, kind, baseline_hours, target_hours, note, updated_by, updated_at)
		VALUES ($1,$2,$3,$4,$5,$6,$7,$8)
		ON CONFLICT (org_id, office_id, kind) DO UPDATE SET baseline_hours=EXCLUDED.baseline_hours, target_hours=EXCLUDED.target_hours,
			note=EXCLUDED.note, updated_by=EXCLUDED.updated_by, updated_at=EXCLUDED.updated_at`,
		orgID, b.Office, b.Kind, b.BaselineHours, b.TargetHours, b.Note, b.UpdatedBy, b.UpdatedAt)
}

// DeleteBaseline removes it.
func (s *Store) DeleteBaseline(ctx context.Context, orgID, office, kind string) error {
	return s.exec(ctx, orgID, `DELETE FROM work_baselines WHERE org_id=$1 AND office_id=$2 AND kind=$3`, orgID, office, kind)
}

// GetUsageDetail reads the per-person usage detail switch; disabled when never set.
func (s *Store) GetUsageDetail(ctx context.Context, orgID string) (outcomes.UsageDetail, error) {
	d, err := one(ctx, s, orgID, func(r scanner) (outcomes.UsageDetail, error) {
		var d outcomes.UsageDetail
		err := r.Scan(&d.Enabled, &d.LegalBasis, &d.MinGroup, &d.UpdatedBy, &d.UpdatedAt)
		return d, err
	}, `SELECT enabled, legal_basis, min_group, updated_by, updated_at FROM org_usage_detail WHERE org_id=$1`, orgID)
	if err = mapErr(err); err != nil {
		if errors.Is(err, domain.ErrNotFound) {
			return outcomes.UsageDetail{}, nil
		}
		return outcomes.UsageDetail{}, err
	}
	return d, nil
}

// PutUsageDetail upserts the switch.
func (s *Store) PutUsageDetail(ctx context.Context, orgID string, d outcomes.UsageDetail) error {
	if d.UpdatedAt.IsZero() {
		d.UpdatedAt = time.Now().UTC()
	}
	return s.exec(ctx, orgID, `INSERT INTO org_usage_detail (org_id, enabled, legal_basis, min_group, updated_by, updated_at) VALUES ($1,$2,$3,$4,$5,$6)
		ON CONFLICT (org_id) DO UPDATE SET enabled=EXCLUDED.enabled, legal_basis=EXCLUDED.legal_basis, min_group=EXCLUDED.min_group,
			updated_by=EXCLUDED.updated_by, updated_at=EXCLUDED.updated_at`,
		orgID, d.Enabled, d.LegalBasis, d.MinGroup, d.UpdatedBy, d.UpdatedAt)
}
