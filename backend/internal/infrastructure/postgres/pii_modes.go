package postgres

import (
	"context"
	"errors"

	"github.com/jackc/pgx/v5"

	"aiworkforce/backend/internal/piimode"
)

// Personal-data mode of each department (migration 1180).

type piiModes struct{ s *Store }

// PIIModes adapts the Store to piimode.Store.
func (s *Store) PIIModes() piimode.Store { return piiModes{s} }

func scanPIIMode(r scanner) (piimode.Setting, error) {
	var v piimode.Setting
	err := r.Scan(&v.OfficeID, &v.Mode, &v.UpdatedBy, &v.UpdatedAt)
	v.UpdatedAt = v.UpdatedAt.UTC()
	return v, err
}

func (p piiModes) Get(ctx context.Context, orgID, office string) (piimode.Setting, bool, error) {
	v, err := one(ctx, p.s, orgID, scanPIIMode, `SELECT office_id, mode, updated_by, updated_at FROM office_pii_modes
		WHERE org_id=$1 AND office_id=$2`, orgID, office)
	if errors.Is(err, pgx.ErrNoRows) {
		return piimode.Setting{}, false, nil
	}
	return v, err == nil, err
}

func (p piiModes) Put(ctx context.Context, orgID string, v piimode.Setting) error {
	return p.s.exec(ctx, orgID, `INSERT INTO office_pii_modes (org_id, office_id, mode, updated_by, updated_at)
		VALUES ($1,$2,$3,$4,$5)
		ON CONFLICT (org_id, office_id) DO UPDATE SET mode=EXCLUDED.mode, updated_by=EXCLUDED.updated_by, updated_at=EXCLUDED.updated_at`,
		orgID, v.OfficeID, v.Mode, v.UpdatedBy, v.UpdatedAt)
}
