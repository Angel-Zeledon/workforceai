package postgres

import (
	"context"

	"aiworkforce/backend/internal/application"
)

var _ application.DeptTierCapStore = (*Store)(nil)

// ListDeptTierCaps returns the tier ceiling of each department that has one (migration 1660, RLS by organization).
func (s *Store) ListDeptTierCaps(ctx context.Context, orgID string) (map[string]string, error) {
	type row struct{ office, tier string }
	rows, err := many(ctx, s, orgID, func(r scanner) (row, error) {
		var x row
		return x, r.Scan(&x.office, &x.tier)
	}, `SELECT office_id, max_tier FROM dept_model_tier_caps WHERE org_id=$1`, orgID)
	if err != nil {
		return nil, err
	}
	out := make(map[string]string, len(rows))
	for _, x := range rows {
		out[x.office] = x.tier
	}
	return out, nil
}

// PutDeptTierCap sets the ceiling of a department.
func (s *Store) PutDeptTierCap(ctx context.Context, orgID, officeID, tier, by string) error {
	return s.exec(ctx, orgID, `INSERT INTO dept_model_tier_caps (org_id, office_id, max_tier, updated_by) VALUES ($1,$2,$3,$4)
		ON CONFLICT (org_id, office_id) DO UPDATE SET max_tier=EXCLUDED.max_tier, updated_by=EXCLUDED.updated_by, updated_at=now()`,
		orgID, officeID, tier, by)
}

// DeleteDeptTierCap removes the ceiling of a department (it inherits again).
func (s *Store) DeleteDeptTierCap(ctx context.Context, orgID, officeID string) error {
	return s.exec(ctx, orgID, `DELETE FROM dept_model_tier_caps WHERE org_id=$1 AND office_id=$2`, orgID, officeID)
}
