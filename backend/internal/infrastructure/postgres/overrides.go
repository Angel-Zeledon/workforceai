package postgres

import (
	"context"

	"github.com/jackc/pgx/v5"

	"aiworkforce/backend/internal/deptdefaults"
	"aiworkforce/backend/internal/overrides"
)

// OverridesStore implements overrides.Store on Postgres (migration 945). Every call runs through WithOrgTx, so
// Row-Level Security isolates the organizations; the org_id filters are a second barrier.
type OverridesStore struct{ S *Store }

var _ overrides.Store = (*OverridesStore)(nil)

func (s *OverridesStore) Of(ctx context.Context, org, agentID string) (map[string]bool, error) {
	rows, err := many(ctx, s.S, org, func(r scanner) (string, error) {
		var v string
		return v, r.Scan(&v)
	}, `SELECT setting FROM agent_overrides WHERE org_id=$1 AND agent_id=$2`, org, agentID)
	out := map[string]bool{}
	for _, v := range rows {
		out[v] = true
	}
	return out, err
}

func (s *OverridesStore) Set(ctx context.Context, org, agentID, setting, by string) error {
	return s.S.exec(ctx, org, `INSERT INTO agent_overrides (org_id, agent_id, setting, set_by) VALUES ($1,$2,$3,$4)
		ON CONFLICT (org_id, agent_id, setting) DO UPDATE SET set_by=EXCLUDED.set_by, set_at=now()`, org, agentID, setting, by)
}

func (s *OverridesStore) Clear(ctx context.Context, org, agentID, setting string) error {
	return s.S.exec(ctx, org, `DELETE FROM agent_overrides WHERE org_id=$1 AND agent_id=$2 AND setting=$3`, org, agentID, setting)
}

// DeptDefaultsStore implements deptdefaults.Store on Postgres (migration 946).
type DeptDefaultsStore struct{ S *Store }

var _ deptdefaults.Store = (*DeptDefaultsStore)(nil)

func scanDefaults(r scanner) (deptdefaults.Defaults, error) {
	var d deptdefaults.Defaults
	err := r.Scan(&d.OfficeID, &d.DefaultLevel, &d.SpendCapUSD, &d.NothingLeaves, &d.UpdatedBy, &d.UpdatedAt)
	return d, err
}

const defaultsCols = `office_id, default_level, spend_cap_usd, nothing_leaves, updated_by, updated_at`

func (s *DeptDefaultsStore) Get(ctx context.Context, org, officeID string) (deptdefaults.Defaults, error) {
	rows, err := many(ctx, s.S, org, scanDefaults, `SELECT `+defaultsCols+` FROM office_defaults WHERE org_id=$1 AND office_id=$2`, org, officeID)
	if err != nil || len(rows) == 0 {
		return deptdefaults.Defaults{OfficeID: officeID}, err
	}
	return rows[0], nil
}

func (s *DeptDefaultsStore) Put(ctx context.Context, org string, d deptdefaults.Defaults) error {
	return s.S.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		_, err := tx.Exec(ctx, `INSERT INTO office_defaults (org_id, office_id, default_level, spend_cap_usd, nothing_leaves, updated_by, updated_at)
			VALUES ($1,$2,$3,$4,$5,$6,$7)
			ON CONFLICT (org_id, office_id) DO UPDATE SET default_level=EXCLUDED.default_level, spend_cap_usd=EXCLUDED.spend_cap_usd,
				nothing_leaves=EXCLUDED.nothing_leaves, updated_by=EXCLUDED.updated_by, updated_at=EXCLUDED.updated_at`,
			org, d.OfficeID, d.DefaultLevel, d.SpendCapUSD, d.NothingLeaves, d.UpdatedBy, d.UpdatedAt)
		return err
	})
}
