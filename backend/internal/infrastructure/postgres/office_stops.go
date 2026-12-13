package postgres

import (
	"context"

	"aiworkforce/backend/internal/controls"
)

// The stopped departments (migration 1341): controls.OfficeStore on the same store as the other controls.
var _ controls.OfficeStore = (*ConnStore)(nil)

func (c *ConnStore) ListOfficeStops(ctx context.Context, org string) ([]controls.OfficeStop, error) {
	return many(ctx, c.S, org, func(r scanner) (controls.OfficeStop, error) {
		var s controls.OfficeStop
		err := r.Scan(&s.OfficeID, &s.Reason, &s.StoppedBy, &s.StoppedAt)
		return s, err
	}, `SELECT department_id, reason, stopped_by, stopped_at FROM office_stops WHERE org_id=$1 ORDER BY stopped_at`, org)
}

func (c *ConnStore) PutOfficeStop(ctx context.Context, org string, s controls.OfficeStop) error {
	return c.S.exec(ctx, org, `INSERT INTO office_stops (org_id, department_id, reason, stopped_by, stopped_at) VALUES ($1,$2,$3,$4,$5)
		ON CONFLICT (org_id, department_id) DO UPDATE SET reason=EXCLUDED.reason, stopped_by=EXCLUDED.stopped_by, stopped_at=EXCLUDED.stopped_at`,
		org, s.OfficeID, s.Reason, s.StoppedBy, s.StoppedAt)
}

func (c *ConnStore) DeleteOfficeStop(ctx context.Context, org, officeID string) error {
	return c.S.exec(ctx, org, `DELETE FROM office_stops WHERE org_id=$1 AND department_id=$2`, org, officeID)
}
